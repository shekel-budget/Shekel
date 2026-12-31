"""
Shekel Budget App -- Loan route package: shared helpers.

The Marshmallow schema singletons, the loan-account loader / ownership check,
the resolver-state and full-context loaders, and the chart-balance utilities
shared across the loan route sub-modules.  Schema instances are constructed
once at import time so every handler reuses the same instance (Marshmallow
contract), preserving the pre-split monolith's behaviour.
"""

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from flask import abort, flash, redirect, render_template, url_for
from flask_login import current_user

from app.extensions import db
from app.models.account import Account
from app.models.loan_params import LoanParams
from app.models.ref import AccountType
from app.schemas.validation import (
    EscrowComponentSchema,
    EscrowLineMergeSchema,
    EscrowLineRenameSchema,
    EscrowVersionSchema,
    LoanAnchorTrueupSchema,
    LoanParamsCreateSchema,
    LoanParamsUpdateSchema,
    LoanPaymentExtraSchema,
    LoanPaymentTransferSchema,
    PayoffCalculatorSchema,
    RateChangeSchema,
    RefinanceSchema,
)
from app.services import (
    balance_at,
    cash_ledger,
    escrow_calculator,
    liability_sign,
)
from app.services.balance_at import BalanceContext, LoanFigures, LoanTerms
from app.services.installment_calendar import installment_dates
from app.services.escrow_calculator import ResolvedEscrowLine
from app.utils.auth_helpers import get_or_404
from app.utils.business_days import bank_day
from app.utils.dates import add_months, display_today
from app.utils.money import round_money


# Field allowlist for the loan-params update route -- the LoanParams
# columns the update form may set directly.  The balance is not one: the
# seam derives it from :class:`LoanAnchorEvent`, and the demoted
# ``current_principal`` seed (E-18 / D-C) was dropped at plan step
# ``recurrence:R20``.  ``interest_rate`` is excluded (DH-#56): the column
# was retired, and the form's rate field edits the loan's origination
# RateHistory row through ``update_params``'s ``_upsert_origination_rate``
# instead of a column set.
_PARAM_FIELDS = {
    "payment_day", "term_months",
    "is_arm", "arm_first_adjustment_months", "arm_adjustment_interval_months",
}

_create_schema = LoanParamsCreateSchema()
_update_schema = LoanParamsUpdateSchema()
_trueup_schema = LoanAnchorTrueupSchema()
_rate_schema = RateChangeSchema()
_escrow_schema = EscrowComponentSchema()
_escrow_version_schema = EscrowVersionSchema()
_escrow_rename_schema = EscrowLineRenameSchema()
_escrow_merge_schema = EscrowLineMergeSchema()
_payoff_schema = PayoffCalculatorSchema()
_refinance_schema = RefinanceSchema()
_transfer_schema = LoanPaymentTransferSchema()
_payment_extra_schema = LoanPaymentExtraSchema()


def _load_loan_account(account_id):
    """Load and validate a loan account for the current user.

    Verifies ownership and that the account type has has_amortization=True.

    Returns:
        (account, params, account_type) or (None, None, None) if invalid.
    """
    account = get_or_404(Account, account_id)
    if account is None:
        return None, None, None

    account_type = db.session.get(AccountType, account.account_type_id)
    if account_type is None or not account_type.has_amortization:
        return None, None, None

    params = (
        db.session.query(LoanParams)
        .filter_by(account_id=account.id)
        .first()
    )
    return account, params, account_type


def render_loan_setup(
    account: Account,
    account_type: AccountType,
    submitted: Mapping[str, str] | None = None,
) -> str:
    """Render the loan setup form for an account that has no ``LoanParams`` yet.

    **A refused POST the form itself can remedy comes back exactly as typed**
    (review 7c of plan step recurrence:R16-c-2): the schema's refusal, the
    term cap's, the pre-origination one, the loan's start one (card
    step#2436) and the tracking-start one each pass the POST's own form as
    *submitted*, and every field the template draws reads its posted string
    from it.  Until then a refusal re-rendered the
    defaults below over a blank form, so an owner who followed a refusal by
    changing only the date re-submitted the prefilled balance instead of the
    one typed -- measured: a prefilled ``0.00`` configured a loan owing
    $0.00.  The defaults serve the form's FIRST showing only.  Three
    answers redirect instead.  An account that is not a loan type goes to
    ``savings.dashboard`` and a loan already configured to its own page
    (``loan.dashboard``, which shows it configured): neither
    has a setup form to re-render.  The standing payment's two refusals
    (:func:`app.routes._standing_payment.sync_loan_payment_start_or_refuse`)
    roll the whole setup back and redirect to the loan's page, which shows
    this form's first showing, so what was typed is lost; their remedy is
    the recurring transfer's while the typed contract is right, and a
    mistyped origination can meet them too (REC-554).

    The ONE renderer of ``loan/setup.html`` -- the dashboard shows it for an
    unconfigured loan, and ``create_params`` re-shows it on a refused POST --
    so the two prefills are spelled once: the "balance today" field opens on
    what the account's latest cash assertion
    (:func:`app.services.cash_ledger.resolve_anchor`, the ONE answer to "what
    balance has this account been asserted to hold"; plan step X-f1c3a) says
    it OWES (:func:`app.services.liability_sign.shown_figure`, plan step
    credit_card:CC-5-5b), and
    its "as of" date on today, the setup date (plan step ``recurrence:R20``,
    ruling **R-R72** part 3: the stated balance is a dated assertion, dated by
    the owner and defaulting to the day it is typed).  Today is the DISPLAY
    day (:func:`app.utils.dates.display_today`), the civil day the owner is
    typing on; the form's ``max`` is the same day.

    Args:
        account: The loan :class:`Account` being configured.
        account_type: Its :class:`AccountType` row (labels, icon, term cap).
        submitted: The refused POST's form (``request.form``), or ``None``
            for the form's first showing.  Passed through whole: the
            template names its own fields, so no second list of them lives
            here, and a field the POST lacked comes back empty.  Each value
            is the raw posted string, autoescaped by the template.

    Returns:
        The rendered setup page.
    """
    return render_template(
        "loan/setup.html",
        account=account,
        account_type=account_type,
        # The field is the loan's balance OWED (``min="0"``, and the loan
        # domain's store is positive-owed), while the assertion it opens on is
        # HELD since plan step credit_card:CC-5-5b -- a car loan created owing
        # 5,000.00 holds -5,000.00 -- so the pre-fill crosses through the
        # door's one function (ruling R-CC52) and opens on 5,000.00.  Read
        # raw, it would pre-fill a negative figure the box refuses.  Read for
        # the first showing only: a refused POST re-renders what was typed.
        anchor_balance=(
            None if submitted is not None
            else liability_sign.shown_figure(
                account_type, cash_ledger.resolve_anchor(account).balance,
            )
        ),
        today_iso=display_today().isoformat(),
        submitted=submitted,
    )


def _require_configured_loan(account_id):
    """Load a loan account that the owner has fully configured, or reject.

    The shared precondition for the parameter-mutation and
    payment-transfer routes: the account must be owned by the current
    user, be an amortizing type, AND already have ``LoanParams``.  On
    failure it raises (never returns) the appropriate response:

      * 404 (``abort``) for a cross-owner / non-existent / non-loan
        account -- the project's "404 for not-found and not-yours" rule.
      * a redirect to the dashboard with a warning flash when the owner
        reached the endpoint without configured params (a stale form,
        hand-crafted URL, or back-button reload after a deletion);
        ``abort(redirect(...))`` raises this as a 302 so callers do not
        repeat the load/guard, and it is never conflated with the IDOR
        404 above.

    Args:
        account_id: The loan account id from the route.

    Returns:
        (account, params, account_type) -- only on success; failure
        paths raise.
    """
    account, params, account_type = _load_loan_account(account_id)
    if account is None:
        abort(404)
    if params is None:
        flash("Loan parameters are not configured.", "warning")
        abort(redirect(url_for("loan.dashboard", account_id=account_id)))
    return account, params, account_type


@dataclass(frozen=True)
class _RouteLoanContext:
    """One read pass's loan state for the loan ROUTE surfaces, sourced from the seam.

    The loan detail page reads its displayed balance and rich figures from the
    :mod:`app.services.balance_at` seam like every other loan surface (plan step
    C4), instead of resolving a private :class:`LoanState` and rendering
    ``state.current_balance`` -- a balance-at-T produced outside the seam that,
    for a loan whose genesis ledger is missing, answered from the money-blind
    anchor replay while the seam folds the source facts (finding B-13).

    Composes two inputs from ONE ``BalanceContext``:

      * ``balance_ctx`` -- the read pass's context (memoizes the loan's
        contract, single resolution and ledger walk); its ``as_of`` is today.
      * ``figures`` -- the seam's :class:`LoanFigures` (payment, rate, payoff,
        arm), carrying deliberately NO balance.

    The page's rate history and escrow lines are the pass's contract
    (:meth:`~app.services.balance_at.BalanceContext.loan_contract`).  A second
    load of both rode here as ``loan`` until plan step recurrence:R16-f
    (finding **REC-559**).

    What the loan owes is a property that reads the seam on demand; the figures
    fields are exposed as properties so the dashboard / calculators read typed
    attributes (``ctx.current_owed`` / ``ctx.monthly_payment`` /
    ``ctx.current_rate`` / ``ctx.payoff_date``) exactly as they read the old
    ``ctx.state.*``.
    """

    account: Account
    balance_ctx: BalanceContext
    figures: LoanFigures

    @property
    def current_owed(self) -> Decimal:
        """What the loan OWES today, from the seam (the fold, plan C4).

        :func:`app.services.liability_sign.owed` of
        :func:`app.services.balance_at.balance_at` at the pass's ``as_of``
        (today) -- the same seam entry and the same flip the /savings tile, the
        net-worth hero and /debt-strategy read, so the loan card's figure is
        produced in the one tested place instead of off a private resolver.

        It was ``current_balance`` and returned the seam's figure raw until
        plan step credit_card:CC-5-5c, when that figure was the loan's owed
        amount; the seam reports a configured loan HELD since then (ruling
        R-CC47), so the property is named for what every consumer reads it as
        -- the balance hero, the true-up pre-fill, the payment summary and the
        payoff / refinance calculators' principal.
        """
        return liability_sign.owed(balance_at.balance_at(
            self.account, self.balance_ctx, self.balance_ctx.as_of,
        ))

    @property
    def monthly_payment(self) -> Decimal:
        """The loan's P&I payment as of today (the seam's resolved figure)."""
        return self.figures.terms.monthly_payment

    @property
    def current_rate(self) -> Decimal:
        """The annual interest rate in effect today (the seam's resolved figure)."""
        return self.figures.terms.current_rate

    @property
    def payoff_date(self) -> date | None:
        """The DERIVED payoff -- the date the balance folds to zero (plan C8d).

        ``None`` for a loan already RETIRED and for one that never pays off at
        its current payment; :attr:`is_retired` separates the two.  It used to be
        the committed schedule's last row, which reports a contractual date even
        for a loan paying short.
        """
        return self.figures.payoff_date

    @property
    def is_retired(self) -> bool:
        """Whether the loan has originated and now owes nothing (the seam figure).

        The disambiguator for a ``None`` :attr:`payoff_date`: retired (badge it
        "Paid off") versus never-pays-off (say so).
        """
        return self.figures.is_retired


def nothing_projected_context(ctx: _RouteLoanContext) -> dict[str, object]:
    """Return the template vars saying why a loan has nothing to project.

    What ``loan/_nothing_projected.html`` words, for each surface that finds
    the loan's plan, its schedule or its chart empty: the loan is paid off; or
    it is past its last scheduled payment and still owes, for which the app
    invents no payment; or it owes and nothing is planned for it (a recurring
    payment that has ended).  Until task#4953 the schedule and the
    chart said "paid off" of all three, and the target-date answer blamed the
    date.

    Read only where something IS empty: it replays the contract line.  A loan
    that owes and whose contract bills nothing more is past its term, the line
    the strategy page names such a loan off too.

    Args:
        ctx: The route's read pass over the loan.

    Returns:
        ``{"nothing_projected": {...}}``: ``is_retired``, whether the loan is
        paid off; ``contract_bills_more``, whether its contract still has an
        installment ahead of its record; and ``owed``, what it owes today.
    """
    return {
        "nothing_projected": {
            "is_retired": ctx.is_retired,
            "contract_bills_more": bool(
                balance_at.loan_contract_installments(
                    ctx.account, ctx.balance_ctx,
                ),
            ),
            "owed": ctx.current_owed,
        },
    }


def _require_figures(account, balance_ctx: BalanceContext) -> LoanFigures:
    """Return a configured loan's seam :class:`LoanFigures`, or fail loud.

    The loan route only reaches the seam for a loan the caller has already
    confirmed is configured (``_load_loan_account`` / ``_require_configured_loan``
    loaded its :class:`LoanParams`), so ``None`` here -- the seam's not-a-loan
    signal -- is a caller bug, not a display case.  Raising keeps the callers'
    ``figures`` non-nullable and matches the seam's fail-loud contract, rather
    than letting a ``None`` render an empty payment silently.

    Args:
        account: The configured loan account (ownership already verified by the
            caller -- the seam's trust-the-caller contract).
        balance_ctx: The read pass's :class:`BalanceContext`.

    Returns:
        The loan's :class:`LoanFigures`.

    Raises:
        ValueError: When *account* has no ``LoanParams`` (a caller error).
    """
    figures = balance_at.loan_figures(account, balance_ctx)
    if figures is None:
        raise ValueError(
            f"loan figures unavailable for account {account.id}: it has no "
            f"LoanParams. Load a configured loan before reaching the seam."
        )
    return figures


def _require_terms(account: Account, balance_ctx: BalanceContext) -> LoanTerms:
    """Return a configured loan's seam :class:`LoanTerms`, or fail loud.

    The accessor the loan route's non-balance WRITE surfaces read the monthly
    payment / current rate off -- the escrow card's total payment and the
    payment-transfer default (:func:`_total_payment_from_seam`) and the
    rate-history OOB swap
    (:func:`app.routes.loan.escrow_rates._render_rate_history`).  Each hands in
    the read pass it renders from, built AFTER its write, so the figure
    reflects any just-committed rate / escrow change; the values are the same
    the loan card shows, produced by the one seam resolution.

    **It takes the pass since plan step recurrence:R16-f** (finding
    **REC-559**).  It built one of its own, so an escrow write re-rendered its
    card off two passes, each loading the loan's terms.

    **It takes :class:`~app.services.balance_at.LoanTerms`, not the wider
    ``LoanFigures``** (plan step C8e).  These surfaces read only the payment and
    the rate -- both derived from the loan's params and rate history alone -- so
    binding them to the scenario-scoped bundle bound them to a baseline scenario
    they never needed.  Step C8d made that visible by giving the bundle its first
    scenario-scoped field: escrow editing began raising the seam's
    ``require_scenario`` for a user whose baseline is missing, which is a state a
    configured loan can outlive (see ``baseline_service``).  The narrow value
    needs no scenario, so these surfaces keep working while the fail-loud stays on
    the reads that genuinely need one.

    Args:
        account: The configured loan account (ownership already verified by the
            caller).
        balance_ctx: The read pass's :class:`BalanceContext`.

    Returns:
        The loan's :class:`LoanTerms` on the pass's day.

    Raises:
        ValueError: When *account* has no ``LoanParams`` (a caller error -- these
            surfaces load a configured loan first).
    """
    terms = balance_at.loan_terms(account, balance_ctx)
    if terms is None:
        raise ValueError(
            f"loan terms unavailable for account {account.id}: it has no "
            f"LoanParams. Load a configured loan before reaching the seam."
        )
    return terms


def _load_route_context(account: Account) -> _RouteLoanContext:
    """Build the loan ROUTE's read pass: one BalanceContext and the loan's figures.

    The single loader the loan detail READ surfaces (the dashboard GET and the
    calculators) resolve a loan through.  It builds ONE
    :class:`BalanceContext` for the pass, so the balance, the rich figures and
    the contract rows the page shows come from the same memoized reads.  It no
    longer runs the private resolver seeding the pre-C4 route did: what it owes
    is the seam's fold (:attr:`_RouteLoanContext.current_owed`), and the
    payment / rate / payoff are the seam's figures, so the loan tile is no
    longer the one surface whose balance was produced outside the seam.

    Ownership was already verified by ``_load_loan_account -> get_or_404`` before
    this runs, satisfying the seam's trust-the-caller contract.

    Args:
        account: ORM :class:`Account` instance for a configured loan.

    Returns:
        The :class:`_RouteLoanContext` for this read pass.
    """
    balance_ctx = BalanceContext.build(current_user.id)
    return _RouteLoanContext(
        account=account,
        balance_ctx=balance_ctx,
        figures=_require_figures(account, balance_ctx),
    )


def _escrow_now(
    account: Account, balance_ctx: BalanceContext,
) -> list[ResolvedEscrowLine]:
    """Return the loan's escrow lines in effect on the pass's day.

    The loan CARD's escrow set, what the owner pays this month, for every loan
    surface that shows or adds it: the page, the card an escrow write swaps in,
    and the payment default (:func:`_total_payment_from_seam`).  It is NOT an
    installment's escrow: whatever prices one resolves the lines on that
    installment's own date (ruling **R-IJ**).

    Args:
        account: The loan account, configured or not.
        balance_ctx: The read pass, whose contract holds the lines.

    Returns:
        The lines active that day, each at its version in effect
        (:class:`~app.services.escrow_calculator.ResolvedEscrowLine`).
    """
    return escrow_calculator.resolve_active_lines(
        balance_ctx.loan_contract(account).escrow_lines, balance_ctx.as_of,
    )


def _total_payment_from_seam(
    account: Account, balance_ctx: BalanceContext,
) -> Decimal:
    """Return the loan's total monthly payment on the pass's day: P&I + escrow.

    The loan's resolved P&I (:func:`_require_terms`, which owns the payment for
    both ARM -- re-amortized from the loan's balance over the remaining term --
    and fixed-rate loans) plus the escrow in effect (:func:`_escrow_now`),
    summed by :func:`~app.services.escrow_calculator.calculate_total_payment`.
    The escrow card's OOB swap and the loan-payment default / auto-track switch
    (:func:`app.routes.loan.payment_transfer._contractual_monthly_payment`)
    both read it here, off one pass each, and the loan page adds the same two
    figures through the same sum
    (:func:`app.routes.loan.dashboard._build_payment_summary`), so the number
    the loan card shows, the recurring-payment default, and the drift /
    track-payment comparison cannot silently diverge.

    Args:
        account: The configured loan account (ownership verified by the caller).
        balance_ctx: The read pass's :class:`BalanceContext`.

    Returns:
        The total monthly payment (P&I + escrow) as a ``Decimal``.

    Raises:
        ValueError: When *account* has no ``LoanParams``.
    """
    return escrow_calculator.calculate_total_payment(
        _require_terms(account, balance_ctx).monthly_payment,
        _escrow_now(account, balance_ctx),
    )


def _forward_boundary(
    account: Account, balance_ctx: BalanceContext,
) -> date | None:
    """Return the escrow forward-only guard boundary for a loan, or ``None``.

    The latest installment a recorded payment's split read its escrow on,
    which the pass's walk of the loan's facts recorded as it charged it
    (:attr:`~app.services.loan_ledger.LoanLedgerWalk.last_settled_charge_date`,
    **ruling#3990**), so a new or edited escrow version strictly after it
    cannot move any recorded payment's split.  It was the latest settled
    payment's DUE date until plan step recurrence:R16-f, which also refused
    the versions dated between a payment due off the loan's day and the
    installment it pays, though no split reads them (finding **REC-544**).

    **The facts are the pass's, so an installment SKIPPED ahead of its day
    does not bound it yet.**  One closed at ``$0.00`` before it falls due
    counts from that installment (ruling **R-R107**): until then its escrow is
    what the owner plans to be charged, no cash is frozen against it, and a
    change the lender has announced for it still applies.

    ``None`` (nothing is frozen) when the user has no baseline scenario, the
    loan is not configured yet, or no recorded payment has faced an
    installment.  Shared by the escrow HTMX routes (which apply the guard and
    mark each drawer row editable / deletable) and the loan dashboard GET
    (which builds the same drawer inline), so both derive the boundary one
    way.

    Args:
        account: The loan account whose recorded payments bound the guard.
        balance_ctx: The read pass whose walk to read; the page's own for a
            GET, a fresh one for a write.

    Returns:
        The boundary date, or ``None`` when nothing is frozen.
    """
    if balance_ctx.scenario is None:
        return None
    return balance_ctx.loan_walk(account).last_settled_charge_date


def band_chart_dates(
    history_rows, contract, installments, params, start,
) -> list[date]:
    """Return the band chart's x-axis: the loan's installments, its record's start to the payoff.

    **Every installment the loan owes, whatever days its payments fall on**
    (ruling **R-R110**, plan step recurrence:R16-c-2): the loan's own
    installment calendar
    (:func:`~app.services.installment_calendar.installment_dates`, the ONE
    producer its charges are dated by, so a loan due on the 31st returns to
    the month's end after a February) from the first installment AFTER the
    day the app's record of the loan starts (*start*, ruling **R-R111**) --
    an origination is never itself an installment, and a tracking-start
    assertion dated on one already states the balance after it, since the
    walk applies an assertion after its day's charge and payments -- through
    the installment the CONTRACT line clears the loan on, extended month by
    month whenever the plan's payoff falls later -- an underpaying plan
    clears the loan in the post-contractual extension, and the line must run
    to where the balance actually reaches zero rather than stop at the last
    labelled tick.  A plan that never clears it runs to the plan's last
    installment instead; a retired loan (no payoff, no plan, no contract
    left) ends with its history, as does the contract side of a loan whose
    record already reaches past its term.  Each
    point behind today is the balance the ledger holds that day
    (:func:`_read_on`), so a payment shows as the drop into the first
    installment after its money moved, and two payments inside one
    installment's interval are one point.
    The same grid serves the lever's preview (:func:`accelerated_overlay`),
    which is what keeps the overlay aligned to the band one point to one.

    **The months were the rows' own dates until R-R110**: the confirmed rows'
    then the contractual forward's.  Once ruling R-R109 dated a confirmed row
    by the installment its payment pays, a payment due off the loan's day was
    plotted at an installment before its money moved and never after it, and
    the month after it vanished, because the forward started from the
    payment's own due date (``rate_period_engine.replay_schedule``, deleted
    at plan step recurrence:R16-e); two payments in one interval repeated a
    month, and a month nobody paid had no point at all.

    Pure over values the caller already holds -- the confirmed history, the
    contract line's and the plan's installments and the loan's terms -- so
    the grid costs the page no fold of its own.  Each end is its
    trajectory's last installment, which is where the loan is paid off: the
    replay walks no payment past it (finding **REC-539**), and a plan that
    never clears the loan ends with its last payment.  *Until plan step
    recurrence:R16-f the contract's end was the composer's
    ``original_forward``'s last row, a walk of its own, and the payoff came in
    as a separate argument.*

    Args:
        history_rows: The rows of the loan's recorded payments
            (:func:`~app.services.balance_at.loan_confirmed_rows`);
            its last row ends the grid's contract side when the contract bills
            nothing more, and with no contract left either there is nothing to
            chart.
        contract: The contract line's remaining installments
            (:func:`~app.services.balance_at.loan_contract_installments`).
        installments: The plan as it stands
            (:func:`~app.services.balance_at.loan_installments`), ending with
            its payoff, or with its last payment when it never clears the loan.
        params: The loan's :class:`~app.models.loan_params.LoanParams`, whose
            origination and due day name its installment calendar.
        start: The day the loan's record starts
            (:attr:`~app.services.balance_at.LoanTerms.recorded_start`).

    Returns:
        Ascending installment dates, one per month; empty for a loan with no
        confirmed history and no contract left (a retired loan that recorded
        no payment), and empty when *start* is on or after the grid's last
        installment (a tracking start recorded at or after a loan's end), so
        no point ever falls past it.
    """
    if contract:
        contract_end = contract[-1].due_date
    elif history_rows:
        contract_end = history_rows[-1].payment_date
    else:
        return []
    # Through the contract's last installment, or the first installment on or
    # after a later payoff (a payoff on a definition's own cadence can fall
    # between two).  The end is tested whether or not an installment is
    # charted, so a start on or after it charts nothing past it.
    last = max(
        contract_end,
        installments[-1].due_date if installments else contract_end,
    )
    dates: list[date] = []
    for due in installment_dates(
        params.origination_date, params.payment_day, add_months(last, 1),
    ):
        if due > start:
            dates.append(due)
        if due >= last:
            break
    return dates


def _read_on(due: date, as_of: date) -> date:
    """Return the day the band reads its balance on for the installment due *due*.

    **A day behind reads the ledger that day** (ruling **R-R110**), whatever days payments
    fell on.  **A day ahead reads the first day a bank is open from it**: a payment due
    Saturday, May 22 that its bank takes on Monday the 24th
    (:mod:`app.utils.money_day`) is May's, and read on the 22nd May would show April's
    balance, June would fall by two payments, and a line whose last installment is due on
    such a day would end still owing.  One taken the business day before has been taken by
    then too.

    Args:
        due: One of the band's dates (:func:`band_chart_dates`).
        as_of: The read pass's day.

    Returns:
        The day.
    """
    return due if due <= as_of else bank_day(due, before=False)


def build_band_chart(account, balance_ctx, dates):
    """Serialize the loan-detail band chart: the seam's balance on the contractual axis.

    The Fable 5 loan-detail band chart (docs/design/loan_audit.md, locked
    anatomy) draws a SINGLE balance trajectory which the client splits at the
    confirmed / projected boundary via :func:`ShekelChart.splitSegment`
    (``current_index``).  **The line is the balance seam's own balance for
    every grid date since plan step R7d-g-3** (ruling **R-R88**; the day each
    is read on is :func:`_read_on`'s):
    :func:`~app.services.balance_at.positions` reads a past date off the
    ledger and a future one off the forward plan fold -- the same producer the
    balance hero, the "Projected payoff" chip and the /savings debt card read
    -- so the band cannot disagree with any of them.  Until that step it drew
    ``loan_resolver.compute_payoff_scenarios``' committed slice, a second
    forward walk that priced the months no generated row covered from the
    contract plus one picked definition's extra, and lagged the chip beside it
    by years on a loan paying extra.  A loan with no recurring payment folds
    the contract's own installments, so there is no contractual-versus-committed
    switch any more: one line, whatever the plan is.

    Args:
        account: The loan account (the caller owns the ownership check).
        balance_ctx: The read pass.
        dates: The band's grid (:func:`band_chart_dates`).

    Returns:
        dict with ``labels`` (list[str]), ``balance`` (list[float], the seam's
        owed balance at each label -- ``float()`` only here, the Chart.js
        serialization boundary), and ``current_index`` (int -- the count of
        grid dates at or before the pass's as-of, i.e. the solid / dashed
        boundary: the ledger's points, whether or not anything was paid).
    """
    read_on = [_read_on(on_date, balance_ctx.as_of) for on_date in dates]
    owed = balance_at.positions(account, balance_ctx, read_on) if dates else {}
    return {
        "labels": [on_date.strftime("%b %Y") for on_date in dates],
        "balance": [float(owed[day]) for day in read_on],
        "current_index": sum(
            1 for on_date in dates if on_date <= balance_ctx.as_of
        ),
    }


def accelerated_overlay(account, balance_ctx, dates, extra_monthly):
    """Forward-only what-if balances for the band chart's payoff-lever preview.

    The green dashed "pay off sooner" preview (docs/design/loan_audit.md, locked
    anatomy) the band chart overlays when the extra-payment lever runs: the
    seam's forward fold with *extra_monthly* added once a month
    (:func:`~app.services.balance_at.loan_what_if_owed_at_dates`), on the
    band's own grid (:func:`band_chart_dates`) and read on the days the band
    is (:func:`_read_on`), with the confirmed-history positions left ``None``
    so the green line begins at Today and diverges from the projected line
    rather than redrawing the shared solid history.
    With ``0.00`` it IS the band's projected line, which is what makes the
    preview and the plan one walk apart by exactly the extra.

    Args:
        account: The loan account (the caller owns the ownership check).
        balance_ctx: The read pass.
        dates: The band's grid (:func:`band_chart_dates`).
        extra_monthly: The lever's hypothetical extra a month.

    Returns:
        list of ``float | None`` whose length equals the band chart's balance
        array: ``None`` at every grid date at or before the pass's as-of, the
        what-if balance at every date after it.
    """
    future = [
        _read_on(on_date, balance_ctx.as_of) for on_date in dates
        if on_date > balance_ctx.as_of
    ]
    owed = (
        balance_at.loan_what_if_owed_at_dates(
            account, balance_ctx, future, extra_monthly,
        ) if future else {}
    )
    return [None] * (len(dates) - len(future)) + [
        float(owed[day]) for day in future
    ]


def build_loan_band_chart(account, params, balance_ctx):
    """Build the loan-detail band chart dict from the loan as a read pass sees it.

    The band's balance-over-time chart is a function of the loan's plan and
    ledger, so a mutation that RE-AMORTIZES the loan (an ARM rate change --
    :func:`app.routes.loan.escrow_rates.add_rate_change`) leaves the band stale
    until the chart is rebuilt.  This is the single producer both the dashboard
    GET path and that HTMX rate route share
    (:func:`~app.services.balance_at.loan_confirmed_rows` +
    :func:`band_chart_dates` + :func:`build_band_chart`), so the refreshed
    chart cannot diverge from the initially-rendered one.  Ownership
    is verified by the caller before this runs (``add_rate_change`` is
    ``require_owner``-gated), satisfying the seam's trust-the-caller contract.

    Args:
        account: ORM :class:`Account` instance for the loan.
        params: ORM :class:`LoanParams` instance.
        balance_ctx: The read pass: the page's own for a GET, one built after
            the commit for the rate route.

    Returns:
        The serializable band-chart dict (``labels`` / ``balance`` /
        ``current_index``) -- identical in shape to the dashboard's initial
        ``band_chart`` -- for the rate route to hand to ``loan_detail.js``.
    """
    return build_band_chart(
        account, balance_ctx,
        band_chart_dates(
            balance_at.loan_confirmed_rows(account, balance_ctx),
            balance_at.loan_contract_installments(account, balance_ctx),
            balance_at.loan_installments(account, balance_ctx),
            params, _require_figures(account, balance_ctx).terms.recorded_start,
        ),
    )


def _compute_schedule_totals(schedule):
    """Sum payment, principal, interest, escrow, and extra from a schedule.

    The Payment column in the schedule shows P&I + escrow for each month.
    Totals are computed from the actual schedule rows so the footer row
    matches the individual data rows exactly -- including the escrow column,
    which is the SUM of the per-row figures rather than one figure times the
    row count (ruling **R-IJ**, plan step X-au-g-2b, finding **N-410**): once
    escrow is effective-dated, a schedule spanning a version boundary has no
    single monthly escrow to multiply.

    Args:
        schedule: List of AmortizationRow objects.

    Returns:
        dict with keys: total_payment, total_principal, total_interest,
        total_escrow, total_extra, has_extra.  Empty dict if schedule
        is empty.
    """
    if not schedule:
        return {}
    total_pi = sum((row.payment for row in schedule), Decimal("0.00"))
    total_principal = sum((row.principal for row in schedule), Decimal("0.00"))
    total_interest = sum((row.interest for row in schedule), Decimal("0.00"))
    total_extra = sum((row.extra_payment for row in schedule), Decimal("0.00"))
    total_escrow = sum((row.escrow for row in schedule), Decimal("0.00"))
    return {
        "total_payment": total_pi + total_escrow + total_extra,
        "total_principal": total_principal,
        "total_interest": total_interest,
        "total_escrow": total_escrow,
        "total_extra": total_extra,
        "has_extra": total_extra > Decimal("0.00"),
    }


def build_schedule_context(schedule, params):
    """Build the amortization-schedule template context from the schedule's rows.

    The standalone schedule route's (:mod:`app.routes.loan.schedule`) template
    context.  The rows arrive whole from the balance seam
    (:func:`~app.services.balance_at.loan_schedule_rows`), each figure on them
    the walk's own, so what is worked out here is display alone, server-side so
    the template renders without inline Jinja arithmetic (MED-04 / E-16): two
    index-parallel lists (consumed via ``loop.index0``) of each row's total
    outflow (P&I + its escrow + extra) and its ARM display rate
    (storage-domain fraction times 100), and the footer's sums.

    **Each row's escrow is what its payment impounded** (plan step
    recurrence:R16-f, finding **REC-551**).  It was looked up here by a
    confirmed row's date, so a second payment inside one installment's
    interval, or one a balance statement had already squared, showed a month's
    escrow it never paid.  The number in the "#" column was worked out here a
    second time too (``schedule_row_numbers``); it is the row's ``month``.

    **The ARM rate column reads the row's own rate and has no fallback**: it is
    the rate of the period the row's payment was charged under
    (:attr:`~app.services.loan_ledger.PaymentOutcome.period`), which no outcome
    is without.  A control asserts it:
    ``test_loan.test_schedule_terms.TestScheduleRowsResolveTheirOwnTerms``'s
    ``test_every_rendered_row_carries_its_own_rate``.

    Args:
        schedule: The loan's schedule rows, recorded then planned
            (:func:`~app.services.balance_at.loan_schedule_rows`).
        params: The loan's :class:`~app.models.loan_params.LoanParams`, whose
            ``is_arm`` decides the rate column.

    Returns:
        dict of template vars: amortization_schedule, show_rate_column,
        show_escrow_column, schedule_totals, schedule_row_totals,
        schedule_row_rates_pct.
    """
    show_rate_column = bool(params.is_arm)
    totals = _compute_schedule_totals(schedule)
    return {
        "amortization_schedule": schedule,
        "show_rate_column": show_rate_column,
        # The column is shown when the schedule CHARGES escrow anywhere in it,
        # not when the loan escrows something TODAY.  A loan whose first escrow
        # version starts mid-schedule used to render no column at all; one
        # whose escrow ends part-way through used to render today's figure on
        # every row after it ended.
        "show_escrow_column": totals.get("total_escrow", Decimal("0.00")) > 0,
        "schedule_totals": totals,
        "schedule_row_totals": [
            round_money(row.payment + row.escrow + row.extra_payment)
            for row in schedule
        ],
        "schedule_row_rates_pct": [
            row.interest_rate * Decimal("100") for row in schedule
        ] if show_rate_column else None,
    }
