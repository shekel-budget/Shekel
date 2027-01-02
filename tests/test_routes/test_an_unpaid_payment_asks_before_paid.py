"""
Shekel Budget App -- an unpaid payment is in no typed balance, so Paid asks first

**ruling#6698** (developer 2026-12-24), task#6702.  A card's website drops as soon as he pays
(ruling#6700), so a payment dated by the balance he typed could be in it or not, and only he
knows.  Marking one paid therefore asks "Is this payment already in the $800.00 you typed for
Jan 17?", and a Yes given of an unpaid payment IS its Paid, on the day he says it was sent.

**The example.**  Checking opens at $1,000.00, $800.00 is bought on the card Jan 3, and $200.00
is planned from checking for Jan 16.  $800.00 is typed for Jan 17.  By hand, on Jan 30:

* **Yes**: the $800.00 already counts it.  The card owes $800.00 and checking holds
  1,000 - 200 = $800.00.
* **No**: it comes off after.  The card owes 800 - 200 = $600.00 and checking holds $800.00.

**The failing control**, measured at 1acc8d187: Paid pressed counted it inside the balance and
asked nobody, so the card owed $800.00 either way.

Every save posts what the page rendered, with what a person typed over it.
"""

import json
from datetime import date
from decimal import Decimal

import pytest

from app import ref_cache
from app.enums import StatusEnum
from app.extensions import db
from app.models.transfer import Transfer
from app.services import cash_anchor_service, cash_ledger, transfer_service
from app.services.liability_sign import owed
from app.services.opening_service import BooksOpening, apply_opening_restatement
from app.utils.balance_predicates import is_projected
from tests._card_charges import plan_charge
from tests._card_payments import checking_and_card, one_off_payment
from tests._card_terms import a_visa
from tests._events import BankDay, HowKnown, event_of, events_of, matched
from tests._held_clock import held_at
from tests._reconcile_ticks import panel_of, sides_of, tick_and_save
from tests._test_helpers import create_account_via_service
from tests._form_controls import BrowserHoldsThePress, press
from tests._typed_balances import balance_it_is_not_in, say_checking_holds
from tests.test_routes._reconcile_page import payment_on_the_cards_statement
from tests.test_routes.test_a_typed_payoff_asks_about_the_balance import (
    _answer,
    _List,
    _said,
    _typed,
    _words,
)
from tests.test_routes.test_card_repeating_row_moved import _save

_JAN_2 = date(2026, 1, 2)
_JAN_3 = date(2026, 1, 3)
_JAN_4 = date(2026, 1, 4)
_JAN_5 = date(2026, 1, 5)
_JAN_10 = date(2026, 1, 10)
_JAN_15 = date(2026, 1, 15)
_JAN_16 = date(2026, 1, 16)
_JAN_17 = date(2026, 1, 17)
_JAN_18 = date(2026, 1, 18)
_JAN_20 = date(2026, 1, 20)
_JAN_30 = date(2026, 1, 30)

#: ``(checking, what the card owes)`` on Jan 30, by hand above.
_IN_IT = (Decimal("800.00"), Decimal("800.00"))
_NOT_IN_IT = (Decimal("800.00"), Decimal("600.00"))

_ASKS = "Is this payment already in the $800.00 you typed for Jan 17?"
_WAITS = (
    "Not marked Paid yet. Say whether this payment is already in the balance you typed for "
    "the card."
)


@pytest.fixture(name="on_jan_17", autouse=True)
def _on_jan_17():
    """Today is Jan 17, the day the balance is typed, from before the client signs in."""
    with held_at(_JAN_17):
        yield


@pytest.fixture(name="client")
def _client(request):
    """The signed-in client."""
    return request.getfixturevalue("auth_client")


@pytest.fixture(name="card")
def _the_card(seed_user, seed_periods):
    """The module's card: $800.00 bought on it Jan 3."""
    card = a_visa(seed_user)
    plan_charge(seed_user, card, seed_periods[0], "800.00", _JAN_3)
    return card


@pytest.fixture(name="extra")
def _the_payment(seed_user, seed_periods, card):
    """The module's payment: $200.00 from checking, planned for Jan 16."""
    return one_off_payment(seed_user, card, seed_periods[1], "200.00", _JAN_16)


@pytest.fixture(name="balance")
def _the_balance(request, card):
    """$800.00 typed for the card for Jan 17.

    *extra* is planned before the balance is typed.
    """
    request.getfixturevalue("extra")
    return _typed(card, "800.00")


def _opened(seed_user, owes, on):
    """A card whose records start on *on*, owing *owes*, through the account factory."""
    card = create_account_via_service(
        seed_user, db.session, "Credit Card", "Visa",
        anchor_balance=-Decimal(owes), observed_on=on,
    )
    db.session.commit()
    return card


def _ends_at(seed_user, card, on=_JAN_30):
    """``(checking, what the card owes)`` on *on*, read on Jan 17."""
    db.session.expire_all()
    checking, held = checking_and_card(seed_user, card, _JAN_17, on)
    return checking, -held


def _popup(client, row, query=""):
    """*row*'s popup, opened from checking's cell on the grid."""
    response = client.get(
        f"/transfers/{row.id}/full-edit?leg_account_id={row.from_account_id}{query}",
    )
    assert response.status_code == 200
    return response


def _pressed(client, row, says, *, query="", **typed):
    """Press *says*, ``None`` for Enter, on *row*'s popup, and re-read the row.

    *typed* goes over what its boxes hold.
    """
    response = press(
        _popup(client, row, query).get_data(as_text=True), says, **typed,
    ).send(client)
    db.session.expire_all()
    return response


def _days(row):
    """The day and basis of each side of *row*, the paying account's first."""
    sides = sides_of(row)
    return [sides[account][:2] for account in (row.from_account_id, row.to_account_id)]


def _status(member):
    """*member*'s id as a page posts it."""
    return str(ref_cache.status_id(member))


class TestOneClickPaidAsks:
    """The grid's tick and the Paid on a phone's row, which have nowhere to answer."""

    @pytest.mark.parametrize("surface", [
        {}, {"render": "mobile_card", "card_prefix": "tp"},
    ], ids=["grid", "phone"])
    @pytest.mark.usefixtures("balance")
    def test_it_saves_nothing_and_opens_the_popup(self, client, extra, surface):
        """The answer raises ``askBeforePaid`` on the button and leaves the page as it is."""
        checking = extra.from_account_id
        response = client.post(
            f"/transfers/instance/{extra.id}/mark-done",
            data={"leg_account_id": str(checking), **surface},
        )

        assert (response.status_code, response.data) == (400, b"")
        assert response.headers["HX-Reswap"] == "none"
        assert json.loads(response.headers["HX-Trigger"]) == {
            "askBeforePaid": {"xferId": extra.id, "legAccountId": checking},
        }
        db.session.expire_all()
        assert is_projected(extra)
        assert (events_of(extra), extra.after_balance_id) == ((), None)

    @pytest.mark.parametrize("already_in", [True, False])
    def test_the_popup_it_opens(
        self, client, seed_user, card, extra, balance, already_in,
    ):
        """Neither answer chosen, and Enter means Mark paid there, since Paid was pressed."""
        page = _popup(client, extra, "&paid_waits=1")
        assert _WAITS in _words(page) and _ASKS in _words(page)
        assert (
            "It is marked Paid, and comes off what the card owes after that balance."
        ) in _words(page)
        with pytest.raises(BrowserHoldsThePress, match="balance_answer"):
            press(page.get_data(as_text=True), None)

        response = _pressed(
            client, extra, None, query="&paid_waits=1",
            balance_answer=_said(balance, already_in),
        )

        assert response.status_code == 200
        assert response.headers["HX-Trigger"] == "gridRefresh"
        assert extra.status_id == ref_cache.status_id(StatusEnum.DONE)
        assert balance_it_is_not_in(extra, card) == (None if already_in else balance)
        assert _ends_at(seed_user, card) == (_IN_IT if already_in else _NOT_IN_IT)
        assert _ends_at(seed_user, card, _JAN_17) == (
            _IN_IT if already_in else _NOT_IN_IT
        )

    def test_answered_since_on_another_page(self, client, extra, balance):
        """No given meanwhile: nothing waits, so the popup opens as it always does."""
        assert _save(client, extra, **_answer(balance, False)).status_code == 200
        page = _popup(client, extra, "&paid_waits=1")

        assert _WAITS not in _words(page)
        assert "act" not in press(page.get_data(as_text=True), None).posted

    def test_once_answered_it_marks_it_paid(self, client, seed_user, card, extra, balance):
        """No, then the tick: Paid, and still not in the balance."""
        assert _save(client, extra, **_answer(balance, False)).status_code == 200
        response = client.post(f"/transfers/instance/{extra.id}/mark-done", data={})

        assert response.status_code == 200
        db.session.expire_all()
        assert balance_it_is_not_in(extra, card) == balance
        assert _ends_at(seed_user, card, _JAN_17) == _NOT_IN_IT


class TestTheQuestionInThePopup:
    """It stands open on a payment of his own amount until somebody answers."""

    @pytest.mark.usefixtures("balance")
    def test_it_stands_open(self, client, seed_user, extra):
        """Neither chosen, what each does said under it, and the day it was planned filled in."""
        page = _popup(client, extra)
        words = _words(page)

        assert _ASKS in words and "data-asks-of-" not in words
        assert "Mark it Paid, sent on" in words
        assert (
            f"It stays unpaid, still to leave {seed_user['account'].name}." in words
        )
        assert 'value="2026-01-16" max="2026-01-17"' in words
        assert 'checked' not in words

    @pytest.mark.parametrize("says", ["Save", "Mark paid"])
    @pytest.mark.usefixtures("balance")
    def test_every_save_waits_for_it(self, client, extra, says):
        """A note alone, or Mark paid: the browser holds the press until one is chosen."""
        page = _popup(client, extra).get_data(as_text=True)
        with pytest.raises(BrowserHoldsThePress, match="balance_answer"):
            press(page, says, notes="From the joint account")

    @pytest.mark.usefixtures("balance")
    def test_cancel_does_not(self, client, seed_user, card, extra):
        """Never sent, so it is cancelled: $1,000.00 stays and $800.00 is owed."""
        response = client.post(f"/transfers/instance/{extra.id}/cancel", data={})

        assert response.status_code == 200
        assert _ends_at(seed_user, card) == (Decimal("1000.00"), Decimal("800.00"))
        assert "Is this payment already in" not in _words(_popup(client, extra))

    def test_no_leaves_it_unpaid(self, client, seed_user, card, extra, balance):
        """Still to leave: today both read as before, and on Jan 30 it has left."""
        response = _pressed(client, extra, "Save", balance_answer=_said(balance, False))

        assert response.headers["HX-Trigger"] == "balanceChanged"
        assert is_projected(extra)
        assert extra.after_balance_id == balance
        assert _ends_at(seed_user, card, _JAN_17) == (Decimal("1000.00"), Decimal("800.00"))
        assert _ends_at(seed_user, card) == _NOT_IN_IT

    def test_yes_marks_it_paid_on_the_day_given(
        self, client, seed_user, card, extra, balance,
    ):
        """Save pressed and Jan 15 typed: Paid, on both accounts, Jan 15.

        The card's side is in the balance he said had it (a Decision on step#6768), on the day
        he gave.
        """
        response = _pressed(
            client, extra, "Save", balance_answer=_said(balance, True),
            balance_sent_on=_JAN_15.isoformat(),
        )

        assert response.headers["HX-Trigger"] == "gridRefresh"
        assert extra.status_id == ref_cache.status_id(StatusEnum.DONE)
        paying, on_the_card = event_of(extra).sides
        assert on_the_card.after_balance_id is None
        assert paying.bank_day == BankDay(_JAN_15, HowKnown.OWNER)
        assert on_the_card.bank_day == BankDay(_JAN_15, HowKnown.OWNER)
        assert on_the_card.in_balance_id == balance
        assert _ends_at(seed_user, card) == _IN_IT

    def test_no_and_paid(self, client, seed_user, card, extra, balance):
        """No, with Paid pressed: sent since, so it comes off the $800.00 today."""
        _pressed(client, extra, "Mark paid", balance_answer=_said(balance, False))

        assert not is_projected(extra)
        assert balance_it_is_not_in(extra, card) == balance
        assert _ends_at(seed_user, card, _JAN_17) == _NOT_IN_IT

    @pytest.mark.parametrize("paycheck,due,filled", [
        (1, _JAN_16, _JAN_16),
        (0, _JAN_5, _JAN_17),
        (1, None, _JAN_17),
        (0, None, _JAN_17),
    ], ids=["running", "ended", "undated-running", "undated-ended"])
    def test_the_day_filled_in(
        self, client, seed_user, seed_periods, card, paycheck, due, filled,
    ):
        """Its own date while its paycheck runs on Jan 17, else Jan 17.

        One nobody gave a date is due the day it was added, Jan 17 (ruling#2965).
        """
        row = one_off_payment(seed_user, card, seed_periods[paycheck], "200.00", due)
        _typed(card, "800.00")

        assert f'value="{filled}" max="2026-01-17"' in _words(_popup(client, row))

    @pytest.mark.parametrize("typed,says", [
        (
            {"status_id": StatusEnum.CANCELLED},
            "A payment already in the balance you typed was sent, so it cannot be Cancelled "
            "as well.",
        ),
        ({"balance_sent_on": ""}, "Say which day the payment already in the balance was sent."),
        (
            {"balance_sent_on": _JAN_18.isoformat()},
            "A payment sent Jan 18 cannot be in the balance you typed for Jan 17.",
        ),
    ], ids=["cancelled", "no-day", "after-the-balance"])
    def test_a_yes_that_cannot_be(self, client, extra, balance, typed, says):
        """Refused whole, and the popup drawn again saying why."""
        posted = {**_answer(balance, True), **typed}
        if "status_id" in posted:
            posted["status_id"] = _status(posted["status_id"])
        response = _save(client, extra, **posted)

        assert response.status_code == 400
        assert response.headers["HX-Retarget"] == f"#xfer-full-edit-{extra.id}"
        assert f"Nothing was saved. {says}" in _words(response)
        assert "press again to go ahead" not in _words(response)
        db.session.expire_all()
        assert is_projected(extra) and extra.after_balance_id is None

    def test_sent_before_checking_was_kept_here(self, client, seed_user, extra, balance):
        """Checking's first balance already leaves it out, so there is nothing to record."""
        opened = cash_ledger.required_books_start(extra.from_account_id).opened_on
        response = _save(
            client, extra, balance_answer=_said(balance, True),
            balance_sent_on=opened.isoformat(),
        )

        assert response.status_code == 400
        assert (
            f"Nothing was saved. The first balance of {seed_user['account'].name} already "
            f"leaves out a payment sent {opened:%b} {opened.day}. Cancel this payment instead."
        ) in _words(response)


    def test_sent_before_the_card_was_kept_here(self, client, seed_user, seed_periods):
        """The card's records start with Jan 2's balance, so a Jan 2 payment has no place."""
        card = _opened(seed_user, "0.00", _JAN_2)
        row = one_off_payment(seed_user, card, seed_periods[0], "200.00", _JAN_5)
        balance = _typed(card, "800.00")
        response = _save(
            client, row, balance_answer=_said(balance, True),
            balance_sent_on=_JAN_2.isoformat(),
        )

        assert response.status_code == 400
        assert (
            "Nothing was saved. The records of Visa start after Jan 2. Give a later day."
        ) in _words(response)
        db.session.expire_all()
        assert is_projected(row)


class TestTheDayTheCardsRecordsStart:
    """The balance a card was opened with is asked about like any other (step#7251)."""

    def test_a_card_whose_only_balance_is_its_first(
        self, client, seed_user, seed_periods,
    ):
        """Added Jan 2 with no date, so due that day, the first of the card's records."""
        card = _opened(seed_user, "0.00", _JAN_2)
        with held_at(_JAN_2):
            row = one_off_payment(seed_user, card, seed_periods[0], "200.00", None)

        assert "Is this payment already in the $0.00 you typed for Jan 2?" in (
            _words(_popup(client, row))
        )
        response = client.post(f"/transfers/instance/{row.id}/mark-done", data={})
        assert (response.status_code, response.headers["HX-Reswap"]) == (400, "none")

    def test_the_first_balance_put_right_the_same_day(self, client, seed_user, seed_periods):
        """Opened at $700.00 on Jan 5 and typed again at $800.00: asked about the $800.00.

        What each answer leaves the card owing is
        ``test_services/test_a_new_card_and_its_payer_ask.py``'s.
        """
        card = _opened(seed_user, "700.00", _JAN_5)
        cash_anchor_service.apply_anchor_true_up(
            account=card, new_balance=Decimal("-800.00"), observed_on=_JAN_5,
        )
        row = one_off_payment(seed_user, card, seed_periods[0], "200.00", _JAN_4)
        assert [
            owed(fact.anchor_balance) for fact in cash_ledger.cash_anchor_facts(card.id)
        ] == [Decimal("700.00"), Decimal("800.00")]

        assert "Is this payment already in the $800.00 you typed for Jan 5?" in (
            _words(_popup(client, row))
        )


class TestTheRecordsStartMovedBack:
    """The card's first balance is $800.00 on Jan 10; its records are moved back to Jan 2."""

    @pytest.fixture(name="first")
    def _first_balance(self, seed_user, seed_periods):
        """``(card, payment, the first balance's id)``: $200.00 planned for Jan 5."""
        card = _opened(seed_user, "800.00", _JAN_10)
        row = one_off_payment(seed_user, card, seed_periods[0], "200.00", _JAN_5)
        apply_opening_restatement(
            account=card, opening=BooksOpening(_JAN_2, Decimal("-100.00"), rewards=None),
        )
        db.session.commit()
        return card, row, cash_ledger.governing_anchor(card.id).anchor_id

    @pytest.mark.parametrize("already_in, reads", [
        (True, _IN_IT),
        (False, _NOT_IN_IT),
    ])
    def test_the_first_balance_is_asked_about(
        self, client, seed_user, first, already_in, reads,
    ):
        """In it: owes $800.00.  Not in it: 800 - 200 = $600.00.  Checking 1,000 - 200."""
        card, row, balance = first
        said = {"balance_answer": _said(balance, already_in)}
        if already_in:
            said["balance_sent_on"] = _JAN_5.isoformat()

        assert _pressed(client, row, "Save", **said).status_code == 200

        assert is_projected(row) is not already_in
        assert _ends_at(seed_user, card) == reads


class TestThePayingAccountsList:
    """The question stands beside a payment's tick, once it is ticked."""

    @pytest.mark.parametrize("already_in", [True, False, None])
    def test_ticked_at_the_figure_drawn(  # pylint: disable=too-many-arguments,too-many-positional-arguments
        self, client, seed_user, card, extra, balance, already_in,
    ):
        """$200.00 as drawn, $800.00 typed for checking: owed as answered, refused unanswered.

        Pylint: ``too-many-arguments``, ``too-many-positional-arguments`` (6/5) -- the
        scenario's fixtures and the answer.
        """
        say_checking_holds(seed_user, "800.00")
        listed = _List(client, seed_user["account"])
        assert _ASKS in _words(listed.page)
        assert "data-asks-of-tick=" in _words(listed.page)
        assert "data-asks-of-amount=" not in _words(listed.page)
        answers = {} if already_in is None else {
            f"transfer_balance_answer__{extra.id}": _said(balance, already_in),
        }
        response = listed.saved(extra, **answers)

        db.session.expire_all()
        if already_in is None:
            assert "Nothing was saved. Say whether this payment is already" in _words(response)
            assert is_projected(extra)
            return
        assert response.status_code == 200
        assert _ends_at(seed_user, card) == (_IN_IT if already_in else _NOT_IN_IT)

    def test_a_yes_about_one_with_no_date(self, client, seed_user, seed_periods, card):
        """Ticked on checking's Jan 17 statement and in Jan 10's $800.00: it stays in it.

        Nobody gave it a day, so it is due the day it was added, Jan 17.  Two balances had it and
        nothing else says when it moved, so it had moved by the earlier of the two, Jan 10, on
        both accounts (step#7254's Decision), and the card owes the $800.00 that counted it.
        Dated checking's Jan 17, after the card's balance, it would owe $600.00.
        """
        row = one_off_payment(seed_user, card, seed_periods[0], "200.00", None)
        balance = _typed(card, "800.00", _JAN_10)
        say_checking_holds(seed_user, "800.00")
        response = _List(client, seed_user["account"]).saved(
            row, **{f"transfer_balance_answer__{row.id}": _said(balance, True)},
        )

        assert response.status_code == 200, response.data[:400]
        assert [day for day, _basis in _days(row)] == [_JAN_10, _JAN_10]
        assert _ends_at(seed_user, card) == _IN_IT


class TestTheCardsOwnList:
    """A tick there says its balance holds the payment."""

    def test_an_earlier_no_is_kept(self, seed_user, seed_periods, card):
        """Not in Jan 10's $800.00, ticked on Jan 17's $600.00: the two agree.

        Dated Jan 5, it is recorded Jan 10: he had not sent it when that day's was read.  It
        comes off after, so the card owes 800 - 200 = $600.00 from Jan 10 on, which is what
        he typed for Jan 17.  Forgotten, it read $800.00 up to Jan 16.
        """
        row = one_off_payment(seed_user, card, seed_periods[0], "200.00", _JAN_5)
        first = _typed(card, "800.00", _JAN_10)
        transfer_service.update_transfer(
            row.id, row.user_id,
            balance_answer=transfer_service.BalanceAnswer(first, already_in=False),
        )
        db.session.commit()
        _typed(card, "600.00")
        assert tick_and_save(panel_of(seed_user, card), transfers={row.id}) == 1

        db.session.expire_all()
        assert balance_it_is_not_in(row, card) == first
        assert [day for day, _basis in _days(row)] == [_JAN_10, _JAN_10]
        assert [
            _ends_at(seed_user, card, day)[1] for day in (_JAN_10, _JAN_16, _JAN_17)
        ] == [Decimal("600.00")] * 3


class TestTheCardsOwnLine:
    """The card's own file, which cannot date a payment before he sent it (ruling#6700)."""

    @pytest.mark.parametrize("line_day,reads", [(_JAN_16, _IN_IT), (_JAN_17, _NOT_IN_IT)])
    def test_after_a_no(  # pylint: disable=too-many-arguments,too-many-positional-arguments
        self, client, seed_user, card, extra, balance, line_day, reads,
    ):
        """Dated before the balance it was in it after all; on its day it says no hour.

        His No is kept either way, and the line is read against it (a Decision of
        2026-12-24 on step#6768): undone, the No is what is left.

        Pylint: ``too-many-arguments``, ``too-many-positional-arguments`` (7/5) -- the
        scenario's fixtures, the day and the answer.
        """
        _pressed(client, extra, "Mark paid", balance_answer=_said(balance, False))
        matched(payment_on_the_cards_statement(seed_user, card, line_day), extra)
        db.session.commit()

        assert _ends_at(seed_user, card) == reads
        assert balance_it_is_not_in(db.session.get(Transfer, extra.id), card) == balance
