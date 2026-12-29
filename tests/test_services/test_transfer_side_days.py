"""What is said of each side of a transfer's day (``transfer_service._side_days``).

Plan step ``balance:X-bi-6-4c-3``, ruling **R-BAL142**: a side the bank showed, a balance was
asserted over or the owner typed a day for keeps that day.  One nobody gave a day stores
none, and what it reads is graded in ``test_a_transfers_day_nobody_gave.py``.

Everything here is values in, values out: no database, no clock.  The writer
that feeds the functions their inputs, and the doors that state days, are graded
in ``test_each_side_keeps_its_own_day.py``.
"""

from datetime import date

import pytest

from app.enums import SettledDayBasisEnum
from app.services.settle_day import SettleDay
from app.services.transfer_service import SideDay
from app.services.transfer_service._side_days import NO_DAYS, PairDays, given_days, stated_by_side

OBSERVED = SettledDayBasisEnum.OBSERVED
ENTERED = SettledDayBasisEnum.ENTERED

EARLY = date(2026, 9, 1)
LATE = date(2026, 9, 3)

CHECKING = 1
SAVINGS = 2


def _day(day, basis):
    """Return a :class:`SettleDay` -- shorthand, so each case reads as its pair."""
    return SettleDay(day=day, basis=basis)


class TestSideDay:
    """What a door STATES: a day on one account, known one way."""

    def test_a_statement_of_nothing_is_refused(self):
        """A door stating no day passes no SideDay; wrapping ``None`` is a caller bug."""
        with pytest.raises(ValueError, match="cannot wrap None"):
            SideDay(CHECKING, None)

    @pytest.mark.parametrize("basis", list(SettledDayBasisEnum))
    def test_a_day_known_any_way_is_stated(self, basis):
        """Each way a day is known is a legal statement."""
        assert SideDay(CHECKING, _day(EARLY, basis)).day == _day(EARLY, basis)


class TestStatedBySide:
    """The doors state by ACCOUNT; the writer works by SIDE."""

    def test_nothing_stated_is_no_days(self):
        """An empty statement maps to the pair that states nothing."""
        assert stated_by_side((), CHECKING, SAVINGS) == NO_DAYS

    def test_the_source_account_is_the_expense_side(self):
        """``from`` is the side the money leaves; ``to`` the side it reaches."""
        stated = stated_by_side(
            (
                SideDay(SAVINGS, _day(LATE, ENTERED)),
                SideDay(CHECKING, _day(EARLY, OBSERVED)),
            ),
            CHECKING, SAVINGS,
        )
        assert stated == PairDays(
            expense=_day(EARLY, OBSERVED), income=_day(LATE, ENTERED),
        )

    def test_an_account_on_neither_side_is_refused_by_name(self):
        """A door pairing a transfer with the wrong account is a programming error."""
        with pytest.raises(ValueError, match="account 7, which is neither side"):
            stated_by_side((SideDay(7, _day(EARLY, ENTERED)),), CHECKING, SAVINGS)

    def test_two_days_for_one_side_are_refused(self):
        """A side has one day."""
        with pytest.raises(ValueError, match="Two days were stated for account 1"):
            stated_by_side(
                (
                    SideDay(CHECKING, _day(EARLY, ENTERED)),
                    SideDay(CHECKING, _day(LATE, OBSERVED)),
                ),
                CHECKING, SAVINGS,
            )


class TestGivenDays:
    """Ruling R-BAL142, case by case: the day each side has been GIVEN once an act lands."""

    def test_a_statement_on_one_side_dates_that_side_alone(self):
        """The bank showed Checking: Savings is still a side nobody gave a day."""
        assert given_days(
            NO_DAYS, PairDays(expense=_day(EARLY, OBSERVED), income=None),
        ) == PairDays(expense=_day(EARLY, OBSERVED), income=None)

    def test_a_side_with_its_own_day_does_not_follow(self):
        """Savings holds its own day: correcting Checking leaves it where it is."""
        assert given_days(
            PairDays(expense=_day(EARLY, ENTERED), income=_day(EARLY, OBSERVED)),
            PairDays(expense=_day(LATE, ENTERED), income=None),
        ) == PairDays(expense=_day(LATE, ENTERED), income=_day(EARLY, OBSERVED))

    def test_a_statement_of_nothing_moves_no_side(self):
        """Finding N-304: a figure correction states no day, and no side moves."""
        held = PairDays(expense=_day(EARLY, OBSERVED), income=_day(LATE, ENTERED))
        assert given_days(held, NO_DAYS) == held

    def test_a_stated_day_replaces_the_sides_own(self):
        """A stated day ALWAYS applies to its side; the verb decides which reach here."""
        assert given_days(
            PairDays(expense=_day(EARLY, OBSERVED), income=None),
            PairDays(expense=_day(LATE, ENTERED), income=None),
        ) == PairDays(expense=_day(LATE, ENTERED), income=None)

    def test_nothing_orders_the_two_sides_days(self):
        """Seam S4: the money may reach Savings before it leaves Checking's statement."""
        stated = PairDays(expense=_day(LATE, OBSERVED), income=_day(EARLY, ENTERED))
        assert given_days(NO_DAYS, stated) == stated
