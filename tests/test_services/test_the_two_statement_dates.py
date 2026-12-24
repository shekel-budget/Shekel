"""
Shekel Budget App -- two dates copied off a card statement, and the two facts they say

step#6149, developer **ruling#6321**: the Card terms form asks for the last day
of the billing cycle and the payment due date off one statement, never a count
of days.  :func:`~app.services.card_statement.terms_printed_on` turns the two
into the due day and the days from the close to it, and
:func:`~app.services.card_statement.statement_to_copy` turns a version back into
two dates for an edit.  What is pinned:

* the developer's three statements each say the 7th and 25 days (dates only);
* the way back gives dates that say exactly the version's facts, for every due
  day and every number of days, from every month of a leap and a plain year, so
  saving an untouched edit changes nothing (Decisions 5 and 6);
* a due date on the last day of a month shorter than 31 days is refused, and a
  31st, or a 28th in a leap February, is not (Decision 6);
* dates that are not one statement's are refused by the days between them, 1 to
  28, whichever wrong date was copied (Decision 8), each in words that say which
  date to look for.

Pure: the versions are plain namespaces, as the module's own tests build them.
"""

from datetime import date, timedelta
from types import SimpleNamespace

import pytest

from app.exceptions import StatementDatesRefused
from app.services.card_statement import (
    StatementDates,
    next_statement,
    statement_to_copy,
    terms_printed_on,
)


def _version(effective_date, due_day, days):
    """A stand-in terms version: the attributes the statement's dates read."""
    return SimpleNamespace(
        effective_date=effective_date,
        payment_due_day=due_day,
        days_from_close_to_due=days,
    )


class TestWhatTheTwoDatesSay:
    """The due day is the due date's, the days the difference."""

    @pytest.mark.parametrize(
        ("closes", "due"),
        [
            (date(2026, 2, 10), date(2026, 3, 7)),
            (date(2026, 7, 13), date(2026, 8, 7)),
            (date(2026, 12, 13), date(2027, 1, 7)),
        ],
        ids=["feb", "jul", "dec"],
    )
    def test_each_of_his_statements_says_the_7th_and_25_days(self, closes, due):
        """Feb 10 to Mar 7: 18 days left of February and 7 of March, 25.

        Jul 13 to Aug 7 and Dec 13 to Jan 7: 18 days left of a 31-day month and
        7 of the next, 25.  So any one statement of the year gives one answer.
        """
        assert terms_printed_on(closes, due) == {
            "payment_due_day": 7, "days_from_close_to_due": 25,
        }

    def test_a_31st_is_the_31st(self):
        """Mar 31 is the last day of March, and only a due day of 31 falls on it."""
        assert terms_printed_on(date(2026, 3, 6), date(2026, 3, 31)) == {
            "payment_due_day": 31, "days_from_close_to_due": 25,
        }

    def test_the_28th_of_a_leap_february_is_the_28th(self):
        """Feb 28, 2028 is not that February's last day, so it says the 28th."""
        assert terms_printed_on(date(2028, 2, 3), date(2028, 2, 28)) == {
            "payment_due_day": 28, "days_from_close_to_due": 25,
        }

    @pytest.mark.parametrize(
        ("closes", "days"), [(date(2027, 1, 6), 1), (date(2026, 12, 10), 28)],
    )
    def test_the_fewest_and_the_most_days_are_taken(self, closes, days):
        """Jan 7, 2027 less 1 day is Jan 6, and less 28 is Dec 10."""
        assert terms_printed_on(closes, date(2027, 1, 7)) == {
            "payment_due_day": 7, "days_from_close_to_due": days,
        }


def _refusal(closes, due):
    """The refusal of two dates: the control it names and its sentence."""
    with pytest.raises(StatementDatesRefused) as refused:
        terms_printed_on(closes, due)
    return refused.value.field, str(refused.value)


class TestDatesThatAreNotOneStatements:
    """Decision 8: refused by the days between them, on the closing date's control."""

    @pytest.mark.parametrize(
        ("closes", "days"),
        [
            # The cycle's FIRST day: 17 days of November, 31 of December, 7: 55.
            (date(2026, 11, 13), 55),
            # The year before: 365 more than the right date's 25.
            (date(2025, 12, 13), 390),
            # One day past the most: Dec 9 to Jan 7.
            (date(2026, 12, 9), 29),
        ],
        ids=["first-day", "last-year", "29-days"],
    )
    def test_a_date_too_early_says_to_copy_the_second(self, closes, days):
        """More than 28 days before the due date."""
        field, sentence = _refusal(closes, date(2027, 1, 7))
        assert field == "statement_closes_on"
        assert sentence == (
            f"The last day of the billing cycle, "
            f"{closes.strftime('%b %-d, %Y')}, is {days} days before the "
            f"payment due date, Jan 7, 2027, and it can be at most 28. If your "
            f"statement shows \"Nov 13 - Dec 13\", copy the second date, not "
            f"the first, and check the year on both dates."
        )

    @pytest.mark.parametrize(
        "closes",
        [date(2027, 1, 13), date(2027, 12, 13), date(2027, 1, 7)],
        ids=["next-closing-date", "next-year", "same-day"],
    )
    def test_a_date_not_before_the_due_date_says_to_copy_the_second(self, closes):
        """The upcoming closing date, a year too late, and the due date itself."""
        field, sentence = _refusal(closes, date(2027, 1, 7))
        assert field == "statement_closes_on"
        assert sentence == (
            f"The last day of the billing cycle, "
            f"{closes.strftime('%b %-d, %Y')}, has to be before the payment "
            f"due date, Jan 7, 2027. If your statement shows "
            f"\"Nov 13 - Dec 13\", copy the second date, not the next closing "
            f"date, and check the year on both dates."
        )


class TestADueDateThatCouldMeanTwoDays:
    """Decision 6: the last day of a month shorter than 31 days, on the due date's control."""

    @pytest.mark.parametrize(
        "due",
        [date(2026, 2, 28), date(2028, 2, 29), date(2026, 4, 30),
         date(2026, 6, 30), date(2026, 9, 30), date(2026, 11, 30)],
    )
    def test_it_is_refused_with_the_way_out(self, due):
        """Each says its own day and to copy a neighbouring statement instead."""
        field, sentence = _refusal(due - timedelta(days=25), due)
        assert field == "payment_due_on"
        assert sentence == (
            f"{due.strftime('%b %-d, %Y')} is the last day of its month, so it "
            f"doesn't show whether your payments are due on day {due.day} or "
            f"on the last day of every month. Copy both dates from the "
            f"statement before or after this one instead."
        )

    @pytest.mark.parametrize("due_day", (28, 29, 30, 31))
    @pytest.mark.parametrize("month", (2, 4, 6, 9, 11))
    def test_the_way_out_is_never_refused_in_turn(self, due_day, month):
        """The statements before and after a short month's are due in 31-day months."""
        for beside in (month - 1, month + 1):
            due = date(2026, beside, due_day)
            said = terms_printed_on(due - timedelta(days=25), due)
            assert said["payment_due_day"] == due_day


class TestTheWayBack:
    """What an edit's two boxes show."""

    def test_the_latest_statement_closed_fills_the_form(self):
        """Due the 7th, 25 days, on Dec 23, 2026: the statement that closed Dec 13."""
        version = _version(date(2026, 1, 1), 7, 25)
        assert statement_to_copy(
            [version], version, date(2026, 12, 23),
        ) == StatementDates(closes=date(2026, 12, 13), due=date(2027, 1, 7))

    def test_on_a_closing_day_it_is_the_one_before(self):
        """Dec 13 itself: that statement is still open, so Nov 12's, due Dec 7."""
        version = _version(date(2026, 1, 1), 7, 25)
        assert statement_to_copy(
            [version], version, date(2026, 12, 13),
        ) == StatementDates(closes=date(2026, 11, 12), due=date(2026, 12, 7))

    def test_a_due_date_in_doubt_is_passed_over(self):
        """Due the 31st, 25 days, on Apr 10: Apr 30 could mean two days, so Mar 31's.

        The latest close is Apr 5 (Apr 30 less 25) and its due date is April's
        last day; the statement before closed Mar 6 and is due Mar 31.
        """
        version = _version(date(2026, 1, 1), 31, 25)
        assert statement_to_copy(
            [version], version, date(2026, 4, 10),
        ) == StatementDates(closes=date(2026, 3, 6), due=date(2026, 3, 31))

    def test_a_replaced_version_shows_its_own_last_statement(self):
        """Due the 7th until Jun 1, the 27th since: its last was May 13's, due Jun 7.

        May 13 is Jun 7 less 25, the last close before Jun 1.  Read in December,
        never a statement of December's.
        """
        old = _version(date(2026, 1, 1), 7, 25)
        new = _version(date(2026, 6, 1), 27, 22)
        assert statement_to_copy(
            [old, new], old, date(2026, 12, 23),
        ) == StatementDates(closes=date(2026, 5, 13), due=date(2026, 6, 7))
        assert statement_to_copy(
            [old, new], new, date(2026, 12, 23),
        ) == StatementDates(closes=date(2026, 12, 5), due=date(2026, 12, 27))

    def test_starting_terms_a_change_replaced_show_their_own_last_statement(self):
        """No date, due the 7th until Jun 1: May 13's, due Jun 7, as a dated version's would be."""
        starting = _version(None, 7, 25)
        change = _version(date(2026, 6, 1), 27, 22)
        assert statement_to_copy(
            [change, starting], starting, date(2026, 12, 23),
        ) == StatementDates(closes=date(2026, 5, 13), due=date(2026, 6, 7))

    def test_a_version_with_no_statement_yet_still_has_two_dates(self):
        """Terms from Dec 20, read Dec 23: the dates they say, held flat backwards."""
        old = _version(date(2026, 1, 1), 27, 22)
        new = _version(date(2026, 12, 20), 7, 25)
        assert statement_to_copy(
            [old, new], new, date(2026, 12, 23),
        ) == StatementDates(closes=date(2026, 12, 13), due=date(2027, 1, 7))

    @pytest.mark.parametrize("due_day", range(1, 32))
    def test_every_version_comes_back_as_itself(self, due_day):
        """All 28 numbers of days, asked on the 1st and 15th of two years' months."""
        asked = [
            date(year, month, day)
            for year in (2027, 2028) for month in range(1, 13) for day in (1, 15)
        ]
        for days in range(1, 29):
            version = _version(date(2026, 1, 1), due_day, days)
            for today in asked:
                shown = statement_to_copy([version], version, today)
                assert shown.closes < today
                assert terms_printed_on(shown.closes, shown.due) == {
                    "payment_due_day": due_day, "days_from_close_to_due": days,
                }, (days, today)


class TestTheNextStatement:
    """When the open statement closes and falls due, to check against a printed one."""

    def test_it_is_the_one_his_december_statement_prints_as_upcoming(self):
        """Dec 23, 2026: closes Jan 13, 2027 and is due Feb 7, as ruling#6321 says."""
        version = _version(date(2026, 1, 1), 7, 25)
        assert next_statement([version], date(2026, 12, 23)) == StatementDates(
            closes=date(2027, 1, 13), due=date(2027, 2, 7),
        )

    def test_on_a_closing_day_it_is_that_days(self):
        """Dec 13 closes at its end, so it is still the open statement."""
        version = _version(date(2026, 1, 1), 7, 25)
        assert next_statement([version], date(2026, 12, 13)) == StatementDates(
            closes=date(2026, 12, 13), due=date(2027, 1, 7),
        )

    def test_a_change_of_terms_to_come_dates_the_statement_it_closes(self):
        """Due the 27th, 22 days, from Jan 1, 2027: the open one closes Jan 5.

        Jan 13 would have been the old terms' close; the new version is in force
        by then, and its first close is Jan 5 (Jan 27 less 22).
        """
        versions = [
            _version(date(2026, 1, 1), 7, 25), _version(date(2027, 1, 1), 27, 22),
        ]
        assert next_statement(versions, date(2026, 12, 23)) == StatementDates(
            closes=date(2027, 1, 5), due=date(2027, 1, 27),
        )
