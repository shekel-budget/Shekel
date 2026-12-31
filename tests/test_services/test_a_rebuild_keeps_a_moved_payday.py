"""
Shekel Budget App -- a rebuild of the coming paydays keeps one its owner had moved (step#7747)

``pay_period_change.with_days_given``, through the door that rebuilds.  The form asks for the
days payroll scheduled, and the day one paycheck really comes is another fact, so it stands
wherever the new schedule still has that paycheck and the day is one it can be put on.
Paydays are every second Friday from Jan 2 to May 8, and today is Jan 20, inside Jan 16's
paycheck, so a rebuild starts from Jan 30's.
"""

from datetime import date
from functools import partial

import pytest

from app.enums import BusinessDayShiftEnum
from app.extensions import db
from app.models.pay_period import PayPeriod
from app.services import pay_period_admin
from app.services.balance_at import BalanceContext
from app.services.pay_calendar import calendar_for
from app.services.period_population import bring_active_templates_into_line
from tests._cadences import EVERY_PERIOD
from tests._moved_paydays import put_payday_on
from tests._recurring_items import monthly_item, recurring_item
from tests._test_helpers import freeze_today, rhythm_of

#: A day of 2026, by its month.
_jan, _feb, _mar, _jul = (partial(date, 2026, month) for month in (1, 2, 3, 7))

pytestmark = pytest.mark.usefixtures("seed_periods")


@pytest.fixture(name="on_jan_20", autouse=True)
def _on_jan_20(monkeypatch):
    """Today is Jan 20."""
    freeze_today(monkeypatch, _jan(20))


@pytest.fixture(name="owner")
def _owner(seed_user):
    """The owner's id."""
    return seed_user["user"].id


def _rebuilt(user_id, start, cadence_days=14, *, periods=8, shift=BusinessDayShiftEnum.NONE):
    """Build the coming paydays again from *start*, by the write alone."""
    pay_period_admin.regenerate_pay_periods(
        user_id, new_start_date=start, num_periods=periods,
        rhythm=rhythm_of(cadence_days, shift),
    )
    db.session.commit()


def _paydays(user_id, count=None):
    """*user_id*'s first *count* saved paydays of 2026, read from the database."""
    return [
        payday for (payday,) in db.session.query(PayPeriod.start_date)
        .filter(PayPeriod.user_id == user_id, PayPeriod.start_date >= date(2025, 12, 1))
        .order_by(PayPeriod.start_date).all()
    ][:count]


def test_built_again_as_it_was_nothing_changes(seed_user, owner):
    """Feb 13's was put on Feb 12: no payday, no bill and no transfer is on another day."""
    bill = recurring_item(seed_user, "bill", EVERY_PERIOD, _jan(2), "100.00")
    monthly = monthly_item(seed_user, "transfer", _feb(12))
    put_payday_on(owner, _feb(13), _feb(12))

    def _rows():
        """The day and the paycheck of each row, by its id."""
        db.session.expire_all()
        return {
            (type(row).__name__, row.id): (row.occurs_on, row.due_date, row.payday)
            for row in (*bill.transactions, *monthly.transfers)
        }

    paydays, rows = _paydays(owner), _rows()
    assert _feb(12) in paydays

    _rebuilt(owner, _jan(30))

    assert _paydays(owner) == paydays
    assert _rows() == rows
    bring_active_templates_into_line(BalanceContext.build(owner), _jan(20))
    db.session.commit()
    assert _rows() == rows


def test_the_first_one_rebuilt_is_asked_for_by_its_usual_day(owner):
    """Jan 30's comes on Jan 29, which is in Jan 16's paycheck as it is planned: not refused."""
    put_payday_on(owner, _jan(30), _jan(29))

    _rebuilt(owner, _jan(30))

    assert _paydays(owner, 4) == [_jan(2), _jan(16), _jan(29), _feb(13)]


def test_one_that_stays_is_followed_by_the_next(owner):
    """Jan 16's was put on Jan 19 and stays; Jan 30's is still the one after it."""
    put_payday_on(owner, _jan(16), _jan(19))

    _rebuilt(owner, _jan(30))

    assert _paydays(owner, 4) == [_jan(2), _jan(19), _jan(30), _feb(13)]


@pytest.mark.parametrize("given, now", [
    # Each week from Jan 30, Feb 12 is nearest Feb 13 still, and Feb 7 is Feb 6's.
    (_feb(12), _feb(12)), (_feb(7), _feb(13)),
])
def test_on_another_rhythm_it_stands_where_it_is_that_paycheck_still(owner, given, now):
    """Paid each week from Jan 30, with Feb 13's paycheck put on *given* before."""
    put_payday_on(owner, _feb(13), given)

    _rebuilt(owner, _jan(30), 7)

    assert _paydays(owner, 6) == [_jan(2), _jan(16), _jan(30), _feb(6), now, _feb(20)]


def test_a_paycheck_the_new_schedule_does_not_have_leaves_no_day(owner):
    """From Feb 2 on the paydays are Feb 16 and Mar 2, and none is scheduled for Feb 13."""
    put_payday_on(owner, _feb(13), _feb(12))

    _rebuilt(owner, _feb(2))

    assert _paydays(owner, 5) == [_jan(2), _jan(16), _feb(2), _feb(16), _mar(2)]


#: Jul 3 is a holiday, and the day its paycheck comes under each rule for one.
_PLANNED = {BusinessDayShiftEnum.NONE: _jul(3), BusinessDayShiftEnum.PRIOR: _jul(2)}


@pytest.mark.parametrize("given", [None, _jul(1)])
@pytest.mark.parametrize("before, after", [
    (BusinessDayShiftEnum.NONE, BusinessDayShiftEnum.PRIOR),
    (BusinessDayShiftEnum.PRIOR, BusinessDayShiftEnum.NONE),
])
def test_a_payday_the_old_rhythm_planned_is_not_one_given(owner, before, after, given):
    """Saved by the rhythm alone, Jul 3's goes where the new one pays it.

    Put on Jul 1 by its owner, it is on Jul 1 still.
    """
    _rebuilt(owner, _jan(30), periods=12, shift=before)
    assert _paydays(owner)[-1] == _PLANNED[before]
    if given is not None:
        put_payday_on(owner, _PLANNED[before], given)

    _rebuilt(owner, _jan(30), periods=12, shift=after)

    assert _paydays(owner)[-1] == (_PLANNED[after] if given is None else given)


def test_the_first_paycheck_of_a_new_rhythm_keeps_that_rhythm(monkeypatch, owner):
    """Paid each week from Feb 6, whose paycheck came on Feb 5: the next is Feb 13's still.

    The new rhythm takes Jan 30's place.  The rebuild is asked for on Feb 5, inside that
    paycheck, and states the same rhythm.
    """
    _rebuilt(owner, _feb(6), 7)
    monkeypatch.undo()
    freeze_today(monkeypatch, _feb(5))
    put_payday_on(owner, _feb(6), _feb(5))
    rhythms = calendar_for(owner).eras
    assert [era.effective_from for era in rhythms][-1] == _feb(6)

    _rebuilt(owner, _feb(13), 7, periods=2)

    assert calendar_for(owner).eras == rhythms
    assert _paydays(owner) == [_jan(2), _jan(16), _feb(5), _feb(13), _feb(20)]


def test_starting_the_schedule_over_puts_each_on_its_usual_day(owner):
    """A full reset says every payday again, so none given before is kept."""
    put_payday_on(owner, _feb(13), _feb(12))

    pay_period_admin.reset_pay_periods(owner, _jan(2), 6, rhythm_of(14))
    db.session.commit()

    assert _paydays(owner) == [
        _jan(2), _jan(16), _jan(30), _feb(13), _feb(27), _mar(13),
    ]
