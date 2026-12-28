"""The day money moved on a side of a transfer that nobody gave a day (step#7250).

``money_moved``'s rule, asked first of values alone, and then of transfers as they are stored:
the other side's day, else the day the transfer was paid, and on a card the payment's own date
(**ruling#4906**).  It is worked out each time the money is read, so whatever is said later is
heard (finding#6793).
"""

from datetime import date, timedelta
from decimal import Decimal

import pytest

from app.enums import SettledDayBasisEnum
from app.exceptions import ValidationError
from app.extensions import db
from app.services import transfer_legs, transfer_service
from app.services.cash_ledger import earliest_recorded_movement_day
from app.services.money_moved import moved_on
from app.services.money_moved._worked_out import CardDate, worked_out_day
from app.services.settle_day import SettleDay
from app.services.transfer_service import SideDay
from tests._events import BankDay, HowKnown, Plan, event_of, side_on
from tests._test_helpers import (
    an_entered_day,
    an_observed_day,
    create_account_via_service,
    create_settled_transfer,
    plant_sides_with_no_day,
)
# Pylint: ``shekel-private-module-import`` -- the statement-match builders are the one way a
# test stages a typed balance to mark a record in; the convention
# ``test_statement_reconcile`` keeps.
from tests.test_services.test_statement_match._builders import (  # pylint: disable=shekel-private-module-import
    an_assertion,
)

OBSERVED = SettledDayBasisEnum.OBSERVED
ASSERTED = SettledDayBasisEnum.ASSERTED
ENTERED = SettledDayBasisEnum.ENTERED

TODAY = date(2026, 9, 30)
EARLY = date(2026, 9, 1)
LATE = date(2026, 9, 3)


def _day(day, basis):
    """Return a :class:`SettleDay`: the other side's day, and how it is known."""
    return SettleDay(day=day, basis=basis)


class TestOffACard:
    """The other side's day, else the day the transfer was paid (ruling R-BAL142)."""

    @pytest.mark.parametrize("basis", list(SettledDayBasisEnum))
    def test_it_is_the_other_sides_day(self, basis):
        """Known any way: the money that moved there moved here."""
        assert worked_out_day(_day(EARLY, basis), TODAY, None) == EARLY

    def test_with_no_day_on_either_side_it_is_the_day_it_was_paid(self):
        """Paid was pressed TODAY and nobody gave a day."""
        assert worked_out_day(None, TODAY, None) == TODAY


class TestACardKeepsThePaymentsOwnDate:
    """ruling#4906: a card's side with no day of its own keeps the payment's date."""

    @pytest.mark.parametrize("basis", [OBSERVED, ASSERTED])
    def test_it_does_not_take_the_other_sides_day(self, basis):
        """The bank or a statement shows Checking LATE: the card keeps EARLY."""
        assert worked_out_day(
            _day(LATE, basis), TODAY, CardDate(own=EARLY, after=None),
        ) == EARLY

    def test_nor_the_day_paid_was_pressed(self):
        """Nobody gave Checking a day either: the payment's date, not the press."""
        assert worked_out_day(None, TODAY, CardDate(own=EARLY, after=None)) == EARLY

    def test_a_typed_day_moves_it(self):
        """The owner types LATE for Checking: the card follows (ruling#2889)."""
        assert worked_out_day(
            _day(LATE, ENTERED), TODAY, CardDate(own=EARLY, after=None),
        ) == LATE

    def test_never_after_the_day_the_money_had_left_by(self):
        """Dated LATE but gone by EARLY: the card takes EARLY."""
        assert worked_out_day(
            _day(EARLY, ASSERTED), TODAY, CardDate(own=LATE, after=None),
        ) == EARLY

    @pytest.mark.parametrize("after, expected", [
        (EARLY, TODAY),
        (LATE, TODAY),
        (TODAY, TODAY),
        (None, EARLY),
    ])
    def test_a_payment_that_came_after_a_balance_is_paid_after_it(self, after, expected):
        """After a balance that closed its date, that same day's among them: the press day."""
        assert worked_out_day(None, TODAY, CardDate(own=EARLY, after=after)) == expected

    def test_dated_after_that_balance_it_keeps_its_date(self):
        """Dated LATE, after an EARLY balance, pressed TODAY: LATE."""
        assert worked_out_day(None, TODAY, CardDate(own=LATE, after=EARLY)) == LATE

    def test_it_is_never_before_that_balance(self):
        """The bank shows Checking EARLY, the balance is LATE's: LATE."""
        assert worked_out_day(
            _day(EARLY, OBSERVED), TODAY, CardDate(own=EARLY, after=LATE),
        ) == LATE

    @pytest.mark.parametrize("held_on", [TODAY, LATE, None])
    def test_a_balance_typed_since_does_not_have_it_by_its_date(self, held_on):
        """Its own date is its balance's day, EARLY, and it is pressed TODAY: TODAY.

        One typed LATE, a day before the press, may or may not have it, so he is asked
        (ruling#7331).  One typed TODAY closes over the press day itself.
        """
        assert worked_out_day(
            None, TODAY, CardDate(own=EARLY, after=EARLY, held_on=held_on),
        ) == TODAY

    @pytest.mark.parametrize("paid_on, expected", [
        (EARLY, EARLY), (LATE, EARLY), (LATE + timedelta(days=1), TODAY),
    ])
    def test_one_typed_since_he_paid_has_it_however_late_the_bank(self, paid_on, expected):
        """Checking's bank shows it TODAY, and a balance is typed for LATE.

        Paid by LATE, the card's website had dropped by then (ruling#6700), so it stays in that
        balance, counted from its own date.  Paid the day after, it is counted from TODAY.
        """
        assert worked_out_day(
            _day(TODAY, OBSERVED), paid_on, CardDate(own=EARLY, after=EARLY, held_on=LATE),
        ) == expected

    def test_with_no_date_of_its_own_it_takes_the_other_sides(self):
        """No date of its own and no balance named: the other side's day, as off a card."""
        assert worked_out_day(
            _day(LATE, OBSERVED), TODAY, CardDate(own=None, after=None),
        ) == LATE


class TestEveryStoredState:
    """The app's reading of 315 payments into a card, against another's writing of the rule."""

    @pytest.mark.parametrize("side", ["card", "checking"])
    def test_each_reads_the_day_the_rule_gives_it(self, app, seed_user, seed_periods, side):
        """Read together, as a balance reads them, and each against :mod:`tests._events`."""
        del app
        planted = plant_sides_with_no_day(seed_user, seed_periods[1])
        account = getattr(planted, side)
        read = {
            share.plan.transfer.id: share.side.bank_day.civil
            for share in moved_on(account.id, seed_user["scenario"].id)
        }
        assert {number: read[number] for number in planted.transfer_ids} == {
            number: side_on(event_of(Plan(number, is_transfer=True)), account).bank_day.day
            for number in planted.transfer_ids
        }


def _to_savings(seed_user, *, opened_on, settled_on=None):
    """A $500.00 transfer from checking, Paid, to savings whose books open on *opened_on*."""
    savings = create_account_via_service(
        seed_user, db.session, "Savings", "Rainy day",
        anchor_balance=Decimal("2000.00"), observed_on=opened_on,
    )
    transfer = create_settled_transfer(
        seed_user, db.session, seed_user["account"], savings, seed_user["bootstrap_period"],
        amount=Decimal("500.00"), settled_on=settled_on,
    )
    db.session.commit()
    return savings, transfer


class TestTheOpeningOfTheAccountItReached:
    """A worked-out day is never on or before the day the account's records start."""

    def test_a_day_typed_for_the_other_side_may_not_carry_it_there(self, app, seed_user):
        """Savings opens on day 5.  Day 5 typed for checking would put savings' side there."""
        del app
        start = seed_user["bootstrap_period"].start_date
        opened_on = start + timedelta(days=5)
        savings, transfer = _to_savings(seed_user, opened_on=opened_on)
        before = event_of(transfer)

        with pytest.raises(ValidationError, match=opened_on.isoformat()):
            transfer_service.update_transfer(
                transfer.id, seed_user["user"].id, side_days=(SideDay(
                    seed_user["account"].id, an_entered_day(opened_on),
                ),),
            )
        db.session.rollback()
        assert event_of(transfer) == before

        after = opened_on + timedelta(days=1)
        transfer_service.update_transfer(
            transfer.id, seed_user["user"].id, side_days=(SideDay(
                seed_user["account"].id, an_entered_day(after),
            ),),
        )
        db.session.commit()
        assert side_on(event_of(transfer), savings).bank_day == BankDay(
            after, HowKnown.WORKED_OUT,
        )

    def test_it_is_the_first_day_that_opening_may_not_reach(self, app, seed_user):
        """Checking's day is typed as day 7, so savings' records may not start by day 7."""
        del app
        start = seed_user["bootstrap_period"].start_date
        savings, transfer = _to_savings(seed_user, opened_on=start)
        assert earliest_recorded_movement_day(savings.id) == (
            side_on(event_of(transfer), savings).bank_day.day
        )
        day = start + timedelta(days=7)
        transfer_service.update_transfer(
            transfer.id, seed_user["user"].id, side_days=(SideDay(
                seed_user["account"].id, an_entered_day(day),
            ),),
        )
        db.session.commit()
        assert earliest_recorded_movement_day(savings.id) == day


class TestATypedDaySpeaksForTheOtherSide:
    """Savings' side has no day, and is said to be in the balance typed for day 5."""

    @pytest.mark.parametrize("known, after, kept", [
        (an_entered_day, 5, True), (an_entered_day, 6, False), (an_observed_day, 6, True),
    ])
    def test_it_ends_a_balance_that_had_not_got_the_money(
        self, app, seed_user, known, after, kept,
    ):
        """Day 5 typed for checking says nothing against it; day 6 is after it, so it ends.

        Checking's bank showing day 6 says nothing of savings, so what he said stands.
        """
        del app
        start = seed_user["bootstrap_period"].start_date
        savings, transfer = _to_savings(
            seed_user, opened_on=start, settled_on=start + timedelta(days=2),
        )
        balance = an_assertion(
            seed_user, account=savings, observed_on=start + timedelta(days=5),
        )
        transfer_service.record_leg_clearing(
            transfer_legs.leg_of(transfer, savings.id), balance.id,
        )
        db.session.commit()
        assert side_on(event_of(transfer), savings).in_balance_id == balance.id

        transfer_service.update_transfer(
            transfer.id, seed_user["user"].id, side_days=(SideDay(
                seed_user["account"].id, known(start + timedelta(days=after)),
            ),),
        )
        db.session.commit()
        assert side_on(event_of(transfer), savings).in_balance_id == (
            balance.id if kept else None
        )
