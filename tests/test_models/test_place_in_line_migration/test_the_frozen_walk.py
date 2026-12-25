"""The migration's frozen walk, by hand: which place each held date takes, for every unit.

``places_of`` numbers a rule's dates from 1, before any bound and after its per-month ceiling,
and answers the place of each date a row holds that the walk names.  Production held monthly,
yearly and every-paycheck rules only (the migration's docstring), so the week, the due dates,
the weekday readings, the ceiling and the refusals are graded here and nowhere else.  Every
expected place is counted by hand in the case's docstring, and every date is a literal: the walk
reads no clock.
"""

from datetime import date

import pytest

from ._helpers import PLACES, RULE_ID, rule_of

#: An owner paid every 14 days from Friday Jan 2 2026, through Mar 27.
_PAYDAYS = [
    date(2026, 1, 2), date(2026, 1, 16), date(2026, 1, 30), date(2026, 2, 13),
    date(2026, 2, 27), date(2026, 3, 13), date(2026, 3, 27),
]


def _places(rule, held, *, paydays=(), terms=()):
    """Return ``places_of`` for *rule* over *held*.

    Args:
        rule: The rule, from :func:`rule_of`.
        held: The dates its rows hold.
        paydays: The owner's saved paydays, ascending.
        terms: The card's ``(effective_date, days, due_day)`` versions, *days* being how
            many days before its due date a statement closes.

    Returns:
        ``{date: place}``.
    """
    return PLACES.places_of(rule, list(paydays), list(terms), set(held))


class TestTheMonthWalk:
    """Month and year rules: one date per stepped month, each month's day read off the rule."""

    def test_the_day_clamps_to_each_months_length(self):
        """Monthly on the 31st from Jan 31: Jan 31 is 1st, Feb 28 2nd, Mar 31 3rd, Apr 30 4th.

        Apr 15 is no date the walk names, so its row takes no place.
        """
        rule = rule_of("month", date(2026, 1, 31), months_per_unit=1)

        assert _places(
            rule, {date(2026, 2, 28), date(2026, 4, 30), date(2026, 4, 15)},
        ) == {date(2026, 2, 28): 2, date(2026, 4, 30): 4}

    def test_the_nominal_day_outlasts_the_first_months_clamp(self):
        """First due Apr 30 meaning the 31st: May 31 is 2nd, Jun 30 3rd, and May 30 none."""
        rule = rule_of(
            "month", date(2026, 4, 30), months_per_unit=1, nominal_day=31,
        )

        assert _places(
            rule, {date(2026, 5, 31), date(2026, 6, 30), date(2026, 5, 30)},
        ) == {date(2026, 5, 31): 2, date(2026, 6, 30): 3}

    def test_every_three_months_steps_three_months(self):
        """Every 3 months from Jan 15 2026: Apr 15 2nd, Jul 15 3rd, Oct 15 4th, Jan 15 2027 5th.

        Feb 15 falls between two of its months, so it takes none.
        """
        rule = rule_of("month", date(2026, 1, 15), months_per_unit=1, interval_n=3)

        assert _places(
            rule, {date(2026, 10, 15), date(2027, 1, 15), date(2026, 2, 15)},
        ) == {date(2026, 10, 15): 4, date(2027, 1, 15): 5}

    def test_every_two_years_steps_twenty_four_months(self):
        """Every 2 years from Feb 29 2024: Feb 28 2026 2nd (clamped), Feb 29 2028 3rd.

        Feb 28 2025 is a year the rule skips.
        """
        rule = rule_of("year", date(2024, 2, 29), months_per_unit=12, interval_n=2)

        assert _places(
            rule, {date(2026, 2, 28), date(2028, 2, 29), date(2025, 2, 28)},
        ) == {date(2026, 2, 28): 2, date(2028, 2, 29): 3}

    def test_a_weekday_counted_from_the_start(self):
        """Tue Jan 13 2026 is the 2nd Tuesday: Feb 10 2nd, Mar 10 3rd; Tue Mar 3 none."""
        rule = rule_of(
            "month", date(2026, 1, 13), months_per_unit=1,
            weekday_reading="from_start",
        )

        assert _places(
            rule, {date(2026, 2, 10), date(2026, 3, 10), date(2026, 3, 3)},
        ) == {date(2026, 2, 10): 2, date(2026, 3, 10): 3}

    def test_a_weekday_counted_from_the_end(self):
        """Fri Jan 30 2026 is the last Friday: Feb 27 2nd, Mar 27 3rd; Fri Mar 20 none."""
        rule = rule_of(
            "month", date(2026, 1, 30), months_per_unit=1,
            weekday_reading="from_end",
        )

        assert _places(
            rule, {date(2026, 2, 27), date(2026, 3, 27), date(2026, 3, 20)},
        ) == {date(2026, 2, 27): 2, date(2026, 3, 27): 3}


class TestTheWeekAndThePaycheckWalks:
    """Week rules step by days; paycheck rules step through the owner's saved paydays."""

    def test_every_two_weeks_steps_fourteen_days(self):
        """Every 2 weeks from Mon Jan 5: Jan 19 2nd, Feb 2 3rd, Feb 16 4th; Jan 12 none."""
        rule = rule_of("week", date(2026, 1, 5), interval_n=2)

        assert _places(
            rule, {date(2026, 1, 19), date(2026, 2, 16), date(2026, 1, 12)},
        ) == {date(2026, 1, 19): 2, date(2026, 2, 16): 4}

    def test_a_paycheck_line_starts_at_the_paycheck_holding_its_start(self):
        """Started Tue Jan 20, inside the Jan 16 paycheck: Jan 16 1st, Jan 30 2nd, Feb 27 4th.

        Jan 2's paycheck ended before the start, so its payday takes none.
        """
        rule = rule_of("period", date(2026, 1, 20))

        assert _places(
            rule,
            {date(2026, 1, 16), date(2026, 1, 30), date(2026, 2, 27), date(2026, 1, 2)},
            paydays=_PAYDAYS,
        ) == {date(2026, 1, 16): 1, date(2026, 1, 30): 2, date(2026, 2, 27): 4}

    def test_a_start_before_the_first_payday_starts_at_it(self):
        """Started Dec 20 2025, before any saved paycheck: the first payday, Jan 2, is 1st."""
        rule = rule_of("period", date(2025, 12, 20))

        assert _places(
            rule, {date(2026, 1, 2), date(2026, 1, 16)}, paydays=_PAYDAYS,
        ) == {date(2026, 1, 2): 1, date(2026, 1, 16): 2}

    def test_every_other_paycheck_steps_two_paydays(self):
        """Every 2nd paycheck from Jan 2: Jan 30 2nd, Feb 27 3rd; Jan 16 none."""
        rule = rule_of("period", date(2026, 1, 2), interval_n=2)

        assert _places(
            rule,
            {date(2026, 1, 30), date(2026, 2, 27), date(2026, 1, 16)},
            paydays=_PAYDAYS,
        ) == {date(2026, 1, 30): 2, date(2026, 2, 27): 3}


class TestTheCardsDueDates:
    """A due-date repeat walks each statement's due date under the terms in force at its close."""

    def test_a_terms_change_moves_the_later_due_dates(self):
        """Due the 28th, 23 days; from Feb 15 due the 10th, 18 days.  From Jan 10 2026:

        Jan 5 closes (due Jan 28, 1st), Feb 5 closes (due Feb 28, 2nd), then the new terms:
        Feb 20 closes (due Mar 10, 3rd), Mar 23 closes (due Apr 10, 4th).  Dec 28 2025 falls
        due before the start, and Mar 28 under terms no longer in force: neither takes one.
        """
        rule = rule_of("due_date", date(2026, 1, 10), card_id=5)
        terms = [
            (date(2025, 1, 1), 23, 28),
            (date(2026, 2, 15), 18, 10),
        ]

        assert _places(
            rule,
            {
                date(2026, 1, 28), date(2026, 2, 28), date(2026, 3, 10),
                date(2026, 4, 10), date(2025, 12, 28), date(2026, 3, 28),
            },
            terms=terms,
        ) == {
            date(2026, 1, 28): 1, date(2026, 2, 28): 2,
            date(2026, 3, 10): 3, date(2026, 4, 10): 4,
        }


class TestTheCeiling:
    """A per-month ceiling drops a date before it takes a place."""

    def test_a_weekly_rule_keeps_its_first_two_of_each_month(self):
        """Weekly from Mon Jan 5, at most 2 a month: Jan 5 1st, Jan 12 2nd, Feb 2 3rd, Feb 9 4th.

        Jan 19 and Jan 26 are January's 3rd and 4th: dropped, and numbered nothing.
        """
        rule = rule_of("week", date(2026, 1, 5), max_per_month=2)

        assert _places(
            rule, {date(2026, 1, 19), date(2026, 2, 2), date(2026, 2, 9)},
        ) == {date(2026, 2, 2): 3, date(2026, 2, 9): 4}

    def test_a_paycheck_rule_counts_the_months_paydays_on_the_calendar(self):
        """Every 2nd paycheck from Jan 2, at most 2 a month: Jan 2 1st, Feb 27 2nd, Mar 27 3rd.

        Jan 30 is the rule's 2nd date in January but the calendar's 3rd payday there, so it is
        dropped: the count is of the owner's paydays, not of the rule's own dates.
        """
        rule = rule_of("period", date(2026, 1, 2), interval_n=2, max_per_month=2)

        assert _places(
            rule,
            {date(2026, 1, 30), date(2026, 2, 27), date(2026, 3, 27)},
            paydays=_PAYDAYS,
        ) == {date(2026, 2, 27): 2, date(2026, 3, 27): 3}


class TestALimitWhereThePaychecksBeganEarlier:
    """A limited paycheck rule is refused where paydays the app never saved could count.

    Paid every 14 days, first saved Jan 16 2026.  The live walk counts Jan 2 too once the
    owner says their paychecks began before it, so "at most 1 a month" from Jan 16 names
    Feb 13 first; the saved paydays alone name Jan 16 first and Feb 13 second.
    """

    @pytest.mark.parametrize("began", [date(2025, 6, 1), date(2026, 1, 15)])
    def test_a_line_through_the_first_saved_month_is_refused(self, began):
        """Begun long before, or the day before the first saved payday: the rule is named."""
        rule = rule_of(
            "period", date(2026, 1, 16), max_per_month=1, history_opens_on=began,
        )

        with pytest.raises(
            # Pylint: ``protected-access`` -- the migration's own refusal type,
            # which its backfill gathers by class.
            PLACES._Refused,  # pylint: disable=protected-access
            match=f"rule {RULE_ID} .* at most 1 a month, .* begun {began}, .* 2026-01-16",
        ):
            _places(rule, {date(2026, 2, 13)}, paydays=_PAYDAYS[1:])

    @pytest.mark.parametrize("began", [None, date(2026, 1, 16)])
    def test_no_earlier_paycheck_said_is_placed(self, began):
        """Nothing said, or begun on the first saved payday: Jan 16 1st, Feb 13 2nd."""
        rule = rule_of(
            "period", date(2026, 1, 16), max_per_month=1, history_opens_on=began,
        )

        assert _places(
            rule, {date(2026, 1, 16), date(2026, 2, 13)}, paydays=_PAYDAYS[1:],
        ) == {date(2026, 1, 16): 1, date(2026, 2, 13): 2}

    def test_a_line_starting_in_a_later_month_is_placed(self):
        """Started Feb 13: every payday of February and March is saved.  Mar 13 is 2nd."""
        rule = rule_of(
            "period", date(2026, 2, 13), max_per_month=1,
            history_opens_on=date(2025, 6, 1),
        )

        assert _places(
            rule, {date(2026, 2, 13), date(2026, 3, 13)}, paydays=_PAYDAYS[1:],
        ) == {date(2026, 2, 13): 1, date(2026, 3, 13): 2}

    def test_a_first_saved_payday_on_the_1st_is_placed(self):
        """First saved Jan 1: no day of January comes before it.  Jan 1 1st, Feb 12 2nd."""
        paydays = [date(2026, 1, 1), date(2026, 1, 15), date(2026, 1, 29), date(2026, 2, 12)]
        rule = rule_of(
            "period", date(2026, 1, 1), max_per_month=1,
            history_opens_on=date(2025, 6, 1),
        )

        assert _places(
            rule, {date(2026, 1, 1), date(2026, 2, 12)}, paydays=paydays,
        ) == {date(2026, 1, 1): 1, date(2026, 2, 12): 2}

    def test_a_rule_with_no_limit_is_placed(self):
        """The same history with no limit counts no month: Jan 16 1st, Feb 13 3rd."""
        rule = rule_of("period", date(2026, 1, 16), history_opens_on=date(2025, 6, 1))

        assert _places(
            rule, {date(2026, 1, 16), date(2026, 2, 13)}, paydays=_PAYDAYS[1:],
        ) == {date(2026, 1, 16): 1, date(2026, 2, 13): 3}


class TestAStartBeforeTheFirstSavedPayday:
    """A line from an earlier payday the app never saved is refused; first saved Jan 16."""

    @pytest.mark.parametrize("began", [date(2025, 6, 1), date(2026, 1, 1)])
    def test_begun_before_it_is_refused(self, began):
        """From Jan 2, so Jan 16's is the 2nd: the saved paydays alone would say the 1st."""
        rule = rule_of("period", date(2026, 1, 2), history_opens_on=began)

        with pytest.raises(
            # Pylint: ``protected-access`` -- the migration's own refusal type,
            # which its backfill gathers by class.
            PLACES._Refused,  # pylint: disable=protected-access
            match=f"rule {RULE_ID} starts 2026-01-02, .* begun {began}, .* 2026-01-16",
        ):
            _places(rule, {date(2026, 1, 16)}, paydays=_PAYDAYS[1:])

    @pytest.mark.parametrize("began", [None, date(2026, 1, 16)])
    def test_no_earlier_paycheck_said_is_placed(self, began):
        """Nothing said, or begun on the first saved payday: the line opens there, its 1st."""
        rule = rule_of("period", date(2026, 1, 2), history_opens_on=began)

        assert _places(
            rule, {date(2026, 1, 16), date(2026, 1, 30)}, paydays=_PAYDAYS[1:],
        ) == {date(2026, 1, 16): 1, date(2026, 1, 30): 2}


class TestTheOtherTwoRefusals:
    """The two other shapes the walk refuses, each beside the shape it lets through."""

    def test_a_start_after_the_last_saved_payday_is_refused_where_a_row_holds_it(self):
        """Started Tue Jan 20 after the last saved payday Jan 16, a row on Jan 16: refused.

        Whether Jan 16 is the line's first place depends on where the last saved paycheck ends,
        which the era grid decides and the migration does not copy.
        """
        rule = rule_of("period", date(2026, 1, 20))

        # Pylint: ``protected-access`` -- the migration's own refusal type,
        # which its backfill gathers by class.
        with pytest.raises(PLACES._Refused, match=f"rule {RULE_ID} starts 2026-01-20"):  # pylint: disable=protected-access
            _places(rule, {date(2026, 1, 16)}, paydays=_PAYDAYS[:2])

    def test_a_start_on_the_last_saved_payday_is_placed(self):
        """Started on the last saved payday itself: no guess, Jan 16 is the 1st place."""
        rule = rule_of("period", date(2026, 1, 16))

        assert _places(
            rule, {date(2026, 1, 16)}, paydays=_PAYDAYS[:2],
        ) == {date(2026, 1, 16): 1}

    def test_a_start_past_the_last_saved_payday_with_no_row_on_it_places_nothing(self):
        """Started Jan 20 past the last payday, its row on Jan 2: before the start, no place."""
        rule = rule_of("period", date(2026, 1, 20))

        assert _places(rule, {date(2026, 1, 2)}, paydays=_PAYDAYS[:2]) == {}

    def test_a_due_date_repeat_on_a_card_with_no_terms_is_refused(self):
        """A dated row of a due-date repeat whose card holds no terms: refused, naming both."""
        rule = rule_of("due_date", date(2026, 1, 10), card_id=5)

        # Pylint: ``protected-access`` -- as above.
        with pytest.raises(PLACES._Refused, match=f"rule {RULE_ID} .* account 5"):  # pylint: disable=protected-access
            _places(rule, {date(2026, 1, 28)})

    def test_a_due_date_repeat_with_no_dated_row_is_not_walked(self):
        """The same repeat holding no dated row: nothing to number, so nothing refused."""
        rule = rule_of("due_date", date(2026, 1, 10), card_id=5)

        assert _places(rule, set()) == {}
