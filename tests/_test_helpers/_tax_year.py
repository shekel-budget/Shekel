"""The year the Taxes tab's suites price: a salary profile, the year's 26 paydays, and those
paydays as the app reads them.
"""

from datetime import date, timedelta
from decimal import Decimal

from app.extensions import db
from app.models.pay_period import PayPeriod
from app.models.ref import FilingStatus
from app.models.salary_profile import SalaryProfile
from app.services.pay_calendar import calendar_for

from ._salary_and_entries import start_test_pay_list


#: The profile columns :func:`make_tax_profile` sets unless a case names its own:
#: one active North Carolina job with no W-4 amounts and no dependents.
_PROFILE_COLUMNS = {
    "name": "Tax Year Profile",
    "state_code": "NC",
    "additional_income": Decimal("0.00"),
    "additional_deductions": Decimal("0.00"),
    "qualifying_children": 0,
    "other_dependents": 0,
    "sort_order": 0,
}


def make_tax_profile(
    seed_user,
    *,
    filing_status_name="single",
    pay="5000.00",  # $130,000.00 a year / 26
    first_payday=date(2026, 1, 2),
    **columns,
):
    """Build and flush an active salary profile, which prices under the shipped law.

    The pay is $130,000.00 a year unless a case says otherwise, $5,000.00 a paycheck at 26 with
    no residue; $10,000.00 crosses the 2026 Social Security wage base mid-year.

    Args:
        seed_user: The ``seed_user`` fixture's mapping, whose profile it is.
        filing_status_name: The filing status, by its stored name.
        pay: What one paycheck pays.
        first_payday: The day the pay list starts: the 2026 calendar's first payday unless a case
            prices another year (2025's is 2025-01-03, 26 x 14 days earlier).  It is a payday
            whether the case has saved the year's periods or not, since it is 52 x 14 days on
            from the seed owner's 2024 bootstrap.
        **columns: :class:`SalaryProfile` columns that replace :data:`_PROFILE_COLUMNS`' entries.
            A second profile needs a ``name`` of its own, since
            ``uq_salary_profiles_user_scenario_name`` forbids two of one name for one owner.

    Returns:
        The profile.
    """
    filing_status = db.session.query(FilingStatus).filter_by(name=filing_status_name).one()
    profile = SalaryProfile(
        period_end_days_before_payday=6,
        user_id=seed_user["user"].id,
        scenario_id=seed_user["scenario"].id,
        filing_status_id=filing_status.id,
        is_active=True,
        **{**_PROFILE_COLUMNS, **columns},
    )
    db.session.add(profile)
    start_test_pay_list(profile, Decimal(pay), first_payday)
    db.session.flush()
    return profile


def make_full_year_periods(user, count=26, start=date(2026, 1, 2)):
    """Save *count* biweekly pay periods from *start*, and return them.

    The default is all of 2026, 2026-01-02 to 2026-12-18.  ``seed_periods`` saves ten, and a year's
    tax needs every paycheck of it: the Social Security wage base is crossed at the nineteenth.
    The seed owner's first period is a 2024 one, so none of theirs falls in the year.
    """
    periods = [
        PayPeriod(user_id=user.id, start_date=start + timedelta(days=14 * step))
        for step in range(count)
    ]
    db.session.add_all(periods)
    db.session.flush()
    return periods


def paychecks_of(user_id, first_payday=date(2026, 1, 2)):
    """The owner's paychecks of *first_payday*'s year, 14 days apart, as the engine takes them.

    The app's own rule for this is ``tax_withholding_service.year_paydays``.  The days are written
    out here, a biweekly owner's from the year's first payday to its last whether they are saved or
    not, so that a figure graded over these paychecks does not take them from the code it grades:
    all of 2026 is 26 of them, 2026-01-02 to 2026-12-18.  A day the calendar pays nobody on is a
    ``KeyError``.
    """
    days = [first_payday + timedelta(days=14 * step) for step in range(27)]
    by_day = {
        period.start_date: period
        for period in calendar_for(user_id).axis(first_payday, days[-1])
    }
    return tuple(by_day[day] for day in days if day.year == first_payday.year)
