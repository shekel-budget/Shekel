"""
Shekel Budget App -- Savings Cockpit: long-horizon net-worth producer.

The server-side data producer for the Accounts / Net-Worth cockpit's
``Horizon`` range (P-AC1 Loop B P1): an ANNUAL net-worth composition +
net-trajectory series that runs from today out to the horizon domain end
(the last loan payoff plus one year, rounded to year end; a loan-free user
gets a fixed :data:`_LOAN_FREE_HORIZON_YEARS`-year window), plus the
milestone flags a long chart raises (loan payoffs, debt-free, and every
``$500k`` net-worth crossing).

Where the ``2 years`` range (:func:`.._net_worth.compute_net_worth_series`)
sums the engine-real biweekly period balances, this range models a distance
the real pay-period calendar does not reach.  **Every account is valued by ONE
producer, the balance seam's forward view** (rulings plan#4134 and plan#4198):
:func:`app.services.balance_at.forward_balances`, one call for the set, answers
what each account HOLDS at every sample by the seam's own kind-correct rule.

* **A configured loan** follows its forward plan fold.
* **Every other account** follows its event replay: its planned rows, then,
  past the owner's last saved paycheck, the rows its recurring items would
  write (plan#1097's estimated tier), plus whatever modelled tier its
  parameters put on it: an interest account's interest, a Property's
  appreciation, a retirement or investment account's return and contributions.

So a transfer between any two of the owner's accounts is one row read on both,
on one day, and moves net worth by nothing: a card payment funded from checking
(finding BAL-520), and a transfer into or out of a retirement account, whether
planned, overdue, over the year's contribution limit or estimated past the
saved calendar (plan#4143).  The two legs of a loan payment can still land on
different days: checking pays it in the pay period it is filed in, while the
loan's principal drops on the installment's due date, so a sample valued
between the two reads the payment as a loss (finding plan#4268, owned by
plan#1081).

**It held two other models of a forward balance, and both are gone.**

* A growth model of its own, until plan task plan#4147: each asset's today
  balance compounded to the sample at its ``apy`` or
  ``annual_appreciation_rate``, with plain cash flat.  It read no planned row,
  so only the liability side of a move between two accounts counted, and it was
  a second interest formula beside the seam's.
* The /retirement engine for the Retirement and Investment categories, until
  plan task plan#4845.  That engine read no transfer OUT of an account and
  capped the ones into it, so one transfer moved its two accounts by different
  amounts.  /retirement's own projection became this same fold first (plan task
  plan#4844), which is why the cutover here moved no figure.

**The loan asymmetry the Horizon always had (a loan amortizes, checking holds
flat) ends wherever a recurring transfer pays the loan.**  Inside the saved
calendar checking pays each loan payment the plan records, the two legs of one
transfer.  Past the owner's last saved paycheck checking's estimated tier pays
each payment the loan's own forward plan walks from that transfer, read off
that plan (:mod:`app.services.balance_at._cash_estimate`), so the loan and the
account paying it read one figure and the payments stop at the payoff.  A loan
no recurring transfer pays still amortizes by its contract's own installments,
with no account paying them.  Until plan#1097 merged, checking held its last
balance past the saved calendar while the loans it paid kept amortizing.

Both ranges sum their bands and ``net`` through ONE reduction,
:func:`.._net_worth._composition_series` (ruling plan#4135): a liability's band
is what it OWES (:func:`app.services.liability_sign.owed` of what it holds) on
both, and the composition reconciles to ``net`` by construction.

The today point (index 0) is each account's real today balance, so the horizon
net at index 0 equals the net-worth hero and the ``2 years`` series' current
point by construction.  Every later sample is labelled with its year end and
valued, on every band, at the end of the pay period holding that year end, or
on the year end itself where no pay period holds it (ruling plan#4139,
:func:`_build_frame`).

No Flask imports; every function takes plain data (the loaded core data, the
per-account :class:`~.._types.AccountProjection` values, each carrying its own
resolved category) and returns plain ``Decimal`` / ``dict`` data the route
serializes at the presentation boundary.
"""

from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import TYPE_CHECKING

from app.services import balance_at
from app.services.savings_dashboard_service._debt_line import (
    debt_line_loans,
    loan_payoff_outlook,
)
from app.services.savings_dashboard_service._net_worth import (
    _composition_series,
)
from app.services.savings_dashboard_service._types import AccountProjection

if TYPE_CHECKING:
    from app.services.savings_dashboard_service._types import _DashboardCoreData

# The horizon window for a user with no active amortizing loans: with no
# payoff to anchor the "last payoff + 1 year" domain, the chart shows a fixed
# forward decade so it still reads as a long-term view.
_LOAN_FREE_HORIZON_YEARS = 10

# Net-worth milestone flags fire at each whole multiple of this step the net
# trajectory crosses inside the domain (D11 structural markers).
_MILESTONE_NET_STEP = Decimal("500000")
_ONE_MILLION = Decimal("1000000")
_ONE_THOUSAND = Decimal("1000")

# The debt-free flag's label, named here because a milestone's label is now its
# only handle (plan step X-s1, ruling R-BC).  The per-loan payoff label is
# interpolated inline at its one site rather than given a constant of its own:
# it has no second reader to keep in step, and a named constant with one use is
# the speculative shape this step exists to remove.  A milestone dict carried a
# machine ``kind`` until X-s1; nothing in ``app/`` read it -- the serializer
# copied it into the payload and the client's flag plugin never looked at it --
# so it was a published key with no consumer, which is finding N-100's own
# defect one level down.  Deleting it leaves the label as the identity, and a
# label a test matches on must come from HERE rather than be re-typed at the
# assertion: plan step X-q3 renamed the debt-free flag ("Debt-free" -> the
# string below) and a hand-typed copy in a test would have gone silently stale.
#
# **The two labels CAN collide, and that is ruled acceptable** (developer,
# 2026-07-28, finding N-110): "<name> paid off" equals this string exactly for
# an account a user names "All loans".  Two flags at two dates are two true
# statements and the chart draws both; DROPPING one to keep labels unique would
# hide a real payoff, which is the worse failure.  What a collision breaks is a
# consumer that identifies a flag by its label ALONE -- so identify one by the
# ``(label, date)`` PAIR, which is unique by construction because a per-loan
# flag fires only strictly before the debt-free date.  Pinned by
# ``TestAMilestoneLabelCanCollide``; re-adding a machine ``kind`` was rejected
# on the same ground X-s3 deleted ``DtiMetrics.gross_monthly_income``: a field
# whose only consumer is a test is a field with no consumer.
_DEBT_FREE_MILESTONE_LABEL = "All loans paid off"

# The most milestone flags the chart's two staggered lanes stay readable
# with (P-AC1 ruling: "flag count capped for lane readability").  The cap
# bounds the net-worth crossings -- the only unbounded set, since a very
# wealthy trajectory crosses many $500k levels; the structural flags (loan
# payoffs + debt-free) are naturally bounded by the user's loan count and
# are always shown in full, filled first.
_MILESTONE_CAP = 8


@dataclass(frozen=True)
class _HorizonFrame:
    """The horizon's shared time frame, threaded through its builders.

    Built once per render by :func:`_build_frame`; every field derives from
    ``today``, the resolved domain end and the owner's pay calendar.

    Attributes:
        today: The producer's as-of date (the index-0 "Today" sample); equals
            ``sample_dates[0]``.
        sample_dates: The annual sample dates -- ``today`` followed by each
            calendar year end through the domain end -- the output columns and
            the chart's labels.  A band is valued ON a year end only where no
            pay period holds it; see :attr:`valuation_dates`.
        valuation_dates: Parallel to :attr:`sample_dates`: the day each sample
            is valued on, every band alike (ruling plan#4139).  Each is on or
            after :attr:`today`, the forward view's domain, whose splice
            answers :attr:`today` with each account's own today figure.
    """

    today: date
    sample_dates: list[date]
    valuation_dates: list[date]


def _build_frame(
    ctx: balance_at.BalanceContext, horizon_end: date,
) -> _HorizonFrame:
    """Build the horizon's time frame: its samples and each sample's valuation day.

    **Every band values a sample at the end of the pay period holding it**
    (ruling plan#4139), and this is the one place that period is found.  Until
    plan task plan#4149 cash and debts were read on the year end itself while
    retirement and investment accounts were read at the end of the period
    holding it, a few days apart, so a planned transfer into a 401(k) due in
    that gap read as a gain at that one sample: the 401(k) held it and checking
    had not paid it yet.

    Two samples are valued on their own date instead:

    * **Index 0**, today itself: each account's own today balance, the figure
      the net-worth hero sums (:func:`.._tile.tile_balance_on`).  For every
      account but a configured loan that is the current pay period's end when
      a saved period holds today, and the seam's figure at today itself when
      none does; a configured loan's is today's balance.
    * **A year end before the owner's first payday**, which no pay period
      holds (:meth:`~app.services.pay_calendar.PayCalendar.span_containing`
      answers ``None``): a new owner whose first paycheck is still ahead can
      have one.  The seam answers that Dec 31 exactly, an in-flight purchase
      landing before it included (it lands on the day after today at the
      earliest, ruling R-BAL77, in no pay period).

    A year end inside the CURRENT period is valued at that period's end.  For
    an account other than a configured loan, that equals index 0 when a saved
    period holds today; when none does, index 0 is the seam's figure at today
    itself, and the two differ by whatever lands between today and that
    period's end.

    Args:
        ctx: The render's one read pass: its ``as_of`` is the frame's today
            and its memoized calendar places each year end, projecting past the
            owner's saved schedule at the cadence they recorded, so this render
            derives the calendar once.
        horizon_end: The resolved domain end, a year end
            (:func:`_resolve_horizon_domain`).

    Returns:
        The :class:`_HorizonFrame`.
    """
    today = ctx.as_of
    calendar = ctx.calendar()
    sample_dates = _build_sample_dates(today, horizon_end)
    valuation_dates = [today]
    for year_end in sample_dates[1:]:
        period = calendar.span_containing(year_end)
        valuation_dates.append(
            year_end if period is None else period.end_date
        )
    return _HorizonFrame(
        today=today,
        sample_dates=sample_dates,
        valuation_dates=valuation_dates,
    )


def _resolve_horizon_domain(
    account_data: list[AccountProjection], today: date,
) -> tuple[date, date | None]:
    """Resolve the horizon domain end and the debt-free flag's date.

    The domain runs to the payoff of the user's last debt-line loan plus one
    year, rounded up to that year's end (so the final sample lands on a year
    end).  The payoff is NOT derived here: it is
    :func:`~.._debt_line.loan_payoff_outlook`, the ONE derivation the cockpit
    caption and the dashboard debt track read as well (plan step X-q), so the
    flag this chart plants and the caption beside it cannot come from two
    membership rules -- which is exactly how they came to be 19 years apart on
    the developer's own data (finding N-98).

    **This producer applies one rule of its own, and it is a RENDERING
    constraint rather than a second opinion**: the axis is today-forward, so a
    payoff that is not in the future cannot size a domain and cannot carry a
    flag -- :func:`app.routes.savings._milestone_axis_x` clamps a target at or
    before ``dates[0]`` to index ``0.0``, so the flag would be planted on the
    "Today" sample rather than on the month the loan actually cleared.  The
    outlook legitimately reports such a date -- an overdue-but-still-projected
    installment that clears the loan folds at a past DUE date, developer ruling
    at plan step X-q -- and this falls back to the fixed
    :data:`_LOAN_FREE_HORIZON_YEARS`-year window for it, exactly as it does
    when there is no date at all.  The caption on the same page reports the
    date either way, which is the ruling's other half.

    **This answers what the AXIS needs and nothing else** (plan step X-q2,
    finding N-100).  The three states the ``None`` date covers -- no loans at
    all, a loan that never clears, and a payoff already behind us -- belong to
    :class:`~.._debt_line.LoanPayoffOutlook`, which is where they are derived;
    the cockpit footer beside this chart renders the same distinction off the
    :class:`~.._debt_line.LoanPayoffOutlook` the debt summary carries WHOLE
    (plan step X-s3 closed finding N-104's field-by-field copy this sentence
    used to describe; corrected at X-t5).  This returned a
    third ``is_loan_free`` element until X-q2; nothing ever read it, and a
    producer republishing another module's derived property is the copy ruling
    R-AW deleted from the projection dict one layer down.

    Args:
        account_data: The per-account projections (a configured loan carries a
            :class:`~.._types.LoanDetail`).
        today: The producer's as-of date.

    Returns:
        ``(horizon_end, debt_free_date)`` -- the year-end domain end, and the
        last FUTURE payoff date (``None`` when loan-free, when a debt-line loan
        never clears, and when the only payoff is already past; a caller that
        must tell those apart reads the outlook, not this).
    """
    outlook = loan_payoff_outlook(account_data)
    if outlook.all_clear_on is None or outlook.all_clear_on <= today:
        return date(today.year + _LOAN_FREE_HORIZON_YEARS, 12, 31), None
    return date(outlook.all_clear_on.year + 1, 12, 31), outlook.all_clear_on


def _build_sample_dates(today: date, horizon_end: date) -> list[date]:
    """Build the annual sample dates: today, then each year end to the domain.

    ``today`` anchors the series at the real current net worth (the hero);
    the subsequent points are the December 31 of each year through
    ``horizon_end``, so the final point coincides with the domain end (a year
    end).  A year end that is not strictly after ``today`` is dropped, so a run
    exactly on December 31 does not duplicate the anchor.

    Args:
        today: The anchor date (index 0).
        horizon_end: The domain end (a December 31).

    Returns:
        The chronological sample dates, ``today`` first and ``horizon_end``
        last.
    """
    year_ends = [
        date(year, 12, 31)
        for year in range(today.year, horizon_end.year + 1)
    ]
    return [today] + [d for d in year_ends if d > today]


def _format_net_milestone(amount: Decimal) -> str:
    """Format a net-worth crossing amount as a compact milestone label.

    ``$500k`` under a million; ``$1M`` / ``$1.5M`` / ``$10M`` at or above
    (a whole-million multiple drops its ``.0``), matching the horizon mock's
    flag labels.  The integral case is formatted through ``int`` rather than
    ``Decimal.normalize`` so a round ten-million reads ``$10M`` and not
    ``Decimal.normalize``'s scientific ``1E+1``.

    Args:
        amount: The whole ``$500k`` multiple the net crossed.

    Returns:
        A label such as ``"Net $500k"``, ``"Net $1.5M"``, or ``"Net $10M"``.
    """
    if amount >= _ONE_MILLION:
        millions = amount / _ONE_MILLION
        if millions == millions.to_integral_value():
            return f"Net ${int(millions)}M"
        # A $500k step gives only half-million residues (1.5, 2.5, ...); the
        # fractional Decimal formats without an exponent.
        return f"Net ${millions.normalize()}M"
    thousands = int(amount / _ONE_THOUSAND)
    return f"Net ${thousands}k"


def _structural_milestones(
    account_data: list[AccountProjection],
    debt_free_date: date | None,
    frame: _HorizonFrame,
) -> list[dict]:
    """Build the loan-payoff and debt-free milestone flags.

    One "paid off" flag per debt-line loan that retires BEFORE the final one
    (its payoff strictly precedes ``debt_free_date``), then one "Debt-free"
    flag at ``debt_free_date`` -- so the last loan's payoff is not
    double-flagged as both its own payoff and the debt-free moment.  Empty
    for a loan-free user (``debt_free_date`` is ``None``).

    The loan selection is :func:`~.._debt_line.debt_line_loans`, the SAME one
    the domain resolver's outlook folds, so a loan cannot size the axis while
    being skipped by the flags on it -- or the reverse.  A loan that selection
    drops is already retired, and a retired loan's ``payoff_date`` is ``None``
    (there is no forward crossing left to date), so the flag loop's own
    ``payoff is not None`` test would have excluded it too; sharing the
    selection makes that a property of the construction rather than of two
    rules agreeing.

    Args:
        account_data: The per-account projections.
        debt_free_date: The last future loan payoff, or ``None``.
        frame: The horizon time frame (its ``today`` bounds the payoffs).

    Returns:
        The structural milestone dicts (unsorted, unbounded -- the caller
        caps and orders them).
    """
    if debt_free_date is None:
        return []
    result: list[dict] = []
    for ad in debt_line_loans(account_data):
        payoff = ad.loan.figures.payoff_date
        if payoff is not None and frame.today < payoff < debt_free_date:
            result.append({
                "date": payoff,
                "label": f"{ad.account.name} paid off",
            })
    # The label says what the date MEASURES (plan step X-q3, finding N-99):
    # the derivation behind it covers amortizing loans, the only debts with a
    # payoff MODEL; a revolving balance on the same chart's liability band
    # follows its fold (plan step credit_card:CC-1) but no schedule names the
    # day it reaches zero.
    result.append({
        "date": debt_free_date,
        "label": _DEBT_FREE_MILESTONE_LABEL,
    })
    return result


def _net_crossing_milestones(
    net: list[Decimal], frame: _HorizonFrame,
) -> list[dict]:
    """Build a milestone flag at each ``$500k`` net-worth crossing.

    For every whole :data:`_MILESTONE_NET_STEP` multiple the net trajectory
    reaches inside the domain, flags the first sample date it reaches it --
    but only for a level the net STARTS below (a level already exceeded today
    is not a future crossing).

    Args:
        net: The net-worth series over ``frame.sample_dates``.
        frame: The horizon time frame.

    Returns:
        The net-crossing milestone dicts, ascending by threshold.
    """
    result: list[dict] = []
    if not net:
        return result
    peak = max(net)
    multiple = _MILESTONE_NET_STEP
    while multiple <= peak:
        if net[0] < multiple:
            for k in range(1, len(net)):
                if net[k] >= multiple:
                    result.append({
                        "date": frame.sample_dates[k],
                        "label": _format_net_milestone(multiple),
                    })
                    break
        multiple += _MILESTONE_NET_STEP
    return result


def _build_milestones(
    account_data: list[AccountProjection],
    net: list[Decimal],
    debt_free_date: date | None,
    frame: _HorizonFrame,
) -> list[dict]:
    """Assemble the capped, date-ordered milestone flags.

    Structural flags (loan payoffs + debt-free) are kept first; net-worth
    crossings fill the remaining slots up to :data:`_MILESTONE_CAP` so the
    two staggered flag lanes stay readable.  The combined list is ordered by
    date for the chart's left-to-right layout.

    Args:
        account_data: The per-account projections.
        net: The net-worth series over ``frame.sample_dates``.
        debt_free_date: The last future loan payoff, or ``None``.
        frame: The horizon time frame.

    Returns:
        The milestone dicts (``{date, label}``), ascending by date.

    Note:
        **Both keys are CONSUMED by the presentation boundary** (plan step
        X-s1, finding N-104): ``date`` positions the flag on the annual axis
        (:func:`app.routes.savings._milestone_axis_x`) and ``label`` is the
        chip's text.  There was a third, a machine ``kind``, which the
        serializer copied into the payload and the client's flag plugin never
        read -- so the same remove-a-key-and-require-a-crash guard that pins
        the horizon dict now reaches these dicts too, rather than stopping one
        level above them.
    """
    structural = _structural_milestones(account_data, debt_free_date, frame)
    crossings = _net_crossing_milestones(net, frame)
    remaining = max(_MILESTONE_CAP - len(structural), 0)
    combined = structural + crossings[:remaining]
    combined.sort(key=lambda milestone: milestone["date"])
    return combined


def _assemble_composition(
    core: "_DashboardCoreData",
    account_data: list[AccountProjection],
    frame: _HorizonFrame,
) -> tuple[dict[str, list[Decimal]], list[Decimal]]:
    """Assemble the per-band composition and the net line over the horizon frame.

    ONE :func:`app.services.balance_at.forward_balances` call for the page's
    whole account set answers what each account HOLDS at every sample's
    valuation day, and the reduction the ``2 years`` range uses
    (:func:`.._net_worth._composition_series`, ruling plan#4135) sums them.
    This module therefore holds no growth model and no balance-at-T boundary
    rule of its own, and a row between two accounts is read on both, because
    both are folds of the same rows.

    The today point is each account's ``current_balance``, the figure the hero
    sums, handed to the view beside the account rather than re-read, so index 0
    reconciles to the hero by construction.

    **Every account is valued once, by one producer, by construction** (plan
    task plan#4845).  Retirement and Investment accounts went to the
    /retirement engine until then, which selected its own accounts by a
    category filter in ``account_service``, so the two producers partitioned
    the set by two selections agreeing (plan step X-z8, ruling R-CV).

    Args:
        core: The loaded dashboard core data, whose ``balance_ctx`` is the
            render's one read pass.  A pass with no baseline is refused by the
            seam (``BaselineMissingError``, ruling plan#4136), as every other
            balance read on the page refuses it first.
        account_data: The per-account projections (each carrying its
            ``account``, its resolved ``category`` and its HELD
            ``current_balance``).
        frame: The horizon time frame.  Its ``today`` is the pass's ``as_of``,
            so the valuation days and the seam's present/future boundary share
            ONE clock read rather than racing across a midnight boundary.

    Returns:
        ``(composition, net)``: the ``{band: [Decimal, ...]}`` map over the
        composition bands and the net worth at each sample, each parallel to
        ``frame.sample_dates``.
    """
    held = balance_at.forward_balances(
        {ad.account: ad.current_balance for ad in account_data},
        core.balance_ctx,
        frame.valuation_dates,
    )
    return _composition_series(account_data, [
        {account_id: series[index] for account_id, series in held.items()}
        for index in range(len(frame.sample_dates))
    ])


def build_horizon(
    core: "_DashboardCoreData",
    account_data: list[AccountProjection],
) -> dict | None:
    """Build the long-horizon annual net-worth composition + milestones.

    The reusable core of the ``Horizon`` range producer: it takes the loaded
    core data and the already-projected accounts, each carrying its own
    resolved category (so a caller that has already run the dashboard build
    threads them in rather than re-projecting), resolves the domain, and
    assembles every band on one annual sample axis.  The bands reconcile to
    ``net`` by construction (:func:`.._net_worth._composition_series`), and
    index 0 is each account's real today balance (so the horizon starts at the
    net-worth hero).

    **Every key here is one the presentation boundary reads** (plan step X-q2,
    finding N-100): :func:`app.routes.savings._serialize_horizon` consumes all
    five and the client's chart renders them.  It published ``horizon_end`` and
    ``is_loan_free`` as well until X-q2, and no serializer, template or script
    named either -- ``horizon_end`` because it is ``dates[-1]`` by construction
    (the domain end is always the last annual sample, so it was one fact under
    two keys), and ``is_loan_free`` because it is
    :attr:`~.._debt_line.LoanPayoffOutlook.is_loan_free`, whose three-state
    distinction the cockpit footer on this same page renders from the same
    derivation.  A key added here that no consumer reads is the defect this
    step closed; the contract is pinned by ``TestHorizonSerialization``, which
    removes each key in turn and requires the serializer to break.

    **The contract now reaches one level DOWN as well** (plan step X-s1,
    finding N-104): the milestone dicts inside ``milestones`` carried a machine
    ``kind`` the client read no more than it read the two keys X-q2 deleted, so
    a dead key rode inside a live one where the guard could not see it.  X-s1
    deleted it at both ends and the guard now removes each MILESTONE key in
    turn as well, which is why this producer's contract is "every key, at every
    level, is subscripted by the serializer" rather than "every top-level key
    is".

    Args:
        core: The loaded dashboard core data, whose ``balance_ctx`` is the
            render's one read pass -- the clock this frame opens at, the
            calendar that places its year ends, and the pass every balance is
            read in.
        account_data: The per-account projections from
            ``_compute_account_projections``, each carrying its own resolved
            :attr:`~.._types.AccountProjection.category` -- which, in the
            reduction both ranges share, names the band it is summed into.

    Returns:
        A dict with ``dates`` (the sample dates, whose last element is the
        domain end), ``current_index`` (always ``0`` -- the whole horizon is
        forward from today), ``composition`` (the ``{band: [Decimal, ...]}``
        map over :data:`.._net_worth._COMPOSITION_BANDS`), ``net`` (the
        trajectory), and ``milestones`` (the ``{date, label}`` flags).
        ``None`` when the user has no pay periods (no axis to project over).
    """
    if not core.balance_ctx.reported_periods():
        return None

    horizon_end, debt_free_date = _resolve_horizon_domain(
        account_data, core.balance_ctx.as_of,
    )
    frame = _build_frame(core.balance_ctx, horizon_end)

    composition, net = _assemble_composition(core, account_data, frame)
    milestones = _build_milestones(account_data, net, debt_free_date, frame)

    return {
        "dates": frame.sample_dates,
        "current_index": 0,
        "composition": composition,
        "net": net,
        "milestones": milestones,
    }
