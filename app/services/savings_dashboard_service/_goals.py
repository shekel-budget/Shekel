"""
Shekel Budget App -- Savings Dashboard: savings-goal progress.

Computes per-goal progress, the committed monthly contribution from
recurring transfer templates, and the projected completion trajectory.

**A goal on a DEBT is a milestone to get under** (plan step
credit_card:CC-5-5d, rulings R-CC69..R-CC73, R-CC88, R-CC91, R-CC93): its
progress runs from what the debt owed when the goal was set to its target
(R-CC70); that start is RECORDED at creation for a card or other non-loan debt
(R-CC91) and re-read from the books for a configured loan (R-CC71); and its
projected date is the day the debt first owes at most the target (R-CC73).
Every one of those figures is what the debt's /savings TILE shows on that day
(:func:`._tile.tile_balance_on`, ruling R-CC88), so a goal and the tile above
it cannot disagree.  A goal is a debt goal by its account's category, asked of
the account; nothing on the goal row says so.

**A SAVINGS goal reads its own part of its account** (step#7072, **ruling#7654**):
what it has and what goes into it a month are :mod:`._goal_money`'s, which divides
both between the account's goals.

No Flask imports.
"""

from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from app import ref_cache
from app.enums import GoalModeEnum
from app.extensions import db
from app.models.savings_goal import SavingsGoal
from app.services import balance_at, savings_goal_service
from app.services.account_category import is_liability_account
from app.services.balance_at import BalanceContext
from app.services.liability_sign import owed, shown_figure
from app.services.pay_calendar import PeriodWindow
from app.services.paycheck_calculator import PayLevel
from app.services.savings_dashboard_service._goal_money import (
    GOAL_ORDER,
    AccountGoals,
    divided,
    monthly_by_goal,
)
from app.services.savings_dashboard_service._tile import (
    TileReading,
    first_tile_day_owing_at_most,
    is_configured_loan,
    tile_balance_on,
    tile_reading_on,
)
from app.services.savings_dashboard_service._types import AccountProjection
from app.services.savings_goal_service import GoalTargetSpec, GoalTrajectory
from app.utils.dates import to_display_date
from app.utils.money import percent_complete

#: A debt goal the debt has already reached reads complete.  Stated rather than
#: left to :func:`~app.utils.money.percent_complete`'s ceiling, which a met goal
#: does not always reach: a start the books have since corrected to at or
#: below the target (ruling R-CC71 re-reads it) leaves no span to divide.
_DEBT_GOAL_MET = Decimal("100.00")


@dataclass(frozen=True)
class _GoalInputs:
    """The read-pass facts every goal datum in one build shares.

    A parameter object introduced at plan step R7a-2a, and forced by that
    step's third field: :func:`_compute_goal_progress` and
    :func:`_build_goal_datum` each took five positional arguments, and the
    owner's pay cadence -- which the contribution floor and the income-relative
    target both need -- would have been a sixth on both.  A raised ``max-args``
    is not the project's answer; grouping is, and these three ARE one thing:
    the per-owner facts resolved once for the whole build that no individual
    goal changes.

    Loaded rows and the read pass rather than the whole
    :class:`~.._types._DashboardCoreData`, so a helper here never reads an
    account list it was not built for.

    **It carries the READ PASS since plan step R7d-e, where it carried three
    of the pass's derivations as scalars.**  The committed-contribution filter
    now asks what stops a definition through the composed door -- the rule's
    own bound AND its destination's derived stop -- and the door needs the
    pass to fold a loan.  Keeping the scalars beside the pass would have made
    ``inputs.as_of`` and ``inputs.balance_ctx.as_of`` two spellings of one day
    (``CLAUDE.md`` rule 14), and the same for the reported window, so both
    are DERIVED from the pass below instead -- each off a memo the pass
    already holds, so a property costs nothing -- and every reader keeps the
    name it had.  (The calendar was the third until step#3129, whose target
    reads no rhythm of its own.)

    Attributes:
        salary: What the owner's active profiles pay in a year at today's
            terms (:func:`~._metrics._salary_level`), or ``None`` when they
            have no salary configured, which an income-relative target reads
            as ``$0.00`` and :attr:`GoalProgress.has_salary_data` reports.
            **The whole value** (ruling **R-SAL70**): a goal stated in
            paychecks of salary divides by the paychecks in the year that was
            priced, and only this value holds that count.
        balance_ctx: The render's read pass.  Its calendar is the WHOLE
            schedule ``obligations_aggregator`` needs to tell whether a
            contribution template bounded "after N occurrences" has spent its
            count (plan step R7b-3); its reported
            window is what the periods-until-target count walks, the same
            window the account balances beside it were reported over
            (pay-calendar plan step C2-f2d-3); and its ``as_of`` is the
            build's ONE clock (that step, ledger row **P55**): the
            committed-contribution filter and the periods-until-target count
            both resolve against a day, and reading it twice let one goal
            card answer from two.
    """

    salary: PayLevel | None
    balance_ctx: BalanceContext

    @property
    def all_periods(self) -> PeriodWindow:
        """The owner's saved schedule, off the pass's reported window."""
        return self.balance_ctx.reported_periods()

    @property
    def as_of(self) -> date:
        """The read pass's day, the build's one clock."""
        return self.balance_ctx.as_of


@dataclass(frozen=True)
class GoalProgress:  # pylint: disable=too-many-instance-attributes
    """One savings goal's progress: where it stands and when it lands.

    The per-goal record the ``/savings`` goal cards and the budget dashboard's
    savings track both reduce over -- two templates, through two packages.  A
    frozen value object since plan step X-w4 (ruling R-CI); it was an ELEVEN-key
    untyped dict, the largest record container on this read path, and its
    contract was stated only in two ``Returns:`` blocks that had to be kept in
    step with each other by hand.

    **One of those eleven keys was read by NOTHING, and it did not become a
    field** -- eleven keys in, ten fields out.  (This said "a TWELFTH key" until
    plan step X-w6's adversarial review recounted the dict it describes, which
    is the "a count in a docstring is a claim" class inside the paragraph that
    deletes a field for being one.)
    ``goal_mode_id`` was a straight copy of ``goal.goal_mode_id`` -- one fact
    under two keys, on a record that already carries the goal -- and an AST
    census over ``app/`` and ``tests/`` found ZERO readers of the copy: every
    ``goal_mode_id`` site in the tree is either the ref-cache accessor
    (``ref_cache.goal_mode_id``), the ORM column, the goal FORM's own field, or
    the create/update schema's payload.  That is finding N-100's defect
    (a published key with no consumer) in a container being typed, so it went
    with the dict rather than being carried into the record.

    Pylint: ``too-many-instance-attributes`` (12/7) -- suppressed because this
    is a cohesive per-goal display record read flat by two templates, not an
    object accumulating state.  Every field has a named reader (each was
    counted before the record was written), and there is no cohesive sub-group
    to nest: the goal's own columns are read THROUGH ``goal`` rather than
    copied, and the trajectory is already one nested value.  Grouping any of
    the rest would invent a concept to satisfy a count.  Mirrors
    :class:`~.._types.AccountProjection`, whose 8/7 carries the same rationale.

    Attributes:
        goal: The :class:`~app.models.savings_goal.SavingsGoal` row.  Every
            field the cards read off the goal itself -- its name, account,
            target date, manual per-period contribution, and its mode -- is
            read HERE rather than copied onto this record.
        current_balance: What the goal has.  A SAVINGS goal's is its part of
            what its account holds (:func:`.._goal_money.divided`, step#7072):
            all of it for a goal alone on its account.  A DEBT goal's is what
            the debt holds, negative when it owes, and the cards render
            :attr:`shown_balance`.  Both read the account's tile, so a card and
            the tile above it cannot report different balances: off its
            :class:`~.._types.AccountProjection`, or for an ARCHIVED account,
            which has none, by the tile's rule directly
            (:func:`.._tile.tile_reading_on`), so a debt that still owes never
            reads "met" (plan step CC-5-5d) and savings that are there never
            read ``$0.00`` (ledger row CC-372).
        progress_pct: Completion percent through the canonical
            :func:`app.utils.money.percent_complete` contract (ROUND_HALF_UP,
            clamped ``[0, 100]``), so this card, the budget-dashboard card and
            the companion entry view report one number for one goal.  A DEBT
            goal's runs from :attr:`start_owed` down to the target (ruling
            R-CC70): what has been paid down since the goal was set over what
            the goal set out to pay down.
        remaining_periods: Pay periods from today to the target date, or
            ``None`` when the goal has no target date.
        required_contribution: The per-period contribution needed to land on
            the target date, or ``None`` when there is no actionable target or
            the date has passed (the card renders "Past target date" for the
            second).  ALWAYS ``None`` for a debt goal, which has no per-period
            figure (ruling R-CC73); the debt card never renders that line.
        resolved_target: The dollar target -- ``target_amount`` for a FIXED
            goal, the income-relative computation for the other mode.
        income_descriptor: The income-relative caption ("3 months of salary"),
            or ``None`` for a fixed goal.  Presentation microcopy composed in
            the service because templates display and never compute.
        has_salary_data: Whether the owner's salary comes to a positive net.
            STORED rather than derived: the pay figure itself is not
            carried here, and an income-relative goal with no salary profile is
            exactly the state the card warns about.
        trajectory: The goal's
            :class:`~app.services.savings_goal_service.GoalTrajectory` -- when
            it lands at the current rate, and how that reads against its target
            date.  **NEVER absent**: its producer has three returns and every
            one fills all four fields.  Plan step X-w4 typed this as
            ``dict | None`` and the goal card guarded it with a truthiness
            test; both were unreachable, and plan step X-aa deleted them with
            the dict (ruling R-CO).  A nullable that cannot be null is ruling
            R-CA's defect; a guard that cannot be false is not a guard.
        monthly_contribution: What the recurring transfers into the goal's account
            put in it a month (:func:`.._goal_money.monthly_by_goal`), through
            the one canonical obligations aggregator.  ``None`` for a DEBT goal:
            its date reads the debt's own plan and its card renders no
            contribution (ruling R-CC73), so the figure would have no reader.
        start_owed: For a DEBT goal, what the debt owed when the goal was set,
            as its tile showed it.  A CARD or other non-loan debt's is the
            figure the goal door RECORDED at creation (ruling R-CC91: its tile
            reads the pay period's END, so a later re-read would take in the
            rest of that period); a CONFIGURED loan's is re-read from the books
            on every build (ruling R-CC71), so a back-dated correction moves it.
            ``None`` for a savings goal, which has no start: its progress is
            its balance over its target.
        account_goals: How the goal's account is divided between its goals
            (step#7072), :attr:`current_balance` this one's part; the screens
            draw it once over the account's goals where they share it.
            ``None`` for a DEBT goal, which holds no money.
    """

    goal: SavingsGoal
    current_balance: Decimal
    progress_pct: Decimal
    remaining_periods: int | None
    required_contribution: Decimal | None
    resolved_target: Decimal
    income_descriptor: str | None
    has_salary_data: bool
    trajectory: GoalTrajectory
    monthly_contribution: Decimal | None
    start_owed: Decimal | None = None
    account_goals: AccountGoals | None = None

    @property
    def is_debt(self) -> bool:
        """Whether this is a goal on a DEBT -- its account's category is Liability.

        DERIVED from the account through the canonical id-based classifier
        (:func:`app.services.account_category.is_liability_account`), the rule
        every liability surface asks, so the goal's kind cannot disagree with
        its account's.

        Returns:
            ``True`` for a debt goal.
        """
        return is_liability_account(self.goal.account)

    @property
    def shown_balance(self) -> Decimal:
        """The figure the goal cards SHOW: what a debt owes, else the balance.

        :func:`app.services.liability_sign.shown_figure`, the crossing the
        account's own tile speaks (:attr:`~.._types.AccountProjection.shown_balance`),
        so a debt goal reads ``$14,745.51`` owed where :attr:`current_balance`
        holds ``-14,745.51``.

        Returns:
            What is owed for a debt goal; the balance for a savings goal.
        """
        return shown_figure(self.goal.account.account_type, self.current_balance)


def _load_active_goals(user_id):
    """Load the user's active savings goals.

    The single active-goal loader shared by both savings-dashboard entry
    points: the narrow ``compute_goal_progress`` (which also needs the
    goals up front to restrict the projected accounts to those backing a
    goal) and the full ``compute_dashboard_data``.  Centralizing the
    query here means :func:`_compute_goal_progress` no longer re-runs the
    identical ``is_active`` query its caller already issued.

    Args:
        user_id: Integer ID of the current user.

    Returns:
        List of active :class:`SavingsGoal` instances, in the order they are
        drawn (:data:`.._goal_money.GOAL_ORDER`).
    """
    return (
        db.session.query(SavingsGoal)
        .filter_by(user_id=user_id, is_active=True)
        .order_by(*GOAL_ORDER)
        .all()
    )


@dataclass(frozen=True)
class _GoalBasics:
    """The four figures a goal's record carries whatever kind of goal it is.

    Shared by the savings and the debt builder (plan step credit_card:CC-5-5d)
    so each is written once: the goal door keeps a debt goal Fixed, but a build
    must still answer for every row the table can hold, and one resolver
    answers both.

    Attributes:
        resolved_target: The dollar target -- ``target_amount`` for a FIXED
            goal, the income-relative computation for the other mode.
        income_descriptor: The income-relative caption, ``None`` for Fixed.
        remaining_periods: Paydays from the pass's day to the target date, or
            ``None`` without a target date.
        has_salary_data: Whether the owner's salary comes to a positive net.
    """

    resolved_target: Decimal
    income_descriptor: str | None
    remaining_periods: int | None
    has_salary_data: bool


def _goal_basics(goal, inputs: _GoalInputs) -> _GoalBasics:
    """Resolve the figures every goal's record carries (:class:`_GoalBasics`).

    For income-relative goals the resolved target is calculated from a year of
    the user's net pay and the goal's multiplier/unit; for fixed goals the
    stored target_amount is used directly.

    Args:
        goal: The SavingsGoal instance.
        inputs: The build's shared per-owner facts (:class:`_GoalInputs`).

    Returns:
        The goal's :class:`_GoalBasics`.
    """
    resolved_target = savings_goal_service.resolve_goal_target(
        GoalTargetSpec(
            goal_mode_id=goal.goal_mode_id,
            target_amount=goal.target_amount,
            income_unit_id=goal.income_unit_id,
            income_multiplier=goal.income_multiplier,
        ),
        inputs.salary,
    )
    if goal.goal_mode_id == ref_cache.goal_mode_id(GoalModeEnum.FIXED):
        income_descriptor = None
    else:
        unit_name = (
            goal.income_unit.name.lower()
            if goal.income_unit else "units"
        )
        income_descriptor = f"{goal.income_multiplier} {unit_name} of salary"
    return _GoalBasics(
        resolved_target=resolved_target,
        income_descriptor=income_descriptor,
        remaining_periods=savings_goal_service.count_periods_until(
            goal.target_date, inputs.all_periods, inputs.as_of,
        ),
        has_salary_data=(
            inputs.salary is not None and inputs.salary.annual_net > Decimal("0.00")
        ),
    )


def _build_goal_datum(
    goal, account_goals: AccountGoals, monthly_contribution, inputs: _GoalInputs,
) -> GoalProgress:
    """Build the per-goal progress record for one SAVINGS goal.

    The target, caption, period count and salary flag come from
    :func:`_goal_basics`.  Computes progress percent, required contribution
    and the projected trajectory.  A goal on a debt is
    :func:`_build_debt_goal_datum`'s.

    Args:
        goal: The SavingsGoal instance.
        account_goals: What each goal of its account has, this one among them
            (:func:`.._goal_money.divided`).
        monthly_contribution: What repeats into it a month
            (:func:`.._goal_money.monthly_by_goal`).
        inputs: The build's shared per-owner facts (:class:`_GoalInputs`) --
            the pay periods and what the owner's salary pays.

    Returns:
        The goal's :class:`GoalProgress` (an eleven-key dict until plan step
        X-w4, ruling R-CI).
    """
    basics = _goal_basics(goal, inputs)
    resolved_target = basics.resolved_target
    has = account_goals.has[goal.id]

    required = savings_goal_service.calculate_required_contribution(
        has, resolved_target, basics.remaining_periods,
    ) if resolved_target and resolved_target > 0 else None

    # Progress percent via the canonical money.percent_complete contract
    # (ROUND_HALF_UP, clamped [0, 100], Decimal) so this savings card, the
    # budget-dashboard savings-goal card (dashboard_service), and the companion
    # entry view (entry_service) all report the same number for the same goal,
    # and a negative projected balance renders 0%, not a negative-width bar
    # (deep-quality-hunt #20).
    progress_pct = Decimal("0")
    if resolved_target and resolved_target > Decimal("0.00"):
        progress_pct = percent_complete(has, resolved_target)

    # Trajectory: projected completion date and pace indicator.
    trajectory = savings_goal_service.calculate_trajectory(
        current_balance=has,
        target_amount=resolved_target,
        monthly_contribution=monthly_contribution,
        target_date=goal.target_date,
    )

    # ``goal_mode_id`` is NOT carried (plan step X-w4).  It was a copy of
    # ``goal.goal_mode_id`` on a record that carries the goal, and an AST
    # census found the copy had zero readers anywhere -- finding N-100's
    # published-key-with-no-consumer, inside the container this step typed.
    return GoalProgress(
        goal=goal,
        current_balance=has,
        progress_pct=progress_pct,
        remaining_periods=basics.remaining_periods,
        required_contribution=required,
        resolved_target=resolved_target,
        income_descriptor=basics.income_descriptor,
        has_salary_data=basics.has_salary_data,
        trajectory=trajectory,
        monthly_contribution=monthly_contribution,
        account_goals=account_goals,
    )


def _build_debt_goal_datum(
    goal, projection: AccountProjection | None, inputs: _GoalInputs,
) -> GoalProgress:
    """Build the per-goal progress record for one goal on a DEBT.

    Every figure is what the debt's tile shows (ruling R-CC88):

    * **today** -- the projection's own balance, which the tile was drawn
      from; an ARCHIVED debt has no projection, so the tile's rule is read
      for it directly and it never falls back to ``$0.00`` owed;
    * **the start** -- what the tile showed when the goal was set.  For a card
      or other non-loan debt the goal door RECORDED it at creation (ruling
      R-CC91): that tile reads the pay period's END, and a re-read with
      today's books would take in every payment or purchase recorded in the
      rest of that period.  For a CONFIGURED loan it is re-read from the books
      on the goal's creation day (ruling R-CC71): a loan's tile reads the day,
      which the books reproduce, so a back-dated correction moves it.  That
      day is ``created_at`` in the display timezone, and it is the pass's own
      "today" only because the process runs in that timezone (the image pins
      ``TZ`` to America/New_York; CI runs Pacific/Kiritimati, a day ahead for
      eighteen hours out of every twenty-four, when a goal set today reads its
      start the day before the pass's "today");
    * **the projected date** -- the first day the tile shows the debt owing at
      most the target (ruling R-CC73; asked only while it owes more).

    The percentage runs from the start down to the target (ruling R-CC70),
    and a debt already at or under its target reads complete.  There is no
    per-period figure (ruling R-CC73), so there is no contribution either.

    Args:
        goal: The SavingsGoal instance, on a liability.
        projection: The debt's :class:`~.._types.AccountProjection`, or
            ``None`` when the account is archived and was not projected.
        inputs: The build's shared per-owner facts (:class:`_GoalInputs`).

    Returns:
        The goal's :class:`GoalProgress`, with :attr:`GoalProgress.start_owed`
        set.
    """
    ctx = inputs.balance_ctx
    account = goal.account
    if projection is not None:
        is_loan = projection.loan is not None
        balances = projection.balances
        held_now = projection.current_balance
    else:
        # One fold for the reads below, rather than one each.
        is_loan = is_configured_loan(account, ctx)
        balances = None if is_loan else balance_at.balance_map(account, ctx)
        held_now = tile_balance_on(
            account, ctx, ctx.as_of, is_loan=is_loan, balances=balances,
        )
    if goal.start_owed is not None:
        start_owed = goal.start_owed
    else:
        start_owed = owed(tile_balance_on(
            account, ctx, to_display_date(goal.created_at),
            is_loan=is_loan, balances=balances,
        ))
    owed_now = owed(held_now)
    basics = _goal_basics(goal, inputs)
    resolved_target = basics.resolved_target

    is_met = owed_now <= resolved_target
    crossing = None if is_met else first_tile_day_owing_at_most(
        account, ctx, resolved_target, is_loan=is_loan, balances=balances,
    )
    return GoalProgress(
        goal=goal,
        current_balance=held_now,
        progress_pct=_DEBT_GOAL_MET if is_met else percent_complete(
            start_owed - owed_now, start_owed - resolved_target,
        ),
        remaining_periods=basics.remaining_periods,
        required_contribution=None,
        resolved_target=resolved_target,
        income_descriptor=basics.income_descriptor,
        has_salary_data=basics.has_salary_data,
        trajectory=savings_goal_service.calculate_debt_trajectory(
            owed_now=owed_now,
            target_amount=resolved_target,
            crossing_date=crossing,
            target_date=goal.target_date,
            as_of=inputs.as_of,
        ),
        monthly_contribution=None,
        start_owed=start_owed,
    )


def _readings_of(
    goals, projections: dict[int, AccountProjection], ctx: BalanceContext,
) -> dict[int, TileReading]:
    """Return what the tile of each account of *goals* shows today, and the day it is as of.

    Args:
        goals: Savings goals, whose accounts to read.
        projections: The projected accounts, by id.  An ARCHIVED one is not among them.
        ctx: The read pass.

    Returns:
        Each account's reading, by its id.
    """
    return {
        account.id: tile_reading_on(
            account, ctx, ctx.as_of,
            is_loan=None if projection is None else projection.loan is not None,
            balances=None if projection is None else projection.balances,
        )
        for account, projection in {
            goal.account: projections.get(goal.account_id) for goal in goals
        }.items()
    }


def _compute_goal_progress(
    account_data, inputs: _GoalInputs, goals,
) -> list[GoalProgress]:
    """Compute savings goal progress, contributions, and trajectory.

    For income-relative goals, the resolved target is calculated from
    the user's net pay, their pay cadence and the goal's multiplier/unit.  For
    fixed goals, the stored target_amount is used directly.

    A SAVINGS goal's date is worked out from what it has and what repeats into
    it a month, each its part of its account's (:mod:`._goal_money`), both on the
    PASS's day (pay-calendar plan step C2-f2d-3, ledger row **P55**).  A goal on
    a DEBT reads its debt's own plan instead (:func:`_build_debt_goal_datum`).

    Args:
        account_data: The per-account projections from
            _compute_account_projections.
        inputs: The build's shared per-owner facts (:class:`_GoalInputs`) --
            the pay periods, the net pay for one paycheck, and the pay
            cadence every monthly equivalent here is measured against.
        goals: The user's active :class:`SavingsGoal` instances, already
            loaded by the caller via :func:`_load_active_goals`.  Passed
            in rather than re-queried so the active-goal lookup runs once
            per request, not twice (both entry points already load it).

    Returns:
        One :class:`GoalProgress` per active goal, in *goals* order.
    """
    ctx = inputs.balance_ctx
    projections = {ad.account.id: ad for ad in account_data}
    savings_goals = [
        goal for goal in goals if not is_liability_account(goal.account)
    ]
    money = divided(savings_goals, _readings_of(savings_goals, projections, ctx), ctx)
    contributions = monthly_by_goal(savings_goals, ctx)
    return [
        _build_debt_goal_datum(goal, projections.get(goal.account_id), inputs)
        if is_liability_account(goal.account)
        else _build_goal_datum(
            goal, money[goal.account_id], contributions[goal.id], inputs,
        )
        for goal in goals
    ]
