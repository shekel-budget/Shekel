"""
Shekel Budget App -- a past "Amount effective from" dates the amount and account, not the schedule

Step#5216, its task#6722.  A date typed there that had gone by also said how far back the save
worked the schedule out.  So an unpaid $1,200.00 left over from an ended paycheck went, against
**ruling#4960**, and a bill ended Jan 31 and made to go on again owed Feb 10's too; the list on
the edit page said neither.  Now the schedule is worked out from today, whatever is typed, and
the amount, account and category reach back to the date.

**Every schedule case is saved twice over**, with the date blank and with Jan 28 typed, and
leaves the same bills due.  :mod:`tests.test_routes.test_a_save_from_a_later_date` holds the
other direction.

Paydays are every second Friday from Nov 28, 2025 (Dec 12, Dec 26, Jan 9, Jan 23, Feb 6,
Feb 20, Mar 6, Mar 20, Apr 3) to May 29, 2026, the last paycheck to Jun 11.  Rent is $1,200.00.
Today is Mar 7, unless a case says otherwise: Mar 6's paycheck is open and Feb 20's is over.
"""

from datetime import date
from decimal import Decimal

import pytest

from app.enums import PeriodPlacementEnum, RecurrenceUnitEnum
from app.models.transfer import Transfer
from tests._definition_edits import save_edit
from tests._held_clock import signed_in_on
from tests._recurring_items import empty_savings, price_read_at, recurring_item, row_answering
from tests._test_helpers import rebuild_calendar
from tests.oracles.recurrence_baseline import EVERY_PERIOD, MONTHLY
from tests.test_routes._coming_dates_list import listed_by
from tests.test_routes.test_a_change_of_rhythm import _repeats, _still_to_pay
from tests.test_routes.test_an_answer_takes_the_whole_edit import _answered, _follow, _type_over
from tests.test_routes.test_an_edit_keeps_a_leftover_row import _placement
from tests.test_routes.test_card_repeating_row_moved import _move

_DEC_26 = date(2025, 12, 26)
_JAN_9 = date(2026, 1, 9)
_JAN_10 = date(2026, 1, 10)
_JAN_20 = date(2026, 1, 20)
_JAN_23 = date(2026, 1, 23)
_FEB_6 = date(2026, 2, 6)
_FEB_10 = date(2026, 2, 10)
_FEB_20 = date(2026, 2, 20)
_FEB_21 = date(2026, 2, 21)
_MAR_7 = date(2026, 3, 7)
_MAR_10 = date(2026, 3, 10)
_APR_1 = date(2026, 4, 1)
_APR_10 = date(2026, 4, 10)
_MAY_10 = date(2026, 5, 10)
_JUN_10 = date(2026, 6, 10)

_FROM_JAN_28 = {"effective_from": "2026-01-28"}
_ENDS_ON = {"recurrence_end_mode": "on_date", "max_occurrences": ""}
_NEVER_ENDS = {"recurrence_end_mode": "never", "end_date": "", "max_occurrences": ""}


@pytest.fixture(name="paydays", autouse=True)
def _paydays(seed_user):
    """Every second Friday, Nov 28, 2025 to May 29, 2026."""
    return rebuild_calendar(seed_user["user"].id, date(2025, 11, 28), 14, 14)


@pytest.fixture(name="kind", params=["bill", "transfer"])
def _kind(request):
    """Whose edit form the case is over."""
    return request.param


@pytest.fixture(name="typed", params=[{}, _FROM_JAN_28], ids=["blank", "from-jan-28"])
def _typed(request):
    """What is typed in "Amount effective from": nothing, or Jan 28."""
    return request.param


@pytest.fixture(name="holiday_fund")
def _holiday_fund(seed_user):
    """Another savings account, made before a case holds the clock."""
    return empty_savings(seed_user, "Holiday Fund")


@pytest.fixture(name="rent")
def _rent(seed_user, kind):
    """Rent of $1,200.00 on the 10th from Jan 10, none of it paid."""
    return recurring_item(seed_user, kind, MONTHLY, _JAN_10, "1200.00")


def _payday(paydays, day):
    """The paycheck whose payday is *day*."""
    return next(period for period in paydays if period.start_date == day)


def _account_of(row):
    """The account a bill's row is paid from, or a transfer's row pays into."""
    return row.to_account_id if isinstance(row, Transfer) else row.account_id


class TestTheSameBillsAreLeftDue:
    """The date typed adds no bill to an ended paycheck, and removes none from one."""

    def test_one_left_over_stays_when_the_dates_move(
        self, auth_client, seed_user, kind, typed,
    ):
        """Every paycheck, paychecks saved to Mar 20's; Apr 1 typed for Feb 6's, at $1,300.00.

        Mar 6's and Mar 20's follow it past the saved paychecks, and are written when theirs
        are.  Feb 20's was due before them and stays: from Jan 28 it was the one that went.
        It costs $1,300.00 only where the new amount starts before it.
        """
        rebuild_calendar(seed_user["user"].id, date(2025, 11, 28), 9, 14)
        rent = recurring_item(seed_user, kind, EVERY_PERIOD, _DEC_26, "1200.00")
        with signed_in_on(auth_client, _MAR_7):
            edit = {
                "starts_on": _APR_1.isoformat(), "repeats_on": "",
                "next_due_taken_by": "4", "amount": "1300.00", **typed,
            }
            listed = listed_by(auth_client, rent, **edit)
            save_edit(auth_client, rent, **edit)

            left = _still_to_pay(rent)
            assert left == [_DEC_26, _JAN_9, _JAN_23, _FEB_20, _APR_1]
            assert [one.due_after for one in listed.still_due][:len(left)] == left
            assert price_read_at(row_answering(rent, _FEB_20), _MAR_7) == Decimal(
                "1300.00" if typed else "1200.00",
            )
            assert price_read_at(row_answering(rent, _APR_1), _MAR_7) == Decimal("1300.00")

    def test_one_its_end_stopped_is_not_owed_after_all(self, auth_client, rent, typed):
        """Ended Jan 31 on Jan 20, made to go on again on Mar 7: Jan 10's, then Mar 10 on.

        Feb 10's paycheck is over, so nothing is written there: it was not owed then.
        """
        with signed_in_on(auth_client, _JAN_20):
            save_edit(auth_client, rent, end_date="2026-01-31", **_ENDS_ON)
            assert _still_to_pay(rent) == [_JAN_10]

        with signed_in_on(auth_client, _MAR_7):
            listed = listed_by(auth_client, rent, **_NEVER_ENDS, **typed)
            save_edit(auth_client, rent, **_NEVER_ENDS, **typed)

            left = _still_to_pay(rent)
            assert left == [_JAN_10, _MAR_10, _APR_10, _MAY_10, _JUN_10]
            assert [one.due_after for one in listed.still_due][:len(left)] == left

    @pytest.mark.parametrize("kind", ["transfer"], indirect=True)
    def test_a_transfer_stopped_leaves_those_already_owed(self, auth_client, rent, typed):
        """"Does not repeat": Jan 10's and Feb 10's are still owed, Mar 10's on are gone."""
        with signed_in_on(auth_client, _MAR_7):
            save_edit(auth_client, rent, recurrence_unit="", **typed)

            assert _still_to_pay(rent) == [_JAN_10, _FEB_10]

    @pytest.mark.parametrize("kind", ["transfer"], indirect=True)
    def test_a_schedule_given_back_starts_in_the_open_paycheck(
        self, auth_client, rent, typed,
    ):
        """Stopped on Jan 9, then monthly again from Feb 10 on Mar 7: Mar 10 on."""
        with signed_in_on(auth_client, _JAN_9):
            save_edit(auth_client, rent, recurrence_unit="")
            assert not _still_to_pay(rent)

        with signed_in_on(auth_client, _MAR_7):
            save_edit(
                auth_client, rent, starts_on=_FEB_10.isoformat(), repeats_on="",
                recurrence_placement=_placement(PeriodPlacementEnum.CONTAINING_DATE),
                recurrence_end_mode="never", **_repeats(RecurrenceUnitEnum.MONTH), **typed,
            )

            assert _still_to_pay(rent) == [_MAR_10, _APR_10, _MAY_10, _JUN_10]

    def test_one_in_an_ended_paycheck_keeps_its_own_due_date(
        self, auth_client, rent, paydays, typed,
    ):
        """Funded from the next payday on: Feb 10's stays due the 10th, in Feb 6's paycheck.

        Mar 10's is the first the change reaches: Mar 20's payday pays it.
        """
        with signed_in_on(auth_client, _MAR_7):
            save_edit(
                auth_client, rent, recurrence_placement=_placement(
                    PeriodPlacementEnum.PERIOD_STARTING_ON_OR_AFTER,
                ), **typed,
            )

            february, march = row_answering(rent, _FEB_10), row_answering(rent, _MAR_10)
            assert (february.due_date, february.pay_period_id) == (
                _FEB_10, _payday(paydays, _FEB_6).id,
            )
            assert march.due_date == date(2026, 3, 20)


class TestWhatThePastDateStillChanges:
    """The amount, account and category reach a bill from the date typed, unpaid ones alone."""

    def test_the_bills_between_it_and_today(self, auth_client, seed_user, rent, holiday_fund):
        """$1,300.00 from Jan 28, another account and category: Feb 10's takes all three.

        Jan 28 is in Jan 23's paycheck, so Jan 10's, in Jan 9's, keeps what it had.
        """
        january = row_answering(rent, _JAN_10)
        account, category = _account_of(january), january.category_id
        groceries = seed_user["categories"]["Groceries"].id
        assert category != groceries
        moved_to = "to_account_id" if isinstance(january, Transfer) else "account_id"
        with signed_in_on(auth_client, _MAR_7):
            save_edit(auth_client, rent, amount="1300.00", category_id=str(groceries), **{
                moved_to: str(holiday_fund.id),
            }, **_FROM_JAN_28)

            rows = [row_answering(rent, day) for day in (_JAN_10, _FEB_10, _MAR_10)]
            assert [price_read_at(row, _MAR_7) for row in rows] == [
                Decimal("1200.00"), Decimal("1300.00"), Decimal("1300.00"),
            ]
            assert [_account_of(row) for row in rows] == [
                account, holiday_fund.id, holiday_fund.id,
            ]
            assert [row.category_id for row in rows] == [category, groceries, groceries]

    def test_one_typed_over_there_is_asked_about(self, auth_client, rent, paydays):
        """Feb 10's typed as $1,250.00, then $1,300.00 from Jan 28 and followed: $1,300.00."""
        with signed_in_on(auth_client, _MAR_7):
            february = row_answering(rent, _FEB_10)
            _type_over(auth_client, february, "1250.00")

            _answered(
                auth_client, rent, _follow(february), amount="1300.00", **_FROM_JAN_28,
            )

            february = row_answering(rent, _FEB_10)
            assert price_read_at(february, _MAR_7) == Decimal("1300.00")
            assert february.pay_period_id == _payday(paydays, _FEB_6).id


class TestOneMovedByHandIntoAPaycheckSinceEnded:
    """Mar 10's was moved into Feb 20's paycheck on Feb 21, so no save works it out again."""

    @pytest.fixture(name="march")
    def _march(self, auth_client, rent, paydays):
        """Mar 10's row, moved."""
        with signed_in_on(auth_client, _FEB_21):
            return _move(auth_client, row_answering(rent, _MAR_10), _payday(paydays, _FEB_20))

    def test_the_page_says_no_question_is_coming(
        self, auth_client, rent, paydays, march, typed,
    ):
        """Ended Mar 8: it is still due in Feb 20's paycheck, and the save asks nothing.

        The page said "Saving asks whether to keep it".
        """
        assert march.is_override is True
        edit = {"end_date": "2026-03-08", **_ENDS_ON, **typed}
        with signed_in_on(auth_client, _MAR_7):
            listed = listed_by(auth_client, rent, **edit)
            save_edit(auth_client, rent, **edit)

            assert "Saving asks" not in listed.text
            assert [
                (one.due_after, one.paycheck) for one in listed.still_due
            ] == [(_JAN_10, _JAN_9), (_FEB_10, _FEB_6), (_MAR_10, _FEB_20)]
            assert _still_to_pay(rent) == [_JAN_10, _FEB_10, _MAR_10]
            assert row_answering(rent, _MAR_10).pay_period_id == _payday(paydays, _FEB_20).id

    def test_one_that_follows_the_template_stays_through_the_next_save(
        self, auth_client, rent, paydays, march, typed,
    ):
        """Typed as $1,250.00, followed at $1,300.00 from Jan 28, then the rent ends Mar 8.

        It is nobody's by then but the schedule's, whose own paycheck for it, Mar 6's, is
        open.  It is still due in the one it sits in.
        """
        with signed_in_on(auth_client, _MAR_7):
            _type_over(auth_client, march, "1250.00")
            _answered(
                auth_client, rent, _follow(march), amount="1300.00", **_FROM_JAN_28,
            )
            assert row_answering(rent, _MAR_10).is_override is False

            edit = {"end_date": "2026-03-08", **_ENDS_ON, **typed}
            listed = listed_by(auth_client, rent, **edit)
            save_edit(auth_client, rent, **edit)

            stays = row_answering(rent, _MAR_10)
            assert (stays.due_date, stays.pay_period_id) == (
                _MAR_10, _payday(paydays, _FEB_20).id,
            )
            assert price_read_at(stays, _MAR_7) == Decimal("1300.00")
            assert [one.due_after for one in listed.still_due] == _still_to_pay(rent)
