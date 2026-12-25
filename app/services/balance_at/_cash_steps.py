"""Balance-at-T seam -- what a cash account's running total steps on.

The dated steps :mod:`._cash_fold` samples into a balance: the account's recorded
movements, what a card counts beside them, its assertions' corrections and its
planned nets, merged once.  **A module of its own since task#6167**, its code
moved from :mod:`._cash_fold`, which stood at 989 lines against the 1,000-line
ceiling when a card's automatic redemptions became lines of its books.  The
dependency runs one way: the fold imports this and this imports nothing of it.

**What a card counts beside its records is ONE list** (:func:`card_lines`), handed
to the replay that measures each true-up (:func:`~._assertions.assertion_corrections`),
to the running total and to every reader that lists the books' lines.  Two lists
would let a redemption, or the interest worked out for a close, be in the balance and
out of the true-up holding it, which is the defect task#6167 closed.

Boundary discipline (``CLAUDE.md``): no Flask symbol, no query, no write; all
money is :class:`~decimal.Decimal`.  Seam-PRIVATE.
"""

from collections.abc import Iterable
from datetime import date
from decimal import Decimal

from app.services.cash_ledger import CashLedgerWalk, dated_deltas

from ._assertions import CardLine, CashAnchorCorrection
from ._card_owed import InterestCharge
from ._card_rewards import AutomaticRedemption
from ._cash_plan import _CashPlan


def card_lines(
    plan: _CashPlan,
    redemptions: "Iterable[AutomaticRedemption]",
    charges: "Iterable[InterestCharge]",
) -> "tuple[CardLine, ...] | None":
    """Return every line of a card's books that no dated movement records.

    Its plan's items on their own dates (ruling#2926,
    :attr:`~._cash_plan._CashPlan.priced_on_their_dates`), then the redemptions it
    makes by itself (ruling#5569) and the interest worked out for its closes
    (step#1247).  Arguments rather than the plan's own because they are worked out
    from the walk as well as the plan, and a what-if folds the real plan over another
    walk (:func:`~._cash_fold_what_if.fold_without_movement`).

    Args:
        plan: The account's plan.
        redemptions: The automatic redemptions in the card's books
            (:meth:`~._card_rewards.RewardsWalk.in_the_books`); none to read the
            card as if it redeemed nothing by itself.
        charges: The interest in the card's books
            (:attr:`~._card_payment.CardPayments.charges`); none for the books its
            payments and closes are priced over, which the walk lays each on
            (:mod:`._card_owed`).

    Returns:
        The lines, or ``None`` for an account that is no card, which
        :func:`~._assertions.assertion_corrections` must be told and an empty tuple
        does not say.
    """
    if plan.card_opened_on is None:
        return None
    return (
        *(item.as_line() for item in plan.priced_on_their_dates),
        *(redemption.as_line() for redemption in redemptions),
        *(charge.as_line() for charge in charges),
    )


def recorded_steps(
    walk: CashLedgerWalk, laid_on: "tuple[CardLine, ...] | None",
) -> "list[tuple[date, Decimal]]":
    """Return what the books hold: the walk's movements and what a card counts beside them.

    **What the running total steps on**, read too by the cash clock (less the
    redemptions and the worked-out interest, which are no row) and the outstanding
    difference, so those three hold one set.  A day's facts list the same two
    collections a second time, through the books' classification, which sets a card's
    lines waiting to post apart (:func:`~._assertions.dated_lines`, ruling#5371);
    step#5394 makes the two listings one.  A card's unmarked row is here because
    nothing further need be recorded for it (ruling#2926), and the worked-out ledger
    (``ledger_lines``) books each on the same day, off the fold
    (:func:`~._card_books.card_books`, task#4583).

    Args:
        walk: The account's walk.
        laid_on: What a card counts beside it (:func:`card_lines`).

    Returns:
        ``(day, delta)`` pairs in no promised order.
    """
    return [*dated_deltas(walk), *((line.day, line.net) for line in laid_on or ())]


def _actual_steps(
    walk: CashLedgerWalk,
    laid_on: "tuple[CardLine, ...] | None",
    corrections: "list[CashAnchorCorrection]",
) -> "list[tuple[date, Decimal]]":
    """Return the steps the RECORDED facts contribute, on top of the opening equity.

    :func:`recorded_steps` plus the assertion RESETS the fold has chosen to
    apply; nothing is re-keyed, re-valued or compensated.
    That restraint is deliberate: the same re-key is what the posting writer
    consumed from plan step X-d until task#3133, and a second
    statement of "which day does this
    event count from, and for how much" is precisely how the fold and the posted
    ledger drift apart (the shape plan step E1a found on the loan side).

    **The assertion steps are the fold's CHOICE since plan step X-f3c-1**, and
    naming that is the point: ``dated_deltas`` carried them until then, so every
    consumer of the leaf inherited the RESET whether its account kind wanted one
    or not (ruling R-FO says the modelled kinds do and plan step X-f3c says the
    PLAIN ones do not).  They are merged HERE, from
    :func:`~._assertions.assertion_corrections`, which is the one place the
    cutover has to delete them from.

    **The seed they are added to is a RECORDED FACT, and ruling R-I's
    back-projection is GONE** (plan step **X-f3c-2a**, ruling **R-GX**).  It is
    the walk's stored opening equity, which the fold reads there.  This function
    used to compute the seed: the replay started at zero, so the first assertion's correction
    came out as the whole of what the account held before its records began, and
    the fold moved that correction into the seed and cancelled it with an
    equal-and-opposite step on the opening's own day.  The arithmetic was right
    and the QUANTITY was inferred -- re-derived on every read from whichever
    assertion sorted first, over scenario-scoped rows, with nowhere to correct
    it.  ``budget.account_openings`` records it, so the seed is a read and there
    is no compensator to keep in step with anything.

    **What that deletes, concretely.**  The ``corrections[0]`` special case, the
    appended ``-opening.delta`` step, the ``if not corrections`` branch (an
    account with no assertion now folds from its real opening rather than from
    zero), and the pin
    ``TestTheOpeningMovesIntoTheSeed.test_at_and_after_the_opening_it_equals_the_zero_seeded_walk``
    existed to hold -- the cancellation it asserted has no terms left.  The
    balance at every date is unchanged on production, and that is arithmetic
    rather than a hope: with ``E`` the stored opening, ``P`` the records the
    first assertion cleared and ``A`` what it asserted, the migration seeds
    ``E = A - P``, so a date BEFORE the opening reads ``E + <records through
    it>`` exactly as the old seed did, and a date at or after it reads
    ``E + P + (A - E - P) = A`` -- the same reset, reached without a
    compensator, and independent of ``E`` because the assertion overwrites it.

    Args:
        walk: The account's :class:`~app.services.cash_ledger.CashLedgerWalk`.
        laid_on: What a card counts beside them (:func:`card_lines`).
        corrections: Its assertion corrections
            (:func:`~._assertions.assertion_corrections`), replayed once by
            :func:`~._cash_fold._fold_walk` and shared with every other reader
            of the fold.

    Returns:
        The dated deltas with every assertion's correction merged in: a fresh
        list the caller owns and may extend, and it is NOT sorted: the caller
        sorts once after merging in the planned tier (which
        :func:`~app.services.balance_at._fold.sample_cumulative` requires).
        Within-day order is immaterial -- ``sample_cumulative`` reads a day's
        boundary AFTER every step on it, so only the day's SUM is observable.
    """
    steps = recorded_steps(walk, laid_on)
    steps.extend(
        (correction.observed_on.civil, correction.delta)
        for correction in corrections
    )
    return steps


def running_steps(
    walk: CashLedgerWalk,
    laid_on: "tuple[CardLine, ...] | None",
    corrections: "list[CashAnchorCorrection]",
    day_nets: "dict[date, Decimal]",
) -> "list[tuple[date, Decimal]]":
    """Return the steps a whole cash account folds from, short of the estimate.

    The ONE assembly, and the reason the fold's readers are readings of
    ONE valued row set rather than two producers a test keeps in step (ruling
    R-K): :func:`~._cash_fold.balances_at` samples these steps for a balance, and
    :func:`~._cash_periods.period_view_of` samples them for its balance row while
    grouping the SAME facts on the budget clock beside it.  Each samples them
    through :meth:`~._cash_fold.AssembledCashFold.through`, which adds the
    ESTIMATED tier as far as that reader samples (plan step
    ``pay_calendar:C9``); this is every tier with an end of its own.

    Args:
        walk: The account's :class:`~app.services.cash_ledger.CashLedgerWalk`.
        laid_on: What a card counts beside them (:func:`card_lines`).
        corrections: Its assertion corrections
            (:func:`~._assertions.assertion_corrections`).
        day_nets: The PLANNED tier's per-day nets
            (:func:`~._cash_plan._planned_day_nets`), merged in as later steps on the same
            running total -- never spliced on as a second producer's series.

    Returns:
        The steps, ASCENDING by date, which is what
        :func:`~app.services.balance_at._fold.sample_cumulative` requires.
    """
    steps = _actual_steps(walk, laid_on, corrections)
    steps.extend(day_nets.items())
    steps.sort(key=lambda step: step[0])
    return steps


__all__ = ["card_lines", "recorded_steps", "running_steps"]
