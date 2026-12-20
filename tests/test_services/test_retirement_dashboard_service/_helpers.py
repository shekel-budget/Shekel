"""The helpers and constants every part of this package shares: the module-level helpers of
``tests/test_services/test_retirement_dashboard_service.py``, moved verbatim by ``tools/split``.
"""

from datetime import date
from decimal import Decimal

from app import ref_cache
from app.enums import CalcMethodEnum, PaycheckLineKindEnum
from app.extensions import db
from app.models.paycheck_line import PaycheckLine
from app.models.ref import AccountType, FilingStatus
from app.models.salary_pay_entry import SalaryPayEntry
from app.models.salary_profile import SalaryProfile
from app.models.transaction_entry import TransactionEntry
from app.models.user import UserSettings
from app.services.balance_at import BalanceContext
from app.services.pay_calendar import PayCadence
from app.services import (
    account_service,
    cash_ledger,
    paycheck_calculator,
    retirement_dashboard_service,
)
from app.services.pay_rhythm import FixedDays
from app.services.projection_inputs import load_investment_params_for_accounts
from app.services.retirement_plan import load_retirement_inputs, picture_at
from app.services.salary_raises import terms_of
from tests._tax_configs import own_year_rules
from tests._test_helpers import (
    figure_source_columns,
    derived_calendar,
    generate_row_of,
    make_expense_template,
    make_investment_account,
    make_salary_profile,
    mark_purchase_settled,
    start_test_pay_list,
)


def _picture(user_id, as_of=None):
    """The retirement picture a /retirement render derives at *point*.

    The route's own two steps, in one place: build the render's inputs from its
    read pass, derive the picture.  Spelling those out per case would let a
    test drift from what the route does, and two spellings of one sequence is
    the class of defect this arc removes.

    Args:
        user_id: The owner to render for.
        as_of: The read pass's pinned day, or ``None`` for the pass's own
            default. Supplied by the cases that grade what the RENDER threads
            into its producers, which is a different question from what those
            producers do with a day handed to them directly.

    Returns:
        The :class:`~app.services.retirement_plan.RetirementPicture`.
    """
    inputs = load_retirement_inputs(BalanceContext.build(user_id, as_of=as_of))
    return picture_at(inputs, inputs.stored_plan)


#: The read pass's day these pure-unit gap cases pin.  ``compute_gap_net_biweekly``
#: takes it since pay-calendar plan step C2-f2e.  Its YEAR is the horizon
#: guard's (a retirement year before it answers the current net); the two
#: scaling cases retire in 2055, well past it, and the other three return
#: before the guard -- which is why one literal serves all five.
_AS_OF = date(2026, 3, 20)


#: The first payday of the pure cases' calendar, and the payday their
#: profiles' one pay entry is recorded from.
_FIRST_PAYDAY = date(2026, 1, 2)


def _pay_calendar(cadence_days=14):
    """The owner's calendar for the pure cases: one payday, :data:`_FIRST_PAYDAY`.

    ``compute_gap_net_biweekly`` and ``compute_pension_summary`` walk a
    profile's pay list at the calendar's rhythms since plan step
    salary:X-av-3a, so a case that reaches the walk hands one in; a derived
    calendar keeps the case free of the database.
    """
    return derived_calendar([_FIRST_PAYDAY], cadence_days=cadence_days)


def _paid(pay):
    """A transient profile paying *pay* a paycheck from :data:`_FIRST_PAYDAY`, raise-free.

    The pay list's one entry is the salary's stored fact since plan step
    salary:X-av-3a (ruling R-SAL59); with no raise the walk answers the
    entry's pay on every later payday, so a projected final year is exactly
    *pay* and the case's figures depend only on the arithmetic it grades.
    Its pay periods end six days before payday (ruling plan#3096), as every
    profile the suite builds states.
    """
    return SalaryProfile(
        pay_entries=[SalaryPayEntry(payday=_FIRST_PAYDAY, amount=Decimal(pay))],
        period_end_days_before_payday=6,
    )


def _gap_inputs(profile, cadence_days=14):
    """Wrap a profile in the bundle the producer takes.

    ``compute_gap_net_biweekly`` reads the owner's salary profiles off its
    :class:`~app.services.retirement_dashboard_service.GapInputs` since
    pay-calendar plan step C2-f2e, so the pure-unit cases build the bundle the
    one production caller builds rather than handing the values in loose.
    Two fields are inert: the producer reads neither the settings nor the
    pensions.  **The pay cadence is NOT one of them since plan step R-F16**,
    which is what divides the projected final-year salary into a paycheck --
    it read a ``pay_periods_per_year`` column off the profile until then, and
    this docstring said the field was inert.  *A third inert field, the
    bundle's STORED merit horizon, went with the setting at plan step
    salary:S3-c; the current-pay snapshot left it at plan step salary:S3-f-2a,
    when the paycheck became a per-point argument the cases below hand in as
    the engine's own breakdown (:func:`_current_paycheck`).*

    Args:
        profile: The owner's primary :class:`SalaryProfile`.
        cadence_days: Days between the owner's paydays.  Stated rather than
            fixed so a case can vary the one axis a 14-day fixture cannot
            see: at 26 the derived count equals the constant it replaced.

    Returns:
        The :class:`GapInputs` bundle.
    """
    return retirement_dashboard_service.GapInputs(
        settings=None,
        pensions=[],
        salary_profiles=[profile],
        pay_cadence=PayCadence(FixedDays(cadence_days)),
    )


def _stored_terms(profile):
    """The raise set a profile is believed under when nothing is probed: its rows.

    What :meth:`~app.services.retirement_plan.PlanPoint.terms_for` answers at
    the stored plan, spelled directly so these pure cases need no plan point.
    """
    return terms_of(profile.raises)


def _believed(pay):
    """The believed payroll ``compute_gap_net_biweekly`` takes, at the stored set.

    Since plan step salary:S3-f-2b the producer takes the current paycheck
    and the believed raise set together as one
    :class:`~app.services.retirement_dashboard_service.BelievedPayroll`; these
    cases hand in the paycheck each names under the rows' own terms.
    """
    return retirement_dashboard_service.BelievedPayroll(
        terms_for=_stored_terms, current_paycheck=pay,
    )


def _current_paycheck(
    net_pay, gross_biweekly, annual_salary, cadence=PayCadence(FixedDays(14)),
):
    """The engine's breakdown for one current paycheck, with hand-set figures.

    ``compute_gap_net_biweekly`` takes the current paycheck as the engine's own
    :class:`~app.services.paycheck_calculator.PaycheckBreakdown` since plan
    step salary:S3-f-2a (inside :func:`_believed` since S3-f-2b), and reads
    three things off it: ``net_pay``, the ``take_home_rate_pct`` the earnings
    derive from net over gross, and -- through that rate's ``None`` -- whether
    the gross is positive.  These cases are pure unit cases over the scaling
    arithmetic, so the breakdown is built here with the figures each case
    names rather than priced by the engine, which is what keeps the asserted
    numbers hand-checkable.

    Args:
        net_pay: The paycheck's net, as the case states it.
        gross_biweekly: Its gross -- the take-home rate's denominator.  A
            case may hand in ``0`` to reach the no-positive-gross arm, a
            state the engine cannot price into being.
        annual_salary: The annual figure the earnings record carries.
        cadence: The rhythm the paycheck was priced at (ruling R-SAL70):
            biweekly, the gap inputs' own, unless a case prices the current
            paycheck under an earlier era than the latest.

    Returns:
        The :class:`~app.services.paycheck_calculator.PaycheckBreakdown`.
    """
    return paycheck_calculator.PaycheckBreakdown(
        period=paycheck_calculator.PeriodInfo(
            date(2026, 1, 2), period_id=1, cadence=cadence,
        ),
        earnings=paycheck_calculator.Earnings(
            annual_salary=annual_salary,
            base_biweekly=gross_biweekly,
            gross_biweekly=gross_biweekly,
            net_pay=net_pay,
        ),
        taxes=paycheck_calculator.TaxLines(rules=own_year_rules(2026)),
    )


# ── C8: retirement projection uses the canonical entries-aware producer ─
#
# Pre-Commit-8 ``_project_retirement_accounts`` built per-account
# transaction queries with no ``selectinload(Transaction.entries)``
# and called ``balance_calculator.calculate_balances`` directly.  When
# a retirement / investment account had a Projected envelope expense
# with cleared debit entries -- unusual but a valid configuration that
# the contract must handle uniformly -- the silent-degrade seam
# (closed at the math layer by Commit 5) was the only safety net.
# Commit 8 / R-1 routes this through ``balance_resolver.balances_for``
# so the per-account ``current_balance`` input to the gap calculation
# matches the grid and /investment dashboard byte-for-byte.


def _add_envelope_expense_with_settled_entries_ret(
    db_session, *, seed_user, account, period, category_key,
    estimated, settled_amounts,
):
    """Create a Projected envelope expense with already-posted debit entries.

    Same shape as the helper used in the C8 year-end / investment
    tests; copied here so this file stays standalone.  The envelope is the
    engine's own row of a priced, every-paycheck definition on *account*
    (:func:`generate_row_of`, plan step balance:X-cf) -- the engine puts a
    row on its definition's account, which is why the definition is built
    there -- and the purchases are then recorded against it.

    **Each purchase is dated on the account's own latest asserted day and
    routed through ``mark_purchase_settled``** (plan step S1-c, ruling
    R-DH (d), finding N-132 / R8).  It carried a hardcoded ``2026-05-15`` and a
    stored ``is_cleared`` flag, which claimed the purchases were inside an
    anchor the account asserts for the frozen today (2026-03-20) -- two months
    EARLIER, a state production cannot reach.  Deriving the day from the
    account's assertion also removes the fixture's calendar dependence: it
    holds whatever day the suite runs on, which is the ``.claude/rules/testing``
    property N-131 and N-132 are both about.
    """
    template = make_expense_template(
        db_session, seed_user, amount=estimated,
        name="Retirement-side expense", category_key=category_key,
        is_envelope=True, account=account,
    )
    txn = generate_row_of(template, period)

    observed_on = cash_ledger.reconciled_through(account.id).observed_day
    for amt in settled_amounts:
        entry = TransactionEntry(
            **figure_source_columns(),
            transaction_id=txn.id, account_id=txn.account_id, owner_id=txn.user_id,
            user_id=seed_user["user"].id,
            amount=amt,
            description="Confirmed purchase",
            purchased_on=observed_on,
            is_credit=False,
        )
        db_session.add(entry)
        db_session.flush()
        mark_purchase_settled(db_session, account, entry)
    return txn


# ── C20: retirement zero-is-a-value, not "missing" (CRIT-04) ─────────
#
# Pre-Commit-20 ``retirement_dashboard_service`` resolved the SWR
# with truthiness (``or "0.04"``) in ``compute_gap_data`` while
# ``compute_slider_defaults`` used ``is None``; an explicit
# ``safe_withdrawal_rate = Decimal("0.0000")`` displayed 0.00% on
# the slider but drove the projection at 4% -- phantom $4,000/mo of
# retirement income on a $1.2M balance the slider said was zero.
# Separately, ``if params and params.assumed_annual_return:`` truthiness
# dropped any zero-return account from the balance-weighted average
# (two $100k accounts at 0% and 7% reported 7.00% instead of the true
# blended 3.50%).  Commit 20 routes both sites through one
# ``resolve_swr_fraction`` helper and replaces the weighted-return
# truthiness with explicit ``is not None`` so zero stays zero.
# See: CRIT-04, F-042, PA-04, PA-05; coding-standard E-12 ("0 vs None").


def _seed_active_salary_profile(db_session, user, scenario):
    """Attach an active salary profile so ``compute_gap_data`` reaches
    the ``_project_retirement_accounts`` path.

    The retirement dashboard's gap computation short-circuits without
    one (the net-biweekly path is gated on a salary profile being
    present), so the C20 fixtures must guarantee the projection code
    actually runs for the bug repro.
    """
    filing = db_session.query(FilingStatus).first()
    profile = SalaryProfile(
        period_end_days_before_payday=6,
        user_id=user.id,
        scenario_id=scenario.id,
        filing_status_id=filing.id,
        name="C20 Day Job",
        state_code="NC",
        is_active=True,
    )
    db_session.add(profile)
    start_test_pay_list(profile, Decimal("3076.92"))  # $80,000.00 a year / 26
    db_session.flush()
    return profile


def _make_retirement_account(user, name, anchor_balance):
    """Create a 401(k) retirement account with a dated anchor.

    ``account_service.create_account`` writes the matching
    ``AccountAnchorHistory`` row so ``balance_resolver`` reads a
    consistent dated source of truth; the C20 tests then assert
    against the resolved balance, not the raw column.
    """
    inv_type = (
        db.session.query(AccountType)
        .filter_by(name="401(k)").one()
    )
    return account_service.create_account(
        account_service.AccountSpec(
            user_id=user.id,
            account_type_id=inv_type.id,
            name=name,
            anchor_balance=anchor_balance,
        ),
    )


def _settings(seed_user):
    """Return the owner's ``UserSettings`` row."""
    return db.session.query(UserSettings).filter_by(
        user_id=seed_user["user"].id,
    ).one()


def _retiring_account(
    seed_user, seed_periods, retires_on, *, annual_return="0", **kwargs,
):
    """Build one $20,000.00 account on the first payday and a retirement date.

    Args:
        seed_user: The ``seed_user`` fixture dict.
        seed_periods: The owner's saved paychecks.
        retires_on: The planned retirement date, stored in the settings.
        annual_return: The account's assumed annual return, as a string.
        kwargs: What :func:`make_investment_account` takes besides.

    Returns:
        ``(account, params)``, *params* its ``InvestmentParams`` row.
    """
    account = make_investment_account(
        seed_user, db.session, seed_periods[0], Decimal("20000.00"), **kwargs,
    )
    params = load_investment_params_for_accounts([account])[account.id]
    params.assumed_annual_return = Decimal(annual_return)
    _settings(seed_user).planned_retirement_date = retires_on
    db.session.commit()
    return account, params


def _deduct(seed_user, account, params, amount, method=CalcMethodEnum.FLAT):
    """Have a $3,000.00 paycheck put *amount* into *account*.

    Args:
        seed_user: The ``seed_user`` fixture dict.
        account: The account paid into.
        params: Its ``InvestmentParams`` row, which comes to name the job.
        amount: Dollars, or the fraction of pay for a percentage, as a string.
        method: Which of the two *amount* is.

    Returns:
        The job's ``SalaryProfile``.
    """
    profile = make_salary_profile(
        seed_user, db.session, pay=Decimal("3000.00"),
    )
    params.salary_profile_id = profile.id
    db.session.add(PaycheckLine(
        salary_profile_id=profile.id,
        target_account_id=account.id,
        name="401k deferral",
        amount=Decimal(amount),
        calc_method_id=ref_cache.calc_method_id(method),
        paycheck_line_kind_id=ref_cache.paycheck_line_kind_id(
            PaycheckLineKindEnum.PRE_TAX_DEDUCTION,
        ),
        is_active=True,
    ))
    db.session.commit()
    return profile
