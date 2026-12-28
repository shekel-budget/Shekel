"""The helpers and constants every part of this package shares: the module-level helpers of
``tests/test_services/test_tax_report_service.py``, moved verbatim by ``tools/split``.
"""

from decimal import Decimal

from app import ref_cache
from app.enums import PaycheckLineKindEnum
from app.extensions import db as _db
from app.models.paycheck_line import PaycheckLine
from app.models.ref import CalcMethod
from app.services import paycheck_calculator
from tests._tax_configs import payroll_on, tax_configs_for
from tests._test_helpers import payroll_basis


ZERO = Decimal("0")


# ── Helpers ───────────────────────────────────────────────────────


def _add_pretax_deduction(
    profile, amount, name="401k", kind=PaycheckLineKindEnum.PRE_TAX_DEDUCTION,
):
    """Add a flat pre-tax deduction taken every period (26/year).

    ``kind`` is which of the two pre-tax kinds the line is (plan step
    salary:S11-e): the default, "Pre-tax, income tax only" (a 401k), leaves
    the income-tax base alone; ``PRE_FICA_DEDUCTION``, "Pre-tax, all payroll
    taxes" (a Health premium), leaves the Social Security and Medicare wages
    as well.
    """
    flat = _db.session.query(CalcMethod).filter_by(name="flat").one()
    ded = PaycheckLine(
        salary_profile_id=profile.id,
        paycheck_line_kind_id=ref_cache.paycheck_line_kind_id(kind),
        calc_method_id=flat.id,
        name=name,
        amount=Decimal(amount),
    )
    _db.session.add(ded)
    _db.session.flush()


def _project_sum(profile, year, periods):
    """Independent oracle: sum ``project_salary`` over *periods*.

    Same configs SSOT and engine as the producer (one year's law: no case
    here seeds a pay stub, the only thing that reads another year's since
    plan step salary:S11-c-2c, ruling **R-SAL77**).  For the
    flat, sub-cap, no-deduction scenarios here the full-context and
    subset-restart projections coincide (all figures below the 184,500 SS
    wage base and 200,000 Medicare surtax threshold), so this stays a
    genuinely independent check of the producer's dollar values.

    **Since plan step balance:X-bh-1 there is no "subset restart" to
    coincide with**: the engine reads the year's paydays off the owner's
    CALENDAR, which this oracle is now handed too, so both sides carry the
    same year-to-date context and what stays independent is the period
    SUBSET each is asked to sum.
    """
    configs = tax_configs_for(profile, year)
    breakdowns = paycheck_calculator.project_salary(
        payroll_on(payroll_basis(profile, periods), {2026: configs}),
        periods,
    )
    return {
        "wages": sum((b.earnings.taxed_gross for b in breakdowns), ZERO),
        "federal": sum((b.taxes.federal for b in breakdowns), ZERO),
        "state": sum((b.taxes.state for b in breakdowns), ZERO),
        "ss": sum((b.taxes.social_security for b in breakdowns), ZERO),
        "medicare": sum((b.taxes.medicare for b in breakdowns), ZERO),
    }
