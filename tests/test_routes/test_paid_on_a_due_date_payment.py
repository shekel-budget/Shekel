"""
Shekel Budget App -- Paid on a payment due on each statement's due date records its due date

Plan step **credit_card:CC-6**, its task#4044 (**ruling#2889**: "Marking
it Paid records the scheduled date by default; a later real day goes under 'Money
moved on', and a day after the due date means interest").  A transfer entering the
settled band with no day typed borrows the day ``transfer_service.
day_paid_on`` gives it, the one derivation every Paid door reaches; for a
transfer whose definition repeats on each statement's due date that day is its due
date, never after today (ruling R-EJ).  Decided under R-BAL207: the card's
worked-out scheduled payment and a fixed one set up as a plain recurring transfer
alike.  A payoff row each payday, sent by hand, leaves checking on the click
day, and the card keeps its own date (ruling#4906).  Pinned through two doors
a browser posts: the grid's Paid (which the popover's Paid, the keyboard and the
palette post too) and the popover's Status dropdown.

**The calendar** is ``seed_periods``': paychecks from Fri Jan 2 2026, so Jan 16's
covers Jan 16-29 and Jan 30's Jan 30-Feb 12.  **The card** closes on the 5th and
falls due on the 27th; its $0.00 owed is observed Jan 2, so its books open Jan 1,
before every row.  **$800 goes on it Jan 3**, on the statement closing Jan 5 and
due Jan 27, whose payment row is in the Jan 16 paycheck.  **Today is held at Feb
2**, in the Jan 30 paycheck, six days after that due date, unless a class
restates it.

**The failing control**: before this task each Paid below recorded Feb 2, the
click day, so the card read $800.00 owed through Feb 1 and the first assertion
of every scheduled case read Feb 2.
"""

from datetime import date
from decimal import Decimal

import pytest
from werkzeug.datastructures import MultiDict

from app import ref_cache
from app.enums import CardPaymentModeEnum, StatusEnum
from app.extensions import db
from app.models.transfer import Transfer
from app.services.balance_at import BalanceContext, balance_at
from tests._card_charges import plan_charge
from tests._card_payments import (
    due_date_transfer,
    generate_payments,
    payment_due,
    worked_out_payment,
)
from tests._card_terms import a_visa
from tests._events import BankDay, HowKnown, event_of, shown
from tests._form_controls import press
from tests._statement_forms import form_fields
from tests._test_helpers import freeze_today
from tests.figures.page import parsed
from tests.test_routes._not_in_the_balance import says_it_is_not_in

#: Today for every class but one: in the Jan 30 paycheck, after the Jan 27 due date.
_FEB_2 = date(2026, 2, 2)

#: The statement closing Jan 5 falls due on it, in the Jan 16 paycheck.
_JAN_27 = date(2026, 1, 27)

#: The payday of the Jan 16 paycheck, a payoff row's date.
_JAN_16 = date(2026, 1, 16)


@pytest.fixture(name="today")
def _today():
    """The day every request and pass here is held at; a class may restate it."""
    return _FEB_2


@pytest.fixture(autouse=True)
def _frozen(monkeypatch, today):
    """Hold every clock the doors and their passes read at *today*, before any login."""
    freeze_today(monkeypatch, today)


def _scheduled(seed_user, seed_periods):
    """The card's statement balance scheduled on each due date, $800 on it Jan 3.

    Returns:
        ``(card, the Jan 27 payment row)``, committed.
    """
    card = a_visa(seed_user)
    template = worked_out_payment(
        seed_user, card, CardPaymentModeEnum.STATEMENT_BALANCE, on_due_dates=True,
    )
    plan_charge(seed_user, card, seed_periods[0], "800.00", date(2026, 1, 3))
    return card, payment_due(template, _JAN_27)


def _days(row):
    """The bank day of each side of *row*, the account the money left first, read fresh."""
    db.session.expire_all()
    return [side.bank_day for side in event_of(db.session.get(Transfer, row.id)).sides]


def _borrowed(day):
    """What a side with no evidence of its own records on *day*."""
    return BankDay(day, HowKnown.WORKED_OUT)


def _press_paid(auth_client, row):
    """Press the grid's Paid on *row*, as its cell, the keyboard and the palette post."""
    response = auth_client.post(f"/transfers/instance/{row.id}/mark-done")
    assert response.status_code == 200, response.data[:400]


def _set_paid_in_the_popover(auth_client, row):
    """Set *row*'s popover Status to Paid and Save, posting every control it renders."""
    page = auth_client.get(f"/transfers/{row.id}/full-edit")
    assert page.status_code == 200
    door = f"/transfers/instance/{row.id}"
    rendered = form_fields(page.data.decode(), door, attribute="hx-patch")
    payload = [pair for pair in rendered if pair[0] != "status_id"]
    payload.append(("status_id", str(ref_cache.status_id(StatusEnum.DONE))))
    response = auth_client.patch(door, data=MultiDict(payload))
    assert response.status_code == 200, response.data[:400]


def _owed(card, day):
    """The card's balance at the end of *day*, read on a pass held at today."""
    return balance_at(card, BalanceContext.build(card.user_id), day)


class TestAScheduledPaymentRecordsItsDueDate:
    """Paid after the due date, with no day typed, records the due date on both sides."""

    def test_the_cards_worked_out_payment(
        self, app, auth_client, seed_user, seed_periods,
    ):
        """Pressed Feb 2, the Jan 27 statement payment is paid Jan 27.

        It pays the $800.00 statement, so the card owes $800.00 at the end of
        Jan 26 and nothing at the end of Jan 27: the payment is on the day the
        card company took it, not the day it was marked, and no interest runs
        for the six days between.
        """
        with app.app_context():
            card, row = _scheduled(seed_user, seed_periods)

            _press_paid(auth_client, row)

            assert _days(row) == [_borrowed(_JAN_27), _borrowed(_JAN_27)]
            assert event_of(db.session.get(Transfer, row.id)).amount == Decimal("800.00")
            assert _owed(card, date(2026, 1, 26)) == Decimal("-800.00")
            assert _owed(card, _JAN_27) == Decimal("0.00")

    def test_a_fixed_payment_set_up_as_a_plain_recurring_transfer(
        self, app, auth_client, seed_user, seed_periods,
    ):
        """A $200.00 transfer on each due date, pressed Feb 2, is paid Jan 27."""
        with app.app_context():
            template = due_date_transfer(seed_user, a_visa(seed_user))
            generate_payments(seed_user, template)
            db.session.commit()
            row = payment_due(template, _JAN_27)
            assert row.pay_period_id == seed_periods[1].id
            says_it_is_not_in(auth_client, row)

            _press_paid(auth_client, row)

            assert _days(row) == [_borrowed(_JAN_27), _borrowed(_JAN_27)]

    def test_the_popovers_status_dropdown_records_it_too(
        self, app, auth_client, seed_user, seed_periods,
    ):
        """Status set to Paid in the popover and saved: both sides on Jan 27."""
        with app.app_context():
            _, row = _scheduled(seed_user, seed_periods)

            _set_paid_in_the_popover(auth_client, row)

            assert _days(row) == [_borrowed(_JAN_27), _borrowed(_JAN_27)]


class TestItsWindowShowsTheDayItRecords:
    """The window's box for another day is drawn with the due date, the day Mark paid records."""

    def test_left_alone_it_records_the_day_it_shows(
        self, auth_client, seed_user, seed_periods,
    ):
        """Opened Feb 2, the box reads Jan 27, and so do both sides once it is pressed."""
        _, row = _scheduled(seed_user, seed_periods)
        asked = press(
            auth_client.get(f"/transfers/{row.id}/full-edit").get_data(as_text=True), "Mark paid",
        )
        assert asked.posted["moved_on"] == ["2026-01-27"]

        assert asked.send(auth_client).status_code == 200

        assert _days(row) == [_borrowed(_JAN_27), _borrowed(_JAN_27)]

    def test_today_can_be_named(self, auth_client, seed_user, seed_periods):
        """Feb 2 typed, a payment he sent late: checking's side records Feb 2, as his word."""
        _, row = _scheduled(seed_user, seed_periods)

        response = press(
            auth_client.get(f"/transfers/{row.id}/full-edit").get_data(as_text=True), "Mark paid",
            moved_on="2026-02-02",
        ).send(auth_client)

        assert response.status_code == 200
        assert _days(row)[0] == BankDay(_FEB_2, HowKnown.OWNER)


class TestNeverAfterToday:
    """Paid before the due date records today: a day ahead is refused (ruling R-EJ)."""

    @pytest.fixture(name="today")
    def _jan_20(self):
        """Today is Jan 20, in the Jan 16 paycheck, a week before the due date."""
        return date(2026, 1, 20)

    def test_pressed_before_its_due_date_it_is_paid_today(
        self, app, auth_client, seed_user, seed_periods,
    ):
        """Pressed Jan 20, the Jan 27 payment records Jan 20."""
        with app.app_context():
            _, row = _scheduled(seed_user, seed_periods)

            _press_paid(auth_client, row)

            assert _days(row) == [
                _borrowed(date(2026, 1, 20)), _borrowed(date(2026, 1, 20)),
            ]


class TestAPayoffRowLeavesCheckingOnTheClickDay:
    """A payoff row each payday is sent by hand: checking takes the day Paid is pressed."""

    def test_the_jan_16_payoff_row_pressed_feb_2(
        self, app, auth_client, seed_user, seed_periods,
    ):
        """Checking on Feb 2, the press; the card on Jan 16, the payment's own date.

        **Re-expressed by ruling#4906** (developer 2026-12-19: the card keeps a
        payment's own date "however it's marked"): the card's side read Feb 2 too
        while it copied checking's day, so the card owed the $800.00 for the 17 days
        between.  No true-up falls between, so either day leaves it owing nothing now.
        """
        with app.app_context():
            card = a_visa(seed_user)
            template = worked_out_payment(seed_user, card, CardPaymentModeEnum.CARD_BALANCE)
            plan_charge(seed_user, card, seed_periods[0], "800.00", date(2026, 1, 3))
            row = payment_due(template, _JAN_16)

            _press_paid(auth_client, row)

            assert _days(row) == [_borrowed(_FEB_2), _borrowed(_JAN_16)]
            assert _owed(card, date(2026, 1, 15)) == Decimal("-800.00")
            assert _owed(card, _JAN_16) == Decimal("0.00")


class TestThePopoverSaysWhichDayTheCardHolds:
    """The card's date box names its own day, never "same as" a day it does not hold."""

    def test_the_caption_is_the_payments_date(
        self, app, auth_client, seed_user, seed_periods,
    ):
        """The Jan 16 payoff, matched to checking's Jan 20 bank line.

        Checking's box reads Jan 20, from the bank's line.  The card's is empty, and its
        caption reads "01-16 (a guess)"; it read "same as Checking, 01-16".
        """
        with app.app_context():
            card = a_visa(seed_user)
            template = worked_out_payment(seed_user, card, CardPaymentModeEnum.CARD_BALANCE)
            plan_charge(seed_user, card, seed_periods[0], "800.00", date(2026, 1, 3))
            row = payment_due(template, _JAN_16)
            shown(
                row, Decimal("-800.00"), date(2026, 1, 20), account=seed_user["account"],
            )
            db.session.commit()

            page = auth_client.get(f"/transfers/{row.id}/full-edit").data.decode()

            assert "01-16 (a guess)" in page
            assert "same as" not in page
            assert "Matched to the bank's 1/20 $800.00 line." in parsed(page).text()
