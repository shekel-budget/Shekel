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
from app.services.card_statement import (
    DueDateSchedule,
    close_of_statement_paid_on,
    due_dates_of_each_card,
)
from app.services.pay_calendar import calendar_for
from app.services.recurrence import (
    NEVER_ENDS,
    AuthoredLine,
    EarlierTerms,
    EndsAfterOccurrences,
    EndsOnDate,
    RecurrenceSpec,
    occurrences,
    resolve_line,
)
from app.utils.by_day import ByDay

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


def _moved(spec, move, calendar, today):
    """*spec*, the whole of its line, once *move* is made on *today*."""
    new = restated(AuthoredLine(spec), ByDay(move), calendar, today)
    assert not new.earlier
    return new.newest


def _dates(line, terms, calendar, *, through=date(2027, 6, 30)):
    """``{place: due date}`` of *line*, or of a spec that is one, on *terms*, its end obeyed.

    *terms* is one card's, or the ``ByDay`` of the card it is sent to each day.
    """
    if isinstance(line, RecurrenceSpec):
        line = AuthoredLine(line)
    resolved = replace(
        resolve_line(line, calendar),
        due_dates=terms if isinstance(terms, ByDay) else ByDay(terms),
    )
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

        Two places before Dec 15 is Oct 15, place 5, whose statement is due Oct 1.  Four due
        dates before that is Jun 1, so the line still starts at its first place (a Decision
        on step#5218).
        """
        new = _moved(line, DueDateMove(_DUE_15, _DUE_1), calendar, _DEC_4)

        assert (new.starts_on, new.starts_at_place) == (date(2026, 6, 1), 1)
        dates = _dates(new, _DUE_1, calendar)
        assert (dates[5], dates[7], dates[8]) == (
            date(2026, 10, 1), date(2026, 12, 1), date(2027, 1, 1),
        )

    def test_a_closing_day_corrected_alone_moves_nothing(self, line, calendar):
        """Closes 10 days before the 15th: every date is the same, and so is the line."""
        after = _terms((_ALWAYS, 15, 10))

        assert _moved(line, DueDateMove(_DUE_15, after), calendar, _DEC_4) is line

    def test_a_change_taken_back_the_next_day(self, line, calendar):
        """Due the 1st on Dec 4 and the 15th again on Dec 5: Dec 15 is place 7 as before."""
        there = _moved(line, DueDateMove(_DUE_15, _DUE_1), calendar, _DEC_4)

        back = _moved(
            there, DueDateMove(_DUE_1, _DUE_15), calendar, date(2026, 12, 5),
        )

        dates = _dates(back, _DUE_15, calendar)
        assert (dates[7], dates[8]) == (date(2026, 12, 15), date(2027, 1, 15))

    def test_a_line_that_has_not_begun_keeps_its_first_payment(self, line, calendar):
        """From Jan 10, 2027, first due Jan 15: due the 1st, that statement's is Jan 1."""
        ahead = replace(line, starts_on=date(2027, 1, 10))

        new = _moved(ahead, DueDateMove(_DUE_15, _DUE_1), calendar, _DEC_4)

        assert (new.starts_on, new.starts_at_place) == (date(2027, 1, 1), 1)


class TestWhereTheLineEnds:
    """It admits the same payments, whichever day they are due."""

    def _end(self, line, calendar, end, after):
        """The end stored for *line* ending *end* once it is due on *after*'s dates."""
        new = _moved(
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

        That one is place 5 and due Oct 1 now, so the line starts Jun 1: "Never" later
        goes on with January's payment on Jan 1, place 8, where it skipped it before
        (task#6411's Decision).  The end is still Sep 30, and Sep 15's is still the last.
        """
        over = replace(line, end_bound=EndsOnDate(on=date(2026, 9, 30)))

        new = _moved(over, DueDateMove(_DUE_15, _DUE_1), calendar, _DEC_4)

        assert (new.starts_on, new.starts_at_place) == (date(2026, 6, 1), 1)
        assert new.end_bound == EndsOnDate(on=date(2026, 9, 30))
        assert max(_dates(new, _DUE_1, calendar)) == 4
        again = _dates(replace(new, end_bound=NEVER_ENDS), _DUE_1, calendar)
        assert again[8] == date(2027, 1, 1)

    def test_a_line_already_over_gets_no_payment_back(self, line, calendar):
        """Ended Oct 10: Oct 15's was stopped, and due Oct 1 now it is stopped still."""
        over = replace(line, end_bound=EndsOnDate(on=date(2026, 10, 10)))

        new = _moved(over, DueDateMove(_DUE_15, _DUE_1), calendar, _DEC_4)

        assert (new.starts_on, new.starts_at_place) == (date(2026, 6, 1), 1)
        assert new.end_bound == EndsOnDate(on=date(2026, 9, 30))
        assert max(_dates(new, _DUE_1, calendar)) == 4

    def test_a_line_with_no_payment_at_all_gets_none(self, line, calendar):
        """From Dec 10 through Dec 12, it named none; Dec 15's is due Dec 1 now, before it."""
        none = replace(
            line, starts_on=date(2026, 12, 10),
            end_bound=EndsOnDate(on=date(2026, 12, 12)),
        )
        assert not _dates(none, _DUE_15, calendar)

        new = _moved(none, DueDateMove(_DUE_15, _DUE_1), calendar, _DEC_4)

        assert new == none and not _dates(new, _DUE_1, calendar)

    def test_a_number_of_payments_is_still_that_number(self, line, calendar):
        """Eight payments: the eighth was Jan 15, 2027 and is Jan 1."""
        eight = replace(line, end_bound=EndsAfterOccurrences(count=8))

        new = _moved(eight, DueDateMove(_DUE_15, _DUE_1), calendar, _DEC_4)

        dates = _dates(new, _DUE_1, calendar)
        assert (max(dates), dates[8]) == (8, date(2027, 1, 1))


class TestAnOlderSetOfDates:
    """From Jun 15 through Dec 15's, place 7, then from Feb 15, place 8, a month left out."""

    @pytest.fixture(name="two_sets")
    def _two_sets(self, line):
        """The line, with no end."""
        return AuthoredLine(
            newest=replace(line, starts_on=date(2027, 2, 15), starts_at_place=8),
            earlier=(EarlierTerms(line, through_place=7),),
        )

    def test_each_moves_with_its_own_statements(self, two_sets, calendar):
        """Due the 1st: Dec 15's is Dec 1 and Feb 15's is Feb 1, and neither set starts anew."""
        new = restated(two_sets, ByDay(DueDateMove(_DUE_15, _DUE_1)), calendar, _DEC_4)

        (older,), newest = new.earlier, new.newest
        assert (older.spec.starts_on, older.spec.starts_at_place, older.through_place) == (
            date(2026, 6, 1), 1, 7,
        )
        assert (newest.starts_on, newest.starts_at_place) == (date(2027, 2, 1), 8)
        dates = _dates(new, _DUE_1, calendar)
        assert (dates[7], dates[8], dates[9]) == (
            date(2026, 12, 1), date(2027, 2, 1), date(2027, 3, 1),
        )

    def test_taken_back_it_is_the_line_it_was(self, two_sets, calendar):
        """Due the 1st on Dec 4 and the 15th again the next day: every payment is where it was.

        The start stored for the newest may stay Feb 1, whose first due date is Feb 15.
        """
        there = restated(two_sets, ByDay(DueDateMove(_DUE_15, _DUE_1)), calendar, _DEC_4)

        back = restated(there, ByDay(DueDateMove(_DUE_1, _DUE_15)), calendar, date(2026, 12, 5))

        assert _dates(back, _DUE_15, calendar) == _dates(two_sets, _DUE_15, calendar)

    def test_an_end_follows_an_older_payment(self, two_sets, calendar):
        """Ends Dec 16 with Dec 15's: due the 18th, it ends Dec 18 and stops Feb 18's still.

        The first place it may stop is Feb 18's, the 8th, which it had stopped.
        """
        due_18 = _terms((_ALWAYS, 18, 28))
        ended = replace(two_sets, newest=replace(
            two_sets.newest, end_bound=EndsOnDate(on=date(2026, 12, 16)),
        ))

        new = restated(ended, ByDay(DueDateMove(_DUE_15, due_18)), calendar, _DEC_4)

        assert new.newest.end_bound == EndsOnDate(on=date(2026, 12, 18))
        assert new.newest.end_from_place == 8
        assert max(_dates(new, due_18, calendar)) == 7

    def test_one_that_repeats_another_way_now(self, two_sets, calendar, seed_user):
        """Made monthly on the 10th from its 8th: those stay, and the older ones move."""
        monthly = RecurrenceSpec(
            user_id=seed_user["user"].id, unit=RecurrenceUnitEnum.MONTH,
            starts_on=date(2027, 2, 10), starts_at_place=8,
        )

        new = restated(
            replace(two_sets, newest=monthly),
            ByDay(DueDateMove(_DUE_15, _DUE_1)), calendar, _DEC_4,
        )

        assert new.newest == monthly
        assert new.earlier[0].spec.starts_on == date(2026, 6, 1)


class TestSentToAnotherCardFromADay:
    """One card's due day corrected, and the payment on that card only before a day or since.

    A Decision on step#5218.  Every card here closes its statement 20 days before it is due.
    The payment starts Jan 3, 2026, and goes to the second card from Mar 1, 14 or 27.
    """

    @staticmethod
    def _corrections():
        """Each ``(moves, before, after)``: either card's due day to another, the other's kept."""
        days = (3, 10, 17, 24, 28)
        starts = (date(2026, 3, 1), date(2026, 3, 14), date(2026, 3, 27))
        for old, new, other in product(days, repeat=3):
            if new == old or not 1 <= 20 + new - old <= 28:
                continue
            was, now = _terms((_ALWAYS, old, 20)), _terms((_ALWAYS, new, 20 + new - old))
            corrected = DueDateMove(was, now)
            kept = DueDateMove(*[_terms((_ALWAYS, other, 20))] * 2)
            for first, second in ((corrected, kept), (kept, corrected)):
                for start in starts:
                    moves = ByDay(second, ((start - timedelta(days=1), first),))
                    yield (
                        moves, moves.map(lambda move: move.before),
                        moves.map(lambda move: move.after),
                    )

    @pytest.fixture(name="paying")
    def _paying(self, line):
        """The payment, from Jan 3."""
        return replace(line, starts_on=date(2026, 1, 3))

    @pytest.mark.parametrize("paid_ahead", [False, True])
    @pytest.mark.parametrize("today", [
        date(2026, month, day) for month in (2, 3, 4, 5, 6) for day in (1, 12, 22)
    ])
    def test_every_due_date_to_come_is_paid_once(self, paying, calendar, today, paid_ahead):
        """The payments to come have each due date from today, past the ones paid before them.

        Worked here from every payment before the first to come, where the code looks at two:
        each due by its own statement's new date pays one of them, unless that is a day the
        payment goes to the other card.  The first to come keeps its statement's where that
        has gone by.
        """
        last, checked = date(2026, 9, 30), 0
        for moves, before, after in self._corrections():
            had = _dates(paying, before, calendar, through=last)
            to_come = [place for place, day in had.items() if day >= today]
            settled = frozenset(to_come[:1] if paid_ahead else ())
            first = to_come[len(settled)]
            new_days = {place: moves.on(day).taken_by(day) for place, day in had.items()}
            keeps = {
                place for place, day in had.items()
                if moves.since(new_days[place]) == moves.since(day)
            }
            paid_first = {
                new_days[place] for place in keeps
                if place < first and new_days[place] >= today
            }
            expected = list(takewhile(
                last.__ge__, due_dates_of_each_card(after, today),
            ))[len(paid_first):]
            if first in keeps and new_days[first] < today:
                expected.insert(0, new_days[first])

            new = _dates(
                restated(AuthoredLine(paying), moves, calendar, today, settled),
                after, calendar, through=last,
            )

            assert [day for place, day in new.items() if place >= first] == expected, (
                f"{had} became {new}"
            )
            checked += 1
        assert checked == 360

    @pytest.mark.parametrize("today", [date(2026, 1, 2), date(2026, 2, 15), date(2026, 3, 20)])
    def test_two_sets_of_dates_never_name_one_day_twice(self, paying, calendar, today):
        """The second card's payments are a set of dates of their own, as a date typed makes them."""
        for moves, before, after in self._corrections():
            place, start = next(
                (place, day) for place, day in _dates(paying, before, calendar).items()
                if moves.since(day) != date.min
            )
            line = AuthoredLine(
                newest=replace(paying, starts_on=start, starts_at_place=place),
                earlier=(EarlierTerms(paying, through_place=place - 1),),
            )

            days = list(_dates(
                restated(line, moves, calendar, today), after, calendar,
            ).values())

            assert days == sorted(set(days)), days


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
