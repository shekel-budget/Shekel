"""A job's NC-4 reaches its paycheck's state line: the allowances, a blank one, and line 2.

step#2682 (ruling#5239, ruling#5240, ruling#5241): North Carolina's state line
is NC-30's Annualized Method on the profile's own NC-4.  The formula's cases
are ``test_tax_calculator/test_state_withholding.py``'s; these grade that the
engine hands it the PROFILE's two entries (task#5410), which nothing tested
before an adversarial review left two mutants of ``_bracket_state`` alive:
line 2 replaced by $0, and a blank allowances box read as 0.

Each case prices one paycheck with no pay stub on the shipped law's 2026
North Carolina figures for a head of household, the status whose own
deduction ($19,125) differs from the single filer's ($12,750) that NC-30
withholds an employee with no NC-4 under, so a blank box and a 0 price
differently.  $3,000.00 a paycheck, biweekly (26 a year), no lines, so the
taxable pay is the gross; 2026's withholding rate is 3.99% + 0.1% = 4.09%.
"""

from datetime import date
from decimal import Decimal
from types import SimpleNamespace

import pytest

from app.extensions import db
from app.models.ref import FilingStatus
from app.services.paycheck_calculator import calculate_paycheck
from tests._tax_configs import payroll_on, tax_configs_for
from tests._test_helpers import payroll_basis
from tests.test_services._paycheck_stand_ins import FakeProfile

from ._helpers import _period


def _head_of_household_law_2026():
    """The shipped law's 2026 set for a North Carolina head of household.

    Sliced by the resolver's own two steps (``tax_configs_for``) from a
    stand-in carrying the two fields it reads, so the figures are the law's
    and not a fake's.
    """
    status = db.session.query(FilingStatus).filter_by(name="head_of_household").one()
    job = SimpleNamespace(
        id=0, name="Head of household job", filing_status_id=status.id, state_code="NC",
    )
    return tax_configs_for(job, 2026)


@pytest.mark.parametrize("allowances, additional, expected", [
    # No NC-4 on file: single with no allowances (Section 13).
    #   (78,000 - 12,750) x 0.0409 / 26 = 2,668.725 / 26 = 102.6433 -> 103
    pytest.param(None, "0.00", "103.00", id="no NC-4 on file"),
    # An NC-4 claiming 0: the head of household's own deduction.
    #   (78,000 - 19,125) x 0.0409 / 26 = 2,407.9875 / 26 = 92.6149 -> 93
    pytest.param(0, "0.00", "93.00", id="0 allowances"),
    # Line 2 is added after the rounding: 93 + 20.
    pytest.param(0, "20.00", "113.00", id="0 allowances and $20 on line 2"),
    # 4 allowances take 4 x 2,500 = 10,000 more out of the year's pay:
    #   (78,000 - 19,125 - 10,000) x 0.0409 / 26 = 1,998.9875 / 26 = 76.8841 -> 77
    #   77 + 20 = 97
    pytest.param(4, "20.00", "97.00", id="4 allowances and $20 on line 2"),
])
def test_the_profiles_nc4_prices_its_state_line(app, allowances, additional, expected):
    """The state line is NC-30's on the job's own allowances and line 2, as worked by hand."""
    profile = FakeProfile(
        pay=Decimal("3000.00"), pay_from=date(2026, 1, 16), created_at=date(2026, 1, 1),
    )
    profile.state_withholding_allowances = allowances
    profile.state_extra_withholding = Decimal(additional)
    period = _period(start_date=date(2026, 1, 16), period_id=1)

    with app.app_context():
        law = _head_of_household_law_2026()
    result = calculate_paycheck(payroll_on(payroll_basis(profile, [period]), {2026: law}), period)

    assert result.earnings.taxable_income == Decimal("3000.00")
    assert result.taxes.state == Decimal(expected)
