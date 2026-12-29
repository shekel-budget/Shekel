"""
Shekel Budget App -- a date typed between two paydays is the day the first is due

Step#5216, its task#6624.  Something that repeats on paydays took a typed "Next due" to the
payday of the paycheck it falls in, a day its owner never typed and one often gone by: "Feb 4"
typed on Jan 30 was Jan 23, so a $1,200.00 rent still due Jan 25 was dropped as if it came
after it, and a card counted the new bill from the day of the save.  Now the paycheck it falls
in pays it on the day typed, and every one after it is due on its payday (**ruling#6630**).
Where that paycheck has paid its own, or a monthly limit skips it, the next payday takes the
date.  An envelope covers its whole paycheck and keeps its payday.

**The list is read before each save and graded against every row after it** (:func:`_typed`).

Paydays are every second Friday from Nov 28, 2025 (... Jan 9, Jan 23, Feb 6, Feb 20, Mar 6,
Mar 20 ...) to Jul 24, 2026, whose paycheck ends Aug 6.  Every figure is worked by hand.
"""

from dataclasses import replace
from datetime import date
from decimal import Decimal

import pytest

from app.enums import RecurrenceUnitEnum
from app.extensions import db
from app.models.pay_period import PayPeriod
from tests._card_payments import payday_payoff, payment_price
from tests._card_terms import a_visa
from tests._definition_edits import delete_by_its_popover, save_edit
from tests._held_clock import signed_in_on
from tests._recurring_items import monthly_bill, recurring_item, row_answering
from tests._test_helpers import leftover_answer_for, rebuild_calendar
from tests._typed_balances import true_up_card
from tests.oracles.recurrence_baseline import EVERY_PERIOD, MONTHLY
from tests.test_routes._coming_dates_list import listed_by
from tests.test_routes.test_a_change_of_rhythm import _repeats, _starts
from tests.test_routes.test_a_date_typed_after_a_new_rhythm import (
    _each,
    _to_pay,
    _typed,
)
from tests.test_routes.test_a_line_re_dated import _pay
from tests.test_routes.test_a_pay_rebuild_keeps_each_bill import _answer
from tests.test_routes.test_an_end_before_the_current_dates import _ends
from tests.test_routes.test_the_next_due_box import _refused_with

_JAN_23 = date(2026, 1, 23)
_JAN_25 = date(2026, 1, 25)
_JAN_30 = date(2026, 1, 30)
_JAN_31 = date(2026, 1, 31)
_FEB_1 = date(2026, 2, 1)
_FEB_2 = date(2026, 2, 2)
_FEB_3 = date(2026, 2, 3)
_FEB_4 = date(2026, 2, 4)
_FEB_5 = date(2026, 2, 5)
_FEB_6 = date(2026, 2, 6)
_FEB_8 = date(2026, 2, 8)
_FEB_11 = date(2026, 2, 11)
_FEB_12 = date(2026, 2, 12)
_FEB_19 = date(2026, 2, 19)
_FEB_20 = date(2026, 2, 20)
_MAR_6 = date(2026, 3, 6)
_MAR_20 = date(2026, 3, 20)
_APR_3 = date(2026, 4, 3)

_EVERY_PAYCHECK = RecurrenceUnitEnum.PERIOD
_EVERY_2 = replace(EVERY_PERIOD, interval_n=2)
_HUNDRED = Decimal("100.00")
_RENT = Decimal("1200.00")
_HALF_RENT = Decimal("600.00")


@pytest.fixture(name="paydays", autouse=True)
def _paydays(seed_user):
    """Every second Friday, Nov 28, 2025 to Jul 24, 2026."""
    return rebuild_calendar(seed_user["user"].id, date(2025, 11, 28), 18, 14)


@pytest.fixture(name="kind", params=["bill", "transfer"])
def _kind(request):
    """Whose edit form the case is over."""
    return request.param


@pytest.fixture(name="due_jan_23")
def _due_jan_23(seed_user, kind):
    """Make a $100.00 *kind* at a cadence from Jan 23, unpaid."""
    def made(cadence):
        return recurring_item(seed_user, kind, cadence, _JAN_23, "100.00")
    return made


@pytest.fixture(name="paid_jan_23")
def _paid_jan_23(auth_client, due_jan_23):
    """Make the same with Jan 23's paid; while signed in."""
    def made(cadence):
        definition = due_jan_23(cadence)
        _pay(auth_client, row_answering(definition, _JAN_23))
        return definition
    return made


def _title_of(listed, day):
    """Whether *listed* asks which one is due *day*, whatever kind it is of."""
    return listed.title in (f"Which bill is due {day}?", f"Which transfer is due {day}?")


class TestThePaycheckItFallsInPaysIt:
    """Its own bill is still to be paid, or the paycheck has none."""

    def test_every_paycheck(self, auth_client, due_jan_23):
        """The ruling's case: Feb 4, Feb 6, Feb 20, the first out of Jan 23's paycheck.

        Jan 23's is the one due Feb 4, and no other is offered for that paycheck.
        """
        bill = due_jan_23(EVERY_PERIOD)
        with signed_in_on(auth_client, _JAN_30):
            listed = listed_by(auth_client, bill, starts_on="2026-02-04")
            assert _title_of(listed, "Feb 4, 2026")
            assert (listed.dots, listed.marked) == ([1], [1])
            assert listed.dates[0].paycheck == _JAN_23

            left = _typed(auth_client, bill, _JAN_30, starts_on="2026-02-04")

            assert left[:4] == _each([_FEB_4, _FEB_6, _FEB_20, _MAR_6], _HUNDRED)
            row = row_answering(bill, _FEB_4)
            assert (row.due_date, row.pay_period.start_date) == (_FEB_4, _JAN_23)
            assert _starts(bill) == (_FEB_4, 1)

    def test_a_date_of_today(self, auth_client, due_jan_23):
        """Due Jan 30, then on paydays."""
        bill = due_jan_23(EVERY_PERIOD)
        with signed_in_on(auth_client, _JAN_30):
            assert _typed(
                auth_client, bill, _JAN_30, starts_on="2026-01-30",
            )[:3] == _each([_JAN_30, _FEB_6, _FEB_20], _HUNDRED)

    @pytest.mark.parametrize("today, typed", [(_JAN_30, _FEB_11), (_FEB_6, _FEB_19)])
    def test_every_2_whose_paycheck_has_none(self, auth_client, paid_jan_23, today, typed):
        """Jan 23's paid and Feb 20 next: Feb 6's paycheck pays it, and Mar 6 the next."""
        with signed_in_on(auth_client, today):
            bill = paid_jan_23(_EVERY_2)
            assert _title_of(
                listed_by(auth_client, bill, starts_on=typed.isoformat()),
                f"{typed:%b %-d, %Y}",
            )

            left = _typed(auth_client, bill, today, starts_on=typed.isoformat())

            assert left[:3] == _each([typed, _MAR_6, _APR_3], _HUNDRED)

    def test_every_2_with_the_open_ones_still_to_pay(self, auth_client, due_jan_23):
        """Jan 23's is Feb 4's.  Feb 20's is not offered: that paycheck would pay twice."""
        bill = due_jan_23(_EVERY_2)
        with signed_in_on(auth_client, _JAN_30):
            listed = listed_by(auth_client, bill, starts_on="2026-02-04")
            assert (listed.dots, listed.marked) == ([1], [1])

            left = _typed(auth_client, bill, _JAN_30, starts_on="2026-02-04")

            assert left[:3] == _each([_FEB_4, _FEB_20, _MAR_20], _HUNDRED)

    def test_later_saves_leave_it_there(self, auth_client, due_jan_23):
        """Renamed the day before it is due and the day after: still Feb 4, then paydays.

        On Feb 5 it is overdue, and the box opens on it.
        """
        bill = due_jan_23(EVERY_PERIOD)
        with signed_in_on(auth_client, _JAN_30):
            left = _typed(auth_client, bill, _JAN_30, starts_on="2026-02-04")
        for today in (_FEB_3, _FEB_5):
            with signed_in_on(auth_client, today):
                assert listed_by(auth_client, bill).dates[0].due_after == _FEB_4
                save_edit(auth_client, bill, name=f"Renamed on {today}")

                assert _to_pay(bill, today) == left
                assert _starts(bill) == (_FEB_4, 1)

    def test_an_end_is_asked_of_the_day_typed(self, auth_client, due_jan_23):
        """An end on Feb 2 is after its paycheck's payday, and before it; one on Feb 4 is not."""
        bill = due_jan_23(EVERY_PERIOD)
        with signed_in_on(auth_client, _JAN_30):
            _refused_with(
                auth_client, bill,
                "This stops repeating on Feb 2, 2026, before its next due date, "
                "Feb 4, 2026.",
                starts_on="2026-02-04", **_ends(_FEB_2),
            )

            assert _typed(
                auth_client, bill, _JAN_30, starts_on="2026-02-04", **_ends(_FEB_4),
            ) == [(_FEB_4, _HUNDRED)]

    @pytest.mark.parametrize("typed, place", [
        # Jan 23 is the 1st, and every 14 days after it to Aug 7, the 15th.
        (date(2026, 8, 12), 15),
        # In Aug 21's paycheck, so Aug 7's, not saved either, stays on Aug 7.
        (date(2026, 8, 26), 16),
    ])
    def test_past_the_last_saved_paycheck(self, auth_client, paid_jan_23, typed, place):
        """It is the bill of the paycheck it falls in, and every one before it stays."""
        with signed_in_on(auth_client, _JAN_30):
            bill = paid_jan_23(EVERY_PERIOD)
            before = _to_pay(bill, _JAN_30)

            assert _typed(
                auth_client, bill, _JAN_30, starts_on=typed.isoformat(),
            ) == before
            assert before[0] == (_FEB_6, _HUNDRED)
            assert _starts(bill) == (typed, place)

    def test_one_deleted_there_leaves_it_free(self, auth_client, due_jan_23):
        """Every 2 with Jan 23's deleted: that paycheck pays none, so it pays Feb 4's."""
        bill = due_jan_23(_EVERY_2)
        with signed_in_on(auth_client, _JAN_30):
            delete_by_its_popover(auth_client, row_answering(bill, _JAN_23))

            assert _typed(
                auth_client, bill, _JAN_30, starts_on="2026-02-04",
            )[:3] == _each([_FEB_4, _FEB_20, _MAR_20], _HUNDRED)

    def test_a_schedule_from_before_the_first_paycheck(self, auth_client, seed_user, kind):
        """Its start, Nov 20, is in no paycheck, so its first is due on the first payday.

        A reset of the paydays leaves one there.  A rename moves no bill and stores Nov 28.
        """
        bill = recurring_item(seed_user, kind, EVERY_PERIOD, date(2025, 11, 28), "100.00")
        bill.recurrence_rule.newest.starts_on = date(2025, 11, 20)
        db.session.commit()
        with signed_in_on(auth_client, _JAN_30):
            before = _to_pay(bill, _JAN_30)
            save_edit(auth_client, bill, name="Renamed")
            assert (_to_pay(bill, _JAN_30), _starts(bill)) == (before, (date(2025, 11, 28), 1))

            # Nov 28 to Jan 9 are still to be paid, and so older than the one due Feb 4.
            save_edit(auth_client, bill, starts_on="2026-02-04")
            assert _starts(bill) == (_FEB_4, 5)


class TestTheNextPaydayTakesIt:
    """The paycheck it falls in cannot pay for one."""

    @pytest.mark.parametrize("today, typed", [
        (_JAN_30, "2026-02-04"), (_JAN_30, "2026-01-30"), (_FEB_3, "2026-02-05"),
        # A payday that is today: that paycheck's own.
        (_FEB_6, "2026-02-06"),
    ])
    def test_it_has_paid_its_own(self, auth_client, paid_jan_23, today, typed):
        """Every 2 paychecks, Jan 23's paid and Feb 20 next: each of these is Feb 6, Mar 6."""
        with signed_in_on(auth_client, today):
            bill = paid_jan_23(_EVERY_2)
            assert _title_of(listed_by(auth_client, bill, starts_on=typed), "Feb 6, 2026")

            left = _typed(auth_client, bill, today, starts_on=typed)

            assert left[:3] == _each([_FEB_6, _MAR_6, _APR_3], _HUNDRED)

    def test_every_paycheck_has_one_there_already(self, auth_client, paid_jan_23):
        """One is due Feb 6 as it is, so nothing moves."""
        with signed_in_on(auth_client, _JAN_30):
            bill = paid_jan_23(EVERY_PERIOD)
            before = _to_pay(bill, _JAN_30)

            assert _typed(auth_client, bill, _JAN_30, starts_on="2026-02-04") == before
            assert before[0] == (_FEB_6, _HUNDRED)

    def test_an_end_before_it(self, auth_client, paid_jan_23):
        """Every 2, Jan 23's paid, "Feb 4" typed and ending Feb 5: Feb 6 is past the end."""
        with signed_in_on(auth_client, _JAN_30):
            _refused_with(
                auth_client, paid_jan_23(_EVERY_2),
                "This stops repeating on Feb 5, 2026, before its next due date, "
                "Feb 6, 2026.",
                starts_on="2026-02-04", **_ends(_FEB_5),
            )

    def test_one_paid_ahead(self, auth_client, paid_jan_23):
        """Feb 6's is paid early: "Feb 11" is Feb 20, and "Feb 6" itself is refused as a slip."""
        with signed_in_on(auth_client, _JAN_30):
            bill = paid_jan_23(EVERY_PERIOD)
            _pay(auth_client, row_answering(bill, _FEB_6))
            _refused_with(
                auth_client, bill, "There is already one of these on Feb 6, 2026",
                starts_on="2026-02-06",
            )

            assert _typed(
                auth_client, bill, _JAN_30, starts_on="2026-02-11",
            )[:2] == _each([_FEB_20, _MAR_6], _HUNDRED)

    def test_a_monthly_limit_skips_it(self, auth_client, paid_jan_23):
        """At most 2 a month: May 29 is May's third payday, so "Jun 3" is due Jun 12."""
        limited = {"max_per_month": "2"}
        with signed_in_on(auth_client, _JAN_30):
            bill = paid_jan_23(EVERY_PERIOD)
            save_edit(auth_client, bill, **limited)
            before = _to_pay(bill, _JAN_30)
            assert date(2026, 5, 29) not in dict(before)

            assert _title_of(
                listed_by(auth_client, bill, starts_on="2026-06-03"), "Jun 12, 2026",
            )
            assert _typed(auth_client, bill, _JAN_30, starts_on="2026-06-03") == before


class TestTypedWithAChangeOfHowOftenItRepeats:
    """The new schedule's first is due that day, and an old bill before it stays."""

    @pytest.mark.parametrize("still_due", [_JAN_25, _JAN_30])
    def test_an_old_bill_still_due_stays(self, auth_client, seed_user, kind, still_due):
        """Rent of $1,200.00 not paid yet, $600.00 every paycheck from Feb 4: both are owed.

        Through Feb 6: 1,200 + 600 + 600 = $2,400.00.  It was $1,200.00, the rent dropped.
        """
        rent = recurring_item(seed_user, kind, MONTHLY, still_due, "1200.00")
        with signed_in_on(auth_client, _JAN_30):
            left = _typed(
                auth_client, rent, _JAN_30, starts_on="2026-02-04", amount="600.00",
                **_repeats(_EVERY_PAYCHECK),
            )

            assert left[:4] == [
                (still_due, _RENT), *_each([_FEB_4, _FEB_6, _FEB_20], _HALF_RENT),
            ]

    def test_it_takes_the_bill_of_its_own_month(self, auth_client, seed_user, kind):
        """Rent due Feb 1, "Feb 4" typed on Jan 30: Feb 4 pays for February, not both."""
        rent = recurring_item(seed_user, kind, MONTHLY, _FEB_1, "1200.00")
        with signed_in_on(auth_client, _JAN_30):
            left = _typed(
                auth_client, rent, _JAN_30, starts_on="2026-02-04", amount="600.00",
                **_repeats(_EVERY_PAYCHECK),
            )

            assert left[:3] == _each([_FEB_4, _FEB_6, _FEB_20], _HALF_RENT)

    def test_a_bill_picked_to_start_it_is_due_its_own_day(
        self, auth_client, seed_user, kind,
    ):
        """No date typed, and Jan 31's rent picked: Jan 31, Feb 6.  It was due Jan 23."""
        rent = recurring_item(seed_user, kind, MONTHLY, _JAN_31, "1200.00")
        with signed_in_on(auth_client, _JAN_30):
            left = _typed(
                auth_client, rent, _JAN_30, next_due_taken_by="1", amount="600.00",
                **_repeats(_EVERY_PAYCHECK),
            )

            assert left[:3] == _each([_JAN_31, _FEB_6, _FEB_20], _HALF_RENT)

    def test_a_paycheck_that_has_paid_its_own(self, auth_client, paid_jan_23):
        """Every 2 made every paycheck, Jan 23's paid: Feb 6.  It said one was on Jan 23."""
        with signed_in_on(auth_client, _JAN_30):
            bill = paid_jan_23(_EVERY_2)

            assert _typed(
                auth_client, bill, _JAN_30, starts_on="2026-02-04",
                **_repeats(_EVERY_PAYCHECK),
            )[:3] == _each([_FEB_6, _FEB_20, _MAR_6], _HUNDRED)

    def test_a_paycheck_whose_own_is_still_due(self, auth_client, due_jan_23):
        """The same with Jan 23's unpaid: it is the one due Feb 4, and is not owed twice."""
        bill = due_jan_23(_EVERY_2)
        typed = {"starts_on": "2026-02-04", **_repeats(_EVERY_PAYCHECK)}
        with signed_in_on(auth_client, _JAN_30):
            # Feb 20's is not offered: Jan 23's would be left in the same paycheck.
            assert listed_by(auth_client, bill, **typed).dots == [1]

            assert _typed(
                auth_client, bill, _JAN_30, **typed,
            )[:3] == _each([_FEB_4, _FEB_6, _FEB_20], _HUNDRED)

    @pytest.mark.parametrize("paid", [_JAN_23, _JAN_25])
    @pytest.mark.parametrize("saves", [1, 2])
    def test_rent_paid_in_that_paycheck_is_not_its_own(
        self, auth_client, seed_user, kind, paid, saves,
    ):
        """January's, paid on the payday or after it as a monthly bill, holds nothing back.

        Feb 4 is due, typed with the change or in a save of its own after it.
        """
        rent = recurring_item(seed_user, kind, MONTHLY, paid, "1200.00")
        changed = {"amount": "600.00", **_repeats(_EVERY_PAYCHECK)}
        with signed_in_on(auth_client, _JAN_30):
            _pay(auth_client, row_answering(rent, paid))
            if saves == 2:
                assert _typed(auth_client, rent, _JAN_30, **changed)[0] == (_FEB_6, _HALF_RENT)
                changed = {}

            assert _typed(
                auth_client, rent, _JAN_30, starts_on="2026-02-04", **changed,
            )[:3] == _each([_FEB_4, _FEB_6, _FEB_20], _HALF_RENT)

    @pytest.mark.parametrize("typed", [date(2026, 8, 21), date(2026, 8, 26)])
    def test_past_the_last_saved_paycheck(self, auth_client, seed_user, kind, typed):
        """Every 2 weeks from Jan 26, Aug 10's not planned yet, made every paycheck.

        The first payday from Aug 10 on is Aug 21, so that paycheck's bill is what pays for
        Aug 10's, due on its payday or on any other day of it.
        """
        bill = recurring_item(
            seed_user, kind,
            replace(EVERY_PERIOD, unit=RecurrenceUnitEnum.WEEK, interval_n=2),
            date(2026, 1, 26), "100.00",
        )
        with signed_in_on(auth_client, _JAN_30):
            save_edit(
                auth_client, bill, starts_on=typed.isoformat(), **_repeats(_EVERY_PAYCHECK),
            )

            # Jan 26 is the 1st, and Aug 10, 196 days on, the 15th.
            assert _starts(bill) == (typed, 15)


def _an_envelope():
    """What the form posts for a bill made an envelope, from this paycheck on."""
    return {"leftover_answer_id": str(leftover_answer_for(is_envelope=True))}


class TestAnEnvelope:
    """It covers its paycheck from its payday, whatever day of it is typed."""

    @pytest.fixture(name="due_feb_11")
    def _due_feb_11(self, auth_client, seed_user):
        """A $100.00 bill every 2 paychecks, typed on Jan 30 as due Feb 11, Jan 23's paid."""
        bill = recurring_item(seed_user, "bill", _EVERY_2, _JAN_23, "100.00")
        with signed_in_on(auth_client, _JAN_30):
            _pay(auth_client, row_answering(bill, _JAN_23))
            _typed(auth_client, bill, _JAN_30, starts_on="2026-02-11")
            assert _starts(bill) == (_FEB_11, 2)
        return bill

    @pytest.fixture(name="groceries")
    def _groceries(self, auth_client, seed_user):
        """Make a $100.00 envelope at a cadence from Jan 23, unpaid or paid; while signed in."""
        def made(cadence, *, paid):
            groceries = recurring_item(seed_user, "bill", cadence, _JAN_23, "100.00")
            groceries.leftover_answer_id = leftover_answer_for(is_envelope=True)
            db.session.commit()
            if paid:
                _pay(auth_client, row_answering(groceries, _JAN_23))
            return groceries
        return made

    def test_the_open_ones_is_left_as_it_is(self, auth_client, groceries):
        """Jan 23's is still open, and covers Feb 4: nothing moves."""
        with signed_in_on(auth_client, _JAN_30):
            envelope = groceries(_EVERY_2, paid=False)
            before = _to_pay(envelope, _JAN_30)

            assert _typed(auth_client, envelope, _JAN_30, starts_on="2026-02-04") == before
            assert before[:2] == _each([_JAN_23, _FEB_20], _HUNDRED)

    def test_no_other_is_offered_the_open_ones_payday(self, auth_client, groceries):
        """Jan 23's and Feb 6's are both open on Feb 10: "Feb 12" is Feb 6's, whatever is picked.

        Jan 23's could not go to Feb 6, a day gone by, and Feb 6's would be moved to Feb 20.
        """
        today = date(2026, 2, 10)
        with signed_in_on(auth_client, today):
            envelope = groceries(EVERY_PERIOD, paid=False)
            before = _to_pay(envelope, today)

            assert listed_by(auth_client, envelope, starts_on="2026-02-12").dots == [2]
            assert _typed(auth_client, envelope, today, starts_on="2026-02-12") == before
            assert before[:3] == _each([_JAN_23, _FEB_6, _FEB_20], _HUNDRED)

    def test_a_payday_gone_by_starts_none(self, auth_client, groceries):
        """On Feb 10, "Feb 12" is in Feb 6's paycheck, which has none: Feb 20's stays next."""
        with signed_in_on(auth_client, date(2026, 2, 10)):
            envelope = groceries(_EVERY_2, paid=True)
            before = _to_pay(envelope, date(2026, 2, 10))

            assert _typed(
                auth_client, envelope, date(2026, 2, 10), starts_on="2026-02-12",
            ) == before
            assert before[0] == (_FEB_20, _HUNDRED)

    @pytest.mark.parametrize("typed", ["2026-02-04", "2026-02-06", "2026-02-11"])
    def test_otherwise_it_starts_on_a_payday(self, auth_client, groceries, typed):
        """Jan 23's is paid, and Feb 20's next: each of these is Feb 6's paycheck."""
        with signed_in_on(auth_client, _JAN_30):
            envelope = groceries(_EVERY_2, paid=True)

            assert _typed(
                auth_client, envelope, _JAN_30, starts_on=typed,
            )[:2] == _each([_FEB_6, _MAR_6], _HUNDRED)
            assert _starts(envelope)[0] == _FEB_6

    def test_a_bill_picked_to_start_one(self, auth_client, seed_user):
        """Rent due Jan 31 made an envelope every paycheck, starting with it: Jan 23's."""
        rent = recurring_item(seed_user, "bill", MONTHLY, _JAN_31, "1200.00")
        with signed_in_on(auth_client, _JAN_30):
            assert _typed(
                auth_client, rent, _JAN_30, next_due_taken_by="1",
                **_an_envelope(), **_repeats(_EVERY_PAYCHECK),
            )[:2] == _each([_JAN_23, _FEB_6], _RENT)

    @pytest.mark.parametrize("in_one_save", [True, False])
    def test_a_bill_made_one(self, auth_client, seed_user, in_one_save):
        """Due Feb 11 and made an envelope, then or with the date: Feb 6's, on its payday."""
        bill = recurring_item(seed_user, "bill", _EVERY_2, _JAN_23, "100.00")
        with signed_in_on(auth_client, _JAN_30):
            _pay(auth_client, row_answering(bill, _JAN_23))
            first = _an_envelope() if in_one_save else {}
            _typed(auth_client, bill, _JAN_30, starts_on="2026-02-11", **first)
            assert _starts(bill)[0] == (_FEB_6 if in_one_save else _FEB_11)

            left = _typed(auth_client, bill, _JAN_30, **_an_envelope())

            assert left[:2] == _each([_FEB_6, _MAR_6], _HUNDRED)

    def test_a_bill_made_one_on_the_recurring_page(self, auth_client, due_feb_11):
        """By the words under its name on that page: Feb 6's, on its payday."""
        with signed_in_on(auth_client, _JAN_30):
            _answer(auth_client, due_feb_11, is_envelope=True)

            assert _to_pay(due_feb_11, _JAN_30)[:2] == _each([_FEB_6, _MAR_6], _HUNDRED)

    def test_one_made_a_bill_again_is_due_the_day_typed(self, auth_client, due_feb_11):
        """Feb 11 was typed for it as a bill, and is what it is due as one."""
        with signed_in_on(auth_client, _JAN_30):
            _answer(auth_client, due_feb_11, is_envelope=True)
            _answer(auth_client, due_feb_11, is_envelope=False)

            assert _to_pay(due_feb_11, _JAN_30)[:2] == _each([_FEB_11, _MAR_6], _HUNDRED)

    def test_one_from_a_later_paycheck_is_a_bill_till_then(self, auth_client, due_feb_11):
        """An envelope from Mar 6's paycheck on: Feb 6's is a bill still, due Feb 11."""
        with signed_in_on(auth_client, _JAN_30):
            march = db.session.query(PayPeriod).filter_by(
                user_id=due_feb_11.user_id, start_date=_MAR_6,
            ).one()

            assert _typed(
                auth_client, due_feb_11, _JAN_30, **_an_envelope(),
                leftover_start_period_id=str(march.id),
            )[:2] == _each([_FEB_11, _MAR_6], _HUNDRED)
            assert due_feb_11.leftover_setting.is_envelope_on(_MAR_6)

    @pytest.mark.parametrize(("ends", "owed"), [
        (_FEB_5, []), (_FEB_8, [_FEB_6]), (_FEB_12, [_FEB_6]),
    ])
    def test_an_end_is_asked_of_its_payday(self, auth_client, due_feb_11, ends, owed):
        """Due Feb 6: an end of Feb 8 keeps it, before the Feb 11 typed; Feb 5 does not."""
        with signed_in_on(auth_client, _JAN_30):
            _answer(auth_client, due_feb_11, is_envelope=True)

            save_edit(auth_client, due_feb_11, **_ends(ends))

            assert _to_pay(due_feb_11, _JAN_30) == _each(owed, _HUNDRED)

    def test_so_is_one_with_no_bill_before_it(self, auth_client, seed_user):
        """Jan 23's own, unpaid, typed as due Feb 11: Feb 8 ends it after Feb 6, not Feb 5."""
        bill = recurring_item(seed_user, "bill", _EVERY_2, _JAN_23, "100.00")
        with signed_in_on(auth_client, _JAN_30):
            _typed(auth_client, bill, _JAN_30, starts_on="2026-02-11")
            assert _starts(bill) == (_FEB_11, 1)
            _answer(auth_client, bill, is_envelope=True)
            _refused_with(
                auth_client, bill,
                "This stops repeating on Feb 5, 2026, before it first happens on Feb 6, 2026",
                **_ends(_FEB_5),
            )

            assert _typed(
                auth_client, bill, _JAN_30, **_ends(_FEB_8),
            ) == [(_FEB_6, _HUNDRED)]


def test_a_card_counts_it_from_that_day(auth_client, seed_user):
    """A card bill made $600.00 every paycheck, due Feb 4, and the card trued up on Feb 2.

    At $0.00 owed on Feb 2 the $600.00 of Feb 4 is still to come, so Feb 6's payment is
    $600.00.  Counted from Jan 30, the day of the save, the $0.00 held it and Feb 6 paid $0.00.
    """
    with signed_in_on(auth_client, date(2026, 1, 29)):
        card = a_visa(seed_user)
        payoff = payday_payoff(seed_user, card)
        db.session.commit()
        true_up_card(card, "0.00", date(2026, 1, 28))
        streaming = monthly_bill(seed_user, card, date(2026, 3, 1), price="1200.00")
    with signed_in_on(auth_client, _JAN_30):
        save_edit(
            auth_client, streaming, starts_on="2026-02-04", amount="600.00",
            **_repeats(_EVERY_PAYCHECK),
        )
        assert payment_price(payoff, _FEB_6, _JAN_30) == _HALF_RENT
    with signed_in_on(auth_client, _FEB_3):
        true_up_card(card, "0.00", _FEB_2)
        db.session.expire_all()
        assert payment_price(payoff, _FEB_6, _FEB_3) == _HALF_RENT
