"""The day money moved on a side of a transfer that nobody gave a day (step#7250).

``money_moved``'s rule, asked first of one payment and what is said of it, and then of
transfers as they are stored:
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
from app.services import money_writer, transfer_legs, transfer_service
from app.services.cash_ledger import earliest_recorded_movement_day
from app.services.money_moved import SaidOfATransfer, SaidPaid, WorkingOut, moved_on
from app.services.settle_day import SettleDay
from app.services.transfer_service import SideDay
from tests._events import BankDay, HowKnown, Plan, event_of, in_balance, shown, side_on, unmatched
from tests._ledger_rows import an_assertion
from tests._test_helpers import (
    an_entered_day,
    create_account_via_service,
    create_settled_transfer,
    create_transfer,
    plant_sides_with_no_day,
)

OBSERVED = SettledDayBasisEnum.OBSERVED
ASSERTED = SettledDayBasisEnum.ASSERTED
ENTERED = SettledDayBasisEnum.ENTERED

OPENED = date(2026, 1, 2)
EARLY = date(2026, 1, 5)
LATE = date(2026, 1, 7)
TODAY = date(2026, 1, 12)


def _day(day, basis):
    """Return a :class:`SettleDay`: the other side's day, and how it is known."""
    return SettleDay(day=day, basis=basis)


class _Into:
    """Asks the day of the side a payment reached, given everything but that side's own day."""

    def __init__(self, seed_user, paycheck):
        """Its accounts open on ``OPENED``."""
        self.seed_user, self.paycheck = seed_user, paycheck

    def savings(self, other, paid_on, *, after=None):
        """The day savings has the money, where checking says *other*.

        Args:
            other: The day known for checking, or ``None``.
            paid_on: The day Paid was pressed.
            after: The day of a balance typed for savings that it was not in, or ``None``.
        """
        return self._day_of("Savings", other, paid_on, typed_for=(after,))

    def out_of_checking(self, other, paid_on, *, after):
        """The day it left checking, where savings says *other* and it was in *after*'s balance."""
        said = SaidOfATransfer(
            transfer=self._transfer_to(self._account("Savings")),
            paying=None, arriving=other, paid=SaidPaid(paid_on),
            paying_after_balance_id=an_assertion(
                self.seed_user, account=self.seed_user["account"], observed_on=after,
            ).id,
            after_balance_id=None,
        )
        return WorkingOut.over([said]).days_of(said).paying.civil

    def a_card(self, other, paid_on, *, own, after=None, held_on=None):
        """The day a card counts the payment from, where checking says *other*.

        Args:
            other: The day known for checking, or ``None``.
            paid_on: The day Paid was pressed.
            own: The day the payment is due, or ``None``.
            after: The day of a balance typed for the card that it was not in, or ``None``.
            held_on: The day of one typed since, or ``None``.
        """
        return self._day_of("Credit Card", other, paid_on, own, (after, held_on))

    def _day_of(self, kind, other, paid_on, due=None, typed_for=(None,)):
        """Ask of a payment into a new account of *kind*; the first balance has not got it."""
        account = self._account(kind)
        after, *_since = [
            None if day is None else an_assertion(
                self.seed_user, account=account, observed_on=day,
            ).id
            for day in typed_for
        ]
        said = SaidOfATransfer(
            transfer=self._transfer_to(account, due),
            paying=other, arriving=None, paid=SaidPaid(paid_on),
            paying_after_balance_id=None, after_balance_id=after,
        )
        return WorkingOut.over([said]).days_of(said).arriving.civil

    def _account(self, kind):
        """Return a new account of *kind*, opened on ``OPENED``."""
        return create_account_via_service(
            self.seed_user, db.session, kind, "Paid into",
            anchor_balance=Decimal("0.00"), observed_on=OPENED,
        )

    def _transfer_to(self, account, due=None):
        """Return an unpaid transfer from checking to *account*."""
        return create_transfer(
            self.seed_user, self.seed_user["account"], account, self.paycheck, due_date=due,
        )


@pytest.fixture(name="into")
def _into(seed_user, seed_periods):
    """A payment of the owner's first paycheck."""
    return _Into(seed_user, seed_periods[0])


class TestOffACard:
    """The other side's day, else the day the transfer was paid (ruling R-BAL142)."""

    @pytest.mark.parametrize("basis", list(SettledDayBasisEnum))
    def test_it_is_the_other_sides_day(self, into, basis):
        """Known any way: the money that moved there moved here."""
        assert into.savings(_day(EARLY, basis), TODAY) == EARLY

    def test_with_no_day_on_either_side_it_is_the_day_it_was_paid(self, into):
        """Paid was pressed TODAY and nobody gave a day."""
        assert into.savings(None, TODAY) == TODAY

    @pytest.mark.parametrize("side", ["savings", "out_of_checking"])
    @pytest.mark.parametrize("other", [None, OBSERVED, ASSERTED, ENTERED])
    def test_it_is_never_before_a_balance_it_was_not_in(self, into, side, other):
        """Paid EARLY, or dated EARLY for the other account by anyone; not in LATE's: LATE.

        The one rule for both sides of a transfer (step#7251's Decision).
        """
        said = None if other is None else _day(EARLY, other)
        assert getattr(into, side)(said, EARLY, after=LATE) == LATE

    def test_nor_moved_by_a_balance_before_it(self, into):
        """Checking shows LATE and it was not in EARLY's balance: LATE."""
        assert into.savings(_day(LATE, OBSERVED), TODAY, after=EARLY) == LATE


class TestACardKeepsThePaymentsOwnDate:
    """ruling#4906: a card's side with no day of its own keeps the payment's date."""

    @pytest.mark.parametrize("basis", [OBSERVED, ASSERTED])
    def test_it_does_not_take_the_other_sides_day(self, into, basis):
        """The bank or a statement shows Checking LATE: the card keeps EARLY."""
        assert into.a_card(_day(LATE, basis), TODAY, own=EARLY) == EARLY

    def test_nor_the_day_paid_was_pressed(self, into):
        """Nobody gave Checking a day either: the payment's date, not the press."""
        assert into.a_card(None, TODAY, own=EARLY) == EARLY

    def test_a_typed_day_moves_it(self, into):
        """The owner types LATE for Checking: the card follows (ruling#2889)."""
        assert into.a_card(_day(LATE, ENTERED), TODAY, own=EARLY) == LATE

    def test_never_after_the_day_the_money_had_left_by(self, into):
        """Dated LATE but gone by EARLY: the card takes EARLY."""
        assert into.a_card(_day(EARLY, ASSERTED), TODAY, own=LATE) == EARLY

    @pytest.mark.parametrize("after, expected", [
        (EARLY, TODAY),
        (LATE, TODAY),
        (TODAY, TODAY),
        (None, EARLY),
    ])
    def test_a_payment_that_came_after_a_balance_is_paid_after_it(self, into, after, expected):
        """After a balance that closed its date, that same day's among them: the press day."""
        assert into.a_card(None, TODAY, own=EARLY, after=after) == expected

    def test_dated_after_that_balance_it_keeps_its_date(self, into):
        """Dated LATE, after an EARLY balance, pressed TODAY: LATE."""
        assert into.a_card(None, TODAY, own=LATE, after=EARLY) == LATE

    @pytest.mark.parametrize("basis", [OBSERVED, ENTERED])
    def test_it_is_never_before_that_balance(self, into, basis):
        """The bank shows Checking EARLY, or he types it; the balance is LATE's: LATE."""
        assert into.a_card(_day(EARLY, basis), TODAY, own=EARLY, after=LATE) == LATE

    @pytest.mark.parametrize("held_on", [TODAY, LATE, None])
    def test_a_balance_typed_since_does_not_have_it_by_its_date(self, into, held_on):
        """Its own date is its balance's day, EARLY, and it is pressed TODAY: TODAY.

        One typed LATE, a day before the press, may or may not have it, so he is asked
        (ruling#7331).  One typed TODAY closes over the press day itself.
        """
        assert into.a_card(None, TODAY, own=EARLY, after=EARLY, held_on=held_on) == TODAY

    @pytest.mark.parametrize("paid_on, expected", [
        (EARLY, EARLY), (LATE, EARLY), (LATE + timedelta(days=1), TODAY),
    ])
    def test_one_typed_since_he_paid_has_it_however_late_the_bank(self, into, paid_on, expected):
        """Checking's bank shows it TODAY, and a balance is typed for LATE.

        Paid by LATE, the card's website had dropped by then (ruling#6700), so it stays in that
        balance, counted from its own date.  Paid the day after, it is counted from TODAY.
        """
        assert into.a_card(
            _day(TODAY, OBSERVED), paid_on, own=EARLY, after=EARLY, held_on=LATE,
        ) == expected

    def test_with_no_date_of_its_own_it_takes_the_other_sides(self, into):
        """No date of its own and no balance named: the other side's day, as off a card."""
        assert into.a_card(_day(LATE, OBSERVED), TODAY, own=None) == LATE


class TestEveryStoredState:
    """The app's reading of 270 payments into a card, against another's writing of the rule."""

    @pytest.mark.parametrize("side", ["card", "checking"])
    def test_each_reads_the_day_the_rule_gives_it(self, seed_user, seed_periods, side):
        """Read together, as a balance reads them, and each against :mod:`tests._events`."""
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
    """A $500.00 transfer from checking, Paid, to savings whose books open on *opened_on*.

    Planned for the day after, so nobody is asked what savings was opened with (ruling#7410).
    """
    savings = create_account_via_service(
        seed_user, db.session, "Savings", "Rainy day",
        anchor_balance=Decimal("2000.00"), observed_on=opened_on,
    )
    transfer = create_settled_transfer(
        seed_user, seed_user["account"], savings, seed_user["bootstrap_period"],
        amount=Decimal("500.00"), settled_on=settled_on, due_date=opened_on + timedelta(days=1),
    )
    db.session.commit()
    return savings, transfer


class TestTheOpeningOfTheAccountItReached:
    """A worked-out day is never on or before the day the account's records start."""

    def test_a_day_typed_for_the_other_side_may_not_carry_it_there(self, seed_user):
        """Savings opens on day 5.  Day 5 typed for checking would put savings' side there."""
        start = seed_user["bootstrap_period"].start_date
        opened_on = start + timedelta(days=5)
        savings, transfer = _to_savings(seed_user, opened_on=opened_on)
        before = event_of(transfer)

        with pytest.raises(
            ValidationError, match=f"was opened with .* on {opened_on:%b} {opened_on.day}",
        ):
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

    def test_it_is_the_first_day_that_opening_may_not_reach(self, seed_user):
        """Checking's day is typed as day 7, so savings' records may not start by day 7."""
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


class TestABalanceOfTheOtherAccountHadIt:
    """What checking takes from a balance typed for the account the money reached.

    That account shows a payment as soon as it is made, and checking's bank can take it days
    later (ruling#6763).  So its balance dates checking only while nothing better dates it.
    """

    @pytest.fixture(name="ticked", params=["Credit Card", "Savings"])
    def _ticked(self, request, seed_user):
        """$500.00 to a card or to savings, ticked in its balance of day 5: one with a day."""
        start = seed_user["bootstrap_period"].start_date
        other = create_account_via_service(
            seed_user, db.session, request.param, "The other",
            anchor_balance=Decimal("0.00"), observed_on=start,
        )
        transfer = create_transfer(
            seed_user, seed_user["account"], other, seed_user["bootstrap_period"],
            amount=Decimal("500.00"), due_date=start + timedelta(days=5),
        )
        in_balance(an_assertion(
            seed_user, account=other, observed_on=start + timedelta(days=5),
        ), transfer)
        db.session.commit()
        return other, transfer, start

    @staticmethod
    def _left_checking(seed_user, transfer):
        """Return checking's day, as a balance reads it."""
        return side_on(event_of(transfer), seed_user["account"]).bank_day

    def test_alone_it_is_the_day(self, seed_user, ticked):
        """Nothing else says when it moved."""
        _other, transfer, start = ticked
        assert self._left_checking(seed_user, transfer).day == start + timedelta(days=5)

    @pytest.mark.parametrize("checking_was_matched", [False, True])
    def test_the_line_of_the_account_it_reached_is_the_better_word(
        self, seed_user, ticked, checking_was_matched,
    ):
        """Its bank shows it on day 8, so checking counts it from day 8, as that line says.

        The same where checking had a line of its own for a while, and that match is undone.
        """
        other, transfer, start = ticked
        if checking_was_matched:
            of_checking = shown(
                transfer, Decimal("-500.00"), start + timedelta(days=7),
                account=seed_user["account"],
            )
        shown(transfer, Decimal("500.00"), start + timedelta(days=8), account=other)
        if checking_was_matched:
            unmatched(of_checking)
        db.session.commit()

        assert self._left_checking(seed_user, transfer) == BankDay(
            start + timedelta(days=8), HowKnown.WORKED_OUT,
        )

    def test_a_day_typed_for_the_account_it_reached_is_too(self, seed_user, ticked):
        """He types day 4 for it, before that balance, and checking follows."""
        other, transfer, start = ticked
        transfer_service.update_transfer(
            transfer.id, seed_user["user"].id, side_days=(
                SideDay(other.id, an_entered_day(start + timedelta(days=4))),
            ),
        )
        db.session.commit()
        assert self._left_checking(seed_user, transfer) == BankDay(
            start + timedelta(days=4), HowKnown.WORKED_OUT,
        )


class TestATypedDaySpeaksForTheOtherSide:
    """One side has no day and is in the balance typed for day 5; the other's day is typed."""

    @pytest.mark.parametrize("after, moved", [(4, 4), (5, 5), (7, 5)])
    def test_the_paying_balance_had_it_gone_whenever_it_arrived(
        self, seed_user, after, moved,
    ):
        """Ticked in checking's balance of day 5, savings' day typed after it: gone by day 5.

        The money left checking no later than the balance it was already gone from, and
        savings' own day stands as he typed it (step#7254's Decision).
        """
        start, checking = seed_user["bootstrap_period"].start_date, seed_user["account"]
        savings, transfer = _to_savings(
            seed_user, opened_on=start, settled_on=start + timedelta(days=2),
        )
        balance = an_assertion(
            seed_user, account=checking, observed_on=start + timedelta(days=5),
        )
        money_writer.in_balance(
            [transfer_legs.leg_of(transfer, checking.id).record.id], balance.id,
        )
        db.session.commit()

        typed = start + timedelta(days=after)
        transfer_service.update_transfer(
            transfer.id, seed_user["user"].id,
            side_days=(SideDay(savings.id, an_entered_day(typed)),),
        )
        db.session.commit()
        left, reached = (side_on(event_of(transfer), account) for account in (checking, savings))
        assert (left.in_balance_id, left.bank_day) == (
            balance.id, BankDay(start + timedelta(days=moved), HowKnown.WORKED_OUT),
        )
        assert reached.bank_day == BankDay(typed, HowKnown.OWNER)

    @pytest.mark.parametrize("after, moved", [(4, 4), (5, 5), (6, 5)])
    def test_a_balance_he_said_had_the_money_still_had_it(self, seed_user, after, moved):
        """A day typed for checking says when checking's bank took it, and no more.

        Savings moved on that day too, but never after the balance that had the money: typed
        as day 6, it had reached savings by day 5 (step#7254's Decision).
        """
        start = seed_user["bootstrap_period"].start_date
        savings, transfer = _to_savings(
            seed_user, opened_on=start, settled_on=start + timedelta(days=2),
        )
        balance = an_assertion(
            seed_user, account=savings, observed_on=start + timedelta(days=5),
        )
        money_writer.in_balance([transfer_legs.leg_of(transfer, savings.id).record.id], balance.id)
        db.session.commit()
        assert side_on(event_of(transfer), savings).in_balance_id == balance.id

        transfer_service.update_transfer(
            transfer.id, seed_user["user"].id, side_days=(SideDay(
                seed_user["account"].id, an_entered_day(start + timedelta(days=after)),
            ),),
        )
        db.session.commit()
        side = side_on(event_of(transfer), savings)
        assert (side.in_balance_id, side.bank_day) == (
            balance.id, BankDay(start + timedelta(days=moved), HowKnown.WORKED_OUT),
        )
