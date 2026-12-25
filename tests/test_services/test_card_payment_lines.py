"""
Shekel Budget App -- where a card payment's line starts and ends once its terms are corrected

``card_payment_lines.restated`` over terms built from plain versions (step#5216, its
task#6248, by task#5692's first Decision, part B): the worked cases of that Decision, the
end of a line, a line already over, and a change taken back.  What the terms doors do to the
payments themselves is ``tests/test_routes/test_a_terms_change_moves_the_payments.py``.

**The Decision's card** falls due on the 15th, and closes each statement 25 days before: Nov
20 for Dec 15's, Dec 21 for Jan 15's.  $1,000.00 is paid toward each statement.  Its line
starts Jun 15, 2026, so Dec 15 is place 7.  Today is Dec 4.
"""

from dataclasses import replace
from datetime import date, timedelta
from itertools import islice, product, takewhile
from types import SimpleNamespace

import pytest

from app.enums import RecurrenceUnitEnum
from app.services.card_payment_lines import DueDateMove, restated
from app.services.card_statement import DueDateSchedule, close_of_statement_paid_on
from app.services.pay_calendar import calendar_for
from app.services.recurrence import (
    NEVER_ENDS,
    EndsAfterOccurrences,
    EndsOnDate,
    RecurrenceSpec,
    occurrences,
    resolve,
)

_ALWAYS = date(2020, 1, 1)
_DEC_4 = date(2026, 12, 4)


def _terms(*versions):
    """The due dates of ``(effective from, due day, days from close to due)`` versions."""
    return DueDateSchedule.of([
        SimpleNamespace(
            effective_date=day, payment_due_day=due, days_from_close_to_due=days,
        )
        for day, due, days in versions
    ])


_DUE_15 = _terms((_ALWAYS, 15, 25))
#: The same statements, each due on the 1st: Nov 20's on Dec 1, 11 days on.
_DUE_1 = _terms((_ALWAYS, 1, 11))


@pytest.fixture(name="calendar")
def _calendar(app, seed_user, seed_periods):  # pylint: disable=unused-argument
    """The seeded owner's pay calendar, which a due-date line reads no date off.

    Pylint: ``unused-argument`` -- *seed_periods* is asked for only so the paychecks exist.
    """
    with app.app_context():
        yield calendar_for(seed_user["user"].id)


@pytest.fixture(name="line")
def _line(seed_user):
    """The Decision's line: from Jun 15, place 1, with no end."""
    return RecurrenceSpec(
        user_id=seed_user["user"].id, unit=RecurrenceUnitEnum.DUE_DATE,
        starts_on=date(2026, 6, 15),
    )


def _dates(spec, terms, calendar, *, through=date(2027, 6, 30)):
    """``{place: due date}`` of *spec* on *terms*, its end obeyed."""
    resolved = replace(resolve(spec, calendar), due_dates=terms)
    return {
        one.place_in_line: one.day
        for one in occurrences(resolved, calendar, through=through)
    }


class TestTheDecisionsCases:
    """Each statement's payment keeps its place, on its own statement's new date."""

    def test_a_due_day_moved_back_past_today(self, line, calendar):
        """Due the 1st: Dec 15's statement was due Dec 1, and Jan 1 is the next, place 8.

        The statement closing Nov 20 is due Dec 1, 14 days from Dec 15; the one closing Dec
        21 is due Jan 1, 17 days away and 31 days from its close.  Read from Jun 15 with the
        start left alone, place 1 is Jul 1's and Dec 15's place would be Jan 1.
        """
        new = restated(line, DueDateMove(_DUE_15, _DUE_1), calendar, _DEC_4)

        # Two places before Dec 15 is Oct 15, place 5: its statement is due Oct 1.
        assert (new.starts_on, new.starts_at_place) == (date(2026, 10, 1), 5)
        dates = _dates(new, _DUE_1, calendar)
        assert (dates[7], dates[8]) == (date(2026, 12, 1), date(2027, 1, 1))

    def test_a_closing_day_corrected_alone_moves_nothing(self, line, calendar):
        """Closes 10 days before the 15th: every date is the same, and so is the line."""
        after = _terms((_ALWAYS, 15, 10))

        assert restated(line, DueDateMove(_DUE_15, after), calendar, _DEC_4) is line

    def test_a_change_taken_back_the_next_day(self, line, calendar):
        """Due the 1st on Dec 4 and the 15th again on Dec 5: Dec 15 is place 7 as before."""
        there = restated(line, DueDateMove(_DUE_15, _DUE_1), calendar, _DEC_4)

        back = restated(
            there, DueDateMove(_DUE_1, _DUE_15), calendar, date(2026, 12, 5),
        )

        dates = _dates(back, _DUE_15, calendar)
        assert (dates[7], dates[8]) == (date(2026, 12, 15), date(2027, 1, 15))

    def test_a_line_that_has_not_begun_keeps_its_first_payment(self, line, calendar):
        """From Jan 10, 2027, first due Jan 15: due the 1st, that statement's is Jan 1."""
        ahead = replace(line, starts_on=date(2027, 1, 10))

        new = restated(ahead, DueDateMove(_DUE_15, _DUE_1), calendar, _DEC_4)

        assert (new.starts_on, new.starts_at_place) == (date(2027, 1, 1), 1)


class TestWhereTheLineEnds:
    """It admits the same payments, whichever day they are due."""

    def _end(self, line, calendar, end, after):
        """The end stored for *line* ending *end* once it is due on *after*'s dates."""
        new = restated(
            replace(line, end_bound=EndsOnDate(on=end)),
            DueDateMove(_DUE_15, after), calendar, _DEC_4,
        )
        return new.end_bound.end_date, max(_dates(new, after, calendar))

    def test_the_last_payment_moved_later_takes_it_along(self, line, calendar):
        """Ends Jan 16, 2027 with Jan 15's, place 8: due the 18th, it ends Jan 18."""
        due_18 = _terms((_ALWAYS, 18, 28))

        assert self._end(line, calendar, date(2027, 1, 16), due_18) == (
            date(2027, 1, 18), 8,
        )

    def test_the_next_payment_moved_inside_it_stays_out(self, line, calendar):
        """Ends Jan 31 with Jan 15's: due the 1st, Feb 1 is outside it, so it stands.

        Ending Feb 10 it would take in Feb 1's, place 9, so it ends the day before.
        """
        for end in (date(2027, 1, 31), date(2027, 2, 10)):
            assert self._end(line, calendar, end, _DUE_1) == (date(2027, 1, 31), 8)

    def test_a_line_already_over_takes_its_new_dates(self, line, calendar):
        """Ended Sep 30 with Sep 15's, place 4, before the statement paired, Oct 15's.

        That one is place 5 and due Oct 1 now, as for the line with no end: "Never" later
        goes on with January's payment on Jan 1, place 8, where it skipped it before
        (task#6411's Decision).  The end is still Sep 30, and no payment is due.
        """
        over = replace(line, end_bound=EndsOnDate(on=date(2026, 9, 30)))

        new = restated(over, DueDateMove(_DUE_15, _DUE_1), calendar, _DEC_4)

        assert (new.starts_on, new.starts_at_place) == (date(2026, 10, 1), 5)
        assert new.end_bound == EndsOnDate(on=date(2026, 9, 30))
        assert not _dates(new, _DUE_1, calendar)
        again = _dates(replace(new, end_bound=NEVER_ENDS), _DUE_1, calendar)
        assert again[8] == date(2027, 1, 1)

    def test_a_line_already_over_gets_no_payment_back(self, line, calendar):
        """Ended Oct 10: Oct 15's was stopped, and due Oct 1 now it is stopped still."""
        over = replace(line, end_bound=EndsOnDate(on=date(2026, 10, 10)))

        new = restated(over, DueDateMove(_DUE_15, _DUE_1), calendar, _DEC_4)

        assert (new.starts_on, new.starts_at_place) == (date(2026, 10, 1), 5)
        assert new.end_bound == EndsOnDate(on=date(2026, 9, 30))
        assert not _dates(new, _DUE_1, calendar)

    def test_a_line_with_no_payment_at_all_gets_none(self, line, calendar):
        """From Dec 10 through Dec 12, it named none; Dec 15's is due Dec 1 now, before it."""
        none = replace(
            line, starts_on=date(2026, 12, 10),
            end_bound=EndsOnDate(on=date(2026, 12, 12)),
        )
        assert not _dates(none, _DUE_15, calendar)

        new = restated(none, DueDateMove(_DUE_15, _DUE_1), calendar, _DEC_4)

        assert new == none and not _dates(new, _DUE_1, calendar)

    def test_a_number_of_payments_is_still_that_number(self, line, calendar):
        """Eight payments: the eighth was Jan 15, 2027 and is Jan 1."""
        eight = replace(line, end_bound=EndsAfterOccurrences(count=8))

        new = restated(eight, DueDateMove(_DUE_15, _DUE_1), calendar, _DEC_4)

        dates = _dates(new, _DUE_1, calendar)
        assert (max(dates), dates[8]) == (8, date(2027, 1, 1))


class TestTheNearestStatement:
    """``DueDateMove.taken_by`` looks far enough either side to find it."""

    def test_no_nearer_one_lies_outside_the_dates_it_looks_at(self):
        """Every change between nine due days and nine closes before them, against a year.

        The brute force reads every due date from half a year before to half a year after,
        and takes the fewest days between the two closes and the two due dates together,
        the earlier of two as near.
        """
        due_days = (1, 5, 10, 15, 20, 25, 28, 30, 31)
        closes_before = (1, 4, 8, 11, 14, 18, 21, 25, 28)
        half_a_year = timedelta(days=183)
        checked = 0
        for old, new in product(product(due_days, closes_before), repeat=2):
            before, after = _terms((_ALWAYS, *old)), _terms((_ALWAYS, *new))
            day = next(before.on_or_after(date(2026, 2, 10)))
            closed = close_of_statement_paid_on(before.terms, day)
            nearest = min(
                takewhile(
                    lambda due, last=day + half_a_year: due <= last,
                    after.on_or_after(day - half_a_year),
                ),
                key=lambda due, after=after, closed=closed, day=day: (
                    abs((close_of_statement_paid_on(after.terms, due) - closed).days)
                    + abs((due - day).days), due,
                ),
            )
            assert DueDateMove(before, after).taken_by(day) == nearest, (
                f"(due day, days) {old} to {new}"
            )
            checked += 1
        assert checked == 9 ** 4

    def test_a_statement_the_change_leaves_alone_keeps_its_date(self):
        """New terms from Mar 1: January's and February's dates are their own."""
        after = _terms((_ALWAYS, 15, 25), (date(2026, 3, 1), 1, 11))

        for day in islice(_DUE_15.on_or_after(date(2026, 1, 1)), 3):
            assert DueDateMove(_DUE_15, after).taken_by(day) == day
