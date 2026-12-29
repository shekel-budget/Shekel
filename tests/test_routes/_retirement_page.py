"""The Retirement page's assumptions rail: an owner whose plan falls short, a raise on it, and the
raise's end year saved from its row.
"""

import re
from datetime import date
from decimal import Decimal

from app import ref_cache
from app.enums import EmployerContributionTypeEnum
from app.extensions import db
from app.models.investment_params import InvestmentParams
from app.models.ref import AccountType
from app.models.salary_profile import SalaryProfile
from app.models.salary_raise import SalaryRaise
from app.models.user import UserSettings
from app.services import account_service
from app.utils.dates import add_months, display_today
from tests._salary_profiles import main_job_profile
from tests._test_helpers import make_recurring_raise

#: One recurring-raise row of the assumptions rail: ``(raise id, inner markup)``.
#: A ``<form>`` since plan step salary:S3-f-3 gave each row a Save; matched on
#: its two data attributes rather than on attribute order.
RAISE_ROW_MARKUP = (
    r'<form[^>]*data-assumption="raise_terminal_year"[^>]*'
    r'data-raise-id="(\d+)"[^>]*>(.*?)</form>'
)


def matched_401k(seed_user, db_session, type_name="401(k)"):
    """Helper to create a retirement account with investment params.

    COMMITS rather than flushes (plan step balance:X-i3): most callers go on to
    issue a request, and a request holds a transaction of its own in which an
    uncommitted account and its params do not exist.
    """
    acct_type = db_session.query(AccountType).filter_by(name=type_name).one()
    account = account_service.create_account(
        account_service.AccountSpec(
            user_id=seed_user["user"].id,
            account_type_id=acct_type.id,
            name=f"Test {type_name}",
            anchor_balance=Decimal("10000.00"),
        ),
    )
    db_session.add(account)
    db_session.flush()

    params = InvestmentParams(
        account_id=account.id,
        assumed_annual_return=Decimal("0.07000"),
        annual_contribution_limit=Decimal("23500.00"),
        employer_contribution_type_id=ref_cache.employer_contribution_type_id(
            EmployerContributionTypeEnum.MATCH,
        ),
        employer_match_percentage=Decimal("1.0000"),
        employer_match_cap_percentage=Decimal("0.0600"),
    )
    db_session.add(params)
    db_session.commit()
    return account, params


def seed_underfunded(seed_user, db_session):
    """Salary + settings retirement date + capped 401(k), no pension.

    Deterministically underfunded on both levers: the ~$80k salary
    drives a required target well over $1M (net biweekly ~ $2,200 ->
    required = net * 26 / 0.04 ~ $1.4M) while the $10k account at 7%
    with zero contributions projects to only ~$40k by +240 months --
    the contribution lever solves (and its solution, roughly
    shortfall / AF ~ $1.3M / ~1100 ~ $1,200+/period, exceeds the
    23500 / 27 = $870.37 per-period limit headroom), and retiring
    later alone cannot close the gap even at +180 months
    ($10k * 1.07^35 < $110k).  Shared by the lever-fragment (P2c) and
    readiness-fragment (P3a) route tests.
    """
    main_job_profile(seed_user)
    settings = (
        db_session.query(UserSettings)
        .filter_by(user_id=seed_user["user"].id)
        .one()
    )
    settings.planned_retirement_date = add_months(date.today(), 240)
    matched_401k(seed_user, db_session)
    db_session.commit()


def seed_forever_raise(seed_user):
    """An underfunded owner with one recurring 5% January raise, no end year.

    Effective NEXT year so the probe can end it after its first year --
    a smaller salary path, a smaller target, a higher funded ratio.
    """
    seed_underfunded(seed_user, db.session)
    profile = (
        db.session.query(SalaryProfile)
        .filter_by(user_id=seed_user["user"].id).one()
    )
    effective = display_today().year + 1
    row = make_recurring_raise(
        profile.id, db.session, effective_date=date(effective, 1, 1),
    )
    db.session.commit()
    return row.id, effective


def seed_saveable_raise(seed_user, periods, *, terminal_year=None, effective_month=1):
    """An owner with a template-backed profile and one recurring 5% raise.

    Effective the year BEFORE the current payday's (R-SAL21's fixture),
    in *effective_month*.  **It is priced only where it lands AFTER the
    profile's one pay entry** (plan step salary:X-av-3a, ruling R-SAL59:
    a raise landing on or before the entry is already in it), and the
    entry sits on the first of *periods*.  So believed forever it has
    applied twice by the current payday, and believed through its first
    year only once -- the case in which a Save that ends it after its
    first year moves TODAY's paycheck -- only where the caller's calendar
    opens before its first landing; see ``test_the_rail_saves.py``'s
    ``test_an_end_year_is_written_and_the_paychecks_regenerated``.
    Every other caller grades the row's write, saving ``effective + 2`` or
    later: the entry can hold every landing through ``effective + 1``,
    and the Save refuses an end year that leaves no paycheck the raise
    (ruling#3492).

    Returns:
        ``(raise id, effective year, profile id)``.
    """
    current_payday = max(
        period.start_date for period in periods
        if period.start_date <= display_today()
    )
    seed_underfunded(seed_user, db.session)
    profile = (
        db.session.query(SalaryProfile)
        .filter_by(user_id=seed_user["user"].id).one()
    )
    effective = current_payday.year - 1
    row = make_recurring_raise(
        profile.id, db.session, effective_date=date(effective, effective_month, 1),
        terminal_year=terminal_year,
    )
    db.session.commit()
    return row.id, effective, profile.id


def save_end_year(auth_client, raise_id, mode, year, *, htmx=True):
    """POST one row's pair as its form emits it; return the response."""
    return auth_client.post(
        "/retirement/settings",
        data={
            f"raise_end_mode_{raise_id}": mode,
            f"raise_end_year_{raise_id}": year,
        },
        headers={"HX-Request": "true"} if htmx else {},
    )


def stored_end_year(raise_id):
    """The row's ``(terminal_year, version_id)`` as the database holds it."""
    db.session.expire_all()
    row = db.session.get(SalaryRaise, raise_id)
    return row.terminal_year, row.version_id


def raise_row(html, raise_id):
    """The rendered row for *raise_id*, or fail."""
    rows = dict(re.findall(RAISE_ROW_MARKUP, html, re.S))
    assert str(raise_id) in rows, f"no rendered row for raise {raise_id}"
    return rows[str(raise_id)]
