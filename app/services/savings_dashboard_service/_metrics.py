"""
Shekel Budget App -- Savings Dashboard: emergency-fund and debt metrics.

Average monthly expenses (the higher of what recently left checking and the
committed-template floor), the DTI band the aggregate debt summary carries
(the summary itself is :mod:`._debt_summary`'s), the canonical current-pay
producer (the owner's active profiles' net and gross for the current period,
summed), and the liquid balance sum that feeds the emergency fund.  No Flask
imports.
"""

from dataclasses import dataclass
from decimal import Decimal, ROUND_HALF_UP

from sqlalchemy.orm import joinedload

from app import ref_cache
from app.enums import AcctTypeEnum, TxnTypeEnum
from app.extensions import db
from app.models.account import Account
from app.models.salary_profile import SalaryProfile
from app.models.transaction_template import TransactionTemplate
from app.models.transfer_template import TransferTemplate
from app.services import (
    obligations_aggregator,
)
from app.services.account_projection import pays_a_card
from app.services.balance_at import BalanceContext, expenses_paid_from
from app.services.cash_ledger import is_card_payment_definition
from app.services.definition_accounts import accounts_of, moves_money_in
from app.services.pay_calendar import DerivedPeriod, PayCadence, PayCalendar
from app.services.recurring_transfer_query import account_paid_into
from app.services.savings_dashboard_service._types import (
    AccountProjection,
    _DashboardCoreData,
)

_DTI_HEALTHY_THRESHOLD = Decimal("36")
_DTI_HIGH_THRESHOLD = Decimal("43")

#: How many paychecks, the current one the last, the recent average covers.
_RECENT_PAYCHECKS = 6


@dataclass(frozen=True)
class CurrentPay:
    """What the owner's ACTIVE salary profiles pay this period, summed.

    The two figures this page reads off a paycheck and nothing else (plan step
    **salary:C12-b**): the net an income-relative goal is stated in multiples
    of, and the gross the debt-to-income denominator is a month of.  A
    :class:`~app.services.paycheck_calculator.PaycheckBreakdown` was carried
    here until C12-b, one profile's, chosen by an unordered ``.first()``; a
    two-job owner's "current paycheck" is the SUM over their profiles
    (ruling **R-SAL26**), and two breakdowns do not add, so the value is the
    two totals the page consumes.  Absent as a whole (``None`` from
    :func:`_current_pay`) when there is no current period or no active
    profile -- absence of an income source is not a ``$0.00`` income (E-12).

    **It carries the rhythm the paycheck was priced at** (ruling
    **R-SAL70**, plan step salary:X-av-2), because both readers leave paycheck
    space -- the debt-to-income denominator is a MONTH of gross, a goal stated
    in months of income a month of net -- and the conversion must use the
    count the figures were divided by.  They converted at ``cadence_for``,
    the LATEST era's rhythm, which agreed with the engine only while the
    engine divided every paycheck by that same count: once X-av-2 priced a
    payday at its own era's count, an owner paid monthly today with a
    biweekly rhythm recorded to start later would have read a ``$5,000.00``
    paycheck as ``$10,833.33`` a month (made-up figures).

    Attributes:
        net_biweekly: The summed net pay for one paycheck, off the pass's
            pricer, each profile's taxes priced from its own pay stubs (plan
            step salary:S11-c-2c; its calibration until then).
        gross_biweekly: The summed gross for the same paycheck.
        cadence: The rhythm that paycheck was priced at, off the priced
            paychecks' own :attr:`~app.services.paycheck_calculator.PeriodInfo
            .cadence` -- one value for every profile summed, because each is
            priced by the pass's one pricer on the pass's one calendar for
            the one payday.
    """

    net_biweekly: Decimal
    gross_biweekly: Decimal
    cadence: PayCadence


@dataclass(frozen=True)
class DtiMetrics:
    """The debt-to-income block -- present as a whole, or absent as a whole.

    ONE nullable field replacing three parallel ones (plan step X-s3, ruling
    R-BD, finding N-106).  ``dti_ratio``, ``dti_label`` and
    ``gross_monthly_income`` were three keys written together in one branch and
    set to ``None`` together in the other, so "the user has no income data" was
    a state spelled three ways -- and read as three predicates across two
    templates (the cockpit footer tested ``dti_ratio``, the dashboard debt
    track tested ``dti_ratio`` for its tooltip and ``dti_label`` for its
    badge).  A ``DtiMetrics | None`` makes the half-populated combination
    unrepresentable and leaves the consumers ONE thing to ask.

    **ONE stored fact**, and the band label is a :attr:`label` property over
    it.  Storing a value that is a pure function of another field is how a
    summary comes to contradict itself, and this package already had the
    answer -- see that property.

    It carried ``gross_monthly_income`` too, the engine-derived denominator,
    and X-s3's own adversarial review found it had ZERO ``app/`` readers
    (AST-verified; no template renders it either) -- an input already spent
    computing :attr:`ratio`, which is byte-for-byte the reason plan step X-s1
    refused to carry a milestone's ``date`` into the chart payload.  Applying
    this step's own thesis to this step's own new code deleted it (developer
    ruling, 2026-07-28).  The biweekly -> monthly conversion it used to pin
    directly stays pinned through the ratio: :attr:`ratio` is
    ``total_monthly_payments / gross_monthly``, and the numerator is asserted
    on its own, so a wrong gross still shows.

    Attributes:
        ratio: Monthly debt payments as a PERCENT of gross monthly income,
            quantized to one decimal place (e.g. ``Decimal("34.2")``).
    """

    ratio: Decimal

    @property
    def label(self) -> str:
        """The health band this ratio falls in: healthy / moderate / high.

        DERIVED, not stored, so it cannot contradict :attr:`ratio` -- the same
        reason :attr:`~.._debt_line.LoanPayoffOutlook.is_loan_free` is a
        property ("derived rather than stored so it cannot contradict the other
        two"), and the same reason ruling R-AZ deleted the Horizon's stored copy
        of that value one step earlier.  Storing it would let a future edit set
        a ratio of 50% beside a 'healthy' badge, and nothing would catch it.

        Returns:
            ``'healthy'``, ``'moderate'`` or ``'high'`` per
            :func:`_get_dti_label`'s thresholds.
        """
        return _get_dti_label(self.ratio)


def _sum_liquid_balances(account_data: list[AccountProjection]) -> Decimal:
    """Sum the current balances of liquid accounts for the emergency fund.

    Args:
        account_data: The per-account projections from
            ``_compute_account_projections``.

    Returns:
        The total liquid balance as a Decimal.
    """
    total_savings = Decimal("0.00")
    for ad in account_data:
        acct_type = ad.account.account_type
        if acct_type is not None and acct_type.is_liquid:
            total_savings += ad.current_balance
    return total_savings


def _current_pay(balance_ctx, current_period):
    """Return what the owner's active profiles pay for the current period.

    The single income producer this module uses for any engine-derived
    income figure (MED-06 / F-032): both consumers -- the savings-goal
    trajectory's net biweekly pay and the DTI denominator's gross monthly
    income -- route through here so the page cannot silently disagree with
    the paycheck engine on the same period.  Pre-Commit-26 the DTI
    denominator read an off-engine ``annual_salary / pay_periods`` recompute
    that dropped applicable ``SalaryRaise`` rows.

    **Priced through the PASS's pricer, CALIBRATED, since plan step
    salary:C12-b** (ruling **R-SAL25**; ledger row **P62**'s last site).
    It was a direct ``calculate_paycheck`` that loaded the tax configs itself
    and passed NO ``calibration=`` -- the door **R-SAL21** measured on
    ``/retirement`` -- while every other surface priced the same payday with
    the profile's calibration: on the developer's 2026-09-10 paycheck net
    ``$2,541.49`` by this door against ``$2,572.78`` by the pricer, and a
    3-months-of-salary goal target of ``$16,519.69`` against ``$16,723.07``.
    The DTI denominator is gross-based and did not move.  Ledger row P62 had
    recorded the implementations as agreeing; that was never measured across
    the calibration.  (The pricer prices from the profile's pay stubs since
    plan step salary:S11-c-2c, which deleted the calibration.)

    **SUMMED over the owner's active profiles** (ruling **R-SAL26**), where
    it priced ONE profile chosen by an unordered ``.first()`` -- the shape
    ``recurrence:R-F16``'s adversarial review measured at a 39% swing between
    renders on a two-job owner, and which C12-b's own control caught picking
    the SECOND of two.  A goal stated in months of salary and a debt-to-income
    ratio are about total income, as the grid counts both templates' rows for
    two profiles on two templates.  One edge, inherited and ruled here: a
    profile whose template is gone (``SET NULL`` on delete) has no grid rows
    and is summed.  A second edge, two active profiles on ONE template in one
    scenario (ledger row **N-294**), summed here while the amount model priced
    the template by one of them, is unstorable since plan step salary:X-av-1
    (``uq_salary_profiles_scenario_template``, rulings **R-SAL63** and
    **R-SAL69**); across scenarios it is this query's scenario-blindness,
    below.  Ordered by id so the walk is deterministic; the sum makes the
    order immaterial.  ``$0.00`` on the developer's data.

    **The query is scenario-blind, as the old door's was** (and as
    ``retirement_dashboard_service.load_retirement_rows`` is).  Reported rather
    than changed: ``projection_inputs.load_active_salary_profiles`` is the
    scenario-scoped home, and moving onto it decides what a non-baseline
    profile means to this page, a state no scenario writer today produces.

    **It takes the read PASS rather than an owner id** (plan step R-F16, on
    the ruling ``pay_calendar:C2-f2d-1`` set): the pricer is the pass's, so
    the paydays a paycheck is counted over and the paydays the rest of the
    render measures against are one derivation.  A profile the pricer has
    already priced for this payday -- the payroll feed's funding profile --
    costs no second engine run.

    Args:
        balance_ctx: The read pass.  Its ``user_id`` scopes the profile query
            and its pricer prices the period.
        current_period: The current
            :class:`~app.services.pay_calendar.DerivedPeriod`, or ``None``.

    Returns:
        The :class:`CurrentPay` for the current period under the owner's
        active salary profiles, or ``None`` if ``current_period`` is ``None``
        or no active profile exists.  Callers treat ``None`` as "no income
        data on the page" rather than as a zero amount, since absence of an
        income source is structurally different from a real zero (E-12).
    """
    if current_period is None:
        return None

    profiles = (
        db.session.query(SalaryProfile)
        .filter_by(user_id=balance_ctx.user_id, is_active=True)
        .order_by(SalaryProfile.id)
        .all()
    )
    if not profiles:
        return None

    paychecks = balance_ctx.paychecks()
    priced = [
        paychecks.for_profile(profile).at(current_period)
        for profile in profiles
    ]
    return CurrentPay(
        net_biweekly=sum((p.earnings.net_pay for p in priced), Decimal("0.00")),
        gross_biweekly=sum(
            (p.earnings.gross_biweekly for p in priced), Decimal("0.00"),
        ),
        # The paycheck's own rhythm, read off what was priced rather than
        # asked of the calendar again (ruling R-SAL70).  Every profile here is
        # priced for the one payday on the pass's one calendar, so any
        # element's cadence is every element's.
        cadence=priced[0].period.cadence,
    )


def _checking_accounts(accounts: list[Account]) -> list[Account]:
    """Return the owner's checking accounts among *accounts*.

    The single source for the checking-account scope shared by the two
    operands of :func:`_compute_avg_monthly_expenses` (DH-#29): the
    recent-expenses average and the committed-template floor both measure
    outflow from these accounts, so the set is derived once here and threaded
    into both.  Resolved by the CHECKING ref-type id (IDs for logic), not a
    name string.

    Args:
        accounts: The owner's accounts.

    Returns:
        Those whose type is the CHECKING ref type, in the order given.
    """
    checking_type_id = ref_cache.acct_type_id(AcctTypeEnum.CHECKING)
    return [
        acct for acct in accounts
        if acct.account_type_id == checking_type_id
    ]


def _recent_expenses_monthly(
    checking: list[Account],
    ctx: BalanceContext,
    current_period: DerivedPeriod | None,
    pay_cadence: PayCadence,
) -> Decimal:
    """Average what left checking over the last six paychecks, as a monthly figure.

    Formula: ``total out / paychecks counted``, converted to a month at the
    OWNER's pay cadence (a hardcoded 26/12 until plan step R7a-2a, which
    reported a weekly-paid owner's spending at half its true monthly rate and
    so understated the emergency fund they need).

    **What left is what each expense MOVED on checking, whichever account its
    row is on** (ruling#4939, task#4940), read from the producer
    the grid's and the calendar's totals read
    (:func:`~app.services.balance_at.expenses_paid_from`).  This loaded the
    settled rows filed on checking and added each one's whole figure, so a
    purchase put on the card counted there and again in the card's payment:
    $75.00 on the card, paid off, read ``150 / 2 * 26 / 12 = $162.50`` a month
    over two paychecks, where $75.00 paid from checking read $81.25.  Since
    then:

    * a checking bill paid from another account does not count, and another
      account's bill paid from checking does;
    * an OPEN envelope's purchases from checking count as they are recorded.
      They waited for the envelope to close, while the same purchases on a
      card counted as soon as the card was paid.

    A transfer out of checking counts once, one into a second checking account
    included, and money arriving never does.  Scoped to the checking set
    :func:`_committed_expense_floor` uses (DH-#29), so the two operands of
    :func:`_compute_avg_monthly_expenses`'s ``max()`` measure one universe.

    Args:
        checking: The owner's checking accounts (:func:`_checking_accounts`).
        ctx: The render's read pass, which scopes the owner, the scenario and
            the saved paychecks.
        current_period: The current
            :class:`~app.services.pay_calendar.DerivedPeriod`, or ``None``.
        pay_cadence: How often the owner is paid, which turns a per-PAYCHECK
            average into a per-MONTH one.

    Returns:
        The monthly average as a Decimal.  ``Decimal("0.00")`` when there is
        no current period, no checking account, or no recent paycheck.

    Raises:
        BaselineMissingError: When ``ctx`` carries no scenario: a user with no
            baseline is refused, not shown a fabricated ``0.00`` (N-112).
    """
    if current_period is None or not checking:
        return Decimal("0.00")

    recent_period_ids = [
        period.period_id for period in ctx.reported_periods()
        if period.period_index <= current_period.period_index
    ][-_RECENT_PAYCHECKS:]
    if not recent_period_ids:
        return Decimal("0.00")

    total_out = sum(
        (
            expenses_paid_from(account, recent_period_ids, ctx)
            for account in checking
        ),
        Decimal("0.00"),
    )
    return pay_cadence.per_paycheck_to_monthly(
        total_out / len(recent_period_ids),
    )


def _committed_expense_floor(
    checking_ids: list[int], ctx: BalanceContext,
) -> Decimal:
    """Committed monthly expense floor from active checking templates.

    Sums the monthly-normalized commitment of active expense templates
    and active outgoing transfer templates on the user's checking
    accounts, via the canonical obligations aggregator (E-24 / HIGH-05)
    -- so the same skip-non-repeating / skip-expired filter the
    Recurring surface applies governs the emergency-fund baseline.

    **A bill on a card that checking pays counts, and no payment into a card**
    (ruling#3896, task#3700 and task#3898; the Recurring
    page's rule, ruling#3527): the card's bills leave checking through
    the card's one payment, later than they are bought, and the payment
    carries nothing else that commits.  The ruling's cost: a card paid at its
    minimum still counts its bills in full, and a statement payment pays them
    on its due date.  It read the payment
    instead, at its next row times its repeats, which made one purchase a
    monthly commitment and an unmarked $0.00 row none.  $1,500 rent from
    checking and a $100 phone each paycheck on the card read 1,500 + 100 x 26 /
    12 = $1,716.67, whatever the card owes; a single $2,000 balance on the card
    with its payment each payday had read 1,500 + 2,000 x 26 / 12 = $5,833.33
    while that row was next, and $1,500 while an unmarked $0.00 row before it
    was, the phone counting in neither.
    A purchase on a card counts no more than one from checking: neither
    repeats.  **A card checking pays is one whose payment leaves checking**:
    its one worked-out payment, the payoff or a scheduled one
    (:func:`~app.services.cash_ledger.is_card_payment_definition`, at most one
    per card), active and from a checking account.  An extra sent from
    checking does not bring a card's bills in, as no payment into a card is
    counted: a card paid off from savings with $100 a month more from checking
    counts none of its bills here, where any transfer from checking into it
    counted them all until task#3898.  An archived card's bills, whose payment
    is archived with it, are not counted.  The cost is the ruling's: a fixed
    amount sent to the card, or a balance carried and paid down, is not in
    this floor, while the operand
    :func:`_compute_avg_monthly_expenses` sets it beside still counts every
    payment that left checking.

    **It hands the aggregator the READ PASS** (plan step R7d-e), where it
    threaded the pass's calendar and day separately until then.  The expired
    filter now asks what stops a definition through the composed door --
    the rule's own bound AND its destination's derived stop -- so a loan
    payment leaving from checking drops out of this floor on the day its loan
    is finished rather than on the day a chokepoint last rewrote the cached
    bound; the door needs the pass to fold the loan, and a pass carries the
    schedule and the day together so the two cannot disagree.  What the
    calendar and the day bought here is unchanged: a paycheck-space
    template's monthly equivalent is measured against the owner's real
    rhythm, a count-bounded template that has spent its count leaves the
    baseline (plan step R7b-3), and the day is the pass's own rather than a
    bare clock read (pay-calendar plan step C2-f2d-3, ledger row **P55**), so
    this floor sits on the same day as the recent-expenses operand it is
    compared against by ``max()``.  The owner is the pass's, not a second
    argument beside it (developer ruling 2026-08-16: an id beside a required
    pass is two spellings of the owner that nothing checks agree).

    Args:
        checking_ids: IDs of the owner's checking accounts (the
            :func:`_checking_accounts` set the recent-expenses operand
            also uses).
        ctx: The render's read pass; its ``user_id`` scopes both queries.

    Returns:
        The committed monthly floor as a Decimal.  ``Decimal("0.00")``
        when the user has no checking account.
    """
    if not checking_ids:
        return Decimal("0.00")

    # The aggregator prices both queries' definitions on the pass's day as
    # one set (``obligations_aggregator.todays_price``, ruling#2693),
    # which loads what pricing reads itself (task#4236), so neither query
    # applies the pricing options it took from task#2733.  This floor reads
    # two facts of a transfer definition itself, before any pricing: the
    # destination ``pays_a_card`` reads, a joined load on the definition, and
    # the card-payment settings ``is_card_payment_definition`` reads, which
    # this query joins (one-to-one, so the join adds no row; a
    # ``selectinload`` of it would re-select ``budget.transfer_templates``,
    # since the relationship is keyed on the definition's
    # ``(id, to_account_id)`` superkey).
    leaving_checking = {
        template: accounts for template, accounts in (
            (template, accounts_of(template).on(ctx.as_of))
            for template in db.session.query(TransferTemplate)
            .options(joinedload(TransferTemplate.card_payment_settings))
            .filter(
                TransferTemplate.user_id == ctx.user_id,
                moves_money_in(TransferTemplate, *checking_ids),
                TransferTemplate.is_active.is_(True),
            )
        )
        if accounts.from_account_id in checking_ids
    }
    cards_checking_pays = sorted({
        accounts.to_account_id for template, accounts in leaving_checking.items()
        if is_card_payment_definition(template)
    })
    counted_on = [*checking_ids, *cards_checking_pays]
    expense_type_id = ref_cache.txn_type_id(TxnTypeEnum.EXPENSE)
    expenses = [
        template for template in db.session.query(TransactionTemplate).filter(
            TransactionTemplate.user_id == ctx.user_id,
            moves_money_in(TransactionTemplate, *counted_on),
            TransactionTemplate.transaction_type_id == expense_type_id,
            TransactionTemplate.is_active.is_(True),
        )
        if accounts_of(template).on(ctx.as_of).account_id in counted_on
    ]
    return obligations_aggregator.committed_monthly(
        expenses + [
            template for template, accounts in leaving_checking.items()
            if not pays_a_card(account_paid_into(accounts))
        ],
        ctx,
    )


def _compute_avg_monthly_expenses(
    core: _DashboardCoreData, calendar: PayCalendar,
) -> Decimal:
    """Compute average monthly expenses for emergency fund coverage.

    Uses the higher of: what left checking over the last six paychecks
    (:func:`_recent_expenses_monthly`), or the committed monthly baseline from
    active templates (:func:`_committed_expense_floor`).
    Both operands are scoped to the user's checking accounts (DH-#29)
    so the ``max()`` compares like with like -- the "outflow from
    checking" universe the committed floor (E-24) defines -- rather than
    pairing an all-accounts historical figure against a checking-only
    floor.

    **Takes the read-pass bundle rather than four of its fields** (plan step
    R7a-2a).  It had unpacked ``accounts`` / ``all_periods`` /
    ``current_period`` / ``scenario_id`` at the call site and threaded them
    through, and the owner's pay cadence -- which BOTH operands need -- would
    have been a fifth.  All four are reachable from
    :class:`~.._types._DashboardCoreData` (the period SET through its
    ``balance_ctx`` since pay-calendar plan step C2-f2d-3), so the bundle is
    the honest argument and the caller stops restating its contents; the
    cadence does NOT, and is passed separately for the reason that class's
    docstring gives.

    **It took the owner's id beside the bundle until plan step R7d-e**, whose
    only use was to hand it on to the committed floor; that floor reads the
    owner off the pass now (developer ruling 2026-08-16: an id beside a
    required pass is two spellings of the owner), so the argument had no
    reader left and went.

    Args:
        core: The read pass's loaded bundle -- its accounts scope the checking
            set, and its pass's owner, reported periods and scenario scope
            both operands.
        calendar: The owner's whole pay-period schedule.  ``calendar.cadence``
            converts BOTH operands into month space -- one value for both, so
            the ``max()`` cannot compare figures measured against two rhythms
            -- and the committed operand needs the whole schedule to tell
            whether a count-bounded template still commits anything.

    Returns:
        The higher of the two monthly figures, as a Decimal.
    """
    checking = _checking_accounts(core.accounts)
    recent = _recent_expenses_monthly(
        checking, core.balance_ctx, core.current_period, calendar.cadence,
    )
    floor = _committed_expense_floor(
        [account.id for account in checking], core.balance_ctx,
    )
    return max(recent, floor)


def _get_dti_label(dti_pct: Decimal) -> str:
    """Return the DTI health label based on conventional thresholds.

    Boundaries: < 36% is healthy, 36%--43% is moderate, > 43% is high.
    36.0% is moderate (not healthy).  43.0% is moderate (not high).

    Args:
        dti_pct: DTI as a percentage (e.g. Decimal("34.2")).

    Returns:
        'healthy', 'moderate', or 'high'.
    """
    if dti_pct < _DTI_HEALTHY_THRESHOLD:
        return "healthy"
    if dti_pct > _DTI_HIGH_THRESHOLD:
        return "high"
    return "moderate"


def _dti_metrics(
    total_monthly_payments: Decimal, gross_monthly: Decimal,
) -> DtiMetrics | None:
    """Derive the DTI block from monthly debt payments and gross biweekly pay.

    A PURE function returning the whole block or ``None`` (plan step X-s3,
    ruling R-BD).  It used to MUTATE a debt-summary dict, writing three keys in
    one branch and three ``None`` s in the other -- so the "no income data"
    state was spelled three times and read as three predicates by two
    templates, and the summary object was never fully constructed in any one
    place.

    **It takes the MONTHLY gross, and the paycheck-to-monthly conversion moved
    OUT at plan step R7a-2a.**  This function used to take the per-paycheck
    gross and convert it here against a hardcoded
    ``PAY_PERIODS_PER_YEAR / MONTHS_PER_YEAR``, justified as "a structural
    property of the 26-period pay schedule (Shekel is a biweekly app)" -- a
    justification that was false of the schema it described, since
    ``cadence_days`` is user-selectable 1..365.  Giving it the owner's cadence
    instead was the obvious repair and it was the wrong shape twice over: a DTI
    is a ratio of two MONTHLY figures, so the unit conversion was never this
    function's job; and resolving a cadence for it meant reading the owner's
    schedule on a page that answers ``None`` here whenever no salary is
    configured, which put a 500 in front of an owner with a mortgage and no
    salary profile.  The caller converts, behind the one condition that decides
    whether there is anything to convert.

    Args:
        total_monthly_payments: The debt summary's PITI total.
        gross_monthly: Engine-derived gross MONTHLY income, already converted
            from the owner's paycheck at their own cadence and rounded to
            cents by the caller.  ``0.00`` when no salary is configured.

    Returns:
        The :class:`DtiMetrics`, or ``None`` when ``gross_monthly`` is zero --
        no income source, which a consumer must distinguish from a real zero
        ratio (E-12).
    """
    if gross_monthly <= Decimal("0.00"):
        return None
    return DtiMetrics(ratio=(
        total_monthly_payments / gross_monthly * Decimal("100")
    ).quantize(Decimal("0.1"), rounding=ROUND_HALF_UP))
