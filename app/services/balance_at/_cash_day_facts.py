"""Balance-at-T seam -- a cash fold read DAY by day, and what moved each day.

The cash fold's fourth reading (plan step ``bank_import:X-f6e-2``): each day's
folded balance beside the tiers that moved it (:class:`CashDayFacts`), for a
reader comparing the app against an outside record (``bank_agreement``).  A
card's lines waiting to post are a tier of their own (ruling#5371), read off the
one classification of the books' lines (:func:`~._assertions.dated_lines`).

**Split out of** :mod:`._cash_fold` **at plan step** ``pay_calendar:C9``
(task#3941), when that module stood at the 1,000-line ceiling and the
estimated tier was about to join the running total.  The split is by subject:
:mod:`._cash_fold` assembles the running total, and this module reads it back
split by tier.  It imports the fold and the fold imports nothing of it, the
direction :mod:`._cash_periods` already takes.

Boundary discipline (``CLAUDE.md``): no Flask symbol, no writes; all money is
:class:`~decimal.Decimal`.  Seam-PRIVATE.
"""

from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from ._assertions import dated_lines
from ._cash_fold import AssembledCashFold
from ._fold import sample_cumulative

_ZERO_MONEY = Decimal("0.00")


@dataclass(frozen=True)
class CashDayFacts:  # pylint: disable=too-many-instance-attributes
    """One day's folded balance, and the things that moved it.

    Pylint: ``too-many-instance-attributes`` (9/7) -- the balance, each thing that moved
    it, and how much of it the bank has yet to post.  The things are parts of one sum
    (:func:`day_facts`), and a reader comparing the day against an outside record takes
    each on its own, so grouping some would hide a part of the sum from its neighbours.

    **The decomposition lives in the seam, one module from
    :func:`~._cash_steps.running_steps`, because it is that assembly read
    back.**  A consumer deriving it -- "whatever the balance moved by, less the
    rows I can see, must be a true-up" -- would be correct today and silently
    WRONG the day a fourth tier joins the running total, labelling it as
    something it is not.  Stating the split beside the fold that builds the
    steps means a new tier is a change to this class rather than a mislabelled
    number on a report.  *It read THREE until plan step* ``pay_calendar:C9``
    *added* :attr:`estimated`, *which is that sentence's case arriving, and
    FOUR until ruling#5371 set* :attr:`waiting` *apart from* :attr:`recorded`, *and
    step#6768 added* :attr:`early` *and* :attr:`caught_up`.

    Attributes:
        balance: The account's cash-flow balance at the END of the day, cent
            quantized -- the same figure :func:`~._cash_fold.balances_at` samples,
            from the same running total.
        recorded: What the account's OWN settled rows moved that day
            (:attr:`app.services.money_moved.Share.amount`, summed), and
            on a card its unmarked rows counted from that date, past or future
            (ruling#2926), all but a card's lines waiting to post
            (:attr:`waiting`).  On a day that has passed, it and
            :attr:`waiting` are the money the app takes to have changed hands
            then, and it alone is what the app takes the bank's own lines to
            show.  Money a typed balance held before the bank took it is here on
            the bank's day, though the balance counts it from the earlier one.
        waiting: What a card's lines waiting to post moved that day: its
            purchases and refunds the bank has not been seen to take, and the rows
            Credit put on it not ticked (ruling#5060, ruling#5061), each on the day
            it was bought.  The card owes them from that day, but no record the bank
            keeps shows them yet, so a reader setting the books against the bank's
            lines sets these apart (ruling#5371).  ``$0.00`` on every other
            account, where a purchase in flight is :attr:`planned`.
        early: What a typed balance already held that day and the bank took later
            (step#6768): $200.00 sent to a card, off the $800.00 typed for Jan 17 and
            posted Jan 18, is ``$200.00`` of Jan 17's.
        caught_up: How much of :attr:`recorded` a typed balance had held since an
            earlier day, so the bank took it that day and :attr:`balance` did not
            move by it: the ``$200.00``, on Jan 18.
        waiting_through: What the bank has yet to post by the END of the day: every
            waiting line dated on or before it, summed, and the money a typed balance
            held by then that the bank took after it, so the part of
            :attr:`balance` no record the bank keeps shows yet.  A line waits from
            the day it was bought until it posts, so one waiting now waited on
            every day since; one that has posted is no waiting line at all.  The
            running total of :attr:`waiting`, and of :attr:`early` less
            :attr:`caught_up`, from the first line, never from the
            first day asked about, so a range starting after a purchase still
            carries it.  A reader setting the books' balance against the bank's
            reads their gap less this (ruling#5371).
        asserted: What BALANCE ASSERTIONS moved that day -- the jump each reset
            booked, **every assertion included, the first one too** (plan step
            X-f3c-2a).  The opening used to contribute nothing by construction,
            because the fold swallowed its correction into the seed and
            cancelled it on its own day (ruling R-I).  The seed is a stored fact
            now, so the first assertion books what it actually is: the
            difference between what the owner declared and what the books held,
            which is ``0.00`` wherever the two agree and a real movement
            wherever a BACK-DATED assertion disagrees with the recorded
            opening.  Always ``0.00`` on checking, where one moves nothing
            (step#1226).
        planned: What still-Projected rows contribute that day, each landing at
            ``max(its attribution date, as_of + 1)`` (ruling R-G), and a card's
            priced payments the same.  Zero for every day at or before *as_of*,
            which is what lets a reader comparing PAST days against an outside
            record ignore it.
        estimated: What the recurring definitions contribute that day past
            the last saved paycheck, where no row exists (plan step
            ``pay_calendar:C9``, :mod:`._cash_estimate`), and a card's own
            payments and automatic redemptions there
            (:meth:`~._cash_fold.AssembledCashFold.through`).  Zero for every
            day at or before both the last saved paycheck's end and *as_of*,
            for the reason ``planned`` is.
    """

    balance: Decimal
    recorded: Decimal
    waiting: Decimal
    early: Decimal
    caught_up: Decimal
    waiting_through: Decimal
    asserted: Decimal
    planned: Decimal
    estimated: Decimal


@dataclass(frozen=True)
class CashDaySeries:
    """A day-grain reading of one account's fold, and the day its books OPENED.

    Attributes:
        facts: One :class:`CashDayFacts` per requested day.
        opened_on: The day the account's books opened -- the governing
            :attr:`~app.services.cash_ledger.CashOpeningFact.opened_on` off
            the walk this fold was built from.  Never ``None``: the walk cannot
            be loaded without an opening.

    **``opened_on`` travels with the facts because the walk already holds it.**
    A reader comparing the app against an outside record has to tell "we
    disagree here" from "the books do not know this day", and the books'
    boundary is read two ways (:mod:`app.utils.books_boundary`, ruling
    **R-HG**): a balance from ``opened_on`` on, a movement only after it.  The
    facts stay TOTAL -- the flat opening level included -- because what a
    day's figures MEAN beside an outside record is that reader's question
    (:mod:`app.services.bank_agreement`, plan step ``balance:X-f3c-2b-2c``).
    *Until that step this carried the account's first CASH FACT instead*
    (finding **BAL-616**), which counted the opening day's lines as
    disagreements wherever an assertion fell on it and compared a quiet books
    day only once something (a row or a back-dated balance) was recorded on
    or before it.
    """

    facts: "dict[date, CashDayFacts]"
    opened_on: date


def _day_sums(
    pairs: "list[tuple[date, Decimal]]",
) -> "dict[date, Decimal]":
    """Return ``{day: total}`` for ``(day, amount)`` pairs.

    Args:
        pairs: The dated amounts to reduce.

    Returns:
        One entry per DISTINCT day present, summed.
    """
    sums: "dict[date, Decimal]" = {}
    for day, amount in pairs:
        sums[day] = sums.get(day, _ZERO_MONEY) + amount
    return sums


def day_facts(
    folded: AssembledCashFold, days: list[date],
) -> "CashDaySeries":
    """Return each day's folded balance beside the tiers that moved it.

    The fourth reading of the ONE assembled row set (plan step
    ``bank_import:X-f6e-2``), and a reading rather than a second producer: the
    balance it reports is :func:`sample_cumulative` over the very
    ``(seed, steps)`` :func:`~._cash_fold.balances_at` samples, through the
    latest of *days* (:meth:`~._cash_fold.AssembledCashFold.through`), so the
    two cannot disagree about a day's balance.  What it adds is the SPLIT of that day's
    movement, which no other reader needs and a consumer must not re-derive
    (see :class:`CashDayFacts`).

    Args:
        folded: The account's :class:`AssembledCashFold`
            (:func:`~._cash_fold.assembled_fold`).
        days: The days to answer, in any order.  Duplicates collapse.

    Returns:
        The :class:`CashDaySeries` -- one :class:`CashDayFacts` per distinct
        requested day, and the day the account's books opened.

    **The components sum to the day's change in the running total**, ``caught_up``
    taken off and the rest added:
    :func:`~._cash_steps.running_steps` assembles exactly the recorded movements and a
    card's lines, this fold's assertion corrections and the planned steps, and
    :meth:`~._cash_fold.AssembledCashFold.through` adds the estimated nets it
    returns beside the steps.  ``recorded`` and ``waiting`` split the lines
    :func:`~._assertions.dated_lines` lists, which are the two lists
    ``running_steps`` steps on: the walk's movements and what a card counts
    beside them (:attr:`~._cash_fold.AssembledCashFold.card_lines`).  ``early`` less
    ``caught_up`` moves those a typed balance held before the bank took them onto the
    day the total steps them.  That the
    two read one pair of lists is the trace of task#5378, not yet one listing;
    step#5394 makes it one.  The opening equity is in the SEED, not in any day's
    steps, so it moves no day (plan step X-f3c-2a; before it a compensator had to
    cancel the opening correction on its own day to achieve the same thing).
    ``balance`` is quantized where the components are exact, so a reader wanting
    the identity to the cent must compare the components rather than differencing
    two rounded balances.
    """
    if not days:
        return CashDaySeries(facts={}, opened_on=folded.walk.opening.opened_on)
    running = folded.through(max(days))
    balances = sample_cumulative(folded.seed, running.steps, days)
    lines = dated_lines(folded.walk, folded.card_lines)
    recorded = _day_sums(lines.recorded)
    waiting = _day_sums(lines.waiting)
    early = _day_sums(lines.early)
    caught_up = _day_sums(lines.caught_up)
    waiting_through = sample_cumulative(
        _ZERO_MONEY,
        sorted([
            *lines.waiting, *lines.early,
            *((day, -amount) for day, amount in lines.caught_up),
        ]),
        list(balances),
    )
    # EVERY assertion's correction, the first included (plan step X-f3c-2a).
    # The opening's used to be excluded because the fold swallowed it into its
    # seed and cancelled it on its own day; with the seed a stored fact the
    # first assertion is an ordinary correction -- ``0.00`` where the books
    # opened at the level the records imply, and a real movement where a
    # BACK-DATED assertion disagrees with the recorded opening, which is
    # precisely the day a reader needs to see it.
    asserted = _day_sums(
        [
            (correction.observed_on.civil, correction.delta)
            for correction in folded.corrections
        ]
    )
    return CashDaySeries(
        facts={
            day: CashDayFacts(
                balance=balance,
                recorded=recorded.get(day, _ZERO_MONEY),
                waiting=waiting.get(day, _ZERO_MONEY),
                early=early.get(day, _ZERO_MONEY),
                caught_up=caught_up.get(day, _ZERO_MONEY),
                waiting_through=waiting_through[day],
                asserted=asserted.get(day, _ZERO_MONEY),
                planned=folded.day_nets.get(day, _ZERO_MONEY),
                estimated=running.estimated.get(day, _ZERO_MONEY),
            )
            for day, balance in balances.items()
        },
        opened_on=folded.walk.opening.opened_on,
    )


__all__ = ["CashDayFacts", "CashDaySeries", "day_facts"]
