"""The helpers and constants every part of this package shares: the module-level helpers of
``tests/test_services/test_tax_report_service.py``, moved verbatim by ``tools/split``.
"""

from datetime import date
from decimal import Decimal

from app import ref_cache
from app.enums import PaycheckLineKindEnum, WithholdingKindEnum
from app.extensions import db
from app.models.paycheck_line import PaycheckLine
from app.models.ref import CalcMethod
from app.services import paycheck_calculator
from tests._tax_configs import payroll_on, tax_configs_for
from tests._test_helpers import (
    add_test_pay_stub,
    make_flat_paycheck_line,
    make_tax_profile,
    payroll_basis,
    rebuild_calendar,
    record_test_pay_stub_year_to_date,
)


ZERO = Decimal("0")

#: The four taxes a stub prints, in the order the cases write their figures.
_TAXES = (
    WithholdingKindEnum.FEDERAL_INCOME, WithholdingKindEnum.STATE_INCOME,
    WithholdingKindEnum.SOCIAL_SECURITY, WithholdingKindEnum.MEDICARE,
)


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
    flat = db.session.query(CalcMethod).filter_by(name="flat").one()
    ded = PaycheckLine(
        salary_profile_id=profile.id,
        paycheck_line_kind_id=ref_cache.paycheck_line_kind_id(kind),
        calc_method_id=flat.id,
        name=name,
        amount=Decimal(amount),
    )
    db.session.add(ded)
    db.session.flush()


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


def an_owner_with_two_deductions(
    seed_user, opens=date(2026, 3, 13), health=PaycheckLineKindEnum.PRE_FICA_DEDUCTION,
):
    """An owner paid ``$5,000.00`` every 14 days, whose records open on *opens*.

    A single North Carolina filer with a ``$200.00`` "401k" line of the kind
    "Pre-tax, income tax only" and a ``$100.00`` "Health" line, each on every
    paycheck.  2026's paydays are 2026-01-02 to 2026-12-18, 26 of them, and
    the default *opens* is the sixth, so its first five are before the records.

    Args:
        seed_user: The ``seed_user`` fixture's mapping, whose schedule is rebuilt.
        opens: The first payday the records hold.
        health: The kind the Health line has on the salary page.

    Returns:
        The profile, and its lines ``(401k, Health)``.
    """
    rebuild_calendar(seed_user["user"].id, opens, 10, 14)
    profile = make_tax_profile(seed_user, first_payday=opens)
    lines = (
        make_flat_paycheck_line(
            profile, "401k", "200.00", PaycheckLineKindEnum.PRE_TAX_DEDUCTION,
        ),
        make_flat_paycheck_line(profile, "Health", "100.00", health),
    )
    db.session.commit()
    return profile, lines


def a_stub_of_the_year(profile, lines, payday, year_to_date):
    """A stub of :func:`an_owner_with_two_deductions`' paycheck and its year to date, committed.

    It prints the Health line as "Pre-tax, all payroll taxes".  Its eight tax
    figures are made up.

    Args:
        profile: The owner's profile.
        lines: Its lines ``(401k, Health)``.
        payday: The stub's payday.
        year_to_date: ``(gross, 401k, Health)`` for the year so far;
            ``(gross,)`` for a stub saved before its deductions' were asked
            for, and ``()`` for one saved before any were.

    Returns:
        The stub.
    """
    retirement, health = lines
    stub = add_test_pay_stub(
        profile, payday, "5000.00",
        taxes=dict(zip(_TAXES, ("530.00", "180.00", "303.80", "71.05"))),
        lines=(
            (retirement, "200.00"),
            (health, "100.00", PaycheckLineKindEnum.PRE_FICA_DEDUCTION),
        ),
    )
    if year_to_date:
        gross, *deductions = year_to_date
        record_test_pay_stub_year_to_date(
            stub, gross, dict(zip(_TAXES, ("6900.00", "2340.00", "3952.50", "924.38"))),
            deductions=dict(zip(lines, deductions)),
        )
    db.session.commit()
    return stub
