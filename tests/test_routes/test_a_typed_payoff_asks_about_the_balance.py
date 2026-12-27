"""
Shekel Budget App -- another amount typed over a payoff asks whether the balance includes it

**ruling#5127** (developer 2026-12-21), task#5129.  A payoff sent at another amount
could have been sent before or after the balance typed for the card, and the app cannot tell,
so it asks: "Is this payment already in the $800.00 you typed for Jan 17?"

**The two orders.**  Checking opens at $1,000.00, $800.00 is bought on the card Jan 3, and the
Jan 16 payoff asks $800.00.  He sends $300.00.  By hand, either way: the card is left owing
800 - 300 = $500.00, Jan 30's payoff asks $500.00, and checking ends Jan 30 at
1,000 - 300 - 500 = $200.00.

* **Balance first.**  The website says $800.00, that is typed for Jan 17, then $300.00 is
  sent: not in it.
* **Payment first.**  $300.00 is sent, the website says $500.00 and that is typed for Jan 17:
  already in it.

**The failing control**, measured at 1acc8d187, which never asked: balance first read $800.00
owed, $800.00 asked and checking at 1,000 - 300 - 800 = -$100.00.

**An unpaid payment is in no balance** (**ruling#6698**, developer 2026-12-24), so a Yes about
one marks it Paid on the day given, here Jan 16; ``test_an_unpaid_payment_asks_before_paid.py``
holds that rule's own cases.

Every save posts what the page rendered, with what a person typed over it.
"""

import re
from datetime import date, datetime, timezone
from decimal import Decimal
from html import unescape

import pytest
from werkzeug.datastructures import MultiDict

from app import ref_cache
from app.enums import StatusEnum
from app.extensions import db
from app.models.transfer import Transfer
from app.services import cash_ledger, transfer_service
from app.services.transfer_service import BalanceAnswer
from app.utils.balance_predicates import is_projected
from tests._events import event_of, events_of, shown, side_on
from tests._form_controls import BrowserHoldsThePress, press
from tests._test_helpers import append_balance_assertion
from tests.test_routes._statement_forms import form_fields, reconcile_offerable
from tests.test_routes.test_card_repeating_row_moved import (
    _reads,
    _rendered,
    _row_of,
    _save,
)
from tests.test_routes.test_card_row_with_no_date import _held_at
from tests.test_services.test_card_payment_follows_what_is_owed import (
    _balances,
    _payoff,
    _scheduled,
    _true_up,
)
from tests.test_services.test_card_payment_price import _card, _one_off, _spend

_JAN_3 = date(2026, 1, 3)
_JAN_10 = date(2026, 1, 10)
_JAN_15 = date(2026, 1, 15)
_JAN_16 = date(2026, 1, 16)
_JAN_17 = date(2026, 1, 17)
_JAN_20 = date(2026, 1, 20)
_JAN_24 = date(2026, 1, 24)
_JAN_27 = date(2026, 1, 27)
_JAN_30 = date(2026, 1, 30)
_FEB_13 = date(2026, 2, 13)

#: ``(checking on Jan 30, what the card owes, what Jan 30's payoff asks)``, by hand above.
_RIGHT = (Decimal("200.00"), Decimal("500.00"), Decimal("500.00"))
#: The $300.00 counted inside the $800.00: 1,000 - 300 - 800 = -$100.00.
_INSIDE = (Decimal("-100.00"), Decimal("800.00"), Decimal("800.00"))

_ASKS = "Is this payment already in the $800.00 you typed for Jan 17?"
_UNANSWERED = (
    "Nothing was saved. Say whether this payment is already in the balance you typed for "
    "this card for Jan 17."
)


@pytest.fixture(name="on_jan_17", autouse=True)
def _on_jan_17():
    """Today is Jan 17, the day the balance is typed, from before the client signs in."""
    with _held_at(_JAN_17):
        yield


@pytest.fixture(name="client")
def _client(on_jan_17, request):  # pylint: disable=unused-argument
    """The signed-in client.

    Pylint: ``unused-argument`` -- *on_jan_17* orders the clock before the sign-in.
    """
    return request.getfixturevalue("auth_client")


@pytest.fixture(name="card")
def _the_card(seed_user, seed_periods):
    """The module's card: $800.00 bought on it Jan 3."""
    card = _card(seed_user)
    _spend(seed_user, card, seed_periods[0], "800.00", _JAN_3)
    return card


@pytest.fixture(name="payoff")
def _the_payoff(seed_user, card):
    """The module's payoff definition, a payment each payday."""
    return _payoff(seed_user, card)


def _typed(card, owed, on=_JAN_17):
    """Type *owed* for *card* on *on*, and return the stored balance's id."""
    _true_up(card, owed, on)
    return cash_ledger.governing_anchor(card.id).anchor_id


def _said(balance_id, already_in, filled_in=None):
    """The value the page posts for an answer about *balance_id*.

    *filled_in* is the amount the page's Yes is drawn with, where the card's balance is lower
    than the records come to and this payment could be why (step#7183).
    """
    return BalanceAnswer(
        balance_id, already_in, None if filled_in is None else Decimal(filled_in),
    ).posted


def _answer(balance_id, already_in, filled_in=None):
    """What an unpaid payment's popup posts for an answer.

    A Yes gives the day it was sent and, where the page fills one in, how much.
    """
    answer = {"balance_answer": _said(balance_id, already_in, filled_in)}
    if already_in:
        answer["balance_sent_on"] = _JAN_16.isoformat()
        if filled_in is not None:
            answer["balance_sent_amount"] = filled_in
    return answer


def _words(response):
    """What *response* says, its spaces and entities read as a browser does."""
    return " ".join(unescape(response.get_data(as_text=True)).split())


def _says(response):
    """What *response* says with its tags gone, for a sentence that holds a figure in bold."""
    return " ".join(
        unescape(re.sub(r"<[^>]+>", "", response.get_data(as_text=True))).split()
    )


def _popup(client, row):
    """*row*'s popup, as a page."""
    response = client.get(f"/transfers/{row.id}/full-edit")
    assert response.status_code == 200
    return response


def _saved(client, row, **typed):
    """Save *row*'s popup with *typed* over what it renders."""
    response = _save(client, row, **typed)
    assert response.status_code == 200, response.data[:400]
    db.session.refresh(row)


def _press_paid(client, row):
    """Press Paid on *row*."""
    response = client.post(f"/transfers/instance/{row.id}/mark-done", data={})
    assert response.status_code == 200, response.data[:400]
    db.session.refresh(row)


def _not_yet_in(row, card):
    """The last balance typed for *card* that *row*, which is Paid, is said not to be in."""
    return side_on(event_of(row), card).after_balance_id


def _status(member):
    """*member*'s id as the Status menu posts it."""
    return str(ref_cache.status_id(member))


def _ends_at(seed_user, card, payoff):
    """``(checking on Jan 30, what the card owes today, what Jan 30's payoff asks)``."""
    db.session.expire_all()
    checking, _ = _balances(seed_user, card, _JAN_17, _JAN_30)
    _, held = _balances(seed_user, card, _JAN_17, _JAN_17)
    return checking, -held, _reads(_row_of(payoff, _JAN_30), _JAN_17)


def _chosen(client, row):
    """The answer *row*'s popup is drawn with, or ``None`` where none is chosen."""
    return dict(_rendered(client, row)[1]).get("balance_answer")


#: ``(what is typed for the card, whether the $300.00 is already in it)``.
_ORDERS = pytest.mark.parametrize(
    "order", [("800.00", False), ("500.00", True)],
    ids=["balance-first", "payment-first"],
)
#: What the page's Yes is filled in with at each: $500.00 typed is $300.00 less than the
#: $800.00 the records come to, and $800.00 typed is none.
_FILLED_IN = {"800.00": None, "500.00": "300.00"}


class TestThePopupAsks:
    """A payoff whose card had a balance typed on or after its date."""

    def test_the_question_waits_for_another_amount(self, client, card, payoff):
        """Drawn hidden and disabled, about the box it names, with neither answer chosen."""
        balance = _typed(card, "800.00")
        row = _row_of(payoff, _JAN_16)
        page = _popup(client, row)

        assert _ASKS in _words(page)
        assert (
            f'data-asks-of-amount="transfer-amount-{row.id}" hidden disabled>'
        ) in _words(page)
        assert f'id="transfer-amount-{row.id}"' in page.get_data(as_text=True)
        offers = reconcile_offerable(page.get_data(as_text=True))
        assert {value for name, value in offers if name == "balance_answer"} == {
            _said(balance, True), _said(balance, False),
        }
        assert _chosen(client, row) is None

    def test_no_answer_saves_nothing(self, client, card, payoff):
        """$300.00 with neither chosen: refused, and the popup drawn again as it was."""
        _typed(card, "800.00")
        row = _row_of(payoff, _JAN_16)
        response = _save(client, row, amount="300.00")

        assert response.status_code == 400
        assert _UNANSWERED in _words(response)
        assert _ASKS in _words(response)
        assert response.headers["HX-Retarget"] == f"#xfer-full-edit-{row.id}"
        db.session.refresh(row)
        assert (row.amount, row.is_override, row.after_balance_id) == (None, False, None)

    @_ORDERS
    def test_either_order_ends_right_marked_or_not(
        self, client, seed_user, card, payoff, order,
    ):
        """$300.00 typed over it and answered, then Paid: $200.00, $500.00, $500.00.

        In it, the answer marks it Paid (ruling#6698).  Not in it, it is unpaid and leaves
        tomorrow, so the card still owes $800.00 today; the rest reads the same.
        """
        owed, already_in = order
        balance = _typed(card, owed)
        row = _row_of(payoff, _JAN_16)
        _saved(client, row, amount="300.00", **_answer(balance, already_in, _FILLED_IN[owed]))

        assert is_projected(row) is not already_in
        if already_in:
            assert _not_yet_in(row, card) is None
        else:
            assert row.after_balance_id == balance
        assert _ends_at(seed_user, card, payoff) == (_RIGHT[0], Decimal(owed), _RIGHT[2])
        if not already_in:
            _press_paid(client, row)
        assert _ends_at(seed_user, card, payoff) == _RIGHT
        assert _not_yet_in(row, card) == (None if already_in else balance)

    @_ORDERS
    def test_marked_paid_in_the_same_save(
        self, client, seed_user, card, payoff, order,
    ):
        """Status Paid and $300.00 in one save: the same figures at once."""
        owed, already_in = order
        balance = _typed(card, owed)
        row = _row_of(payoff, _JAN_16)
        _saved(
            client, row, amount="300.00", status_id=_status(StatusEnum.DONE),
            **_answer(balance, already_in, _FILLED_IN[owed]),
        )

        assert event_of(row).amount == Decimal("300.00")
        assert _ends_at(seed_user, card, payoff) == _RIGHT

    @_ORDERS
    def test_paid_pressed_on_what_is_typed(self, client, seed_user, card, payoff, order):
        """$300.00 typed, answered and Paid pressed, never Save: the same figures (step#5160).

        Paid recorded the $800.00 asked and dropped both the $300.00 and the answer.
        """
        owed, already_in = order
        balance = _typed(card, owed)
        row = _row_of(payoff, _JAN_16)
        popup = _popup(client, row).get_data(as_text=True)

        assert press(
            popup, "Paid", amount="300.00",
            balance_answer=_said(balance, already_in, _FILLED_IN[owed]),
        ).send(client).status_code == 200

        db.session.refresh(row)
        assert event_of(row).amount == Decimal("300.00")
        assert _not_yet_in(row, card) == (None if already_in else balance)
        assert _ends_at(seed_user, card, payoff) == _RIGHT

    def test_the_question_holds_paid_until_it_is_answered(self, client, card, payoff):
        """$300.00 typed and neither chosen: the browser sends no Paid; untouched, it does."""
        _typed(card, "800.00")
        popup = _popup(client, _row_of(payoff, _JAN_16)).get_data(as_text=True)

        with pytest.raises(BrowserHoldsThePress, match="balance_answer"):
            press(popup, "Paid", amount="300.00")
        assert "balance_answer" not in press(popup, "Paid").posted

    def test_a_balance_typed_since_the_page_was_drawn(self, client, card, payoff):
        """An answer about Jan 17's $800.00 once Jan 17's $500.00 is typed: asked again."""
        first = _typed(card, "800.00")
        row = _row_of(payoff, _JAN_16)
        _typed(card, "500.00")
        response = _save(
            client, row, amount="300.00", balance_answer=_said(first, False),
        )

        assert response.status_code == 400
        assert "The balance it asked about is no longer the last one" in _words(response)
        assert (
            "You typed $500.00 owed for Jan 17. That is $300.00 less than your records come "
            "to, and no payment is recorded for it."
        ) in _says(response)
        db.session.refresh(row)
        assert (row.amount, row.after_balance_id) == (None, None)

    @pytest.mark.parametrize("value", ["yes", "in-", "out-0", "in-1_0", "maybe-4", "-4"])
    def test_a_value_that_is_no_answer(self, client, card, payoff, value):
        """A crafted value is refused by the schema and nothing is saved."""
        _typed(card, "800.00")
        row = _row_of(payoff, _JAN_16)
        response = _save(client, row, amount="300.00", balance_answer=value)

        assert response.status_code == 422
        db.session.refresh(row)
        assert row.amount is None


    def test_a_payment_on_the_due_date(self, client, seed_user, card):
        """Due Jan 27, $800.00 typed that day and $300.00 typed over it: asked like any other.

        An amount he types says nothing of when it was sent, whatever repeats the payment
        (ruling#6516); its due date places it only at the figure the card works out.  Not in
        it: owes 800 - 300 = $500.00 once Paid.
        """
        row = _row_of(_scheduled(seed_user, card), _JAN_27)
        with _held_at(_JAN_27):
            balance = _typed(card, "800.00", _JAN_27)
        assert _save(client, row, amount="300.00").status_code == 400
        _saved(client, row, amount="300.00", **_answer(balance, False))
        with _held_at(_JAN_27):
            transfer_service.settle_transfer(row.id, row.user_id, asks=True)
            db.session.commit()
            db.session.expire_all()
            assert _balances(seed_user, card, _JAN_27, _JAN_27)[1] == Decimal("-500.00")


class TestItAsksOnlyWhereItCannotTell:
    """Everywhere else the dates say it, and another amount saves as it always did."""

    @pytest.mark.parametrize(("typed_on", "planned"), [
        (None, _JAN_30), (_JAN_10, _JAN_30), (_JAN_17, _FEB_13),
    ])
    def test_a_payoff_two_paychecks_on(self, client, card, payoff, typed_on, planned):
        """Past the paycheck after the balance's, the card's first being Jan 2's (ruling#7164)."""
        if typed_on is not None:
            _typed(card, "800.00", typed_on)
        self._saves_without_asking(client, _row_of(payoff, planned))

    def test_a_one_time_payment_two_paychecks_on(
        self, client, seed_user, seed_periods, card,
    ):
        """$200.00 dated Feb 13: Jan 17's balance came first."""
        extra = _one_off(seed_user, card, seed_periods[3], "200.00", _FEB_13)
        _typed(card, "800.00")
        self._saves_without_asking(client, extra)

    @staticmethod
    def _saves_without_asking(client, row):
        """*row*'s popup asks nothing and saves $300.00."""
        assert "Is this payment already in" not in _words(_popup(client, row))
        _saved(client, row, amount="300.00")
        assert _reads(row, _JAN_17) == Decimal("300.00")
        assert row.after_balance_id is None

    def test_paid_on_a_later_day_by_the_cards_own_line(self, client, card, payoff):
        """The card's bank shows it Jan 20, after Jan 17's balance: nothing to ask."""
        _typed(card, "800.00")
        row = _row_of(payoff, _JAN_16)
        with _held_at(_JAN_20):
            shown(
                row, Decimal("300.00"), _JAN_20, account=card,
                difference=Decimal("-500.00"),
            )
            db.session.commit()
        assert "Is this payment already in" not in _words(_popup(client, row))

    def test_closed_at_nothing(self, client, card, payoff):
        """Paid, then $0.00 typed in Actual: no money moved, so none is in a balance."""
        _typed(card, "800.00")
        row = _row_of(payoff, _JAN_16)
        _press_paid(client, row)
        _saved(client, row, settled_amount="0.00")
        assert "Is this payment already in" not in _words(_popup(client, row))

    def test_an_untouched_save(self, client, card, payoff):
        """A note alone, the amount as drawn: nothing to answer, and still worked out."""
        _typed(card, "800.00")
        row = _row_of(payoff, _JAN_16)
        _saved(client, row, notes="From the joint account")

        assert (row.notes, row.amount, row.after_balance_id) == (
            "From the joint account", None, None,
        )


class TestTheAnswerAfterwards:
    """It is kept, shown, and can be changed."""

    @pytest.mark.parametrize("first,paid", [(True, True), (False, True), (False, False)])
    def test_changed_from_the_popup(self, client, seed_user, card, payoff, first, paid):
        """Answered one way, drawn with it chosen, saved the other way: the figures follow.

        Not in it: $200.00, $500.00, $500.00.  In it: -$100.00, $800.00, $800.00.  Unpaid
        and not in it, the card owes $800.00 until the $300.00 leaves; in it, it is Paid
        (ruling#6698).
        """
        reads = {
            True: _INSIDE,
            False: _RIGHT if paid else (_RIGHT[0], Decimal("800.00"), _RIGHT[2]),
        }
        balance = _typed(card, "800.00")
        row = _row_of(payoff, _JAN_16)
        _saved(client, row, amount="300.00", **_answer(balance, first))
        if paid and not first:
            _press_paid(client, row)
        assert _ends_at(seed_user, card, payoff) == reads[first]
        assert _chosen(client, row) == _said(balance, first)
        assert "data-asks-of-amount" not in _words(_popup(client, row))

        _saved(client, row, **_answer(balance, not first))
        assert _ends_at(seed_user, card, payoff) == reads[not first]
        assert _chosen(client, row) == _said(balance, not first)
        assert not is_projected(row)

    def test_paid_at_the_figure_asked_it_shows_not_in_it(self, client, card, payoff):
        """$800.00 paid the day $800.00 was typed: the app took it as after (ruling#4906)."""
        balance = _typed(card, "800.00")
        row = _row_of(payoff, _JAN_16)
        _press_paid(client, row)

        assert _chosen(client, row) == _said(balance, False)

    def test_a_revert_keeps_a_no(self, client, seed_user, card, payoff):
        """Paid, set back to Projected, Paid again: as it was answered, not asked again."""
        balance = _typed(card, "800.00")
        row = _row_of(payoff, _JAN_16)
        _saved(client, row, amount="300.00", **_answer(balance, False))
        _press_paid(client, row)
        _saved(client, row, status_id=_status(StatusEnum.PROJECTED))
        assert _chosen(client, row) == _said(balance, False)

        _press_paid(client, row)
        assert _ends_at(seed_user, card, payoff) == _RIGHT

    def test_a_revert_takes_a_yes_back(self, client, seed_user, card, payoff):
        """In it, then set back to Projected: not sent, so in no balance, and asked again.

        Unpaid the $300.00 leaves tomorrow: 800 - 300 = $500.00 asked Jan 30, $200.00 left.
        """
        balance = _typed(card, "800.00")
        row = _row_of(payoff, _JAN_16)
        _saved(client, row, amount="300.00", **_answer(balance, True))
        _saved(client, row, status_id=_status(StatusEnum.PROJECTED))

        assert is_projected(row)
        assert _chosen(client, row) is None
        assert _ends_at(seed_user, card, payoff) == (
            _RIGHT[0], Decimal("800.00"), _RIGHT[2],
        )

    def test_another_amount_keeps_it(self, client, seed_user, card, payoff):
        """$300.00 not in it, then $250.00: owes 800 - 250 = $550.00 once Paid.

        Checking: 1,000 - 250 - 550 = $200.00.
        """
        balance = _typed(card, "800.00")
        row = _row_of(payoff, _JAN_16)
        _saved(client, row, amount="300.00", balance_answer=_said(balance, False))
        _saved(client, row, amount="250.00")
        _press_paid(client, row)

        assert _ends_at(seed_user, card, payoff) == (
            Decimal("200.00"), Decimal("550.00"), Decimal("550.00"),
        )

    def test_a_day_typed_before_the_balance_still_puts_it_inside(
        self, client, seed_user, card, payoff,
    ):
        """Jan 15 typed for checking, the answer left as drawn: the balance held it."""
        balance = _typed(card, "800.00")
        row = _row_of(payoff, _JAN_16)
        _saved(client, row, amount="300.00", balance_answer=_said(balance, False))
        _press_paid(client, row)
        _saved(client, row, settled_on_from=_JAN_15.isoformat())

        assert _not_yet_in(row, card) is None
        assert _ends_at(seed_user, card, payoff) == _INSIDE

    def test_an_answer_changed_beside_that_day_wins(self, client, seed_user, card, payoff):
        """Jan 15 typed and "not in it" chosen in one save: he said so, so it comes off.

        Checking left on Jan 15 and the website still said $800.00 on Jan 17.
        """
        balance = _typed(card, "800.00")
        row = _row_of(payoff, _JAN_16)
        _saved(client, row, amount="300.00", **_answer(balance, True))
        _saved(
            client, row, settled_on_from=_JAN_15.isoformat(),
            balance_answer=_said(balance, False),
        )

        assert _not_yet_in(row, card) == balance
        assert _ends_at(seed_user, card, payoff) == _RIGHT

    def test_in_a_later_balance_it_still_came_after_the_first(self, client, card, payoff):
        """Not in Jan 17's $800.00, already in Jan 24's $500.00: it goes on naming the first.

        Asked again about Jan 24's, and the day filled in is Jan 17: he had not sent it when
        that day's balance was read.
        """
        first = _typed(card, "800.00")
        row = _row_of(payoff, _JAN_16)
        _saved(client, row, amount="300.00", balance_answer=_said(first, False))
        with _held_at(_JAN_24):
            second = _typed(card, "500.00", _JAN_24)
        page = _popup(client, row).get_data(as_text=True)
        assert _chosen(client, row) is None
        assert 'name="balance_sent_on"' in page and 'value="2026-01-17"' in page
        _saved(
            client, row, balance_answer=_said(second, True),
            balance_sent_on=_JAN_17.isoformat(),
        )
        assert not is_projected(row)
        assert _not_yet_in(row, card) == first

        _saved(client, row, balance_answer=_said(second, False))
        assert _not_yet_in(row, card) == second


def _checking_typed(seed_user, holds, on=_JAN_17):
    """Type *holds* for checking on *on*, which draws its reconcile list."""
    append_balance_assertion(
        db.session, seed_user["account"], Decimal(holds),
        datetime(on.year, on.month, on.day, 18, tzinfo=timezone.utc),
    )
    db.session.commit()


class _List:
    """One account's "Has your bank taken these yet?" list, as its page posts it."""

    def __init__(self, client, account):
        """Open *account*'s list."""
        self.client = client
        self.url = f"/accounts/{account.id}/reconcile"
        self.page = client.get(self.url)
        assert self.page.status_code == 200

    def saved(self, *ticked, **typed):
        """Tick the transfers *ticked*, with *typed* over the boxes, and save."""
        html = self.page.get_data(as_text=True)
        typed = {name.replace("__", "-"): value for name, value in typed.items()}
        ticks = [("transfer_ids", str(row.id)) for row in ticked]
        assert set(ticks) <= reconcile_offerable(html)
        payload = [
            pair for pair in form_fields(html, self.url, attribute="hx-post")
            if pair[0] not in typed
        ]
        return self.client.post(
            self.url, data=MultiDict([*payload, *ticks, *typed.items()]),
        )


class TestThePayersListAsks:
    """The same question beside the amount box, of a row ticked at another amount."""

    def test_the_row_carries_the_question(self, client, seed_user, card, payoff):
        """Hidden and disabled, about its own box and tick, with neither chosen."""
        balance = _typed(card, "800.00")
        _checking_typed(seed_user, "700.00")
        row = _row_of(payoff, _JAN_16)
        listed = _List(client, seed_user["account"])
        html = listed.page.get_data(as_text=True)

        assert _ASKS in _words(listed.page)
        assert "hidden disabled>" in _words(listed.page)
        assert {
            value for name, value in reconcile_offerable(html)
            if name == f"transfer_balance_answer-{row.id}"
        } == {_said(balance, True), _said(balance, False)}
        for named in ("data-asks-of-amount", "data-asks-of-tick"):
            target = html.split(f'{named}="')[1].split('"')[0]
            assert f'id="{target}"' in html

    @_ORDERS
    def test_ticked_at_300_and_answered(
        self, client, seed_user, card, payoff, order,
    ):
        """Checking's website says $700.00 and the $300.00 is ticked: $500.00 is owed.

        Checking: 700 - 500 = $200.00 on Jan 30.
        """
        owed, already_in = order
        balance = _typed(card, owed)
        _checking_typed(seed_user, "700.00")
        row = _row_of(payoff, _JAN_16)
        sent = {f"transfer_sent_amount__{row.id}": "300.00"} if already_in else {}
        response = _List(client, seed_user["account"]).saved(row, **sent, **{
            f"transfer_amount__{row.id}": "300.00",
            f"transfer_balance_answer__{row.id}": _said(
                balance, already_in, _FILLED_IN[owed],
            ),
        })

        assert response.status_code == 200
        db.session.refresh(row)
        assert event_of(row).amount == Decimal("300.00")
        assert _ends_at(seed_user, card, payoff) == _RIGHT

    def test_ticked_at_300_with_no_answer(self, client, seed_user, card, payoff):
        """Refused whole: the row stays unpaid and the list is drawn again."""
        _typed(card, "800.00")
        _checking_typed(seed_user, "700.00")
        row = _row_of(payoff, _JAN_16)
        response = _List(client, seed_user["account"]).saved(
            row, **{f"transfer_amount__{row.id}": "300.00"},
        )

        assert _UNANSWERED in _words(response)
        assert _ASKS in _words(response)
        db.session.expire_all()
        row = db.session.get(Transfer, row.id)
        assert is_projected(row)
        assert not events_of(row)
        assert (row.settled_figure, row.after_balance_id) == (None, None)

    def test_ticked_as_it_asks(self, client, seed_user, card, payoff):
        """$800.00 as drawn needs no answer: 1,000 - 800 leaves $200.00 and nothing owed."""
        _typed(card, "800.00")
        _checking_typed(seed_user, "200.00")
        row = _row_of(payoff, _JAN_16)
        response = _List(client, seed_user["account"]).saved(row)

        assert response.status_code == 200
        assert _ends_at(seed_user, card, payoff) == (
            Decimal("200.00"), Decimal("0.00"), Decimal("0.00"),
        )

    def test_typed_and_not_ticked(self, client, seed_user, seed_periods, card, payoff):
        """$300.00 in an unticked row's box holds up no other row's save."""
        extra = _one_off(seed_user, card, seed_periods[1], "50.00", _JAN_16)
        balance = _typed(card, "800.00")
        _checking_typed(seed_user, "950.00")
        row = _row_of(payoff, _JAN_16)
        response = _List(client, seed_user["account"]).saved(
            extra, **{
                f"transfer_amount__{row.id}": "300.00",
                f"transfer_balance_answer__{extra.id}": _said(balance, True),
            },
        )

        assert response.status_code == 200
        db.session.expire_all()
        assert is_projected(db.session.get(Transfer, row.id))
        assert not is_projected(db.session.get(Transfer, extra.id))

    def test_the_cards_own_list_asks_nothing(self, client, seed_user, card, payoff):
        """The card's balance showed the payment and he ticks it there (ruling#3046)."""
        _typed(card, "800.00")
        row = _row_of(payoff, _JAN_16)
        listed = _List(client, card)
        assert "Is this payment already in" not in _words(listed.page)
        response = listed.saved(row, **{f"transfer_amount__{row.id}": "300.00"})

        assert response.status_code == 200
        db.session.refresh(row)
        assert (event_of(row).amount, _not_yet_in(row, card)) == (Decimal("300.00"), None)
        assert _ends_at(seed_user, card, payoff) == _INSIDE
