"""What a filer's tax years come to, read once each for a read pass (step#7648).

What a year is worked out from is graded through the Taxes tab
(``test_services/test_tax_report_service``); here, what asks for a year's refund: which half is
which return's, that a year not worked out is no year of nothing, and that each is worked out once.
"""

from datetime import date
from decimal import Decimal

import pytest

from app.enums import TaxReturnKindEnum
from app.extensions import db
from app.services.balance_at import BalanceContext
from app.services.tax_refund import EstimatedTaxYear, tax_year_settled_on
from app.services.tax_report_service import compute_tax_report
from app.services.uncovered_tax_year import UncoveredTaxYear
from tests._tax_returns import (
    FEDERAL,
    FEDERAL_2026,
    FEDERAL_OWED_2027,
    STATE,
    STATE_2026,
    STATE_2027,
    years_of_pay,
)
from tests._test_helpers import make_tax_profile, rebuild_calendar

#: A day inside the saved paychecks, before any of the years is over.
_TODAY = date(2026, 3, 1)


def _tax_years(owner):
    """The owner's tax years, as a fresh read pass holds them."""
    return BalanceContext.build(owner["user"].id, as_of=_TODAY).amounts().tax_years


@pytest.mark.parametrize("kind, year, comes_to", [
    (FEDERAL, 2026, FEDERAL_2026),
    (FEDERAL, 2027, -FEDERAL_OWED_2027),
    (STATE, 2026, STATE_2026),
    (STATE, 2027, STATE_2027),
])
def test_each_return_comes_to_its_own_figure(seed_user, kind, year, comes_to):
    """Federal and state apart, what is owed below zero, and each the tab's own figure."""
    years_of_pay(seed_user)

    assert _tax_years(seed_user).refund_of(kind, year) == comes_to
    shown = compute_tax_report(seed_user["user"].id, year, _TODAY).refund
    assert {FEDERAL: shown.federal_refund, STATE: shown.state_refund}[kind] == comes_to


def test_a_year_with_a_paycheck_missing_has_no_figure(seed_user):
    """The records open on the sixth payday and no stub says what came before: None, not $0.00."""
    rebuild_calendar(seed_user["user"].id, date(2026, 3, 13), 10, 14)
    make_tax_profile(seed_user, first_payday=date(2026, 3, 13))
    db.session.commit()
    tax_years = _tax_years(seed_user)

    assert isinstance(tax_years.of(2026), UncoveredTaxYear)
    for kind in TaxReturnKindEnum:
        assert tax_years.refund_of(kind, 2026) is None


def test_no_job_has_no_figure(seed_user):
    """A filer with no active salary profile has nothing to work a year out from."""
    profile = years_of_pay(seed_user)
    profile.is_active = False
    db.session.commit()
    tax_years = _tax_years(seed_user)

    assert tax_years.of(2026) is None
    assert tax_years.refund_of(FEDERAL, 2026) is None


def test_a_year_that_comes_to_nothing_is_a_figure(seed_user):
    """2025 ended before the job's first payday: nothing was withheld and nothing is owed."""
    years_of_pay(seed_user)
    tax_years = _tax_years(seed_user)

    assert isinstance(tax_years.of(2025), EstimatedTaxYear)
    assert tax_years.refund_of(FEDERAL, 2025) == Decimal("0.00")


def test_a_year_is_worked_out_once_for_a_pass(seed_user):
    """Two asks of one year, whichever return they are of, read one working-out."""
    years_of_pay(seed_user)
    tax_years = _tax_years(seed_user)
    first = tax_years.of(2026)

    tax_years.refund_of(FEDERAL, 2026)
    tax_years.refund_of(STATE, 2026)

    assert tax_years.of(2026) is first
    assert tax_years.of(2027) is not first


@pytest.mark.parametrize("day, year", [
    (date(2027, 1, 1), 2026), (date(2027, 12, 31), 2026), (date(2028, 1, 1), 2027),
])
def test_money_settles_the_year_before_its_day(day, year):
    """The first and last days of a calendar year both settle the year before it."""
    assert tax_year_settled_on(day) == year
