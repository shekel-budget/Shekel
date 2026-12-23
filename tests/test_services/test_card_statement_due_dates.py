"""
Shekel Budget App -- a card's statement due dates, walked in date order

Plan step **credit_card:CC-6**, its task#2673 (ruling#2671: a card
payment's dates are its repeat, and a new repeat is each statement's due
date).  :class:`~app.services.card_statement.DueDateSchedule` is what that
repeat walks; these cases pin what it yields:

* every statement's due date, each under the version in force at its close
  (:func:`~app.services.card_statement.due_date_for`);
* in DATE order where close order differs (a short transitional cycle falling
  due before the long one ahead of it), and one date where two statements
  fall due on one day;
* the same dates as a brute-force reading of
  :func:`~app.services.card_statement.statement_sequence`, over every due day
  and number of days and across a change of both, which is what grades the
  walk's start (``_LONGEST_DUE_AFTER_CLOSE``) and its holding of dates;
* stopping at the calendar's last day, and refusing an empty schedule;
* which statement a payment dated on a day pays
  (:func:`~app.services.card_statement.close_of_statement_paid_on`, task#2879),
  each case by hand and then against a brute-force reading of the same terms.

Pure: the versions are plain namespaces, as the module's own tests build them.
"""

from datetime import date, timedelta
from itertools import islice
from types import SimpleNamespace

import pytest

from app.services.card_statement import (
    DueDateSchedule,
    DueDateTerms,
    close_of_statement_paid_on,
    due_date_for,
    last_close_before,
    statement_sequence,
)
from app.utils.dates import CALENDAR_DATE_MAX


def _version(effective_date, due_day, days):
    """One terms version: due on *due_day*, closing *days* before it."""
    return SimpleNamespace(
        effective_date=effective_date,
        payment_due_day=due_day,
        days_from_close_to_due=days,
    )


def _brute_force(versions, day, last):
    """Every distinct due date in ``[day, last]``, from the statement sequence.

    Reads every statement closing from a year before *day*, which is far
    wider than any statement's due date can trail its close, so this cannot
    miss one; it is the answer the lazy walk must reproduce.
    """
    windows = statement_sequence(
        versions, day - timedelta(days=366), last,
    )
    return sorted({
        due for due in (due_date_for(versions, w.closes) for w in windows)
        if day <= due <= last
    })


class TestTheDueDatesInDateOrder:
    """What one card's schedule yields."""

    def test_each_statement_falls_due_on_the_due_day(self):
        """Due the 15th, 25 days: the statement closing Nov 20 is due Dec 15.

        The next two close Dec 21 and Jan 21 (Jan 15 and Feb 15 less 25), so
        from Dec 1 the due dates are Dec 15, Jan 15 and Feb 15.
        """
        schedule = DueDateSchedule.of([_version(date(2026, 1, 1), 15, 25)])

        assert list(islice(schedule.on_or_after(date(2026, 12, 1)), 3)) == [
            date(2026, 12, 15), date(2027, 1, 15), date(2027, 2, 15),
        ]

    def test_starting_terms_decide_the_dates_before_the_first_change(self):
        """No date, due the 15th; due the 20th from Jan 10, both 25 days, given newest first.

        Dec 21 (Jan 15 less 25) closes under the starting terms, so Jan 15; the
        next close from Jan 10 is Jan 26 (Feb 20 less 25), so Feb 20.  A schedule
        read back is the same value, the undated terms first.
        """
        starting = _version(None, 15, 25)
        change = _version(date(2027, 1, 10), 20, 25)
        schedule = DueDateSchedule.of([change, starting])

        assert list(islice(schedule.on_or_after(date(2026, 12, 1)), 3)) == [
            date(2026, 12, 15), date(2027, 1, 15), date(2027, 2, 20),
        ]
        assert schedule == DueDateSchedule.of([starting, change])
        assert schedule.terms[0] == DueDateTerms(None, 15, 25)

    def test_a_short_transitional_cycle_falling_due_first_is_yielded_first(self):
        """Due the 19th, 27 days, then the 6th, 1 day, from Mar 1: Mar 6 before Mar 19.

        The Feb 20 statement (old terms) is due Mar 19; the Mar 5 statement
        (new terms, a 13-day transitional cycle) is due Mar 6.  In close
        order that is Mar 19 then Mar 6; the walk is ascending, as every
        recurrence walk must be (``_occurrence._bounded`` stops at the first
        refused date), so Mar 6 comes first.
        """
        schedule = DueDateSchedule.of([
            _version(date(2026, 1, 1), 19, 27),
            _version(date(2027, 3, 1), 6, 1),
        ])

        assert list(islice(schedule.on_or_after(date(2027, 2, 1)), 4)) == [
            date(2027, 2, 19), date(2027, 3, 6), date(2027, 3, 19),
            date(2027, 4, 6),
        ]

    def test_two_statements_due_on_one_day_are_one_date(self):
        """Due the 19th throughout, 27 days and then 14 from Mar 1: Mar 19 once.

        The Feb 20 statement is due Mar 19 under the old terms, and the Mar 5
        statement is due Mar 19 under the new ones.  One payment answers
        both (the later statement's balance holds the earlier one's), and two
        occurrences on one date would be two rows the generation index keys
        apart by nothing.
        """
        schedule = DueDateSchedule.of([
            _version(date(2026, 1, 1), 19, 27),
            _version(date(2027, 3, 1), 19, 14),
        ])

        assert list(islice(schedule.on_or_after(date(2027, 3, 1)), 3)) == [
            date(2027, 3, 19), date(2027, 4, 19), date(2027, 5, 19),
        ]

    def test_a_corrected_due_day_moves_every_due_date_from_the_start(self):
        """Due day 25 corrected to 15: from Dec 4 the first due date is Dec 15.

        The case task#2673's ``starts_on`` reading was measured on: the
        schedule is read again from the corrected terms, so the statement
        closing Nov 20 falls due Dec 15 and a walk from Dec 4 keeps it.
        """
        typed = DueDateSchedule.of([_version(date(2026, 1, 1), 25, 25)])
        corrected = DueDateSchedule.of([_version(date(2026, 1, 1), 15, 25)])

        assert next(typed.on_or_after(date(2026, 12, 4))) == date(2026, 12, 25)
        assert next(corrected.on_or_after(date(2026, 12, 4))) == date(
            2026, 12, 15,
        )

    def test_a_due_date_on_the_day_asked_from_is_yielded(self):
        """On or after: a walk from Dec 15 yields Dec 15 itself."""
        schedule = DueDateSchedule.of([_version(date(2026, 1, 1), 15, 25)])

        assert next(schedule.on_or_after(date(2026, 12, 15))) == date(
            2026, 12, 15,
        )
        assert next(schedule.on_or_after(date(2026, 12, 16))) == date(
            2027, 1, 15,
        )


class TestTheWalkIsTheStatementSequence:
    """The lazy walk against the brute-force reading of the same terms."""

    @pytest.mark.parametrize("due_day", range(1, 32))
    def test_every_due_day_and_number_of_days_agrees(self, due_day):
        """Every (due day, days) pair, from several start days, over two years.

        A start day mid-month and on a month's last day, so a statement whose
        due date trails its close by the most, 28 days, is reached from both
        sides of the start.
        """
        for days in range(1, 29):
            versions = [_version(date(2025, 1, 1), due_day, days)]
            schedule = DueDateSchedule.of(versions)
            for day in (date(2026, 1, 31), date(2026, 2, 14), date(2026, 3, 1)):
                last = day + timedelta(days=730)
                walked = list(_take_through(schedule.on_or_after(day), last))

                assert walked == _brute_force(versions, day, last), (
                    due_day, days, day,
                )

    @pytest.mark.parametrize(
        ("before", "after"),
        [((19, 27), (6, 1)), ((30, 28), (2, 1)), ((28, 23), (5, 7)),
         ((14, 28), (15, 28)), ((1, 1), (31, 28)), ((19, 27), (19, 14))],
    )
    def test_a_change_of_due_day_and_days_agrees(self, before, after):
        """Across a change of terms, from start days around the change.

        Each pair moves the closes far enough to cut a short or a long
        transitional cycle, which is where close order and date order part.
        """
        versions = [
            _version(date(2025, 1, 1), *before),
            _version(date(2026, 3, 1), *after),
        ]
        schedule = DueDateSchedule.of(versions)
        for day in (date(2026, 1, 15), date(2026, 2, 28), date(2026, 3, 3)):
            last = date(2026, 12, 31)

            assert list(_take_through(schedule.on_or_after(day), last)) == (
                _brute_force(versions, day, last)
            ), (before, after, day)

    def test_the_walk_stops_at_the_calendars_last_day(self):
        """Nothing past ``CALENDAR_DATE_MAX``, and the last date before it is kept."""
        schedule = DueDateSchedule.of([_version(date(2026, 1, 1), 15, 25)])

        tail = list(schedule.on_or_after(date(2100, 10, 1)))

        assert tail == [date(2100, 10, 15), date(2100, 11, 15),
                        date(2100, 12, 15)]
        assert all(due <= CALENDAR_DATE_MAX for due in tail)


class TestTheScheduleIsAValue:
    """What lets the recurrence walk key a memo on it."""

    def test_two_reads_of_one_terms_series_are_equal_in_any_order(self):
        """Equal and hashed alike, whatever order the versions arrive in."""
        first = _version(date(2026, 1, 1), 15, 25)
        second = _version(date(2026, 6, 1), 28, 23)

        one = DueDateSchedule.of([first, second])
        other = DueDateSchedule.of([second, first])

        assert one == other
        assert hash(one) == hash(other)
        assert one.terms == (
            DueDateTerms(date(2026, 1, 1), 15, 25),
            DueDateTerms(date(2026, 6, 1), 28, 23),
        )

    def test_a_change_of_terms_is_a_different_value(self):
        """A corrected due day reads as a different schedule, and so do corrected days."""
        stated = DueDateSchedule.of([_version(date(2026, 1, 1), 15, 25)])
        assert stated != DueDateSchedule.of([_version(date(2026, 1, 1), 25, 25)])
        assert stated != DueDateSchedule.of([_version(date(2026, 1, 1), 15, 24)])

    def test_an_empty_schedule_is_refused(self):
        """A dormant card has no statements, so it has no schedule."""
        with pytest.raises(ValueError, match="dormant"):
            DueDateSchedule.of([])


def _take_through(dates, last):
    """The dates of an ascending iterator up to and including *last*."""
    for due in dates:
        if due > last:
            return
        yield due


class TestTheStatementAPaymentPays:
    """The statement a payment dated on a day pays, each case by hand."""

    def test_a_due_date_and_the_next_close_day_pay_one_statement(self):
        """Due the 27th, 22 days: Jan 27 pays Jan 5, and Feb 5 itself still pays Jan 5."""
        versions = [_version(date(2026, 1, 1), 27, 22)]

        assert close_of_statement_paid_on(versions, date(2026, 1, 27)) == date(
            2026, 1, 5,
        )
        assert close_of_statement_paid_on(versions, date(2026, 2, 5)) == date(
            2026, 1, 5,
        )

    def test_a_due_date_in_the_next_month(self):
        """Due the 15th, 26 days: Feb 15 pays Jan 20, not Dec 20 (due Jan 15, past)."""
        versions = [_version(date(2025, 11, 1), 15, 26)]

        assert close_of_statement_paid_on(versions, date(2026, 2, 15)) == date(
            2026, 1, 20,
        )

    def test_a_due_date_that_is_a_closing_day_pays_the_statement_before(self):
        """Due the 31st, 28 days: Jan 31 is a close and a due date, and pays Jan 3.

        The statement closing Jan 31 is due Feb 28; the one closing Jan 3 is due
        Jan 31.
        """
        versions = [_version(date(2025, 11, 1), 31, 28)]

        assert last_close_before(versions, date(2026, 2, 1)) == date(2026, 1, 31)
        assert close_of_statement_paid_on(versions, date(2026, 1, 31)) == date(
            2026, 1, 3,
        )

    def test_a_transitional_cycle_leaves_the_earlier_statement_due(self):
        """Due the 27th, 22 days, then the 15th, 26 days, from Jan 10.

        Jan 5 falls due Jan 27 and Jan 20 falls due Feb 15, so Jan 27 pays Jan 5
        though Jan 20 has closed since, and Feb 15 pays Jan 20.
        """
        versions = [
            _version(date(2025, 11, 1), 27, 22),
            _version(date(2026, 1, 10), 15, 26),
        ]

        assert close_of_statement_paid_on(versions, date(2026, 1, 27)) == date(
            2026, 1, 5,
        )
        assert close_of_statement_paid_on(versions, date(2026, 2, 15)) == date(
            2026, 1, 20,
        )

    def test_a_short_cycle_falling_due_first_holds_the_earlier_statement(self):
        """Due the 19th, 27 days, then the 6th, 1 day, from Mar 1: out of close order.

        Feb 20 falls due Mar 19 and Mar 5 falls due Mar 6.  Mar 6 pays Mar 5, the
        statement due that day, though the Feb 20 statement before it is not yet
        past due.  Mar 7 and Mar 19 pay Mar 5 too: it closed later and has fallen
        due, so its balance holds all of Feb 20's.
        """
        versions = [
            _version(date(2025, 11, 1), 19, 27),
            _version(date(2026, 3, 1), 6, 1),
        ]

        for day in (date(2026, 3, 6), date(2026, 3, 7), date(2026, 3, 19)):
            assert close_of_statement_paid_on(versions, day) == date(2026, 3, 5), day

    def test_before_the_short_cycle_closes_the_earlier_statement_stands(self):
        """The same terms on Mar 5: the short cycle has not closed, so Feb 20, due next."""
        versions = [
            _version(date(2025, 11, 1), 19, 27),
            _version(date(2026, 3, 1), 6, 1),
        ]

        assert close_of_statement_paid_on(versions, date(2026, 3, 5)) == date(
            2026, 2, 20,
        )

    def test_an_earlier_statement_still_falling_due_after_a_later_one_fell_due(self):
        """Due the 27th, 22 days, then the 21st, 1 day, from Jan 10: Jan 20 is due Jan 21.

        Jan 5 is not due until Jan 27.  A payment moved to Jan 23 falls between, and
        pays Jan 20, overdue and holding all of Jan 5's.
        """
        versions = [
            _version(date(2025, 11, 1), 27, 22),
            _version(date(2026, 1, 10), 21, 1),
        ]

        assert close_of_statement_paid_on(versions, date(2026, 1, 23)) == date(
            2026, 1, 20,
        )

    def test_two_statements_due_on_one_day_pay_the_later(self):
        """Due the 19th, 27 days and then 14 from Mar 1: Mar 19 pays Mar 5.

        The Feb 20 statement (Mar 19 less 27) and the Mar 5 one (Mar 19 less 14)
        both fall due Mar 19.  The later balance holds the earlier one's unpaid
        balance, so one payment answers both.  Only a change of terms does this:
        one version's due dates are each one statement's.
        """
        versions = [
            _version(date(2025, 11, 1), 19, 27),
            _version(date(2026, 3, 1), 19, 14),
        ]

        assert due_date_for(versions, date(2026, 2, 20)) == date(2026, 3, 19)
        assert due_date_for(versions, date(2026, 3, 5)) == date(2026, 3, 19)
        assert close_of_statement_paid_on(versions, date(2026, 3, 19)) == date(
            2026, 3, 5,
        )

    def test_a_day_no_statement_falls_due_pays_the_next_to_fall_due(self):
        """Due the 27th, 22 days, then the 15th, 26 days, from Jan 10: moved to Jan 26.

        Jan 5 falls due the next day and Jan 20 not until Feb 15, so it pays Jan 5.
        """
        versions = [
            _version(date(2025, 11, 1), 27, 22),
            _version(date(2026, 1, 10), 15, 26),
        ]

        assert close_of_statement_paid_on(versions, date(2026, 1, 26)) == date(
            2026, 1, 5,
        )

    def test_with_every_statement_past_due_it_pays_the_last_to_close(self):
        """Due the 27th, 22 days: Feb 1 is past Jan 27, and nothing closed since Jan 5."""
        versions = [_version(date(2025, 11, 1), 27, 22)]

        assert close_of_statement_paid_on(versions, date(2026, 2, 1)) == date(
            2026, 1, 5,
        )

    def test_a_long_cycle_reaches_back_past_the_longest_due_date(self):
        """22 days before the 27th, then 7 from Jan 21: nothing closes until Feb 20.

        Feb 19 is 45 days after the Jan 5 close, which fell due Jan 27.  No
        statement is ahead, so it pays the last to close, Jan 5.
        """
        versions = [
            _version(date(2025, 11, 1), 27, 22),
            _version(date(2026, 1, 21), 27, 7),
        ]

        assert close_of_statement_paid_on(versions, date(2026, 2, 19)) == date(
            2026, 1, 5,
        )

    def test_a_statement_falling_due_the_longest_time_after_its_close(self):
        """Due the 31st, 28 days, then the 5th, 16 days, from Jan 10: Jan 3 is due 28 on.

        Jan 3 falls due Jan 31 and Jan 20 falls due Feb 5, so Jan 31 pays Jan 3,
        at the very edge of how far back a statement can still be due.
        """
        versions = [
            _version(date(2025, 11, 1), 31, 28),
            _version(date(2026, 1, 10), 5, 16),
        ]

        assert due_date_for(versions, date(2026, 1, 3)) == date(2026, 1, 31)
        assert close_of_statement_paid_on(versions, date(2026, 1, 31)) == date(
            2026, 1, 3,
        )

    def test_an_empty_series_is_refused(self):
        """A dormant card has no statement to pay."""
        with pytest.raises(ValueError, match="no terms version"):
            close_of_statement_paid_on([], date(2026, 1, 27))


def _paid_by_brute_force(versions, day):
    """Which statement *day* pays, reading every close in the 100 days before it.

    Wider than any cycle a change of terms can cut (two months) and than any
    statement's due date can trail its close, so it cannot miss one.  It states the
    same rule over every close, so it grades the look-back and not the rule, which
    the hand cases above and the money in ``test_card_payment_dates`` grade.
    """
    closes = [
        window.closes
        for window in statement_sequence(
            versions, day - timedelta(days=100), day - timedelta(days=1),
        )
    ]
    ahead = [
        due_date_for(versions, c) for c in closes if due_date_for(versions, c) >= day
    ]
    if not ahead:
        return closes[-1]
    return max(c for c in closes if due_date_for(versions, c) <= min(ahead))


class TestTheStatementAPaymentPaysByBruteForce:
    """Every day against the brute-force reading of the same terms."""

    @pytest.mark.parametrize("due_day", range(1, 32))
    def test_every_due_day_and_number_of_days_agrees(self, due_day):
        """Every (due day, days) pair, each day of a stretch holding a short February."""
        for days in range(1, 29):
            versions = [_version(date(2025, 1, 1), due_day, days)]
            for offset in range(75):
                day = date(2026, 1, 25) + timedelta(days=offset)

                assert close_of_statement_paid_on(
                    versions, day,
                ) == _paid_by_brute_force(versions, day), (
                    due_day, days, day,
                )

    @pytest.mark.parametrize("due_day", range(1, 32))
    def test_with_one_terms_version_it_is_always_the_last_close(self, due_day):
        """Terms that never change never move the answer off the last close before it."""
        for days in range(1, 29):
            versions = [_version(date(2025, 1, 1), due_day, days)]
            for offset in range(75):
                day = date(2026, 1, 25) + timedelta(days=offset)

                assert close_of_statement_paid_on(versions, day) == last_close_before(
                    versions, day,
                ), (due_day, days, day)

    @pytest.mark.parametrize(
        ("before", "after"),
        [((19, 27), (6, 1)), ((30, 28), (2, 1)), ((28, 23), (5, 7)),
         ((14, 28), (15, 28)), ((1, 1), (31, 28)), ((27, 22), (15, 26)),
         ((31, 28), (5, 16)), ((19, 27), (19, 14))],
    )
    def test_a_change_of_due_day_and_days_agrees(self, before, after):
        """Across a change of terms, from every day around the change."""
        for changes_on in (date(2026, 1, 10), date(2026, 1, 21), date(2026, 3, 1)):
            versions = [
                _version(date(2025, 1, 1), *before),
                _version(changes_on, *after),
            ]
            for offset in range(150):
                day = date(2025, 12, 15) + timedelta(days=offset)

                assert close_of_statement_paid_on(
                    versions, day,
                ) == _paid_by_brute_force(versions, day), (
                    before, after, changes_on, day,
                )

    @pytest.mark.parametrize(
        ("before", "after"),
        [((19, 27), (6, 1)), ((30, 28), (2, 1)), ((28, 23), (5, 7)),
         ((14, 28), (15, 28)), ((19, 27), (19, 14)), ((27, 22), (15, 26))],
    )
    def test_every_due_date_leaves_no_statement_due_by_it_uncovered(self, before, after):
        """Each date the schedule yields pays the last to close of all due by that date.

        So a statement fallen due holds nothing the row does not ask for, and the row
        asks for no statement still to fall due.
        """
        versions = [
            _version(date(2025, 1, 1), *before),
            _version(date(2026, 3, 1), *after),
        ]
        schedule = DueDateSchedule.of(versions)
        days = _take_through(
            schedule.on_or_after(date(2025, 6, 1)), date(2027, 6, 1),
        )

        for day in days:
            paid = close_of_statement_paid_on(versions, day)
            due_by_then = [
                window.closes
                for window in statement_sequence(
                    versions, day - timedelta(days=100), day - timedelta(days=1),
                )
                if due_date_for(versions, window.closes) <= day
            ]

            assert paid == max(due_by_then), (before, after, day)
