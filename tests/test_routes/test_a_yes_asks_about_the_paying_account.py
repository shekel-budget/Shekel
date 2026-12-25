"""
Shekel Budget App -- under a Yes, had checking's bank taken the payment yet?

**ruling#6763** (developer 2026-12-24), task#6765.  A card's website drops as soon as a payment is
sent, and checking's bank can take the money days later.  So a payment already in the card's
balance may still have been inside the balance typed for checking, and a Yes goes on to ask:
"Was it already out of the $2,000.00 you typed for Checking?"

**The example he was shown**, made up.  $1,000.00 is owed on the card.  On Jan 13 $200.00 is sent
to it, then $2,000.00 is typed for checking and 1,000 - 200 = $800.00 for the card, and he answers
Yes.  Checking's records held $2,000.00 before the payment, so it holds 2,000 - 200 = $1,800.00
whichever he answers: a balance typed for it is a check, and moves nothing (ruling#5020,
step#1226).  What the answer decides is what the $2,000.00 is compared with, by hand:

* the bank had taken it: the $2,000.00 has already lost it, so the records it could hold are the
  $1,800.00, and $200.00 is unexplained;
* it had not: the $2,000.00 still held it, so they are the $2,000.00, and nothing is.

*Until step#1226 the answer moved checking itself: $2,000.00 or $1,800.00.*

Every answer posts what the page rendered, through the window a card's balance opens and through
the payment's popup.
"""

import re
from datetime import date, datetime, timezone
from decimal import Decimal

import pytest

from app import ref_cache
from app.enums import StatusEnum
from app.extensions import db
from app.models.transfer import Transfer
from app.services import cash_ledger, transfer_service
from app.services.transfer_legs import leg_of
from app.services.transfer_service import BalanceAnswer, PaymentsUnanswered, SideDay
from app.utils.balance_predicates import is_projected
from tests._events import BankDay, HowKnown, entered_at, event_of, events_of, side_on
from tests._form_controls import BrowserHoldsThePress, press
from tests._test_helpers import (
    an_observed_day,
    create_account_via_service,
    left_unexplained,
    restate_opening_equity,
)
from tests.test_routes.test_a_cards_balance_asks_before_it_is_saved import (
    _answered,
    _no,
    _question,
    _refused,
    _says,
    _window,
    _yes,
)
from tests.test_routes.test_a_typed_payoff_asks_about_the_balance import (
    _checking_typed,
    _said,
    _typed,
    _words,
)
from tests.test_routes.test_an_unpaid_payment_asks_before_paid import _popup, _pressed
from tests.test_routes.test_card_row_with_no_date import _held_at
from tests.test_services.test_card_payment_follows_what_is_owed import _balances
from tests.test_services.test_card_payment_price import _card, _one_off, _spend

_JAN_3 = date(2026, 1, 3)
_JAN_9 = date(2026, 1, 9)
_JAN_10 = date(2026, 1, 10)
_JAN_12 = date(2026, 1, 12)
_JAN_13 = date(2026, 1, 13)
_JAN_14 = date(2026, 1, 14)
_JAN_15 = date(2026, 1, 15)

_ASKS = "Was it already out of the $2,000.00 you typed for Checking?"

#: What checking holds before the payment and after it, by hand above.
_BEFORE = Decimal("2000.00")
_SENT = Decimal("1800.00")
#: What the $2,000.00 leaves unexplained under each answer.
_TAKEN = Decimal("200.00")
_NOT_YET = Decimal("0.00")
_READS = pytest.mark.parametrize(
    ("already_out", "unexplained"), [(True, _TAKEN), (False, _NOT_YET)],
    ids=["taken", "not yet"],
)


@pytest.fixture(name="today", autouse=True)
def _today(request):
    """Today, held from before the client signs in: Jan 13 unless a case says another day."""
    day = getattr(request, "param", _JAN_13)
    with _held_at(day):
        yield day


@pytest.fixture(name="client")
def _client(today, request):  # pylint: disable=unused-argument
    """The signed-in client.

    Pylint: ``unused-argument`` -- *today* orders the clock before the sign-in.
    """
    return request.getfixturevalue("auth_client")


@pytest.fixture(name="card")
def _the_card(seed_user, seed_periods):
    """A card with $1,000.00 bought on it on Jan 3."""
    card = _card(seed_user)
    _spend(seed_user, card, seed_periods[0], "1000.00", _JAN_3)
    return card


@pytest.fixture(name="sent")
def _the_payment(seed_user, seed_periods, card):
    """$200.00 from checking to the card, planned for Jan 13 and unpaid."""
    return _one_off(seed_user, card, seed_periods[0], "200.00", _JAN_13)


@pytest.fixture(name="checking")
def _the_balance_of_checking(seed_user):
    """$2,000.00 typed for checking for Jan 13, which its records hold too; its id."""
    restate_opening_equity(db.session, seed_user["account"], _BEFORE)
    return _balance_typed(seed_user, "2000.00", _JAN_13)


def _balance_typed(seed_user, holds, on):
    """Type *holds* for checking on *on*, and return the stored balance's id."""
    _checking_typed(seed_user, holds, on)
    return cash_ledger.governing_anchor(seed_user["account"].id).anchor_id


def _paying(row, balance, already_out):
    """What choosing an answer about checking's *balance* posts in the window."""
    return {f"payment_paying-{row.id}": _said(balance, already_out)}


def _holds(seed_user, card, on, as_of=None):
    """``(checking, what the card owes)`` at the end of *on*."""
    db.session.expire_all()
    checking, held = _balances(seed_user, card, as_of or on, on)
    return checking, -held


def _asked(client, row):
    """The answer about checking *row*'s popup is drawn with; ``None`` where it asks nothing."""
    page = _popup(client, row).get_data(as_text=True)
    if "Was it already out of the" not in _says(page):
        return None
    drawn = press(page, "Save").posted["paying_balance_answer"]
    assert len(drawn) == 1
    return drawn[0]


def _paid(client, seed_user, card, row, already_out):
    """Mark *row* Paid by a Yes in its popup, saying *already_out* of checking's balance."""
    checking = cash_ledger.governing_anchor(seed_user["account"].id).anchor_id
    response = _pressed(
        client, row, "Save", balance_answer=_said(_typed(card, "800.00", _JAN_13), True),
        paying_balance_answer=_said(checking, already_out),
    )
    assert response.status_code == 200
    assert not is_projected(row)


class TestTheExample:
    """The table he was shown, by each way to answer."""

    @_READS
    def test_in_the_window(  # pylint: disable=too-many-arguments
        self, client, seed_user, card, sent, checking, already_out, unexplained,
    ):
        """Type the card's $800.00 and answer in the window that opens.

        Pylint: ``too-many-arguments`` -- the fixtures, and the answer with what it leaves.
        """
        window = _window(client, card, "800.00")
        saved = _answered(
            client, window, **_yes(sent), **_paying(sent, checking, already_out),
        )

        assert saved.status_code == 200
        assert not is_projected(sent)
        assert _holds(seed_user, card, _JAN_13) == (_SENT, Decimal("800.00"))
        assert left_unexplained(seed_user["account"], _JAN_13) == unexplained

    @_READS
    @pytest.mark.usefixtures("checking")
    def test_in_the_popup(self, client, seed_user, card, sent, already_out, unexplained):
        """The card's balance typed first, and the payment answered in its own popup."""
        _paid(client, seed_user, card, sent, already_out)

        assert _holds(seed_user, card, _JAN_13) == (_SENT, Decimal("800.00"))
        assert left_unexplained(seed_user["account"], _JAN_13) == unexplained

    @pytest.mark.usefixtures("checking")
    def test_paid_pressed_from_the_grid(self, client, seed_user, card, sent):
        """The popup Paid opens asks it too: not yet taken, so the $2,000.00 is explained."""
        balance = _typed(card, "800.00", _JAN_13)
        checking = cash_ledger.governing_anchor(seed_user["account"].id).anchor_id
        response = _pressed(
            client, sent, "Save", query="&paid_waits=1", balance_answer=_said(balance, True),
            paying_balance_answer=_said(checking, False),
        )

        assert response.status_code == 200
        assert _holds(seed_user, card, _JAN_13) == (_SENT, Decimal("800.00"))
        assert left_unexplained(seed_user["account"], _JAN_13) == _NOT_YET

    @pytest.mark.parametrize("today", [_JAN_15], indirect=True)
    @pytest.mark.usefixtures("checking")
    def test_the_next_balance_of_checking_holds_it(self, client, seed_user, card, sent):
        """Not yet taken on Jan 13; the $1,750.00 typed for Jan 15 has lost it.

        So that is compared with the $1,800.00: 1,750 - 1,800 = -$50.00, never with the
        $2,000.00.  Checking holds its $1,800.00 before it is typed and after.
        """
        _paid(client, seed_user, card, sent, False)
        assert left_unexplained(seed_user["account"], _JAN_15) == _NOT_YET

        _checking_typed(seed_user, "1750.00", _JAN_15)

        assert left_unexplained(seed_user["account"], _JAN_15) == Decimal("-50.00")
        assert _holds(seed_user, card, _JAN_15)[0] == _SENT
        assert _holds(seed_user, card, _JAN_14, as_of=_JAN_15)[0] == _SENT


class TestWhenItAsks:
    """Only under a Yes, and only where checking's last balance could hold the payment."""

    def test_the_window_says_so(self, client, card, sent, checking):
        """His words, neither answer chosen, and nothing posted until a Yes opens it."""
        window = _window(client, card, "800.00")
        assert _ASKS in _says(_question(window, sent))
        assert " checked" not in window
        assert f"payment_paying-{sent.id}" not in press(window, "Save balance", **_no(sent)).posted
        assert f"payment_paying-{sent.id}" in press(
            window, "Save balance", **_yes(sent), **_paying(sent, checking, True),
        ).posted

    @pytest.mark.parametrize("today", [_JAN_14], indirect=True)
    def test_sent_after_the_balance(self, client, seed_user, card, sent, checking):
        """Sent Jan 14, after the $2,000.00 of Jan 13: plainly not out of it, so nothing is asked.

        The day moves it: 2,000 - 200 = $1,800.00 from Jan 14, and Jan 13 stays $2,000.00.
        """
        window = _window(client, card, "800.00")
        with pytest.raises(AssertionError, match="offers no enabled"):
            press(
                window, "Save balance", **_yes(sent, "2026-01-14"),
                **_paying(sent, checking, True),
            )
        saved = _answered(client, window, **_yes(sent, "2026-01-14"))

        assert saved.status_code == 200
        assert _holds(seed_user, card, _JAN_14) == (_SENT, Decimal("800.00"))
        assert _holds(seed_user, card, _JAN_13, as_of=_JAN_14)[0] == _BEFORE
        assert left_unexplained(seed_user["account"], _JAN_14) == _NOT_YET

    def test_sent_before_the_balance(self, client, seed_user, card, sent, checking):
        """Sent Jan 12 and still not out of Jan 13's $2,000.00: nothing is unexplained."""
        saved = _answered(
            client, _window(client, card, "800.00"),
            **_yes(sent, "2026-01-12"), **_paying(sent, checking, False),
        )

        assert saved.status_code == 200
        assert _holds(seed_user, card, _JAN_13)[0] == _SENT
        assert left_unexplained(seed_user["account"], _JAN_13) == _NOT_YET

    def test_no_balance_its_records_can_hold_it_by(self, client, seed_user, seed_periods, card):
        """Paid from savings opened Jan 13 at $500.00: its one balance is its first, so no ask."""
        savings = create_account_via_service(
            seed_user, db.session, "Savings", "Spare", anchor_balance=Decimal("500.00"),
            observed_on=_JAN_13,
        )
        row = _one_off(seed_user, card, seed_periods[0], "200.00", _JAN_13)
        transfer_service.update_transfer(row.id, row.user_id, from_account_id=savings.id)
        db.session.commit()

        assert "Was it already out of" not in _window(client, card, "800.00")

    @pytest.mark.usefixtures("checking")
    def test_a_no_to_the_card(self, client, seed_user, card, sent):
        """No: it stays unpaid, still to leave checking, and is asked nothing more."""
        saved = _answered(client, _window(client, card, "1000.00"), **_no(sent))

        assert saved.status_code == 200
        assert (is_projected(sent), events_of(sent)) == (True, ())
        assert _holds(seed_user, card, _JAN_13) == (_BEFORE, Decimal("1000.00"))


class TestAnsweredShort:
    """A Yes that says nothing of checking, or speaks of an older balance: nothing is saved."""

    def test_the_window_says_what_is_missing(self, client, card, sent, checking):
        """Beside the payment, the Yes and its day kept, and the cursor on what is missing."""
        window = _window(client, card, "800.00")
        again = _refused(client, card, window, **_yes(sent, "2026-01-12"))

        assert (
            "Nothing was saved. Say whether this payment was already out of the balance you "
            "typed for Checking for Jan 13."
        ) in _says(_question(again, sent))
        assert is_projected(sent)
        assert 'value="2026-01-12"' in again
        assert re.findall(r'name="([^"]+)"[^>]*autofocus', again) == [f"payment_paying-{sent.id}"]

        assert _answered(client, again, **_paying(sent, checking, False)).status_code == 200
        assert not is_projected(sent)

    def test_the_answer_kept_where_another_payment_waits(
        self, client, seed_user, seed_periods, card, sent, checking,
    ):
        """Two payments, one answered whole: drawn again with both its answers chosen."""
        other = _one_off(seed_user, card, seed_periods[0], "50.00", _JAN_12)
        window = _window(client, card, "800.00")
        again = _refused(
            client, card, window, **_yes(sent), **_paying(sent, checking, False),
        )

        assert f'value="{_said(checking, False)}" checked' in _question(again, sent)
        assert " checked" not in _question(again, other)

    @pytest.mark.usefixtures("checking")
    def test_the_popup_holds_the_save(self, client, card, sent):
        """The browser asks for it first, as it does for the Yes or No itself."""
        balance = _typed(card, "800.00", _JAN_13)
        with pytest.raises(BrowserHoldsThePress, match="paying_balance_answer"):
            press(
                _popup(client, sent).get_data(as_text=True), "Save",
                balance_answer=_said(balance, True),
            )

    @pytest.mark.usefixtures("checking")
    def test_a_popups_save_without_it(self, card, sent):
        """Sent anyway, it is refused before anything is written."""
        balance = _typed(card, "800.00", _JAN_13)
        with pytest.raises(transfer_service.AnswerRefused, match="already out of the balance"):
            transfer_service.update_transfer(
                sent.id, sent.user_id,
                balance_answer=BalanceAnswer(balance, True, sent_on=_JAN_13),
            )
        db.session.rollback()
        assert (is_projected(sent), events_of(sent)) == (True, ())

    def test_a_balance_typed_since(self, client, seed_user, card, sent, checking):
        """$1,900.00 typed for checking in another tab: the answer was about the $2,000.00."""
        window = _window(client, card, "800.00")
        _checking_typed(seed_user, "1900.00", _JAN_13)

        again = _refused(client, card, window, **_yes(sent), **_paying(sent, checking, True))

        assert (
            "Nothing was saved: this page was out of date. The balance it asked about is no "
            "longer the last one typed for Checking."
        ) in _says(_question(again, sent))
        assert "Was it already out of the $1,900.00 you typed for Checking?" in _says(again)
        assert f"payment_paying-{sent.id}" not in press(
            again, "Save balance",
        ).posted, "the answer given was about another balance"
        assert is_projected(sent)

    def test_the_same_save_twice(self, card, sent, checking):
        """The second changes nothing; one that says otherwise of checking is refused."""
        def _saved_with(already_out):
            return transfer_service.record_payment_answers(card, _JAN_13, {
                sent.id: transfer_service.PaymentAnswer(
                    shown, True, _JAN_13, BalanceAnswer(checking, already_out),
                ),
            })

        _typed(card, "800.00", _JAN_13)
        shown = f"{sent.version_id}-200.00"
        assert _saved_with(False) is True
        db.session.commit()

        assert _saved_with(False) is False
        with pytest.raises(PaymentsUnanswered, match="has changed since"):
            _saved_with(True)


class TestInAPaidPaymentsPopup:
    """The answer Shekel counts today, picked, and his to correct (ruling#6761)."""

    @pytest.fixture(name="balance", autouse=True)
    def _typed_for_checking(self, checking):
        """The $2,000.00 every case answers about."""
        return checking

    @_READS
    def test_todays_answer_is_picked(
        self, client, seed_user, card, sent, balance, already_out, unexplained,
    ):
        """And a save of something else leaves it as it was."""
        _paid(client, seed_user, card, sent, already_out)
        assert _asked(client, sent) == _said(balance, already_out)

        assert _pressed(client, sent, "Save", notes="By phone").status_code == 200

        assert _asked(client, sent) == _said(balance, already_out)
        assert _holds(seed_user, card, _JAN_13) == (_SENT, Decimal("800.00"))
        assert left_unexplained(seed_user["account"], _JAN_13) == unexplained

    @pytest.mark.parametrize("first", [True, False])
    def test_the_other_answer_moves_it(self, client, seed_user, card, sent, balance, first):
        """Each way, by $200.00 of what the $2,000.00 leaves unexplained, and no balance moves."""
        _paid(client, seed_user, card, sent, first)
        version = sent.version_id
        response = _pressed(
            client, sent, "Save", paying_balance_answer=_said(balance, not first),
        )

        assert response.status_code == 200
        assert _asked(client, sent) == _said(balance, not first)
        assert _holds(seed_user, card, _JAN_13) == (_SENT, Decimal("800.00"))
        assert left_unexplained(seed_user["account"], _JAN_13) == (
            _NOT_YET if first else _TAKEN
        )
        assert sent.version_id > version, "another tab's popup is out of date"

    def test_a_no_takes_back_the_tick(self, client, seed_user, card, sent, balance):
        """Ticked on the $2,000.00's list, then "not yet": that list had not shown it after all."""
        _paid(client, seed_user, card, sent, True)
        transfer_service.record_leg_clearing(leg_of(sent, seed_user["account"].id), balance)
        db.session.commit()
        assert side_on(event_of(sent), seed_user["account"]).in_balance_id == balance

        _pressed(client, sent, "Save", paying_balance_answer=_said(balance, False))

        assert side_on(event_of(sent), seed_user["account"]).in_balance_id is None
        assert left_unexplained(seed_user["account"], _JAN_13) == _NOT_YET

    def test_no_about_the_card_leaves_it(self, client, seed_user, card, sent):
        """The card's answer changed to No asks nothing of checking and moves nothing there."""
        _paid(client, seed_user, card, sent, False)
        cards = cash_ledger.governing_anchor(card.id).anchor_id
        page = _popup(client, sent).get_data(as_text=True)
        assert "paying_balance_answer" not in press(
            page, "Save", balance_answer=_said(cards, False),
        ).posted

        assert _pressed(
            client, sent, "Save", balance_answer=_said(cards, False),
        ).status_code == 200

        # The card's $800.00 did not hold it: 800 - 200 = $600.00.
        assert _holds(seed_user, card, _JAN_13) == (_SENT, Decimal("600.00"))
        assert left_unexplained(seed_user["account"], _JAN_13) == _NOT_YET


@_READS
@pytest.mark.parametrize("today", [_JAN_15], indirect=True)
@pytest.mark.usefixtures("today", "checking")
def test_a_line_dated_later_leaves_the_answer(  # pylint: disable=too-many-arguments
    client, seed_user, card, sent, *, already_out, unexplained,
):
    """Recorded on Jan 13 and dated Jan 14 by checking's bank: each answer is counted once.

    Money the $2,000.00 had lost comes off its records once, 2,000 - 200 = $1,800.00, and money
    it still held never does, though the payment was recorded by the 13th (step#1226).

    Pylint: ``too-many-arguments`` (6/5) -- the scenario's fixtures and its two answers.
    """
    _paid(client, seed_user, card, sent, already_out)
    entered_at(event_of(sent), datetime(2026, 1, 13, 15, 0, tzinfo=timezone.utc))
    transfer_service.update_transfer(sent.id, sent.user_id, side_days=(
        SideDay(sent.from_account_id, an_observed_day(_JAN_14)),
    ))
    db.session.commit()

    assert left_unexplained(seed_user["account"], _JAN_15) == unexplained


class TestWhatEndsANo:
    """Evidence that the bank had taken the money before that balance."""

    @pytest.fixture(name="not_yet", autouse=True)
    def _answered_not_yet(self, client, seed_user, card, sent, checking):  # pylint: disable=unused-argument
        """$200.00 sent on Jan 13 and not yet out of that day's $2,000.00.

        Pylint: ``unused-argument`` -- *checking* types the balance answered about.
        """
        _paid(client, seed_user, card, sent, False)

    @pytest.mark.parametrize(("today", "bank_day", "unexplained", "asks"), [
        (_JAN_15, _JAN_12, _TAKEN, False),
        (_JAN_15, _JAN_13, _NOT_YET, True),
        (_JAN_15, _JAN_14, _NOT_YET, False),
    ], ids=["before it", "the same day", "after it"], indirect=["today"])
    def test_the_banks_own_line(  # pylint: disable=too-many-arguments
        self, client, seed_user, card, sent, bank_day, unexplained, asks,
    ):
        """Before it, the balance had lost the money.  The same day does not say the hour.

        Pylint: ``too-many-arguments`` (6/5) -- the scenario's fixtures and its three answers.
        """
        transfer_service.update_transfer(sent.id, sent.user_id, side_days=(
            SideDay(sent.from_account_id, an_observed_day(bank_day)),
        ))
        db.session.commit()

        assert _holds(seed_user, card, _JAN_14)[0] == _SENT
        assert left_unexplained(seed_user["account"], _JAN_15) == unexplained
        assert (_asked(client, sent) is not None) is asks

    def test_a_day_he_types_for_checking(self, client, seed_user, card, sent, checking):
        """Jan 12 typed under "Money moved on, Checking": the $2,000.00 had lost it."""
        response = _pressed(client, sent, "Save", settled_on_from="2026-01-12")

        assert response.status_code == 200
        assert _holds(seed_user, card, _JAN_13) == (_SENT, Decimal("800.00"))
        assert left_unexplained(seed_user["account"], _JAN_13) == _TAKEN
        assert _asked(client, sent) == _said(checking, True)

    def test_an_answer_changed_beside_that_day_wins(
        self, client, seed_user, sent, checking,
    ):
        """Yes first, then Jan 12 and "not yet" in one save: the answer is the newer word."""
        _pressed(client, sent, "Save", paying_balance_answer=_said(checking, True))
        _pressed(
            client, sent, "Save", settled_on_from="2026-01-12",
            paying_balance_answer=_said(checking, False),
        )

        assert left_unexplained(seed_user["account"], _JAN_13) == _NOT_YET

    def test_a_day_of_the_cards_leaves_it(self, client, seed_user, card, sent, checking):
        """The card's own line of Jan 12 says nothing of checking's bank."""
        transfer_service.update_transfer(sent.id, sent.user_id, side_days=(
            SideDay(sent.to_account_id, an_observed_day(_JAN_12)),
        ))
        db.session.commit()

        assert _holds(seed_user, card, _JAN_13) == (_SENT, Decimal("800.00"))
        assert left_unexplained(seed_user["account"], _JAN_13) == _NOT_YET
        assert _asked(client, sent) == _said(checking, False)

    def test_a_day_checking_borrowed_leaves_it(self, client, seed_user, sent, checking):
        """Settled by the card's line alone, so checking follows the card's day, back to Jan 12.

        That day says nothing of checking's bank: the $2,000.00 still held it.
        """
        projected = ref_cache.status_id(StatusEnum.PROJECTED)
        transfer_service.update_transfer(sent.id, sent.user_id, status_id=projected)
        transfer_service.settle_transfer(sent.id, sent.user_id, side_days=(
            SideDay(sent.to_account_id, an_observed_day(_JAN_13)),
        ))
        db.session.commit()
        _pressed(client, sent, "Save", paying_balance_answer=_said(checking, False))
        assert left_unexplained(seed_user["account"], _JAN_13) == _NOT_YET

        transfer_service.update_transfer(sent.id, sent.user_id, side_days=(
            SideDay(sent.to_account_id, an_observed_day(_JAN_12)),
        ))
        db.session.commit()

        assert side_on(event_of(sent), seed_user["account"]).bank_day == BankDay(
            _JAN_12, HowKnown.WORKED_OUT,
        )
        assert left_unexplained(seed_user["account"], _JAN_13) == _NOT_YET

    @pytest.mark.usefixtures("card")
    def test_undone_and_paid_again(self, seed_user, sent):
        """Undoing the payment takes the answer with it: nothing says it had not been taken.

        Paid again after the $2,000.00 had matched, it is new spending and no difference
        (step#1226's Decision: what is entered later that day, once the two agree).  Recorded
        before the balance was typed, it was out of it: 2,000 - 1,800 = $200.00, where the
        answer, had it stayed, would still say $0.00.
        """
        projected = ref_cache.status_id(StatusEnum.PROJECTED)
        transfer_service.update_transfer(sent.id, sent.user_id, status_id=projected)
        db.session.commit()
        assert events_of(sent) == ()
        transfer_service.settle_transfer(sent.id, sent.user_id)
        db.session.commit()
        assert left_unexplained(seed_user["account"], _JAN_13) == _NOT_YET

        entered_at(event_of(sent), datetime(2026, 1, 13, 5, 30, tzinfo=timezone.utc))
        db.session.commit()

        assert left_unexplained(seed_user["account"], _JAN_13) == _TAKEN

    def test_paid_from_another_account(self, seed_user, card, sent):
        """The balance was checking's, so a move to savings lets it go; checking is let alone."""
        savings = create_account_via_service(
            seed_user, db.session, "Savings", "Spare", anchor_balance=Decimal("500.00"),
            observed_on=_JAN_3,
        )
        transfer_service.update_transfer(sent.id, sent.user_id, from_account_id=savings.id)
        db.session.commit()

        assert db.session.get(Transfer, sent.id).from_account_id == savings.id
        assert _holds(seed_user, card, _JAN_13) == (_BEFORE, Decimal("800.00"))
        assert left_unexplained(seed_user["account"], _JAN_13) == _NOT_YET


@pytest.mark.usefixtures("checking")
def test_the_page_of_checking_says_what_it_leaves_out(client, seed_user, card, sent):
    """Its Outstanding difference card, which says "plus every transaction you have recorded"."""
    _paid(client, seed_user, card, sent, False)
    page = client.get(f"/accounts/{seed_user['account'].id}/outstanding-difference")

    assert page.status_code == 200
    assert (
        "Leaves out $200.00 your bank had not taken by the time you typed that balance. "
        "It comes out after it."
    ) in _says(_words(page))
    assert "paid to the card after" not in _words(page)
