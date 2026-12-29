"""Salary profiles: each with its pay list and the template it prices, a raise on one, one archived
through its page, and the form of a paycheck line.
"""

from datetime import date
from decimal import Decimal

from app.extensions import db
from app.models.category import Category
from app.models.ref import CalcMethod, FilingStatus, PaycheckLineKind, RaiseType, TransactionType
from app.models.salary_profile import SalaryProfile
from app.models.salary_raise import SalaryRaise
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


def job_paying(
    user_id: int, scenario_id: int, *,
    pay: str = "4000.00",  # $104,000.00 a year / 26
) -> SalaryProfile:
    """Create an active SalaryProfile for the user.

    Helper isolates the FilingStatus lookup + required-column boilerplate
    so each test reads as fixture composition rather than ORM ceremony.
    """
    filing = db.session.query(FilingStatus).first()
    profile = SalaryProfile(
        period_end_days_before_payday=6,
        user_id=user_id,
        scenario_id=scenario_id,
        filing_status_id=filing.id,
        name="Test Salary",
        state_code="NC",
        is_active=True,
    )
    db.session.add(profile)
    start_test_pay_list(profile, Decimal(pay))
    db.session.flush()
    return profile


def paycheck_of(seed_user, profile, *, name="Paycheck", account=None):
    """Create an Income template and link ``profile`` to it.

    The producer treats a transaction as salary-linked iff its
    ``template_id`` maps to an active SalaryProfile for the scenario, so
    the test must set ``profile.template_id`` to the created template.

    **It carries a cadence and states NO price**, and the second is not a
    choice this fixture gets to make.  The cadence is what lets the engine
    write the definition's rows (:func:`generate_row_of`, plan step
    balance:X-cf).  A salary-linked definition's amount is DERIVED rather
    than stated (``template_amount_service.owns_its_amount`` is False once
    the profile names it), so ``set_amount`` on it would set the scalar and
    open no series, and amount rule 3 refuses such a row at that arm before
    any series is read (``_stated_amount``) -- which is what keeps a
    dispatch that fell through to rule 3 from answering the scalar's
    ``$4,000.00``, the profile's own no-raise net.  Measured under review
    2026-09-11: ``_rule_within_definition`` mutated to answer TEMPLATE fails
    here with that refusal, not with an empty-series one.

    Args:
        seed_user: The seeded owner bundle.
        profile: The :class:`~app.models.salary_profile.SalaryProfile` that
            prices this definition's rows; its ``template_id`` is set here.
        name: The definition's name.
        account: The account the paycheck lands on; the seed user's checking
            account when omitted.  The engine puts a row on its definition's
            account, so a case wanting the paycheck on an HYSA says so here.
    """
    income_type = (
        db.session.query(TransactionType).filter_by(name="Income").one()
    )
    category = next(iter(seed_user["categories"].values()))
    template = TransactionTemplate(
        user_id=seed_user["user"].id,
        newest_account_id=(seed_user["account"] if account is None else account).id,
        category_id=category.id,
        transaction_type_id=income_type.id,
        leftover_answer_id=leftover_answer_for(),
        name=name,
    )
    db.session.add(template)
    db.session.flush()
    # The definition first, then the cadence onto it (plan step R-F6).
    make_every_period_rule(template)
    profile.template_id = template.id
    db.session.flush()
    return template


def job_and_its_paycheck(seed_user):
    """Return an ACTIVE salary profile and the template it prices, both flushed.

    A real profile with real pay, because a case that archives one is about the
    difference between what the paycheck engine answers and what the template's
    scalar does -- a planted derivation could not express it.
    """
    profile = job_paying(seed_user["user"].id, seed_user["scenario"].id)
    return profile, paycheck_of(seed_user, profile)


def one_time_raise(
    profile: SalaryProfile, *, percentage: str = "0.0300",
    effective_month: int = 3, effective_year: int = 2026,
) -> SalaryRaise:
    """Attach a one-time percentage raise to the profile."""
    merit = db.session.query(RaiseType).filter_by(name="merit").one()
    salary_raise = SalaryRaise(
        salary_profile_id=profile.id,
        raise_type_id=merit.id,
        effective_date=date(effective_year, effective_month, 1),
        percentage=Decimal(percentage),
        is_recurring=False,
    )
    db.session.add(salary_raise)
    db.session.flush()
    return salary_raise


def archive_profile(auth_client, profile):
    """Archive *profile* through the DOOR, and return its response.

    **It drives the route rather than reproducing its body**, which an
    adversarial review of this step required: a fixture that re-spelled
    ``delete_profile``'s sequence would grade the fixture's ordering, and two
    spellings of one sequence with no reconciler is the shape (``CLAUDE.md``
    rule 14) this whole file is about.  The service's order-sensitivity is
    demonstrated separately, on the service, by
    :class:`TestArchivingFreezesWhatItWasPricing`'s
    ``test_freezing_after_the_flag_would_record_the_vestigial_scalar``.

    Args:
        auth_client: The authenticated test client.
        profile: The profile to archive.

    Returns:
        The route's response.
    """
    return auth_client.post(
        f"/salary/{profile.id}/delete", follow_redirects=True,
    )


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
