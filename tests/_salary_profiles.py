"""Salary profiles, each with its template and its pay list, and the form of a paycheck line."""

from decimal import Decimal

from app.extensions import db
from app.models.category import Category
from app.models.ref import CalcMethod, FilingStatus, PaycheckLineKind, TransactionType
from app.models.salary_profile import SalaryProfile
from app.models.transaction_template import TransactionTemplate
from tests._test_helpers import leftover_answer_for, make_every_period_rule, start_test_pay_list


def _single_filer(seed_user, name, pay, **more):
    """A flushed salary profile *name* paying *pay* a paycheck, and the template it prices.

    Args:
        seed_user: The ``seed_user`` fixture dict (the owner).
        name: The profile's name and its template's.
        pay: What each paycheck pays before anything is taken, as a string.
        **more: Anything else the profile's row states.
    """
    category = db.session.query(Category).filter_by(
        user_id=seed_user["user"].id, group_name="Income", item_name="Salary",
    ).first()
    if category is None:
        category = Category(
            user_id=seed_user["user"].id, group_name="Income", item_name="Salary",
        )
        db.session.add(category)
        db.session.flush()

    template = TransactionTemplate(
        user_id=seed_user["user"].id,
        newest_account_id=seed_user["account"].id,
        category_id=category.id,
        transaction_type_id=db.session.query(TransactionType).filter_by(name="Income").one().id,
        leftover_answer_id=leftover_answer_for(),
        name=name,
    )
    db.session.add(template)
    db.session.flush()
    # The definition first, then the cadence onto it (plan step R-F6).
    make_every_period_rule(template)

    profile = SalaryProfile(
        period_end_days_before_payday=6,
        user_id=seed_user["user"].id,
        scenario_id=seed_user["scenario"].id,
        template_id=template.id,
        filing_status_id=db.session.query(FilingStatus).filter_by(name="single").one().id,
        name=name,
        **more,
    )
    db.session.add(profile)
    start_test_pay_list(profile, Decimal(pay))
    db.session.flush()
    return profile


def main_job_profile(seed_user, name="Main Job"):
    """A profile paying $80,000.00 a year and naming no state, flushed.

    A second profile for the same owner needs a name of its own
    (``uq_salary_profiles_user_scenario_name``).
    """
    return _single_filer(seed_user, name, "3076.92")  # $80,000.00 a year / 26


def day_job_profile(seed_user):
    """A profile in North Carolina paying $75,000.00 a year, committed."""
    profile = _single_filer(
        seed_user, "Day Job", "2884.62", state_code="NC",  # $75,000.00 a year / 26
    )
    db.session.commit()
    return profile


def paycheck_line_form(name, amount="100.00", **cadence):
    """Every non-cadence control the line form renders, plus *cadence*.

    Built to the FORM's control list rather than hand-picked: a browser posts
    every enabled control the template renders, empties included, and
    ``TestDeductionCadenceForm.test_the_payload_is_what_the_form_renders``
    pins this helper's keys to the rendered form in both directions.  The
    SPAN controls (plan step salary:R18-c) post what the rendered form posts
    beside a cadence: a BLANK start (the opening payday), the bound's select
    on its rendered ``never`` (it has no empty option), and the bound's two
    value boxes empty; a case that states a span passes it in *cadence*.
    """
    pre_tax = db.session.query(PaycheckLineKind).filter_by(name="pre_tax_deduction").one()
    flat_method = db.session.query(CalcMethod).filter_by(name="flat").one()
    return {
        "version_id": "",
        "name": name,
        "paycheck_line_kind_id": str(pre_tax.id),
        "target_account_id": "",
        "calc_method_id": str(flat_method.id),
        "amount": amount,
        "annual_cap": "",
        "inflation_rate": "",
        "inflation_effective_month": "",
        "starts_on": "",
        "repeats_on": "",
        "recurrence_end_mode": "never",
        "end_date": "",
        "max_occurrences": "",
        **cadence,
    }
