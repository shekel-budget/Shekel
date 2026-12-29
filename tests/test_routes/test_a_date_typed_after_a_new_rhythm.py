"""
Shekel Budget App -- a date typed after a change of how often a bill repeats

Step#5216, its task#6405.  A change of how often a bill repeats leaves the old schedule's
unpaid bills due and starts the new one after them (**ruling#5684**).  A date typed later is
about the schedule the bill has now, so it moves that schedule's bills and none of the old
one's (**ruling#5682**).  Before, the typed date was matched against both: $50.00 bills left
from a weekly schedule were moved onto the monthly one's dates, and its $200.00 ones were
pushed later or out of the plan.

**The list is read before each save and graded against every row after it** (:func:`_typed`).

Paydays are every second Friday from Nov 28, 2025 (... Feb 6, Feb 20, Mar 6, Mar 20, Apr 3,
Apr 17 ...) to Jul 24, 2026, whose paycheck ends Aug 6.  Every figure is worked by hand from
the rulings and from the card's Decision on this task.
"""

from dataclasses import replace
from datetime import date
from decimal import Decimal

import pytest

from app.enums import RecurrenceUnitEnum
from tests._definition_edits import edit_door, save_edit
from tests._held_clock import signed_in_on
from tests._recurring_items import every_row_of, price_read_at, recurring_item, row_answering
from tests._test_helpers import rebuild_calendar
from tests.oracles.recurrence_baseline import EVERY_PERIOD, MONTHLY
from tests.test_routes._coming_dates_list import listed_by
from tests.test_routes.test_a_change_of_rhythm import _repeats, _starts
from tests.test_routes.test_a_line_re_dated import _pay
from tests.test_routes.test_the_next_due_box import _box, _refused_with

_EVERY_WEEK = replace(EVERY_PERIOD, unit=RecurrenceUnitEnum.WEEK)
_EVERY_PAYCHECK = RecurrenceUnitEnum.PERIOD
_EVERY_MONTH = RecurrenceUnitEnum.MONTH

_DEC_10 = date(2025, 12, 10)
_DEC_11 = date(2025, 12, 11)
_DEC_15 = date(2025, 12, 15)
_JAN_9 = date(2026, 1, 9)
_JAN_23 = date(2026, 1, 23)
_FEB_6 = date(2026, 2, 6)
_FEB_20 = date(2026, 2, 20)
_FEB_21 = date(2026, 2, 21)
_FEB_22 = date(2026, 2, 22)
_MAR_10 = date(2026, 3, 10)
_MAR_11 = date(2026, 3, 11)
_MAR_12 = date(2026, 3, 12)

#: The weekly bill's Fridays paid before it is made monthly, and those still due after.
_PAID = [_FEB_6, date(2026, 2, 13), _FEB_20, date(2026, 2, 27), date(2026, 3, 6)]
_LEFT = [date(2026, 3, 13), date(2026, 3, 20), date(2026, 3, 27)]

_FIFTY = Decimal("50.00")
_TWO_HUNDRED = Decimal("200.00")


@pytest.fixture(name="paydays", autouse=True)
def _paydays(seed_user):
    """Every second Friday, Nov 28, 2025 to Jul 24, 2026."""
    return rebuild_calendar(seed_user["user"].id, date(2025, 11, 28), 18, 14)


@pytest.fixture(name="kind", params=["bill", "transfer"])
def _kind(request):
    """Whose edit form the case is over."""
    return request.param


def _on(day, *months):
    """*day* of each of *months*, 2026."""
    return [date(2026, month, day) for month in months]


def _to_pay(definition, today):
    """``[(date, amount)]`` of each live unpaid row of *definition*, in date order."""
    return sorted(
        (row.occurs_on, price_read_at(row, today)) for row in every_row_of(definition).values()
        if not row.is_deleted and not row.status.is_settled
    )


def _typed(client, definition, today, **typed):
    """Save *definition*'s edit with *typed* and return what is then left to pay.

    The page's list, read first, says every date the save leaves, as far as both go: a list
    is a few lines long, and can run past the last saved paycheck.
    """
    listed = listed_by(client, definition, **typed)
    assert listed.refusal is None
    save_edit(client, definition, **typed)
    left = _to_pay(definition, today)
    shown = [one.due_after for one in listed.still_due if one.due_after < date(2026, 8, 7)]
    assert shown
    assert [day for day, _amount in left][:len(shown)] == shown
    return left


def _each(days, amount):
    """What :func:`_to_pay` says of *amount* due on each of *days*."""
    return [(day, amount) for day in days]


@pytest.fixture(name="weekly_made_monthly")
def _weekly_made_monthly(auth_client, seed_user, kind):
    """$50.00 a week, paid through Mar 6, made $200.00 a month on the 25th on Mar 10.

    Its Mar 13, 20 and 27 stay due at places 6 to 8, and Apr 25 is place 9.
    """
    bill = recurring_item(seed_user, kind, _EVERY_WEEK, _FEB_6, "50.00")
    with signed_in_on(auth_client, _MAR_10):
        for day in _PAID:
            _pay(auth_client, row_answering(bill, day))
        left = _typed(
            auth_client, bill, _MAR_10, amount="200.00", starts_on="2026-02-25",
            **_repeats(_EVERY_MONTH),
        )
        assert left == _each(_LEFT, _FIFTY) + _each(_on(25, 4, 5, 6, 7), _TWO_HUNDRED)
        assert _starts(bill) == (date(2026, 4, 25), 9)
    return bill


class TestTheOldBillsStay:
    """The date typed moves the schedule the bill has now, and none left from the old one."""

    @pytest.mark.parametrize("typed, moved", [
        # Gone by: "the 17th", so April's moves to Apr 17.
        ("2026-02-17", _on(17, 4, 5, 6, 7)),
        # Gone by, in the month of the bills that stay: "the 5th", so Apr 5.
        ("2026-03-05", _on(5, 4, 5, 6, 7, 8)),
        # Ahead: one is due that day, and it is the first monthly one, a month early.
        ("2026-03-17", _on(17, 3, 4, 5, 6, 7)),
        # Ahead, in April: right before this task too.
        ("2026-04-17", _on(17, 4, 5, 6, 7)),
    ])
    def test_a_weekly_bill_made_monthly(
        self, auth_client, weekly_made_monthly, typed, moved,
    ):
        """$50.00 on Mar 13, 20 and 27 stay, and every $200.00 moves to the day typed.

        Feb 17 typed: 3 x 50 + 4 x 200 = $950.00 planned before and after.  It left $150.00.
        """
        april = row_answering(weekly_made_monthly, date(2026, 4, 25)).id
        with signed_in_on(auth_client, _MAR_11):
            left = _typed(auth_client, weekly_made_monthly, _MAR_11, starts_on=typed)

            assert left == sorted(_each(_LEFT, _FIFTY) + _each(moved, _TWO_HUNDRED))
            assert row_answering(weekly_made_monthly, moved[0]).id == april

    def test_every_paycheck_made_monthly(self, auth_client, seed_user, kind):
        """$100.00 paid Feb 6 and 20, made $200.00 on the 25th; "the 10th" is Mar 10 on.

        Matched against February's paid ones it started at place 1, and March was skipped.
        """
        bill = recurring_item(seed_user, kind, EVERY_PERIOD, _FEB_6, "100.00")
        with signed_in_on(auth_client, _FEB_21):
            for day in (_FEB_6, _FEB_20):
                _pay(auth_client, row_answering(bill, day))
            _typed(
                auth_client, bill, _FEB_21, amount="200.00", starts_on="2026-01-25",
                **_repeats(_EVERY_MONTH),
            )
        with signed_in_on(auth_client, _FEB_22):
            left = _typed(auth_client, bill, _FEB_22, starts_on="2026-02-10")

            assert left == _each(_on(10, 3, 4, 5, 6, 7), _TWO_HUNDRED)

    def test_rent_made_every_paycheck(self, auth_client, seed_user, kind):
        """$1,200.00 due Dec 15 stays when Dec 5 is typed: a payday has no day to set.

        $600.00 still starts Jan 9.  Through Jan 23: 1,200 + 600 + 600 = $2,400.00.  It left
        $1,200.00 on Dec 12 and $600.00 on Dec 26, Jan 9 and Jan 23: $3,000.00.
        """
        rent = recurring_item(seed_user, kind, MONTHLY, _DEC_15, "1200.00")
        with signed_in_on(auth_client, _DEC_10):
            before = _typed(
                auth_client, rent, _DEC_10, amount="600.00", **_repeats(_EVERY_PAYCHECK),
            )
        with signed_in_on(auth_client, _DEC_11):
            left = _typed(auth_client, rent, _DEC_11, starts_on="2025-12-05")

            assert left == before
            assert left[:3] == [
                (_DEC_15, Decimal("1200.00")), (_JAN_9, Decimal("600.00")),
                (_JAN_23, Decimal("600.00")),
            ]


class TestASaveAfterThat:
    """The edit after the edit leaves the old bills where they are too."""

    def test_a_third_date_typed(self, auth_client, weekly_made_monthly):
        """The 17th on Mar 11, then Apr 20 on Mar 12: April's moves, and the rest follow it."""
        with signed_in_on(auth_client, _MAR_11):
            _typed(auth_client, weekly_made_monthly, _MAR_11, starts_on="2026-02-17")
        with signed_in_on(auth_client, _MAR_12):
            left = _typed(
                auth_client, weekly_made_monthly, _MAR_12, starts_on="2026-04-20",
            )

            assert left == _each(_LEFT, _FIFTY) + _each(
                _on(20, 4, 5, 6, 7), _TWO_HUNDRED,
            )

    def test_a_day_gone_by_after_a_later_month_was_typed(
        self, auth_client, weekly_made_monthly,
    ):
        """May 20 on Mar 11 keeps Apr 25; then "the 5th" on Mar 12 moves April's to Apr 5.

        The schedule's dates begin at May's by then, and April's is still one of its bills.
        """
        with signed_in_on(auth_client, _MAR_11):
            left = _typed(
                auth_client, weekly_made_monthly, _MAR_11, starts_on="2026-05-20",
            )
            assert left == _each(_LEFT, _FIFTY) + _each(
                [date(2026, 4, 25), *_on(20, 5, 6, 7)], _TWO_HUNDRED,
            )
        with signed_in_on(auth_client, _MAR_12):
            left = _typed(
                auth_client, weekly_made_monthly, _MAR_12, starts_on="2026-03-05",
            )

            assert left == _each(_LEFT, _FIFTY) + _each(
                _on(5, 4, 5, 6, 7, 8), _TWO_HUNDRED,
            )

    def test_a_day_gone_by_that_an_old_one_has(self, auth_client, weekly_made_monthly):
        """Mar 25 typed, then "the 20th" on Mar 12: $200.00 and the old $50.00 on Mar 20.

        Both are owed.  Mar 20 typed ahead is refused, since a day already taken is likelier a
        slip; a date gone by names no such day (task#6413's Decision).
        """
        with signed_in_on(auth_client, _MAR_11):
            _typed(auth_client, weekly_made_monthly, _MAR_11, starts_on="2026-03-25")
        with signed_in_on(auth_client, _MAR_12):
            left = _typed(
                auth_client, weekly_made_monthly, _MAR_12, starts_on="2026-02-20",
            )

            assert left == sorted(
                _each(_LEFT, _FIFTY) + _each(_on(20, 3, 4, 5, 6, 7), _TWO_HUNDRED),
            )

    def test_a_rename_an_archive_and_an_unarchive(self, auth_client, weekly_made_monthly):
        """None of the three states a date, so none moves one."""
        with signed_in_on(auth_client, _MAR_11):
            before = _typed(
                auth_client, weekly_made_monthly, _MAR_11, starts_on="2026-02-17",
            )
            starts = _starts(weekly_made_monthly)

            save_edit(auth_client, weekly_made_monthly, name="Lessons")
            for act in ("archive", "unarchive"):
                url = edit_door(weekly_made_monthly)
                assert auth_client.post(f"{url}/{act}").status_code == 302

            assert _to_pay(weekly_made_monthly, _MAR_11) == before
            assert _starts(weekly_made_monthly) == starts

    def test_the_first_of_the_new_ones_moved_then_a_day_gone_by(
        self, auth_client, seed_user, kind,
    ):
        """Monthly from Feb 25: Apr 20 on Feb 16, then "the 10th" on it.  One is due a month.

        Apr 20 is April's, so the dates start at the third.  Mar 10 is then March's, and the
        10th from there: the start goes back to the second.  A schedule never re-dated below
        its start would leave Mar 25 and Mar 10 both due, $100.00 too much.
        """
        bill = recurring_item(seed_user, kind, MONTHLY, date(2026, 2, 25), "100.00")
        with signed_in_on(auth_client, date(2026, 2, 16)):
            _typed(auth_client, bill, date(2026, 2, 16), starts_on="2026-04-20")
            left = _typed(auth_client, bill, date(2026, 2, 16), starts_on="2026-03-10")

            assert left == _each(
                [date(2026, 2, 25), *_on(10, 3, 4, 5, 6, 7)], Decimal("100.00"),
            )


class TestTheBoxIsAboutTheScheduleThereIs:
    """It opens on the new schedule's next one, says so, and refuses a day an old one has."""

    def test_what_it_opens_on(self, auth_client, weekly_made_monthly):
        """Apr 25, the first $200.00, not Mar 13; and the sentence says where the others are."""
        with signed_in_on(auth_client, _MAR_11):
            assert _box(auth_client, weekly_made_monthly) == ("2026-04-25", "9")
            page = " ".join(auth_client.get(
                f"{edit_door(weekly_made_monthly)}/edit",
            ).data.decode().split())

            assert "The next one on this schedule. Ones from how it repeated before" in page
            assert "The next one still to be paid." not in page

    def test_the_old_ones_paid(self, auth_client, weekly_made_monthly):
        """With none of them left the sentence is every other bill's."""
        with signed_in_on(auth_client, _MAR_11):
            for day in _LEFT:
                _pay(auth_client, row_answering(weekly_made_monthly, day))
            page = auth_client.get(f"{edit_door(weekly_made_monthly)}/edit").data.decode()

            assert "The next one still to be paid." in page
            assert "Ones from how it repeated before" not in page

    def test_nothing_more_of_the_new_ones(self, auth_client, weekly_made_monthly):
        """It stops on Apr 30 and Apr 25 is paid: a blank box, and the old ones still named."""
        with signed_in_on(auth_client, _MAR_11):
            save_edit(
                auth_client, weekly_made_monthly,
                recurrence_end_mode="on_date", end_date="2026-04-30",
            )
            _pay(auth_client, row_answering(weekly_made_monthly, date(2026, 4, 25)))

            assert _box(auth_client, weekly_made_monthly)[0] in (None, "")
            page = " ".join(auth_client.get(
                f"{edit_door(weekly_made_monthly)}/edit",
            ).data.decode().split())
            assert "Nothing more is due on this schedule. Ones from how it" in page
            assert _to_pay(weekly_made_monthly, _MAR_11) == _each(_LEFT, _FIFTY)

    def test_a_day_an_old_one_has(self, auth_client, weekly_made_monthly):
        """Mar 20 typed: $50.00 is due that day already, so $200.00 is not put there too."""
        with signed_in_on(auth_client, _MAR_11):
            listed = listed_by(auth_client, weekly_made_monthly, starts_on="2026-03-20")
            assert "There is already one of these on Mar 20, 2026" in listed.refusal

            _refused_with(
                auth_client, weekly_made_monthly,
                "There is already one of these on Mar 20, 2026", starts_on="2026-03-20",
            )
            assert _starts(weekly_made_monthly) == (date(2026, 4, 25), 9)

    def test_the_list_is_in_date_order(self, auth_client, weekly_made_monthly):
        """Mar 17 typed: $200.00 that day is listed between $50.00 on Mar 13 and on Mar 20."""
        with signed_in_on(auth_client, _MAR_11):
            listed = listed_by(auth_client, weekly_made_monthly, starts_on="2026-03-17")

            assert [one.due_after for one in listed.dates][:5] == [
                date(2026, 3, 13), date(2026, 3, 17), date(2026, 3, 20),
                date(2026, 3, 27), date(2026, 4, 17),
            ]

    def test_an_old_one_is_no_pick(self, auth_client, weekly_made_monthly):
        """Apr 20 typed: only Apr 25's could take it, and a stale pick of Mar 13's is refused."""
        with signed_in_on(auth_client, _MAR_11):
            listed = listed_by(auth_client, weekly_made_monthly, starts_on="2026-04-20")
            assert (listed.marked, listed.dots) == ([9], [9])

            _refused_with(
                auth_client, weekly_made_monthly,
                "The one you picked can't be the one due Apr 20, 2026",
                starts_on="2026-04-20", next_due_taken_by="6",
            )

    def test_an_end_among_the_old_ones(self, auth_client, weekly_made_monthly):
        """"Stop on Mar 22": $50.00 on Mar 13 and 20 are left, each listed once."""
        with signed_in_on(auth_client, _MAR_11):
            left = _typed(
                auth_client, weekly_made_monthly, _MAR_11,
                recurrence_end_mode="on_date", end_date="2026-03-22",
            )

            assert left == _each(_LEFT[:2], _FIFTY)


class TestASecondChangeOfHowOften:
    """It ends the schedule there is, and leaves every bill of the one before that due."""

    def test_the_first_ones_rent_is_still_owed(self, auth_client, seed_user, kind):
        """$1,200.00 due Dec 15, made $600.00 a paycheck, then every 2 paychecks a day later.

        Dec 15's covers December both times.  The second change deleted it, and began the
        $600.00 on Dec 26.
        """
        rent = recurring_item(seed_user, kind, MONTHLY, _DEC_15, "1200.00")
        with signed_in_on(auth_client, _DEC_10):
            _typed(
                auth_client, rent, _DEC_10, amount="600.00", **_repeats(_EVERY_PAYCHECK),
            )
        with signed_in_on(auth_client, _DEC_11):
            left = _typed(auth_client, rent, _DEC_11, **_repeats(_EVERY_PAYCHECK, 2))

            assert left[:3] == [
                (_DEC_15, Decimal("1200.00")), (_JAN_9, Decimal("600.00")),
                (_FEB_6, Decimal("600.00")),
            ]

    def test_the_date_it_takes_its_day_from(self, auth_client, weekly_made_monthly):
        """Every 2 months, the date left alone: the 25th, not Mar 13's day."""
        with signed_in_on(auth_client, _MAR_11):
            left = _typed(
                auth_client, weekly_made_monthly, _MAR_11, **_repeats(_EVERY_MONTH, 2),
            )

            assert left == _each(_LEFT, _FIFTY) + _each(_on(25, 4, 6), _TWO_HUNDRED)

    def test_every_twelve_months_is_every_year(self, auth_client, seed_user, kind):
        """A yearly $1,200.00 saved as "every 12 months" goes on as it was, at one price series.

        It counted as another schedule, and opened a second series of prices.
        """
        yearly = recurring_item(
            seed_user, kind, replace(MONTHLY, unit=RecurrenceUnitEnum.YEAR),
            date(2026, 3, 15), "1200.00",
        )
        with signed_in_on(auth_client, _FEB_21):
            left = _typed(
                auth_client, yearly, _FEB_21, amount="1300.00", **_repeats(_EVERY_MONTH, 12),
            )

            assert left == [(date(2026, 3, 15), Decimal("1300.00"))]
            assert _starts(yearly) == (date(2026, 3, 15), 1)
            assert {version.series_number for version in yearly.amount_versions} == {1}
