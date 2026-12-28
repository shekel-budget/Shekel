"""Unit tests for the card statement's pure derivations.

Pure-function tests (no database) for :mod:`app.services.card_statement`
(plan step **credit_card:CC-3**; since step#2331, developer
**ruling#2333**, every function takes the card's dated terms SERIES).  Every
monetary expectation is hand-computed with the arithmetic shown in a comment.
What is pinned:

* the walk (:func:`~app.services.card_statement.terms_in_effect`): before, at,
  between and after two versions -- the earlier governs up to the day before
  the later, the later from its own day -- and before the EARLIEST version the
  earliest governs (the series holds flat backwards), while an empty series
  is ``None``; in any input order;
* the closing day is the LAST day of its cycle (step#6149), as the issuer
  prints it, and the cycle opens the day after the close before it;
* the close is counted back from the due date (step#6149, Decision 1): the nine
  closes and the due dates the developer's three statements print, 25 days before
  the 7th, come out of the terms;
* the due day clamps through the ONE clamp and never decays: a due day of 31 is
  Jan 31, Feb 28 (29 in a leap year), Mar 31, Apr 30, and the close moves with
  it;
* a statement has fallen due by the time the next one closes, for every due day
  at the most days the terms may hold (Decision 3);
* the sign is NOT pinned here: R-CC29's one flip left this module at plan
  step credit_card:CC-5-5a and its three tests left this file with it at
  CC-5-5b (``tests/test_services/test_liability_sign.py``, beside
  :func:`app.services.liability_sign.owed`);
* the minimum is ``max(floor, round_money(pct x balance))`` clamped to the
  balance and floored at zero, rounded HALF_UP at that one boundary;
* grace is NOT pinned here: R-CC2's test left this module at task#5766, when
  ruling#5785 made it the card payment rule's figure at the due date's end
  (:attr:`app.services.balance_at.StatementToFallDue.grace_kept`, graded in
  ``tests/test_services/test_card_page_figures.py``);
* with one version every figure is its two dates' and its minimum rule's (the
  cases above, each on a one-version series); with two or
  more, a day is a close by the version in
  force on it: ruling#2333's changeover cycle, a changeover month holding two
  closes, a change taking effect ON an old close date, a long transitional
  cycle, a version whose days hold no close at all, the earliest version's
  dates governing before its own day, and a scan of every day against the
  definition itself; the due date and the minimum read the version in force
  at the CLOSE, not a later one; a version dated ON a close date governs the
  statement closing that day (its due date and minimum, and new dates
  entered as its first close closes then: the issuer's convention); and an
  empty series is refused in words.

The done-when of step#2331 -- changing a card's terms leaves every statement
and reward before the change as it was, read as every statement closing before
the change's date and every reward on a day before it -- is graded on saved
versions in ``tests/test_services/test_card_terms.py``.
"""

from datetime import date, timedelta
from decimal import Decimal
from types import SimpleNamespace

import pytest

from app.services.card_statement import (
    CycleWindow,
    close_charged_on,
    cycle_containing,
    due_date_for,
    last_close_before,
    minimum_payment,
    statement_sequence,
    terms_in_effect,
)
from app.utils.dates import clamped_day, month_ordinal
from tests._empty import EMPTY_LIST
from tests._the_only import the_only

#: The fixture card's terms: due on the 27th, closing 7 days before.  No month
#: is too short for a 27th, so it closes on the 20th of every month.
DUE_DAY = 27
DAYS = 7

#: The developer's card: due on the 7th, closing 25 days before, the number his
#: three statements print.
PRINTED = (7, 25)


def _version(effective_date, due_day=DUE_DAY, days=DAYS,
             percent="0.0250", floor="25.00"):
    """A stand-in terms version: the attributes the statement reads."""
    return SimpleNamespace(
        effective_date=effective_date,
        payment_due_day=due_day,
        days_from_close_to_due=days,
        min_payment_percent=Decimal(percent),
        min_payment_floor=Decimal(floor),
    )


def _one(due_day=DUE_DAY, days=DAYS, percent="0.0250", floor="25.00"):
    """A one-version series: every day, before and after its date, reads it."""
    return [_version(date(2026, 1, 1), due_day, days, percent, floor)]


#: The fixture card as a series.
SERIES = _one()


def _closing_in(series, year, month):
    """The one statement of *series* closing in *year*-*month* (one version: one a month)."""
    first = date(year, month, 1)
    last = clamped_day(month_ordinal(first), 31)
    return the_only(statement_sequence(series, first, last))


class TestTheWalk:
    """Which version governs a day (moved here from ``test_card_terms`` with the walk)."""

    JAN = _version(date(2026, 1, 1))
    MAR = _version(date(2026, 3, 1))

    def test_the_earlier_version_governs_up_to_the_day_before_the_later(self):
        """Jan 1 through Feb 28 read January's; Mar 1 is March's from its own day."""
        versions = [self.JAN, self.MAR]
        assert terms_in_effect(versions, date(2026, 1, 1)) is self.JAN
        assert terms_in_effect(versions, date(2026, 2, 10)) is self.JAN
        assert terms_in_effect(versions, date(2026, 2, 28)) is self.JAN
        assert terms_in_effect(versions, date(2026, 3, 1)) is self.MAR
        assert terms_in_effect(versions, date(2027, 6, 1)) is self.MAR

    def test_before_the_earliest_version_the_earliest_governs(self):
        """The series holds flat backwards: Dec 31 and years before read January's.

        So the date the first terms are saved never makes a statement before
        it vanish -- the cycle open on that day began at the close before it.
        """
        versions = [self.JAN, self.MAR]
        assert terms_in_effect(versions, date(2025, 12, 31)) is self.JAN
        assert terms_in_effect(versions, date(2020, 1, 1)) is self.JAN

    def test_the_input_order_does_not_matter(self):
        """Newest-first input answers exactly as earliest-first does."""
        versions = [self.MAR, self.JAN]
        assert terms_in_effect(versions, date(2025, 12, 31)) is self.JAN
        assert terms_in_effect(versions, date(2026, 2, 28)) is self.JAN
        assert terms_in_effect(versions, date(2026, 3, 1)) is self.MAR

    def test_an_empty_series_is_none(self):
        """No version: the dormant card, and the one ``None`` the walk returns."""
        assert terms_in_effect([], date(2026, 3, 1)) is None


class TestTheClosingDayIsTheCyclesLast:
    """Every day after one close, through the next (step#6149)."""

    def test_the_cycle_closing_in_october_follows_septembers_close(self):
        """Due Oct 27, 7 days: the October statement covers Sep 21 - Oct 20."""
        window = _closing_in(SERIES, 2026, 10)
        assert window == CycleWindow(
            previous_close=date(2026, 9, 20), closes=date(2026, 10, 20),
        )
        assert window.opens == date(2026, 9, 21)

    def test_the_close_day_is_inside_and_the_close_before_is_not(self):
        """A movement dated at the close is on the statement closing that day."""
        window = _closing_in(SERIES, 2026, 10)
        assert window.contains(date(2026, 9, 20)) is False
        assert window.contains(date(2026, 9, 21)) is True
        assert window.contains(date(2026, 10, 20)) is True
        assert window.contains(date(2026, 10, 21)) is False

    def test_its_days_are_the_ones_it_contains(self):
        """Sep 21 through Oct 20, 30 days in order, neither close before nor day after."""
        window = _closing_in(SERIES, 2026, 10)
        around = [date(2026, 9, 10) + timedelta(days=number) for number in range(60)]
        assert window.days == [day for day in around if window.contains(day)]
        assert (window.days[0], window.days[-1], len(window.days)) == (
            date(2026, 9, 21), date(2026, 10, 20), 30,
        )

    def test_the_close_day_itself_is_in_the_cycle_it_ends(self):
        """Oct 20 belongs to the statement closing Oct 20."""
        assert cycle_containing(SERIES, date(2026, 10, 20)) == CycleWindow(
            previous_close=date(2026, 9, 20), closes=date(2026, 10, 20),
        )

    def test_the_day_after_the_close_opens_the_next_cycle(self):
        """Oct 21 belongs to the statement closing Nov 20."""
        assert cycle_containing(SERIES, date(2026, 10, 21)) == CycleWindow(
            previous_close=date(2026, 10, 20), closes=date(2026, 11, 20),
        )

    def test_on_a_closing_day_the_last_statement_closed_is_the_one_before(self):
        """Read Oct 20, that day's statement is still open: Sep 20's is the last closed."""
        assert last_close_before(SERIES, date(2026, 10, 20)) == date(2026, 9, 20)
        assert last_close_before(SERIES, date(2026, 10, 21)) == date(2026, 10, 20)

    @pytest.mark.parametrize("due_day", range(1, 32))
    def test_every_day_placed_is_contained_by_its_cycle(self, due_day):
        """The placement and the membership test agree on every day of two
        years for every due day, at the fewest days, the printed 25 and the
        most -- a leap February (2028) and the year boundary included, so the
        clamped months are pinned facts."""
        for days in (1, 25, 28):
            series = _one(due_day, days)
            day = date(2027, 1, 1)
            while day <= date(2028, 12, 31):
                assert cycle_containing(series, day).contains(day) is True, (days, day)
                day = date.fromordinal(day.toordinal() + 1)

    def test_the_year_boundary(self):
        """Dec 25, 2026 and Jan 5, 2027 share the statement closing Jan 20."""
        expected = CycleWindow(
            previous_close=date(2026, 12, 20), closes=date(2027, 1, 20),
        )
        assert cycle_containing(SERIES, date(2026, 12, 25)) == expected
        assert cycle_containing(SERIES, date(2027, 1, 5)) == expected


class TestTheCloseIsCountedBackFromTheDueDate:
    """Decision 1, on the dates the developer's three statements print (dates only)."""

    @pytest.mark.parametrize(
        ("due", "closes"),
        [
            (date(2026, 2, 7), date(2026, 1, 13)),
            (date(2026, 3, 7), date(2026, 2, 10)),
            (date(2026, 4, 7), date(2026, 3, 13)),
            (date(2026, 7, 7), date(2026, 6, 12)),
            (date(2026, 8, 7), date(2026, 7, 13)),
            (date(2026, 9, 7), date(2026, 8, 13)),
            (date(2026, 12, 7), date(2026, 11, 12)),
            (date(2027, 1, 7), date(2026, 12, 13)),
            (date(2027, 2, 7), date(2027, 1, 13)),
        ],
    )
    def test_each_close_he_can_read_off_a_statement(self, due, closes):
        """Nine closes, each 25 days before the 7th; no one closing day fits them.

        February's is the 10th, June's and November's the 12th, the rest the
        13th: 31-day, 30-day and 28-day months each move it.
        """
        window = _closing_in(_one(*PRINTED), closes.year, closes.month)
        assert window.closes == closes
        assert due_date_for(_one(*PRINTED), closes) == due

    @pytest.mark.parametrize(
        ("opens", "closes", "due", "next_closes"),
        [
            (date(2026, 1, 14), date(2026, 2, 10), date(2026, 3, 7), date(2026, 3, 13)),
            (date(2026, 6, 13), date(2026, 7, 13), date(2026, 8, 7), date(2026, 8, 13)),
            (date(2026, 11, 13), date(2026, 12, 13), date(2027, 1, 7), date(2027, 1, 13)),
        ],
        ids=["feb", "jul", "dec"],
    )
    def test_each_statement_as_it_prints(self, opens, closes, due, next_closes):
        """Its first and last day, its due date and its upcoming closing date.

        The December one prints "Nov 13, 2026 - Dec 13, 2026", due Jan 7, 2027,
        and "Upcoming statement closing date: January 13, 2027".
        """
        series = _one(*PRINTED)
        window = cycle_containing(series, closes)
        assert (window.opens, window.closes) == (opens, closes)
        assert due_date_for(series, closes) == due
        assert cycle_containing(series, closes + timedelta(days=1)).closes == next_closes

    def test_a_leap_february_closes_a_day_later(self):
        """Due Mar 7, 2028: Mar 7 less 25 days is Feb 11, since that February has 29."""
        assert _closing_in(_one(*PRINTED), 2028, 2).closes == date(2028, 2, 11)


class TestTheDueDayClampsAndNeverDecays:
    """A due day of 31 is each month's last day, and April's 30 does not become
    May's (rulings R-PC79 / R-R3, through ``clamped_day``), so the close moves
    with it."""

    @pytest.mark.parametrize(
        ("due_day", "expected"),
        [
            # Due Jan 31, Feb 28, Mar 31, Apr 30, May 31, each less 25 days.
            (31, [(1, 6), (2, 3), (3, 6), (4, 5), (5, 6)]),
            # Due Jan 30, Feb 28, Mar 30, Apr 30, May 30.
            (30, [(1, 5), (2, 3), (3, 5), (4, 5), (5, 5)]),
            # Due Jan 29, Feb 28, Mar 29, Apr 29, May 29.
            (29, [(1, 4), (2, 3), (3, 4), (4, 4), (5, 4)]),
        ],
    )
    def test_a_due_day_past_the_28th(self, due_day, expected):
        """February's is clamped to the 28th and March's is the due day again."""
        closes = [
            w.closes for w in statement_sequence(
                _one(due_day, 25), date(2026, 1, 1), date(2026, 5, 31),
            )
        ]
        assert closes == [date(2026, *close) for close in expected]

    @pytest.mark.parametrize("due_day", (29, 30, 31))
    def test_a_leap_february_clamps_to_the_29th(self, due_day):
        """Due Feb 29, 2028 less 25 days: Feb 4."""
        close = _closing_in(_one(due_day, 25), 2028, 2).closes
        assert close == date(2028, 2, 4)
        assert due_date_for(_one(due_day, 25), close) == date(2028, 2, 29)

    def test_february_28_is_the_due_date_of_the_statement_before_it(self):
        """Due the 31st, 28 days: the statement closing Jan 31 is due Feb 28.

        The most days there can be, on the two due dates closest together: Jan
        31 is both the day one statement falls due (it closed Jan 3) and the
        day the next one closes.
        """
        series = _one(31, 28)
        assert cycle_containing(series, date(2026, 1, 31)) == CycleWindow(
            date(2026, 1, 3), date(2026, 1, 31),
        )
        assert due_date_for(series, date(2026, 1, 3)) == date(2026, 1, 31)
        assert due_date_for(series, date(2026, 1, 31)) == date(2026, 2, 28)

    @pytest.mark.parametrize("due_day", range(1, 32))
    def test_a_statement_has_fallen_due_by_the_next_close(self, due_day):
        """Decision 3's reason, for every due day at the most days, over four years.

        So with one set of terms the card's page never leads with a statement
        while an older one is still to fall due.
        """
        series = _one(due_day, 28)
        windows = statement_sequence(series, date(2026, 1, 1), date(2029, 12, 31))
        assert len(windows) >= 47
        for window in windows:
            assert due_date_for(series, window.previous_close) <= window.closes, window


class TestTheStatementSequence:
    """Every cycle whose close date lies in the inclusive span, oldest first."""

    def test_three_closes_inside_a_quarter(self):
        """Sep 1 - Nov 30 holds the Sep 20, Oct 20 and Nov 20 closes."""
        assert statement_sequence(
            SERIES, date(2026, 9, 1), date(2026, 11, 30),
        ) == [
            CycleWindow(date(2026, 8, 20), date(2026, 9, 20)),
            CycleWindow(date(2026, 9, 20), date(2026, 10, 20)),
            CycleWindow(date(2026, 10, 20), date(2026, 11, 20)),
        ]

    def test_both_ends_are_inclusive(self):
        """A span from one close date to another includes both."""
        closes = [
            w.closes for w in statement_sequence(
                SERIES, date(2026, 9, 20), date(2026, 11, 20),
            )
        ]
        assert closes == [date(2026, 9, 20), date(2026, 10, 20), date(2026, 11, 20)]

    def test_a_close_the_day_before_the_span_is_excluded(self):
        """Sep 21 - Nov 20: the Sep 20 close is out, Oct and Nov in."""
        closes = [
            w.closes for w in statement_sequence(
                SERIES, date(2026, 9, 21), date(2026, 11, 20),
            )
        ]
        assert closes == [date(2026, 10, 20), date(2026, 11, 20)]

    def test_a_close_the_day_after_the_span_is_excluded(self):
        """Sep 20 - Nov 19: the Nov 20 close is out."""
        closes = [
            w.closes for w in statement_sequence(
                SERIES, date(2026, 9, 20), date(2026, 11, 19),
            )
        ]
        assert closes == [date(2026, 9, 20), date(2026, 10, 20)]

    def test_a_span_holding_no_close_is_empty(self):
        """Sep 21 - Oct 19 straddles no close date."""
        assert statement_sequence(
            SERIES, date(2026, 9, 21), date(2026, 10, 19),
        ) == EMPTY_LIST

    def test_a_reversed_span_is_empty(self):
        """``last`` before ``first`` holds nothing."""
        assert statement_sequence(
            SERIES, date(2026, 11, 30), date(2026, 9, 1),
        ) == EMPTY_LIST

    def test_the_closes_move_with_the_months(self):
        """Due the 7th, 25 days: Jan 13, Feb 10, Mar 13, Apr 12, each its own month's."""
        closes = [
            w.closes for w in statement_sequence(
                _one(*PRINTED), date(2026, 1, 1), date(2026, 4, 30),
            )
        ]
        assert closes == [
            date(2026, 1, 13), date(2026, 2, 10), date(2026, 3, 13),
            date(2026, 4, 12),
        ]


class TestTheCloseAChargeIsFor:
    """The close an interest charge dated a day is for (step#1247's Decision)."""

    @pytest.mark.parametrize(("day", "closes"), [
        (date(2026, 2, 5), date(2026, 2, 5)),
        (date(2026, 2, 6), date(2026, 2, 5)),
        # Two days before a close is that close's, and three the one before it.
        (date(2026, 2, 3), date(2026, 2, 5)),
        (date(2026, 2, 2), date(2026, 1, 5)),
        # Nearer the next close, and the last one's all the same.
        (date(2026, 1, 21), date(2026, 1, 5)),
        (date(2026, 2, 20), date(2026, 2, 5)),
        (date(2026, 3, 2), date(2026, 2, 5)),
        (date(2026, 3, 3), date(2026, 3, 5)),
    ])
    def test_the_last_one_or_one_within_two_days(self, day, closes):
        """Due the 27th, 22 days after a close on the 5th."""
        assert close_charged_on(_one(due_day=27, days=22), day) == closes


class TestTheDueDateIsTheClosePlusTheDays:
    """The close was counted back from it, so counting forward gives it again."""

    def test_in_the_closes_own_month(self):
        """Due the 28th, 23 days: Sep 5 closes and Sep 28 is due, NOT Oct 28."""
        assert _closing_in(_one(28, 23), 2026, 9).closes == date(2026, 9, 5)
        assert due_date_for(_one(28, 23), date(2026, 9, 5)) == date(2026, 9, 28)

    def test_in_the_next_month(self):
        """Due the 15th, 25 days: Oct 15 less 25 is Sep 20, and Oct 15 is due."""
        assert _closing_in(_one(15, 25), 2026, 9).closes == date(2026, 9, 20)
        assert due_date_for(_one(15, 25), date(2026, 9, 20)) == date(2026, 10, 15)

    def test_the_year_boundary(self):
        """Due Jan 15, 2027, 25 days: Dec 21, 2026."""
        assert _closing_in(_one(15, 25), 2026, 12).closes == date(2026, 12, 21)
        assert due_date_for(_one(15, 25), date(2026, 12, 21)) == date(2027, 1, 15)

    def test_one_day_after_the_close(self):
        """The fewest days: due the 1st, so each statement closes on a month's last day."""
        closes = [
            w.closes for w in statement_sequence(
                _one(1, 1), date(2026, 1, 1), date(2026, 4, 30),
            )
        ]
        assert closes == [
            date(2026, 1, 31), date(2026, 2, 28), date(2026, 3, 31),
            date(2026, 4, 30),
        ]
        assert due_date_for(_one(1, 1), date(2026, 2, 28)) == date(2026, 3, 1)


class TestTheMinimumPayment:
    """``max(floor, round_money(pct x balance))`` clamped to the balance and
    floored at zero (design 3.4; R-CC29's numbers)."""

    #: 2.5% with a $25.00 floor, the fixture card's dates; Oct 20, 2026 is a close.
    SERIES = _one(percent="0.0250", floor="25.00")
    CLOSES = date(2026, 10, 20)

    def test_the_percentage_wins_above_the_floor(self):
        """2.5% x 1,234.56 = 30.864 -> 30.86; max(25.00, 30.86) = 30.86."""
        assert minimum_payment(
            self.SERIES, self.CLOSES, Decimal("1234.56"),
        ) == Decimal("30.86")

    def test_the_floor_wins_below_it(self):
        """2.5% x 400.00 = 10.00; max(25.00, 10.00) = 25.00."""
        assert minimum_payment(
            self.SERIES, self.CLOSES, Decimal("400.00"),
        ) == Decimal("25.00")

    def test_a_balance_below_the_floor_is_due_whole(self):
        """2.5% x 10.00 = 0.25; max(25.00, 0.25) = 25.00; clamped to 10.00."""
        assert minimum_payment(
            self.SERIES, self.CLOSES, Decimal("10.00"),
        ) == Decimal("10.00")

    def test_a_zero_balance_owes_nothing(self):
        """max(25.00, 0.00) = 25.00, clamped to max(0.00, 0) = 0.00."""
        assert minimum_payment(
            self.SERIES, self.CLOSES, Decimal("0.00"),
        ) == Decimal("0.00")

    def test_a_credit_balance_owes_nothing(self):
        """2.5% x -50.00 = -1.25; max(25.00, -1.25) = 25.00; clamped to
        max(-50.00, 0) = 0.00: no minimum on money the issuer owes."""
        assert minimum_payment(
            self.SERIES, self.CLOSES, Decimal("-50.00"),
        ) == Decimal("0.00")

    @pytest.mark.parametrize(
        ("balance", "expected"),
        [
            # 2.5% x 999.60 = 24.99 < 25.00 floor -> 25.00
            (Decimal("999.60"), Decimal("25.00")),
            # 2.5% x 1000.00 = 25.00 = floor -> 25.00
            (Decimal("1000.00"), Decimal("25.00")),
            # 2.5% x 1000.40 = 25.01 > floor -> 25.01
            (Decimal("1000.40"), Decimal("25.01")),
        ],
        ids=["one-cent-under", "at-the-floor", "one-cent-over"],
    )
    def test_the_floor_crossover(self, balance, expected):
        """The cent where the percentage overtakes the floor."""
        assert minimum_payment(self.SERIES, self.CLOSES, balance) == expected

    def test_the_percentage_rounds_half_up_at_the_boundary(self):
        """2.5% x 1,234.60 = 30.865 exactly: HALF_UP gives 30.87 (bankers'
        rounding would give 30.86)."""
        assert minimum_payment(
            self.SERIES, self.CLOSES, Decimal("1234.60"),
        ) == Decimal("30.87")

    def test_a_whole_balance_rule(self):
        """100% with no floor: the minimum IS the balance."""
        assert minimum_payment(
            _one(percent="1.0000", floor="0.00"), self.CLOSES, Decimal("1234.56"),
        ) == Decimal("1234.56")

    def test_no_rule_at_all_owes_nothing(self):
        """0% and a 0.00 floor (both admitted by the CHECKs): 0.00."""
        assert minimum_payment(
            _one(percent="0.0000", floor="0.00"), self.CLOSES, Decimal("1234.56"),
        ) == Decimal("0.00")

    def test_the_result_is_cent_quantized_on_every_arm(self):
        """Percentage, floor, clamp-to-balance, zero AND credit all answer in
        cents -- the credit arm returned the bare ``Decimal("0")`` under
        review, equal to ``0.00`` numerically and one place short."""
        for balance in (
            Decimal("1234.56"), Decimal("400.00"), Decimal("10.00"),
            Decimal("0.00"), Decimal("-50.00"),
        ):
            result = minimum_payment(self.SERIES, self.CLOSES, balance)
            assert result.as_tuple().exponent == -2, (balance, result)


#: A change of every term, as ruling#2333 dates one: due the 15th and closing 23
#: days before, 2% with a $25.00 floor, through February; from Mar 1 due the
#: 30th and closing 25 days before, 3% with a $35.00 floor.  The first closes
#: Dec 23, Jan 23 and Feb 20 (Mar 15 less 23), the second Mar 5 and Apr 5 (the
#: 30th less 25), so the change cuts ruling#2333's own Feb 20 to Mar 5 cycle.
PLAN_2333 = [
    _version(date(2026, 1, 1), due_day=15, days=23, percent="0.0200", floor="25.00"),
    _version(date(2026, 3, 1), due_day=30, days=25, percent="0.0300", floor="35.00"),
]


def _window(previous_close, closes):
    """A :class:`CycleWindow` from two ``(month, day)`` pairs in 2026."""
    return CycleWindow(date(2026, *previous_close), date(2026, *closes))


class TestTheCloseFollowsTheVersionInForce:
    """A day is a close when it is the days before a due date, by the version in force on it."""

    def test_plan_2333s_changeover_cycle(self):
        """Feb 20 closes under the old terms; the next close is Mar 5, under the new.

        The transitional cycle is Feb 21 - Mar 5, 13 days; Mar 23 (Apr 15 less
        23) is no longer a close, so the statement after covers Mar 6 - Apr 5.
        """
        assert cycle_containing(PLAN_2333, date(2026, 2, 10)) == _window((1, 23), (2, 20))
        assert cycle_containing(PLAN_2333, date(2026, 2, 25)) == _window((2, 20), (3, 5))
        assert cycle_containing(PLAN_2333, date(2026, 3, 5)) == _window((2, 20), (3, 5))
        assert cycle_containing(PLAN_2333, date(2026, 3, 6)) == _window((3, 5), (4, 5))
        assert cycle_containing(PLAN_2333, date(2026, 3, 23)) == _window((3, 5), (4, 5))
        assert statement_sequence(PLAN_2333, date(2026, 1, 1), date(2026, 4, 30)) == [
            CycleWindow(date(2025, 12, 23), date(2026, 1, 23)),
            _window((1, 23), (2, 20)),
            _window((2, 20), (3, 5)),
            _window((3, 5), (4, 5)),
        ]

    def test_a_changeover_month_holds_two_closes(self):
        """Closing 22 days before the 27th, then 2 from Mar 10: Mar 5 AND Mar 25."""
        series = [_version(date(2026, 1, 1), days=22),
                  _version(date(2026, 3, 10), days=2)]
        assert statement_sequence(series, date(2026, 3, 1), date(2026, 3, 31)) == [
            _window((2, 5), (3, 5)),
            _window((3, 5), (3, 25)),
        ]

    def test_a_change_taking_effect_on_an_old_close_date_moves_that_close(self):
        """Closing the 5th from Feb 20: Feb 20 is the new version's day, so not a close.

        The cycle after Jan 20's close runs to Mar 5, 44 days, and Feb 20 is inside it.
        The boundary is the issuer's (the module docstring): a change effective
        Feb 20 governs the billing cycle containing Feb 20, the one the issuer
        closes on or after it, so the cycle the old terms would have closed on
        Feb 20 is the changeover cycle instead.
        """
        series = [_version(date(2026, 1, 1)), _version(date(2026, 2, 20), days=22)]
        assert cycle_containing(series, date(2026, 2, 19)) == _window((1, 20), (3, 5))
        assert cycle_containing(series, date(2026, 2, 20)) == _window((1, 20), (3, 5))

    def test_a_long_transitional_cycle(self):
        """Closing the 5th from Mar 10: Mar 5 is still the old terms', Mar 20 the new.

        Neither is a close, so the cycle after Feb 20's runs to Apr 5: 44 days.
        """
        series = [_version(date(2026, 1, 1)), _version(date(2026, 3, 10), days=22)]
        assert cycle_containing(series, date(2026, 3, 1)) == _window((2, 20), (4, 5))
        assert cycle_containing(series, date(2026, 3, 25)) == _window((2, 20), (4, 5))

    def test_a_version_whose_days_hold_no_close(self):
        """17 days before the 27th is the 10th, and Feb 21 to Mar 4 holds none.

        Feb 20 and Mar 20 (the fixture's 7 days again, from Mar 5) are the
        closes either side.  From Mar 15 the backward walk passes the middle
        version's span to reach Feb 20; from Feb 25 the forward walk passes it
        to Mar 20.
        """
        series = [_version(date(2026, 1, 1)),
                  _version(date(2026, 2, 21), days=17),
                  _version(date(2026, 3, 5))]
        assert cycle_containing(series, date(2026, 2, 25)) == _window((2, 20), (3, 20))
        assert cycle_containing(series, date(2026, 3, 15)) == _window((2, 20), (3, 20))

    def test_before_the_earliest_version_its_dates_govern(self):
        """Terms first dated Mar 1, 2026 still cut Nov 20, Dec 20, Jan 20 and Feb 20."""
        series = [_version(date(2026, 3, 1)), _version(date(2026, 6, 1), days=22)]
        assert cycle_containing(series, date(2026, 1, 10)) == CycleWindow(
            date(2025, 12, 20), date(2026, 1, 20),
        )
        assert [
            w.closes for w in statement_sequence(
                series, date(2025, 11, 1), date(2026, 2, 28),
            )
        ] == [date(2025, 11, 20), date(2025, 12, 20), date(2026, 1, 20),
              date(2026, 2, 20)]

    def test_the_input_order_does_not_matter(self):
        """ruling#2333's series newest first cuts the same cycles."""
        reversed_series = PLAN_2333[::-1]
        assert cycle_containing(reversed_series, date(2026, 2, 25)) == _window((2, 20), (3, 5))
        assert statement_sequence(
            reversed_series, date(2026, 1, 1), date(2026, 4, 30),
        ) == statement_sequence(PLAN_2333, date(2026, 1, 1), date(2026, 4, 30))


def _is_close(series, day):
    """The DEFINITION, by brute force: is *day* a close?

    It is when that day plus the days is the clamped due day of its month, by
    the version in force on *day*.
    """
    terms = terms_in_effect(series, day)
    due = day + timedelta(days=terms.days_from_close_to_due)
    return clamped_day(month_ordinal(due), terms.payment_due_day) == due


#: Series the scan grades, each a shape the close walks jump across.
_SCANNED = {
    "printed": _one(*PRINTED),
    "due-31-most-days": [_version(date(2026, 6, 1), due_day=31, days=28)],
    "plan-2333": PLAN_2333,
    "two-closes-a-month": [_version(date(2026, 1, 1), days=22),
                           _version(date(2026, 3, 10), days=2)],
    "on-an-old-close": [_version(date(2026, 1, 1)),
                        _version(date(2026, 2, 20), days=22)],
    "no-close-span": [_version(date(2026, 1, 1)),
                      _version(date(2026, 2, 21), days=17),
                      _version(date(2026, 3, 5))],
    "due-31-then-28-then-1": [_version(date(2026, 1, 15), due_day=31, days=25),
                              _version(date(2027, 2, 27), due_day=28, days=1),
                              _version(date(2027, 3, 2), due_day=1, days=28)],
    "fewer-days-same-due-day": [_version(date(2026, 1, 1), *PRINTED),
                                _version(date(2026, 12, 15), due_day=7, days=20)],
}


@pytest.mark.parametrize("name", sorted(_SCANNED))
def test_every_day_agrees_with_the_definition(name):
    """Two years of days, each placed by the walks and by a scan of the definition.

    The scan reads every day from late 2025 to early 2028 and keeps the ones
    :func:`_is_close` names; each day's cycle must follow the last of them
    before it and close at the first on or after it, and the statement
    sequence over the two years must be exactly the scanned closes.  The
    walks jump span to span on the monthly grid; the scan steps day by day,
    so it shares none of their arithmetic but the clamp and the walk.
    """
    series = _SCANNED[name]
    scan_first, scan_last = date(2025, 11, 1), date(2028, 3, 31)
    closes = []
    day = scan_first
    while day <= scan_last:
        if _is_close(series, day):
            closes.append(day)
        day += timedelta(days=1)
    first, last = date(2026, 1, 1), date(2027, 12, 31)
    day = first
    while day <= last:
        expected = CycleWindow(
            previous_close=max(c for c in closes if c < day),
            closes=min(c for c in closes if c >= day),
        )
        assert cycle_containing(series, day) == expected, (name, day)
        day += timedelta(days=1)
    in_span = [c for c in closes if first <= c <= last]
    assert [w.closes for w in statement_sequence(series, first, last)] == in_span
    assert [w.previous_close for w in statement_sequence(series, first, last)] == [
        max(c for c in closes if c < close) for close in in_span
    ]


class TestTheStatementReadsTheVersionAtItsClose:
    """The due date and the minimum are the CLOSE's version's, not a later one's."""

    def test_the_due_date_is_the_closes_versions(self):
        """Feb 20 closes under due-the-15th: Mar 15, though due-the-30th governs by then.

        The Mar 5 close is the 30th's: Mar 30.
        """
        assert due_date_for(PLAN_2333, date(2026, 2, 20)) == date(2026, 3, 15)
        assert due_date_for(PLAN_2333, date(2026, 3, 5)) == date(2026, 3, 30)

    @pytest.mark.parametrize(
        ("closes", "balance", "expected"),
        [
            # Feb 20 (2%, $25.00): 2% x 600.00 = 12.00; max(25.00, 12.00) = 25.00
            (date(2026, 2, 20), Decimal("600.00"), Decimal("25.00")),
            # Mar 5 (3%, $35.00): 3% x 600.00 = 18.00; max(35.00, 18.00) = 35.00
            (date(2026, 3, 5), Decimal("600.00"), Decimal("35.00")),
            # Feb 20: 2% x 2,000.00 = 40.00 > 25.00
            (date(2026, 2, 20), Decimal("2000.00"), Decimal("40.00")),
            # Mar 5: 3% x 2,000.00 = 60.00 > 35.00
            (date(2026, 3, 5), Decimal("2000.00"), Decimal("60.00")),
        ],
        ids=["feb-floor", "mar-floor", "feb-percent", "mar-percent"],
    )
    def test_the_minimum_is_the_closes_versions(self, closes, balance, expected):
        """Each close's own percent and floor, on the same balance."""
        assert minimum_payment(PLAN_2333, closes, balance) == expected


class TestAVersionDatedOnACloseDate:
    """A version dated ON a close date governs the statement closing that day.

    The issuer's convention (the module docstring): a change effective on a
    date governs the billing cycle containing it, the one closing on or after
    it, whose last day the close is.  Read from the day BEFORE the close
    instead, each case below would answer the old terms or a month later.
    """

    def test_it_sets_that_statements_due_date_and_minimum(self):
        """Due the 28th, 3% with a $35.00 floor, from Feb 20: the Feb 20 statement's.

        Both versions close on the 20th: the 27th less 7 days, then the 28th
        less 8.  The Jan 20 statement is the old terms': due Jan 27, minimum
        max(25.00, 2% x 600.00 = 12.00) = $25.00.  The Feb 20 statement is the
        new version's: due Feb 28, where the old terms say Feb 27, and minimum
        max(35.00, 3% x 600.00 = 18.00) = $35.00.
        """
        series = [
            _version(date(2026, 1, 1), percent="0.0200", floor="25.00"),
            _version(date(2026, 2, 20), due_day=28, days=8,
                     percent="0.0300", floor="35.00"),
        ]
        assert due_date_for(series, date(2026, 1, 20)) == date(2026, 1, 27)
        assert minimum_payment(series, date(2026, 1, 20), Decimal("600.00")) == (
            Decimal("25.00")
        )
        assert due_date_for(series, date(2026, 2, 20)) == date(2026, 2, 28)
        assert minimum_payment(series, date(2026, 2, 20), Decimal("600.00")) == (
            Decimal("35.00")
        )

    def test_new_dates_entered_as_their_first_close_close_then(self):
        """22 days from Mar 5 (a "statements closing on or after Mar 5" notice): Mar 5 closes.

        The cycle after Feb 20's close closes on Mar 5 under the new terms, not
        on Apr 5, and the next runs to Apr 5.
        """
        series = [_version(date(2026, 1, 1)), _version(date(2026, 3, 5), days=22)]
        assert cycle_containing(series, date(2026, 3, 1)) == _window((2, 20), (3, 5))
        assert cycle_containing(series, date(2026, 3, 5)) == _window((2, 20), (3, 5))
        assert cycle_containing(series, date(2026, 3, 6)) == _window((3, 5), (4, 5))


class TestADormantCardHasNoStatement:
    """An empty series is refused in words, never an ``AttributeError``."""

    @pytest.mark.parametrize(
        "call",
        [
            lambda: cycle_containing([], date(2026, 3, 1)),
            lambda: last_close_before([], date(2026, 3, 1)),
            lambda: statement_sequence([], date(2026, 1, 1), date(2026, 3, 31)),
            lambda: due_date_for([], date(2026, 3, 5)),
            lambda: minimum_payment([], date(2026, 3, 5), Decimal("600.00")),
        ],
        ids=["cycle", "last-close", "sequence", "due", "minimum"],
    )
    def test_each_reader_refuses_an_empty_series(self, call):
        """The message names what is missing and the gate to take."""
        with pytest.raises(ValueError, match="The card has no terms version"):
            call()
