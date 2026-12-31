"""
Shekel Budget App -- a card's payment switched to paydays leaves a paycheck one payment

Step#4601, its task#7050 (finding#4927), narrowing **ruling#4960** for a card's own payment.
A payment with no amount typed on it asks for whatever the card owes, so one the due-date
repeat left behind is a second payment for the money the payday's own asks for
(**ruling#4909**: one payoff row a paycheck).  Pinned through what the pages post:

* the switch removes each unpaid old one, moved by hand or left in a paycheck that has
  ended too, and cancels one holding a note; its message names those its owner would look
  for; one sitting on a payday becomes that payday's own payment;
* one its owner typed an amount on is asked about, and kept it is money of its own;
* a paid old one undone is left cancelled, its question saying so first; a cancelled one
  is refused when set back to unpaid.

**The money.**  The card closes on the 5th and falls due on the 27th.  Paydays are Jan 2,
Jan 16, Jan 30, Feb 13, Feb 27 and Mar 13.  Checking opens at $1,000.00 and $800.00 goes on
the card Jan 3.  The card's payment is the statement balance on each due date, Jan 27 the
first, and is switched to everything on the card each payday.  **Today is Jan 22**, inside
Jan 16's paycheck, unless a case says otherwise; a case's clock is its fixture's, asked for
ahead of ``auth_client``.
"""

from datetime import date
from decimal import Decimal
from html import unescape

import pytest

from app import ref_cache
from app.enums import StatusEnum
from app.extensions import db
from app.models.transfer import Transfer
from app.services import transfer_service
from app.services.old_card_payment import is_an_old_payment
from app.services.payoff_row import is_payoff_row
from tests._card_charges import plan_charge
from tests._card_payments import checking_and_card, due_date_payment
from tests._card_terms import a_visa
from tests._empty import EMPTY_LIST, EMPTY_TUPLE
from tests._events import events_of, shown
from tests._held_clock import held_at
from tests.test_routes._not_in_the_balance import says_it_is_not_in
from tests.test_routes._undo_a_match import ask_to_undo, told_by
from tests.test_routes._undo_button import said, undo_button, why_not
from tests.test_routes.test_a_line_re_dated import _pay
from tests.test_routes.test_a_terms_change_moves_the_payments import (
    _figure,
    _row_on,
    _typed_over,
)
from tests.test_routes.test_card_payment_doors import _flashes
from tests.test_routes.test_card_payoff_put_off import _captions
from tests.test_routes.test_card_repeating_row_moved import _move, _save
from tests.test_routes.test_the_card_payment_door import (
    _apply,
    _read_chooser,
    _switch,
)

_ZERO = Decimal("0.00")
_EIGHT_HUNDRED = Decimal("800.00")
_JAN_16 = date(2026, 1, 16)
_JAN_22 = date(2026, 1, 22)
_JAN_27 = date(2026, 1, 27)
_JAN_29 = date(2026, 1, 29)
_JAN_30 = date(2026, 1, 30)
_FEB_13 = date(2026, 2, 13)
_FEB_20 = date(2026, 2, 20)
_FEB_27 = date(2026, 2, 27)
_MAR_13 = date(2026, 3, 13)

_SAVED = "Visa's payment is saved."
_ASKS_NOW = "Each payday's payment asks for what the card owes now."
_FROM_EARLIER = "This payment is from an earlier payment schedule"


@pytest.fixture(name="today")
def _today():
    """The day a case is read on; a class or a case names another."""
    return _JAN_22


@pytest.fixture(name="clock", autouse=True)
def _clock(today):
    """Hold both clocks on *today*, ahead of the login."""
    with held_at(today):
        yield


@pytest.fixture(name="owed")
def _owed(seed_user, seed_periods):
    """The module's card and its payment on each due date, committed."""
    card = a_visa(seed_user)
    plan_charge(seed_user, card, seed_periods[0], "800.00", date(2026, 1, 3))
    return card, due_date_payment(seed_user, card)


def _status(row):
    """*row*'s status, read back from the database."""
    db.session.refresh(row)
    return next(
        member for member in StatusEnum if ref_cache.status_id(member) == row.status_id
    )


def _live(payment):
    """Every row of *payment* not deleted, by the day it is due, read back."""
    db.session.expire_all()
    return sorted(
        db.session.query(Transfer).filter_by(
            transfer_template_id=payment.id, is_deleted=False,
        ),
        key=lambda row: (row.due_date, row.id),
    )


def _is_there(row_id):
    """Whether the payment with *row_id* is still stored, deleted or not."""
    db.session.expire_all()
    return db.session.query(Transfer.id).filter_by(id=row_id).one_or_none() is not None


def _switched(client, card):
    """Switch *card* to paydays, nothing to ask; what the page then says."""
    response = _switch(client, card, "payoff")
    assert response.status_code == 302, response.data[:400]
    return _flashes(client)


def _moved_to_feb_20(client, payment, seed_periods):
    """Jan 27's payment put in Jan 30's paycheck and dated Feb 20, as its page saves it."""
    row = _row_on(payment, _JAN_27)
    _move(client, row, seed_periods[2])
    assert _save(client, row, due_date="2026-02-20").status_code == 200
    db.session.refresh(row)
    assert row.due_date == _FEB_20
    return row


def _asks_once(payment):
    """Assert each paycheck holds at most one unpaid payment nobody typed an amount on."""
    asking = [
        row for row in _live(payment)
        if _status(row) is StatusEnum.PROJECTED and row.amount is None
    ]
    assert asking and all(is_payoff_row(row) for row in asking)
    assert len({row.pay_period_id for row in asking}) == len(asking)


class TestWhatTheSwitchTakesOff:
    """An unpaid one with no amount typed goes, and the page names those worth naming."""

    def test_an_untouched_one_to_come_goes_without_a_word(
        self, owed, auth_client, seed_user,
    ):
        """Jan 27's is removed and Jan 16's payday, passed and unpaid, asks the $800.00."""
        card, payment = owed
        old = _row_on(payment, _JAN_27).id

        assert _switched(auth_client, card) == [_SAVED]

        assert not _is_there(old)
        assert _figure(_row_on(payment, _JAN_16).id, seed_user) == _EIGHT_HUNDRED
        _asks_once(payment)

    def test_one_put_in_another_paycheck_is_removed_and_named(
        self, owed, auth_client, seed_user, seed_periods,
    ):
        """finding#4927's own case: Jan 30's paycheck held its payment and this one."""
        card, payment = owed
        old = _moved_to_feb_20(auth_client, payment, seed_periods).id

        assert _switched(auth_client, card) == [
            f"The unpaid Feb 20 payment was removed. {_ASKS_NOW}", _SAVED,
        ]

        assert not _is_there(old)
        _asks_once(payment)
        # 1,000 - 800 on Jan 16's payday, and the card is clear.
        assert checking_and_card(seed_user, card, _JAN_22, _FEB_27) == (Decimal("200.00"), _ZERO)

    @pytest.mark.parametrize("moved, named", [(False, "Jan 27"), (True, "Feb 20")])
    def test_one_with_a_note_is_cancelled_and_keeps_it(
        self, owed, auth_client, seed_periods, moved, named,
    ):
        """Where it was, its note with it, and the page says why it is there."""
        card, payment = owed
        row = (
            _moved_to_feb_20(auth_client, payment, seed_periods) if moved
            else _row_on(payment, _JAN_27)
        )
        assert _save(auth_client, row, notes="call them").status_code == 200

        assert _switched(auth_client, card) == [
            f"The unpaid {named} payment was cancelled, to keep its note. {_ASKS_NOW}",
            _SAVED,
        ]

        assert (_status(row), row.notes) == (StatusEnum.CANCELLED, "call them")
        assert events_of(row) == EMPTY_TUPLE
        _asks_once(payment)

    def test_money_spent_between_the_two_dates_waits_for_the_next_payday(
        self, owed, auth_client, seed_user, seed_periods,
    ):
        """$50.00 charged Jan 24 leaves checking on Jan 30 and not on Jan 27.

        Jan 16's asks the $800.00 owed when its paycheck began, so checking holds
        1,000 - 800 = $200.00 to Jan 29 and 200 - 50 = $150.00 from Jan 30.  Jan 27's, left
        beside it, asked the $50.00 and checking read $150.00 on Jan 29.
        """
        card, payment = owed
        plan_charge(seed_user, card, seed_periods[1], "50.00", date(2026, 1, 24))
        assert _save(
            auth_client, _row_on(payment, _JAN_27), notes="call them",
        ).status_code == 200

        _switched(auth_client, card)

        assert _figure(_row_on(payment, _JAN_30).id, seed_user) == Decimal("50.00")
        assert checking_and_card(seed_user, card, _JAN_22, _JAN_29) == (
            Decimal("200.00"), Decimal("-50.00"),
        )
        assert checking_and_card(seed_user, card, _JAN_22, _JAN_30) == (Decimal("150.00"), _ZERO)

    def test_two_of_a_kind_are_named_in_one_sentence(
        self, owed, auth_client, seed_periods,
    ):
        """Jan 27's put on Feb 20 and Mar 27's put on Apr 2: both days, and "were"."""
        card, payment = owed
        _moved_to_feb_20(auth_client, payment, seed_periods)
        later = _row_on(payment, date(2026, 3, 27))
        _move(auth_client, later, seed_periods[5])
        assert _save(auth_client, later, due_date="2026-03-20").status_code == 200

        assert _switched(auth_client, card) == [
            f"The unpaid Feb 20 and Mar 20 payments were removed. {_ASKS_NOW}", _SAVED,
        ]
        _asks_once(payment)

    @pytest.mark.parametrize("today, asks_on", [
        (date(2026, 1, 28), _JAN_16), (date(2026, 2, 2), _JAN_30),
    ], ids=["past-due", "its-paycheck-ended"])
    def test_one_unpaid_past_its_day_is_removed_and_named(
        self, owed, auth_client, seed_user, asks_on,
    ):
        """Jan 27's never marked Paid: today's paycheck asks the $800.00 in its place."""
        card, payment = owed
        old = _row_on(payment, _JAN_27).id

        assert _switched(auth_client, card) == [
            f"The unpaid Jan 27 payment was removed. {_ASKS_NOW}", _SAVED,
        ]

        assert not _is_there(old)
        assert _figure(_row_on(payment, asks_on).id, seed_user) == _EIGHT_HUNDRED
        _asks_once(payment)


class TestADueDateThatIsAPayday:
    """Feb 27 is both, so a payment sitting there is that payday's own."""

    def test_a_noted_one_becomes_the_paydays_payment(self, owed, auth_client):
        """The same row, still unpaid, its note with it, and nothing is said of it."""
        card, payment = owed
        row = _row_on(payment, _FEB_27)
        assert _save(auth_client, row, notes="call them").status_code == 200

        assert _switched(auth_client, card) == [_SAVED]

        kept = _row_on(payment, _FEB_27)
        assert (kept.id, kept.notes, _status(kept)) == (
            row.id, "call them", StatusEnum.PROJECTED,
        )
        assert is_payoff_row(kept)
        _asks_once(payment)

    @pytest.mark.parametrize("how", ["paid", "typed"])
    def test_one_moved_off_it_leaves_the_payday_a_payment_of_its_own(
        self, owed, auth_client, seed_user, seed_periods, how,
    ):
        """Feb 27's put in Mar 13's paycheck, then paid or typed over as $300.00.

        It is no payday's payment there, so Feb 27 gets its own beside it and Mar 13's
        paycheck keeps its own.
        """
        card, payment = owed
        row = _row_on(payment, _FEB_27)
        _move(auth_client, row, seed_periods[5])
        assert row.due_date == _MAR_13
        if how == "paid":
            _pay(auth_client, row)
            _switched(auth_client, card)
        else:
            _typed_over(seed_user, payment, _FEB_27)
            _apply(auth_client, _read_chooser(_switch(auth_client, card, "payoff")))

        assert _is_there(row.id)
        db.session.refresh(row)
        assert not is_payoff_row(row)
        asking = {
            each.due_date: each.id for each in _live(payment) if is_payoff_row(each)
        }
        assert {_FEB_27, _MAR_13} <= set(asking)
        assert row.id not in asking.values()


class TestOneTypedOver:
    """An amount its owner typed is money of its own, so it is asked about."""

    @pytest.mark.parametrize("answer, asks, checking", [
        ("keep", "500.00", "200.00"), ("use", "800.00", "200.00"),
    ])
    def test_the_answer_says_whether_it_stays(
        self, owed, auth_client, seed_user, answer, asks, checking,
    ):
        """Jan 27's typed as $300.00: kept, Jan 16's asks the other 800 - 300 = $500.00.

        Either way $800.00 leaves checking by Jan 29.
        """
        card, payment = owed
        typed = _typed_over(seed_user, payment, _JAN_27)

        page = _switch(auth_client, card, "payoff")
        text = said(page.get_data(as_text=True))
        _apply(auth_client, _read_chooser(page), {f"conflict_decision_{typed}": answer})

        assert "Keep: this payment stays on its date for the amount you typed, and" in text
        assert "Move: the amount you typed is dropped, and the payment on" in text
        assert "once saved" not in text
        assert _flashes(auth_client) == [_SAVED]
        assert _is_there(typed) is (answer == "keep")
        assert _figure(_row_on(payment, _JAN_16).id, seed_user) == Decimal(asks)
        assert checking_and_card(seed_user, card, _JAN_22, _JAN_29) == (Decimal(checking), _ZERO)

    def test_kept_it_is_no_part_of_a_payday_put_off(
        self, owed, auth_client, seed_user, seed_periods,
    ):
        """Kept in Jan 30's paycheck, it stays when Jan 16's is put off past it to Feb 27's.

        The paydays' own in between are cancelled with Jan 16's (ruling#4910).  The $300.00
        is money of its own, so it is not.
        """
        card, payment = owed
        kept = _moved_to_feb_20(auth_client, payment, seed_periods)
        _typed_over(seed_user, payment, _JAN_27)
        _apply(
            auth_client, _read_chooser(_switch(auth_client, card, "payoff")),
            {f"conflict_decision_{kept.id}": "keep"},
        )
        put_off = _row_on(payment, _JAN_16)

        assert _save(
            auth_client, put_off, pay_period_id=str(seed_periods[4].id),
        ).status_code == 200

        assert _status(put_off) is StatusEnum.CANCELLED
        assert _status(_row_on(payment, _JAN_30)) is StatusEnum.CANCELLED
        assert _status(kept) is StatusEnum.PROJECTED
        assert (kept.due_date, kept.pay_period_id) == (_FEB_20, seed_periods[2].id)

    def test_kept_it_does_not_answer_for_the_paychecks_own(
        self, owed, auth_client, seed_user, seed_periods,
    ):
        """Kept in Jan 30's paycheck, whose own payment is cancelled: Jan 16's popup says that.

        The $300.00 is money of its own, so what the card owes waits for Feb 13's.
        """
        card, payment = owed
        kept = _moved_to_feb_20(auth_client, payment, seed_periods)
        _typed_over(seed_user, payment, _JAN_27)
        _apply(
            auth_client, _read_chooser(_switch(auth_client, card, "payoff")),
            {f"conflict_decision_{kept.id}": "keep"},
        )
        own = _row_on(payment, _JAN_30)
        transfer_service.update_transfer(
            own.id, own.user_id, status_id=ref_cache.status_id(StatusEnum.CANCELLED),
        )
        db.session.commit()

        words, _hidden = _captions(
            auth_client, _row_on(payment, _JAN_16),
        )[seed_periods[2].id]
        assert words == (
            "The Jan 16 payment will be cancelled, not moved. The Jan 30 payment stays "
            "cancelled, so what the card owes waits for the Feb 13 payment."
        )

    def test_beside_one_only_moved_it_alone_is_asked_about(
        self, owed, auth_client, seed_user, seed_periods,
    ):
        """Asking saves nothing, so what the switch takes off is said once it is saved."""
        card, payment = owed
        moved = _moved_to_feb_20(auth_client, payment, seed_periods).id
        typed = _typed_over(seed_user, payment, date(2026, 4, 27))

        asked = _switch(auth_client, card, "payoff")
        page = _read_chooser(asked)

        assert page.radio_names == {f"conflict_decision_{typed}"}
        assert _flashes(auth_client) == EMPTY_LIST
        assert _is_there(moved)
        _apply(auth_client, page)
        assert _flashes(auth_client) == [
            f"The unpaid Feb 20 payment was removed. {_ASKS_NOW}", _SAVED,
        ]
        assert not _is_there(moved)


class TestAnOldOneFinishedBeforeTheSwitch:
    """Paid or cancelled, it stands as it was, and is never planned again."""

    @staticmethod
    def _paid(client, payment, seed_periods, moved):
        """Jan 27's payment marked Paid, *moved* to Feb 20 first where asked."""
        row = (
            _moved_to_feb_20(client, payment, seed_periods) if moved
            else _row_on(payment, _JAN_27)
        )
        _pay(client, row)
        return row

    @pytest.mark.parametrize("moved", [False, True])
    def test_a_paid_one_undone_is_left_cancelled(
        self, owed, auth_client, seed_user, seed_periods, moved,
    ):
        """Its $800.00 goes back to both accounts and Jan 16's payment asks for it.

        Its page tells him to undo it to change its plan only while an undo opens one.
        Paid, checking holds 1,000 - 800 = $200.00 and Jan 16's asks $0.00.  Undone, Jan
        16's asks the $800.00, once: checking is $200.00 again and the card is clear.
        """
        card, payment = owed
        row = self._paid(auth_client, payment, seed_periods, moved)
        to_change = "undo the payment first."
        page = f"/transfers/{row.id}/full-edit"
        assert to_change in said(auth_client.get(page).get_data(as_text=True))
        assert _switched(auth_client, card) == [_SAVED]
        assert _status(row) is StatusEnum.DONE and is_an_old_payment(row)
        assert _figure(_row_on(payment, _JAN_16).id, seed_user) == _ZERO

        drawn = auth_client.get(page).get_data(as_text=True)
        assert to_change not in said(drawn)
        button = undo_button(drawn)
        assert button.question.endswith(
            f"is removed from both accounts. {_FROM_EARLIER}, so it will be cancelled. "
            "The Jan 16 payment takes its place."
        )
        assert button.press(auth_client).status_code == 200

        assert _status(row) is StatusEnum.CANCELLED
        assert events_of(row) == EMPTY_TUPLE
        assert _figure(_row_on(payment, _JAN_16).id, seed_user) == _EIGHT_HUNDRED
        assert checking_and_card(seed_user, card, _JAN_22, _JAN_29) == (Decimal("200.00"), _ZERO)
        _asks_once(payment)

    def test_one_only_its_bank_line_paid_is_left_cancelled(self, owed, auth_client, seed_user):
        """Checking's $800.00 line of Jan 20 paid it, and Undo of the match says so first.

        ruling#7558's list, where every other payment is "planned $800.00" (step#7253).
        """
        card, payment = owed
        row = _row_on(payment, _JAN_27)
        match = shown(
            row, -_EIGHT_HUNDRED, date(2026, 1, 20), account=seed_user["account"],
            already_in=False,
        )
        db.session.commit()
        assert _switched(auth_client, card) == [_SAVED]
        assert _status(row) is StatusEnum.DONE and is_an_old_payment(row)

        asked = ask_to_undo(auth_client, match)
        assert asked.groups == {"Unpaid again": [(
            "Transfer to Visa", "",
            f"{_FROM_EARLIER}, so it will be cancelled. The Jan 16 payment takes its place.",
        )]}
        _, receipt = told_by(auth_client, asked)

        assert receipt.startswith("Match undone.  Transfer to Visa is cancelled.  ")
        assert _status(row) is StatusEnum.CANCELLED
        assert events_of(row) == EMPTY_TUPLE
        _asks_once(payment)

    @pytest.mark.parametrize("moved", [False, True])
    def test_a_cancelled_one_is_refused_when_set_back(
        self, owed, auth_client, seed_periods, moved,
    ):
        """Its page offers no way back and says why; a save made by hand meets the same."""
        card, payment = owed
        row = (
            _moved_to_feb_20(auth_client, payment, seed_periods) if moved
            else _row_on(payment, _JAN_27)
        )
        assert auth_client.post(f"/transfers/instance/{row.id}/cancel").status_code == 200
        assert _switched(auth_client, card) == [_SAVED]
        reason = (
            f"{_FROM_EARLIER}, so it can't be set back to unpaid. "
            "The Jan 16 payment takes its place."
        )

        page = auth_client.get(f"/transfers/{row.id}/full-edit").get_data(as_text=True)
        db.session.refresh(row)
        refused = _save(
            auth_client, row, status_id=str(ref_cache.status_id(StatusEnum.PROJECTED)),
        )

        assert why_not(page, "Put it back") == reason
        assert 'name="status_id"' not in page
        assert refused.status_code == 400
        assert reason in unescape(refused.get_data(as_text=True))
        assert _status(row) is StatusEnum.CANCELLED

    def test_one_paid_at_an_amount_typed_is_unpaid_again(
        self, owed, auth_client, seed_user,
    ):
        """$300.00 typed on Jan 27's and paid: undone, it is a plan of its own once more."""
        card, payment = owed
        row_id = _typed_over(seed_user, payment, _JAN_27)
        row = db.session.get(Transfer, row_id)
        says_it_is_not_in(auth_client, row)
        _pay(auth_client, row)
        _switched(auth_client, card)

        button = undo_button(
            auth_client.get(f"/transfers/{row_id}/full-edit").get_data(as_text=True),
        )
        assert button.question.endswith(
            "removed from both accounts, and the transfer is waiting to be paid again."
        )
        assert button.press(auth_client).status_code == 200

        assert _status(row) is StatusEnum.PROJECTED
        assert _figure(row_id, seed_user) == Decimal("300.00")

    def test_with_every_payday_paid_or_typed_the_next_payment_is_named(
        self, owed, auth_client, seed_user, seed_periods,
    ):
        """No saved payday is left to ask, so the question names the card's next payment."""
        card, payment = owed
        row = self._paid(auth_client, payment, seed_periods, False)
        _switched(auth_client, card)
        for each in _live(payment):
            if is_payoff_row(each):
                _typed_over(seed_user, payment, each.occurs_on)

        button = undo_button(
            auth_client.get(f"/transfers/{row.id}/full-edit").get_data(as_text=True),
        )

        assert button.question.endswith(
            "so it will be cancelled. The card's next payment takes its place."
        )
