"""
Shekel Budget App -- a date already past, typed as "Next due", changes the day and no month

Step#5216, its task#6413.  A date gone by states the day alone (**ruling#5860**), but the save
matched it to a bill as it does a date ahead, so it stated a month too: $50.00 put off to Apr 1,
with "Mar 10" typed on Mar 15, was due Apr 1 and Apr 10, and $80.00 every 2 months, next due
Apr 1, went to May 5.  Now each bill to come moves to that day in its own month, and none is
added, dropped or billed twice (**ruling#5204**, **ruling#5682**).

A repeat on paydays, or on a card's due dates, has no day of its own to change, and says so.  A
date typed in the paycheck already open has not passed, though its payday has: it is due on the
next one.

**The list is read before each save and graded against every row after it** (:func:`_typed`).

Paydays are every second Friday from Nov 28, 2025 (... Jan 9, Jan 23, Feb 6, Feb 20, Mar 6,
Mar 20 ...) to Jul 24, 2026, whose paycheck ends Aug 6.  Every figure is worked by hand.
"""

import html
from dataclasses import replace
from datetime import date
from decimal import Decimal

import pytest

from app.enums import PeriodPlacementEnum, RecurrenceUnitEnum
from app.extensions import db
from app.models.pay_period import PayPeriod
from tests._test_helpers import rebuild_calendar
from tests.oracles.recurrence_baseline import ANNUAL, EVERY_PERIOD, MONTHLY
from tests.test_routes._coming_dates_list import listed_by
from tests.test_routes.test_a_change_of_rhythm import _made, _repeats, _starts
from tests.test_routes.test_a_date_typed_after_a_new_rhythm import (
    _each,
    _on,
    _to_pay,
    _typed,
)
from tests.test_routes.test_a_line_re_dated import (
    _paid_from_books_opened_on,
    _pay,
    _rows,
)
from tests.test_routes.test_a_terms_change_moves_the_payments import _card_with_payment
from tests.test_routes.test_an_answer_takes_the_whole_edit import _delete
from tests.test_routes.test_an_edit_keeps_a_leftover_row import _saved
from tests.test_routes.test_an_end_before_the_current_dates import _NEVER, _ends
from tests.test_routes.test_card_repeating_row_dated_when_it_came_on import _later
from tests.test_routes.test_card_repeating_row_moved import (
    _bill,
    _move,
    _row_of,
    _save,
)
from tests.test_routes.test_the_next_due_box import _refused_with
from tests.test_services.test_card_payment_price import _card

_EVERY_WEEK = replace(EVERY_PERIOD, unit=RecurrenceUnitEnum.WEEK)
#: Funded by the first payday on or after the day it is due.
_FROM_THE_NEXT_PAYDAY = replace(
    MONTHLY, placement=PeriodPlacementEnum.PERIOD_STARTING_ON_OR_AFTER,
)

_JAN_1 = date(2026, 1, 1)
_JAN_5 = date(2026, 1, 5)
_JAN_20 = date(2026, 1, 20)
_JAN_23 = date(2026, 1, 23)
_JAN_25 = date(2026, 1, 25)
_JAN_30 = date(2026, 1, 30)
_FEB_1 = date(2026, 2, 1)
_FEB_3 = date(2026, 2, 3)
_FEB_6 = date(2026, 2, 6)
_FEB_10 = date(2026, 2, 10)
_FEB_16 = date(2026, 2, 16)
_FEB_20 = date(2026, 2, 20)
_FEB_21 = date(2026, 2, 21)
_FEB_25 = date(2026, 2, 25)
_MAR_10 = date(2026, 3, 10)
_MAR_15 = date(2026, 3, 15)
_MAR_25 = date(2026, 3, 25)
_APR_10 = date(2026, 4, 10)

_FIFTY = Decimal("50.00")
_HUNDRED = Decimal("100.00")

_DAY_ALONE = "has already passed, so it only sets which day this repeats on."


@pytest.fixture(name="paydays", autouse=True)
def _paydays(seed_user):
    """Every second Friday, Nov 28, 2025 to Jul 24, 2026."""
    return rebuild_calendar(seed_user["user"].id, date(2025, 11, 28), 18, 14)


@pytest.fixture(name="kind", params=["bill", "transfer"])
def _kind(request):
    """Whose edit form the case is over."""
    return request.param


@pytest.fixture(name="paid_once")
def _paid_once(auth_client, seed_user, kind):
    """Make a $100.00 *kind* at a cadence from its first date, which is paid; while signed in."""
    def made(cadence, first):
        bill = _made(seed_user, kind, cadence, first, "100.00")
        _pay(auth_client, _row_of(bill, first))
        return bill
    return made


class TestEachBillKeepsItsMonth:
    """The day typed, in the month each bill to come already has."""

    def test_one_put_off_two_months(self, auth_client, seed_user, kind):
        """$50.00 put off from Feb 1 to Apr 1, then "the 10th" on Mar 15: April once, Apr 10.

        Through April: $50.00, where Apr 1 and Apr 10 made it $100.00.
        """
        gym = _made(seed_user, kind, MONTHLY, _JAN_1, "50.00")
        with _later(auth_client, _JAN_20):
            _pay(auth_client, _row_of(gym, _JAN_1))
            assert _typed(
                auth_client, gym, _JAN_20, starts_on="2026-04-01", next_due_taken_by="2",
            ) == _each(_on(1, 4, 5, 6, 7, 8), _FIFTY)
        with _later(auth_client, _MAR_15):
            assert listed_by(auth_client, gym, starts_on="2026-03-10").title == (
                f"Mar 10, 2026 {_DAY_ALONE}"
            )

            left = _typed(auth_client, gym, _MAR_15, starts_on="2026-03-10")

            assert left == _each(_on(10, 4, 5, 6, 7), _FIFTY)
            assert _starts(gym) == (_APR_10, 2)

    @pytest.mark.parametrize("months, due", [
        (2, _on(5, 4, 6, 8)), (3, _on(5, 5, 8)), (6, _on(5, 8)),
    ])
    def test_every_few_months(self, auth_client, paid_once, months, due):
        """Feb 1's paid and "Mar 5" typed on Mar 10: the 5th of the months it already has.

        Every 2 months it was May 5 and Jul 5, with Apr 1 left where it was.
        """
        with _later(auth_client, _MAR_10):
            bill = paid_once(replace(MONTHLY, interval_n=months), _FEB_1)

            assert _typed(
                auth_client, bill, _MAR_10, starts_on="2026-03-05",
            ) == _each(due, _HUNDRED)

    def test_a_yearly_one_keeps_its_year(self, auth_client, paid_once):
        """Paid Jan 1, 2026 and "Feb 1, 2026" typed on Feb 3: due Feb 1, 2027."""
        with _later(auth_client, _FEB_3):
            dues = paid_once(ANNUAL, _JAN_1)

            listed = listed_by(auth_client, dues, starts_on="2026-02-01")
            _saved(auth_client, dues, starts_on="2026-02-01")

            assert [one.due_after for one in listed.dates[:2]] == [
                date(2027, 2, 1), date(2028, 2, 1),
            ]
            assert _to_pay(dues, _FEB_3) == []
            assert _starts(dues) == (_FEB_1, 1)

    def test_a_yearly_one_over_new_year(self, auth_client, seed_user, kind):
        """Due Jan 5, 2026 and "Dec 20" typed on Dec 28: it stays, and the next is Dec 20.

        Its new day is the one 16 days before it, not the one 349 days after.
        """
        dues = _made(seed_user, kind, ANNUAL, _JAN_5, "100.00")
        today = date(2025, 12, 28)
        with _later(auth_client, today):
            listed = listed_by(auth_client, dues, starts_on="2025-12-20")
            _saved(auth_client, dues, starts_on="2025-12-20")

            assert [one.due_after for one in listed.dates[:2]] == [
                _JAN_5, date(2026, 12, 20),
            ]
            assert _to_pay(dues, today) == [(_JAN_5, _HUNDRED)]

    @pytest.mark.parametrize("weeks, typed, due", [
        # Fridays; the nearest Monday to each is three days after it.
        (1, "2026-02-09", [date(2026, 2, 16), date(2026, 2, 23), date(2026, 3, 2)]),
        (2, "2026-02-09", [date(2026, 2, 23), date(2026, 3, 9), date(2026, 3, 23)]),
        # The nearest Wednesday is two days before it, whichever week it was typed in.
        (1, "2026-02-04", [date(2026, 2, 11), date(2026, 2, 18), date(2026, 2, 25)]),
        (2, "2026-01-28", [date(2026, 2, 18), date(2026, 3, 4), date(2026, 3, 18)]),
    ])
    def test_by_the_week(self, auth_client, paid_once, weeks, typed, due):
        """Fridays from Feb 6, which is paid, and another weekday typed on Feb 10."""
        with _later(auth_client, _FEB_10):
            bill = paid_once(replace(_EVERY_WEEK, interval_n=weeks), _FEB_6)

            left = _typed(auth_client, bill, _FEB_10, starts_on=typed)

            assert left[:3] == _each(due, _HUNDRED)

    def test_the_31st(self, auth_client, paid_once):
        """"Jan 31" typed on Feb 3 for a bill on the 5th: each month's last day."""
        with _later(auth_client, _FEB_3):
            bill = paid_once(MONTHLY, _JAN_5)

            left = _typed(auth_client, bill, _FEB_3, starts_on="2026-01-31")

            assert left == _each([
                date(2026, 2, 28), date(2026, 3, 31), date(2026, 4, 30),
                date(2026, 5, 31), date(2026, 6, 30), date(2026, 7, 31),
            ], _HUNDRED)

    def test_the_31st_of_dates_that_begin_in_february(self, auth_client, seed_user, kind):
        """Nothing paid and due first on Feb 5: Feb 28 keeps meaning the 31st, so Mar 31."""
        bill = _made(seed_user, kind, MONTHLY, date(2026, 2, 5), "100.00")
        with _later(auth_client, _FEB_3):
            left = _typed(auth_client, bill, _FEB_3, starts_on="2026-01-31")

            assert left[:3] == _each([
                date(2026, 2, 28), date(2026, 3, 31), date(2026, 4, 30),
            ], _HUNDRED)
            assert _starts(bill) == (date(2026, 2, 28), 1)

    def test_the_31st_past_two_months_the_books_held(self, auth_client, seed_user, kind):
        """Feb 5 and Mar 5 are in books opened Mar 8: "Jan 31" on Mar 10 is Apr 30 on.

        Counted from Feb 28 without the 31st it means, it would be Apr 28.
        """
        bill = _paid_from_books_opened_on(
            seed_user, kind, date(2026, 3, 8), date(2026, 2, 5),
        )
        with _later(auth_client, _MAR_10):
            assert _to_pay(bill, _MAR_10)[0] == (date(2026, 4, 5), _HUNDRED)

            assert _typed(auth_client, bill, _MAR_10, starts_on="2026-01-31") == _each([
                date(2026, 4, 30), date(2026, 5, 31), date(2026, 6, 30), date(2026, 7, 31),
            ], _HUNDRED)

    def test_the_third_tuesday(self, auth_client, paid_once):
        """Jan 20 read as "the third Tuesday" on Feb 16: Feb 5's goes to Feb 17, still ahead."""
        with _later(auth_client, _FEB_16):
            bill = paid_once(MONTHLY, _JAN_5)

            left = _typed(
                auth_client, bill, _FEB_16, starts_on="2026-01-20", repeats_on="from_start",
            )

            assert left == _each([
                date(2026, 2, 17), date(2026, 3, 17), date(2026, 4, 21),
                date(2026, 5, 19), date(2026, 6, 16), date(2026, 7, 21),
            ], _HUNDRED)


class TestNoBillIsAdded:
    """A place whose month nobody owes is not planned on its new day."""

    @pytest.mark.parametrize("books, typed", [
        # Jan 5 and Feb 5 are in the books; Feb 10, after they opened, was planned.
        ((date(2026, 2, 8), _JAN_5), _FEB_10),
        # Due the very day they opened, today: the 28th would be planned in February.
        ((_FEB_16, _FEB_16), date(2026, 1, 28)),
    ])
    def test_a_month_the_books_held(self, auth_client, seed_user, kind, books, typed):
        """$100.00 a month from an account whose *books* hold the first ones, on Feb 16.

        *books* is the day they opened and the first day it was due.
        """
        bill = _paid_from_books_opened_on(seed_user, kind, *books)
        with _later(auth_client, _FEB_16):
            assert _to_pay(bill, _FEB_16)[0][0].month == 3

            assert _typed(
                auth_client, bill, _FEB_16, starts_on=typed.isoformat(),
            ) == _each(_on(typed.day, 3, 4, 5, 6, 7), _HUNDRED)

    def test_a_month_whose_paycheck_ended_with_nothing_planned(
        self, auth_client, seed_user, kind,
    ):
        """Ended Feb 1, so Feb 5's went; "Never" on Feb 21, past its paycheck, plans none.

        "Feb 20" typed then is Mar 20 on, though Feb 20's paycheck is open.  Jan 5's, never
        paid, stays due.
        """
        bill = _made(seed_user, kind, MONTHLY, _JAN_5, "100.00")
        with _later(auth_client, _FEB_3):
            _saved(auth_client, bill, **_ends(_FEB_1))
        with _later(auth_client, _FEB_21):
            _saved(auth_client, bill, **_NEVER)
            assert _to_pay(bill, _FEB_21) == _each(_on(5, 1, 3, 4, 5, 6, 7, 8), _HUNDRED)

            assert _typed(
                auth_client, bill, _FEB_21, starts_on="2026-02-20",
            ) == _each([_JAN_5, *_on(20, 3, 4, 5, 6, 7)], _HUNDRED)

    def test_a_month_before_the_first_payday(self, auth_client, seed_user):
        """Due the 5th from Jan 5, and the first payday is Jan 23: January was never planned.

        "Jan 24" typed on Jan 28 is Feb 24 on, though Jan 24 is in the open paycheck.
        """
        rebuild_calendar(seed_user["user"].id, _JAN_23, 14, 14)
        bill = _made(seed_user, "bill", MONTHLY, _JAN_5, "100.00")
        today = date(2026, 1, 28)
        with _later(auth_client, today):
            assert _to_pay(bill, today)[0] == (date(2026, 2, 5), _HUNDRED)

            assert _typed(
                auth_client, bill, today, starts_on="2026-01-24",
            ) == _each(_on(24, 2, 3, 4, 5, 6, 7), _HUNDRED)

    def test_one_deleted_stays_deleted(self, auth_client, paid_once):
        """Mar 5's deleted, then "the 10th" typed on Feb 16: none in March."""
        with _later(auth_client, _FEB_16):
            bill = paid_once(MONTHLY, _JAN_5)
            _delete(auth_client, _row_of(bill, date(2026, 3, 5)))

            assert _typed(
                auth_client, bill, _FEB_16, starts_on="2026-02-10",
            ) == _each([date(2026, 2, 5), *_on(10, 4, 5, 6, 7)], _HUNDRED)


class TestNoBillIsDropped:
    """One no saved paycheck holds has no row to keep its old day on."""

    @pytest.fixture(name="short_plan")
    def _short_plan(self, seed_user, kind):
        """Make a $100.00 *kind* on the 28th from Jan 28, the last paycheck Feb 6 to Feb 19."""
        def made(cadence):
            rebuild_calendar(seed_user["user"].id, date(2025, 11, 28), 6, 14)
            return _made(seed_user, kind, cadence, date(2026, 1, 28), "100.00")
        return made

    def test_its_new_day_in_a_paycheck_that_has_ended(self, auth_client, short_plan):
        """Feb 28's isn't planned yet and Feb 3's paycheck ended Feb 5: refused, on Feb 10."""
        with _later(auth_client, _FEB_10):
            _refused_with(
                auth_client, short_plan(MONTHLY),
                "Feb 3, 2026 has already passed, and the one due Feb 28, 2026 isn't in your "
                "plan yet, so it would be lost. Choose a date of today or later.",
                starts_on="2026-02-03",
            )

    def test_its_new_day_before_the_first_payday(self, auth_client, seed_user):
        """Yearly, due Jul 10, with paychecks from Jan 23 to Mar 19 and "Jan 20" on Jan 28.

        Jan 20, 2026 is 171 days from it and Jan 20, 2027 is 194, so it would be 2026's.
        """
        rebuild_calendar(seed_user["user"].id, _JAN_23, 4, 14)
        dues = _made(seed_user, "bill", ANNUAL, date(2026, 7, 10), "100.00")
        with _later(auth_client, date(2026, 1, 28)):
            _refused_with(
                auth_client, dues,
                "Jan 20, 2026 has already passed, and the one due Jul 10, 2026 isn't in your "
                "plan yet", starts_on="2026-01-20",
            )

    def test_one_whose_paycheck_is_still_to_be_added(self, auth_client, short_plan):
        """The last paycheck ended Feb 19 and it is Mar 1: Feb 28's is planned once one is added.

        "The 20th" typed then is Feb 20's, and Feb 20's paycheck, added after, holds it.
        """
        today = date(2026, 3, 1)
        with _later(auth_client, today):
            bill = short_plan(MONTHLY)
            _saved(auth_client, bill, starts_on="2026-02-20")
            assert _to_pay(bill, today) == [(date(2026, 1, 28), _HUNDRED)]

            assert auth_client.post("/pay-periods/generate", data={
                "start_date": "2026-02-20", "num_periods": "4", "cadence_days": "14",
            }).status_code == 302

            assert _to_pay(bill, today) == _each(
                [date(2026, 1, 28), *_on(20, 2, 3)], _HUNDRED,
            )

    @pytest.mark.parametrize("cadence, typed", [
        # Feb 8 is in the paycheck still open.
        (MONTHLY, date(2026, 2, 8)),
        # Funded by the first payday on or after it: Feb 3's is Feb 6's, still open.
        (_FROM_THE_NEXT_PAYDAY, _FEB_3),
    ])
    def test_its_new_day_in_one_still_open(self, auth_client, short_plan, cadence, typed):
        """February is planned there, once, on the day gone by that the list names."""
        with _later(auth_client, _FEB_10):
            bill = short_plan(cadence)

            listed = listed_by(auth_client, bill, starts_on=typed.isoformat())
            _saved(auth_client, bill, starts_on=typed.isoformat())

            assert [one.due_after for one in listed.dates[:3]] == [
                date(2026, 1, 28), typed, typed.replace(month=3),
            ]
            assert _to_pay(bill, _FEB_10) == _each([date(2026, 1, 28), typed], _HUNDRED)


class TestBillsFromBeforeTheCurrentDates:
    """The ones that run on into them move with them; one with a month missing after it stays."""

    def test_a_month_missing_after_it(self, auth_client, seed_user, kind):
        """Feb 25, then March's put off to Apr 20; "the 10th" on Mar 15: Feb 25 and Apr 10."""
        bill = _made(seed_user, kind, MONTHLY, _FEB_25, "100.00")
        with _later(auth_client, _FEB_16):
            _saved(
                auth_client, bill, starts_on="2026-04-20", next_due_taken_by="2",
            )
        with _later(auth_client, _MAR_15):
            assert _typed(
                auth_client, bill, _MAR_15, starts_on="2026-03-10",
            ) == _each([_FEB_25, *_on(10, 4, 5, 6, 7)], _HUNDRED)

    def test_a_month_missing_further_back(self, auth_client, seed_user, kind):
        """Jan 25, a gap, Mar 20, Apr 28: "the 5th" moves March's and all after it."""
        bill = _made(seed_user, kind, MONTHLY, _JAN_25, "100.00")
        with _later(auth_client, _JAN_20):
            _saved(auth_client, bill, starts_on="2026-03-20", next_due_taken_by="2")
            _saved(auth_client, bill, starts_on="2026-04-28", next_due_taken_by="3")
            assert _to_pay(bill, _JAN_20)[:3] == _each(
                [_JAN_25, date(2026, 3, 20), date(2026, 4, 28)], _HUNDRED,
            )

            assert _typed(
                auth_client, bill, _JAN_20, starts_on="2026-01-05",
            ) == _each([_JAN_25, *_on(5, 3, 4, 5, 6, 7, 8)], _HUNDRED)
            assert _starts(bill) == (date(2026, 3, 5), 2)

    def test_a_paid_one_before_them_begins_nothing(self, auth_client, paid_once):
        """Mar 25 paid early and Apr 20 typed for the next: "the 28th" moves April's on.

        No month is missing after March's, but it is paid, so the dates begin where they did.
        """
        with _later(auth_client, _MAR_15):
            bill = paid_once(MONTHLY, _MAR_25)
            _saved(auth_client, bill, starts_on="2026-04-20")
            assert _starts(bill) == (date(2026, 4, 20), 2)

            assert _typed(
                auth_client, bill, _MAR_15, starts_on="2026-02-28",
            ) == _each(_on(28, 4, 5, 6, 7), _HUNDRED)
            assert _starts(bill) == (date(2026, 4, 28), 2)

    def test_one_moved_by_hand_onto_the_new_day(self, auth_client, seed_user):
        """March's dated Apr 10 by hand, on a card, then "the 10th" on Mar 15: two on Apr 10.

        Both are owed, March's and April's: $200.00.  March's keeps the date its owner gave it,
        which only a card's bill has a box for.
        """
        bill = _bill(seed_user, _card(seed_user), _FEB_25)
        db.session.commit()
        with _later(auth_client, _MAR_15):
            _pay(auth_client, _row_of(bill, _FEB_25))
            april_3 = db.session.query(PayPeriod).filter_by(
                user_id=bill.user_id, start_date=date(2026, 4, 3),
            ).one()
            march = _move(auth_client, _row_of(bill, _MAR_25), april_3)
            assert _save(
                auth_client, march, due_date=_APR_10.isoformat(),
            ).status_code == 200

            _typed(auth_client, bill, _MAR_15, starts_on="2026-03-10")

            assert sorted(
                row.due_date for row in _rows(bill).values() if not row.status.is_settled
            ) == [_APR_10, *_on(10, 4, 5, 6, 7)]


class TestTheEndIsAsked:
    """A past date typed with a change of the end reads the end the save leaves."""

    @pytest.fixture(name="ended")
    def _ended_with_all_paid(self, auth_client, paid_once):
        """Return $100.00 on the 25th, paid Feb 25 and ended Feb 28; called on Mar 15."""
        def made():
            bill = paid_once(MONTHLY, _FEB_25)
            _saved(auth_client, bill, **_ends(date(2026, 2, 28)))
            assert _to_pay(bill, _MAR_15) == []
            return bill
        return made

    def test_an_ended_one_started_again(self, auth_client, ended):
        """"Never" and "Mar 10" on Mar 15: March is owed once, in the paycheck still open."""
        with _later(auth_client, _MAR_15):
            assert _typed(
                auth_client, ended(), _MAR_15, starts_on="2026-03-10", **_NEVER,
            ) == _each(_on(10, 3, 4, 5, 6, 7), _HUNDRED)

    def test_one_started_again_on_a_day_whose_paycheck_ended(self, auth_client, ended):
        """"Never" and "Mar 3": March's would be in a paycheck that ended Mar 5."""
        with _later(auth_client, _MAR_15):
            _refused_with(
                auth_client, ended(),
                "Mar 3, 2026 has already passed, and the one due Mar 25, 2026 isn't in your "
                "plan yet", starts_on="2026-03-03", **_NEVER,
            )


class TestARepeatWithNoDayOfItsOwn:
    """Paydays and a card's due dates are not its owner's to choose: nothing moves."""

    @pytest.mark.parametrize("paychecks, typed", [
        (1, _FEB_3), (2, _FEB_6), (2, _FEB_3), (2, _JAN_23),
    ])
    def test_paydays(self, auth_client, paid_once, paychecks, typed):
        """Every 2 paychecks, next due Feb 20: "Feb 6" on Feb 10 put it off to Mar 6."""
        with _later(auth_client, _FEB_10):
            bill = paid_once(replace(EVERY_PERIOD, interval_n=paychecks), _JAN_23)
            before = _to_pay(bill, _FEB_10), _starts(bill)
            said = (
                f"The next due date was not changed: {typed:%b %-d, %Y} has already passed, "
                "and this is due on paydays. Choose a date of today or later to move it."
            )

            assert said in listed_by(auth_client, bill, starts_on=typed.isoformat()).text
            page = _saved(
                auth_client, bill, starts_on=typed.isoformat(), name="Dues, renamed",
            )

            assert said in " ".join(html.unescape(page).split())
            assert (_to_pay(bill, _FEB_10), _starts(bill)) == before
            assert "Dues, renamed" in page

    def test_a_cards_due_dates(self, auth_client, seed_user):
        """Due each 27th, "Feb 2" typed on Feb 10: it was read as Feb 27 typed ahead."""
        _card, payment = _card_with_payment(seed_user, starts_on=date(2026, 2, 7))
        with _later(auth_client, _FEB_10):
            before = _to_pay(payment, _FEB_10), _starts(payment)
            listed = listed_by(auth_client, payment, starts_on="2026-02-02")
            _saved(auth_client, payment, starts_on="2026-02-02")

            assert (
                "Feb 2, 2026 has already passed, and this is due on the card's due dates."
            ) in listed.text
            assert not listed.dots
            assert (_to_pay(payment, _FEB_10), _starts(payment)) == before


class TestADateInThePaycheckAlreadyOpen:
    """Its payday has gone by and the date has not: it is due on the next payday."""

    @pytest.mark.parametrize("today, typed", [
        (_JAN_30, "2026-02-04"), (_JAN_30, "2026-01-30"), (_FEB_3, "2026-02-05"),
        # Ahead of any open paycheck, and a payday that is today: that paycheck's own.
        (_JAN_30, "2026-02-11"), (_FEB_6, "2026-02-06"), (_FEB_6, "2026-02-19"),
    ])
    def test_every_2_paychecks(self, auth_client, paid_once, today, typed):
        """Jan 23's paid and Feb 20 next: each of these is Feb 6, then Mar 6."""
        with _later(auth_client, today):
            bill = paid_once(replace(EVERY_PERIOD, interval_n=2), _JAN_23)
            assert listed_by(auth_client, bill, starts_on=typed).title in (
                "Which bill is due Feb 6, 2026?", "Which transfer is due Feb 6, 2026?",
            )

            left = _typed(auth_client, bill, today, starts_on=typed)

            assert left[:3] == _each(
                [_FEB_6, date(2026, 3, 6), date(2026, 4, 3)], _HUNDRED,
            )

    def test_the_open_ones_bill_can_be_the_one_that_stays(
        self, auth_client, seed_user, kind,
    ):
        """Jan 23's unpaid: it goes to Feb 6, or stays while Feb 20's is picked for it."""
        bill = _made(
            seed_user, kind, replace(EVERY_PERIOD, interval_n=2), _JAN_23, "100.00",
        )
        with _later(auth_client, _JAN_30):
            listed = listed_by(auth_client, bill, starts_on="2026-02-04")
            assert (listed.dots, listed.marked) == ([1, 2], [1])

            left = _typed(
                auth_client, bill, _JAN_30, starts_on="2026-02-04", next_due_taken_by="2",
            )

            assert left[:3] == _each([_JAN_23, _FEB_6, date(2026, 3, 6)], _HUNDRED)

    def test_every_paycheck(self, auth_client, seed_user, kind):
        """One is due Feb 6 already, so nothing moves; it said Feb 4 had passed, on Jan 30."""
        bill = _made(seed_user, kind, EVERY_PERIOD, _JAN_23, "100.00")
        with _later(auth_client, _JAN_30):
            before = _to_pay(bill, _JAN_30)
            listed = listed_by(auth_client, bill, starts_on="2026-02-04")

            assert "has already passed" not in listed.text
            assert _typed(
                auth_client, bill, _JAN_30, starts_on="2026-02-04",
            ) == before


class TestTypedWithAChangeOfHowOftenItRepeats:
    """The new schedule has no months yet, so the date typed says which; and the page says so."""

    def test_every_2_months(self, auth_client, paid_once):
        """Jan 1's paid, "Jan 10" typed on Jan 30: Feb 1 stays, then Mar 10 and May 10."""
        with _later(auth_client, _JAN_30):
            rent = paid_once(MONTHLY, _JAN_1)
            typed = {
                "starts_on": "2026-01-10", **_repeats(RecurrenceUnitEnum.MONTH, 2),
            }

            assert listed_by(auth_client, rent, **typed).title == (
                "Counting from Jan 10, 2026, which has already passed, "
                "the new schedule starts Mar 10, 2026."
            )
            assert _typed(auth_client, rent, _JAN_30, **typed) == _each(
                [_FEB_1, *_on(10, 3, 5, 7)], _HUNDRED,
            )
