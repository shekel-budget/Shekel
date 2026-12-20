"""Balance-at-T seam -- the FORWARD view (many accounts, many dates, forward-only).

The seam's third shape, beside the period-keyed maps (:mod:`._kind_correct`)
and the scalar-at-a-date: what every account HOLDS at a list of FORWARD
calendar dates, answered in one pass with every account's modelled-contribution
feed loaded once for the set.

It exists because a long-horizon chart needs each account's balance at ~25
annual sample dates, and the caller should not have to know which forward rule
each account takes.  It reads the seam's ONE kind-correct date-keyed dispatch
(:func:`._kind_correct._account_balances_at_dates`) once per account over the
whole future sample axis -- a configured loan's amortization ``positions``,
every other account's event replay -- so a chart built on it cannot drift from
the balance the rest of the app reports, and no consumer holds a balance-at-T
boundary rule the seam exists to keep out of consumer hands
(``docs/audits/balance_architecture/archive/followup_fence_loan_owed_at_dates.md``,
a historical record of how the view came to be).

**It is kind-blind and sign-blind** (plan task plan#4146, ruling plan#4141).
It was ``_liability.liability_owed_at_dates`` until then: the same splice over
the same dispatch, handed debts alone, with each figure crossed here to what the
debt OWES.  The crossing is a consumer's.  What an account owes is
:func:`app.services.liability_sign.owed` of the balance it holds, and the one
net-worth reduction both ranges of the savings chart share
(``savings_dashboard_service._net_worth._sum_composition_at``) applies it to a
held figure; the Horizon's own liability band applied it until plan task
plan#4147.  This module holds NO kind dispatch of its own (plan step
credit_card:CC-1, ruling R-CC14) and no sign of its own.

**It refuses a missing baseline like every other seam entry** (ruling
plan#4136).  The liability view held every debt flat at what it owed today when
the pass had no baseline, the one seam entry that skipped
:func:`._inputs._require_scenario`.  No page reached that state, because the
page's other balance reads refuse first.

Two rules are left here: the SPLICE (today reads the caller's figure, the future
reads the dispatch, joined by date) and the FORWARD-ONLY domain (a past date is
a ledger read, and is refused).

**Its second entry, :func:`growth_line`, reads ONE investment account** (plan
task plan#4846): the same replay at the same levers, with the return inside
each balance beside it, for the page that draws what was put in under what it
grew to.
"""

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import TYPE_CHECKING

from app.models.account import Account

from ._asset_fold import fold_with_accrual
from ._inputs import (
    _contribution_inputs_for_accounts,
    _require_scenario,
)
from ._kind_correct import _account_balances_at_dates
from ._levers import ProjectionLevers

if TYPE_CHECKING:
    # Type-only: the read pass imports the seam, never the reverse
    # (``_context``'s docstring, plan task plan#4520).
    from ._context import BalanceContext


def _spliced_series(
    sample_dates: list[date],
    today: date,
    current: Decimal,
    held_by_date: dict[date, Decimal],
) -> list[Decimal]:
    """Splice the caller's present with the forward projection, per sample date.

    A date at or before *today* reads *current* -- the balance the caller
    supplied, which is the figure the net-worth hero sums -- and a
    strictly-future date reads its OWN projected value out of *held_by_date*.

    The join is BY DATE, not by position.  An earlier draft consumed the forward
    producer's list positionally, which was correct only because it happened to
    build the list in the caller's order with no sort and no dedupe -- an unwritten
    cross-module contract that a future "harmless" tidy-up (sorting or
    de-duplicating the sample dates before the expensive schedule walk) would have
    broken SILENTLY, mis-valuing every point of the band with no crash and no
    failing test.  The dispatch returns a date-keyed dict, so keying on the date
    here makes that state impossible to reach by construction.

    Both halves are HELD balances, in the one sign every seam balance takes
    (ruling R-CC47): negative when the account owes, positive when it holds
    money or a credit.  This crossed each projected figure to what a debt owes
    until plan task plan#4146 moved the crossing to the consumer (ruling
    plan#4141).

    Args:
        sample_dates: The dates to build the series over (the output order).
        today: The present-vs-future boundary (the caller's as-of date).
        current: What the account holds today, as the caller supplied it.
        held_by_date: The projected HELD balance keyed by each strictly-future
            date among *sample_dates*.

    Returns:
        The HELD balance at each of *sample_dates*, in their order.
    """
    return [
        held_by_date[sample_date] if sample_date > today else current
        for sample_date in sample_dates
    ]


def forward_balances(
    held_today: Mapping[Account, Decimal],
    ctx: BalanceContext,
    sample_dates: list[date],
    levers: Mapping[int, ProjectionLevers] | None = None,
) -> dict[int, list[Decimal]]:
    """Return what every account HOLDS at each FORWARD sample date.

    The seam's multi-date, multi-account FORWARD view.  It is KIND-BLIND: every
    account's future reads the seam's one kind-correct date-keyed dispatch,
    :func:`._kind_correct._account_balances_at_dates`, over the whole future
    sample axis -- ONE read per account per pass, never one per date -- and that
    dispatch, not this module, decides what each account is:

    * **A configured loan** answers from the forward PLAN fold
      (:func:`~app.services.balance_at.positions`, step C6b), reported as the
      balance it HOLDS, minus what it owes (ruling R-CC47): every date is
      strictly future here (filtered below), so it is seeded from the loan's
      confirmed balance and reduced by the payments it is PROJECTED to make --
      its projected transfer records at their live cash, then what every
      recurring transfer paying it would write that no row answers yet, or
      the contract's own installments for a loan no recurring transfer pays
      (:func:`._plan.loan_plan`).  The same forward balance the debt card and
      the ``2 years`` liability series read through the seam.
    * **Every other account** -- checking, interest savings, a Property, a
      revolving Credit Card, a loan with no ``LoanParams`` -- answers from its
      event replay: its opening plus every recorded movement plus the
      still-projected plan (ruling R-G's clamp, the PLANNED tier), then, past
      the owner's last saved paycheck, the rows its recurring items would
      write (the ESTIMATED tier, :mod:`._cash_estimate`, plan step
      ``pay_calendar:C9``), plus whatever modelled tiers its own parameters
      put on it, sampled at each future date.  A planned move between two
      accounts is therefore read on both, and one with no rows, no recurring
      item and no modelled tier reads its opening flat, because that is what
      its fold says.

    **The feeds load ONCE for the set** (plan task plan#4146).
    :func:`._inputs._contribution_inputs_for_accounts` loads every account's
    modelled-contribution feed in one batch -- one investment-params query and
    one payroll-feed load for the whole set -- and each account's feed is
    handed to the dispatch, as :func:`~app.services.balance_at.build_maps` does
    for the period map.  Read through the single-account
    :func:`._kind_correct.balance_at_dates`, each account would load its own.

    **It reads the stored plan, or the one a page asks about** (plan task
    plan#4843, ruling plan#4198).  *levers* names, per account, the annual
    return, the payroll raise set and the typed contribution to project on in
    place of what is stored; the replay and everything else it reads are the
    same.  **One call answers one lever set at every date asked**, so a search
    over many dates at one set asks for them together: a sample does not move
    when the read runs further (:func:`._asset_fold.resolve`).  Today's point
    is the caller's current balance whatever is set, since no lever reaches
    back to it.

    **Sign-blind**: the result is what each account HOLDS (ruling R-CC47),
    negative when it owes.  A consumer that wants what a debt OWES crosses the
    figure through :func:`app.services.liability_sign.owed` itself (ruling
    plan#4141); this view crossed it for its debts-only callers until plan task
    plan#4146.

    **Each account arrives WITH its today figure, as one argument** (plan task
    plan#4845, finding plan#4267).  The accounts and an
    ``{account_id: balance}`` map were two until then, and an account the map
    lacked read ``$0.00`` today beside a real future.  A caller cannot name an
    account here without saying what it holds, so there is no missing figure to
    default or to refuse.

    The today point comes from *held_today*, NOT from a fresh read, and
    that is load-bearing: the caller's current balance is the ledger-confirmed
    figure the net-worth hero renders, so a band built on this reconciles with
    the hero at index 0 by construction.  A schedule walk at ``today`` would
    instead report a loan's balance net of any OVERDUE unconfirmed payment
    (understating the debt), which is why only STRICTLY-future dates are
    forwarded to the dispatch; ``today`` itself reads *held_today* through the
    splice, never the projection.

    *today* is the CALLER'S as-of date, not a fresh :func:`datetime.date.today`
    read here, and that is deliberate.  The caller already built *sample_dates*
    against some notion of "now"; if this function re-read the clock, a request
    that crossed midnight between the two reads would see its own index-0 sample
    as a PAST date and raise.  Re-reading would also silently assume the
    caller's dates are UTC-anchored, when the project's own policy is that
    user-facing dates are display-tz (``app/utils/dates``).  One clock, chosen by
    the caller, so the sample axis and the present/future boundary cannot
    disagree.  (The loan RESOLVER still takes its own as-of internally when it
    decides which payments are confirmed; that is unchanged and independent of
    this projection boundary.)

    Args:
        held_today: ``{account: Decimal}`` the accounts to value, the pass
            owner's, each with its current HELD balance as the caller already
            resolved it (the balance its hero figure sums).  Every one appears
            in the result.  ``account_type`` must be loaded -- the dispatch
            classifies it through :func:`._resolution.configured_loan` and the
            feed loader through the canonical classifier.
        ctx: The read pass's :class:`~app.services.balance_at.BalanceContext`.
            Its ``as_of`` is the present/future boundary AND the "now" its
            *sample_dates* were built against -- one clock, so this guard cannot
            reject the caller's own index-0 sample.
        sample_dates: The calendar dates to value each account at, in the
            desired output order (any order; the projection is joined BY DATE,
            not by position).  Every date must be on or after ``ctx.as_of``.
        levers: ``{account_id: ProjectionLevers}`` for the accounts to project
            on something other than their stored plan; an account absent from
            it, and every account under ``None``, reads what is stored.  A
            configured loan has no lever and reads none.

    Returns:
        ``{account_id: [Decimal held at each sample date]}`` -- one list per
        account in *held_today*, aligned with *sample_dates*.

    Raises:
        BaselineMissingError: When ``ctx.scenario`` is None (ruling
            plan#4136).  A ``ValueError`` subclass; ONE application-level
            handler answers it (plan step X-v2, ruling R-BW), so no caller
            pre-checks.
        ValueError: When any sample date precedes ``ctx.as_of``.  A past
            balance is a LEDGER read, not a projection: ask
            :func:`~app.services.balance_at.balance_at`, which routes an
            amortizing account's past to the fold over its recorded events (the
            only complete record -- it books the true-ups that have no schedule
            row).
        PayCalendarError: The owner's paydays cannot define a calendar, which
            the replay arm reaches through :func:`._asset_fold.modelled_fold`; see
            :func:`._kind_correct.balance_at_dates`.
    """
    _require_scenario(ctx)
    today = ctx.as_of
    stale = sorted({d for d in sample_dates if d < today})
    if stale:
        raise ValueError(
            "forward_balances projects FORWARD; a past date is a ledger read, "
            "not a projection -- ask balance_at.balance_at, which folds an "
            "amortizing account's recorded events for its past. Rejected "
            f"dates: {[d.isoformat() for d in stale]} (today={today.isoformat()})"
        )

    # Deduplicated so a repeated sample date does not pay for a second fold
    # sample; the result is joined BY DATE in the splice, so the dispatch's
    # order and cardinality are its own business, not an implicit contract.
    future_dates = sorted({d for d in sample_dates if d > today})
    # ONE feed load for the whole set, indexed per account below: the map is
    # TOTAL over the accounts, so a missing key is a loader defect, never an
    # account read as unfunded.
    feeds = _contribution_inputs_for_accounts(list(held_today), ctx, levers)
    return {
        account.id: _spliced_series(
            sample_dates,
            today,
            current,
            _account_balances_at_dates(
                account, ctx, future_dates, feeds[account.id],
            ),
        )
        for account, current in held_today.items()
    }


@dataclass(frozen=True)
class GrowthPoint:
    """One date on an investment account's line.

    Attributes:
        balance: What the account holds at the end of the date.
        growth: The part of it that is modelled return credited since the line
            opened.  Negative when the return is.
    """

    balance: Decimal
    growth: Decimal

    @property
    def invested(self) -> Decimal:
        """What the account would hold had it earned nothing since the line opened.

        The balance it opened on, plus everything paid in since (the owner's
        money, the employer's, and transfers in), less everything taken out.
        """
        return self.balance - self.growth


def growth_line(
    account: Account,
    ctx: BalanceContext,
    opens_on: date,
    sample_dates: list[date],
    levers: ProjectionLevers | None = None,
) -> list[GrowthPoint]:
    """Return an investment account's balance at each date, and its growth since *opens_on*.

    The balance is the one every page reads at that date, so a planned
    withdrawal, a transfer overdue or estimated, the year's limit and the
    employer match are in it by the replay's own rules (ruling plan#4198).
    Two calls that differ only in *levers* draw two lines that differ only by
    the lever (ruling plan#4842).

    Args:
        account: The account, the pass owner's, holding an
            :class:`~app.models.investment_params.InvestmentParams` row.
        ctx: The read pass.
        opens_on: The day the line opens at the end of: growth counts from the
            day after it.
        sample_dates: The dates to read, each on or after *opens_on*, in the
            order the points are wanted.
        levers: What to assume after the pass's now in place of the stored
            plan; ``None`` is the stored plan.

    Returns:
        One :class:`GrowthPoint` per sample date, in their order.

    Raises:
        BaselineMissingError: When ``ctx.scenario`` is ``None``.
        ValueError: When the account has no investment parameters, so nothing
            says what it earns.
        AmountUnresolvable: When a transfer the account is on has no price.
    """
    _require_scenario(ctx)
    inputs = _contribution_inputs_for_accounts(
        [account], ctx, None if levers is None else {account.id: levers},
    )[account.id]
    if inputs.investment_params is None:
        raise ValueError(
            f"growth_line: account id={account.id} has no investment "
            "parameters, so there is no assumed return to draw a line at; "
            "ask balance_at.forward_balances for its balance."
        )
    balances, accrued = fold_with_accrual(
        account, ctx, [opens_on, *sample_dates], inputs,
    )
    return [
        GrowthPoint(
            balance=balances[on], growth=accrued[on] - accrued[opens_on],
        )
        for on in sample_dates
    ]
