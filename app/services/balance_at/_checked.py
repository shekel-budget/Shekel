"""Balance-at-T seam -- what a balance that only CHECKS an account is compared with.

On checking, and on savings whose interest is not estimated, a balance the owner types
moves nothing (ruling#5020).  It is his bank's AVAILABLE balance at the moment he typed
it, and two things about that figure are not in the days the records hold.  Both are
step#1226's Decisions:

* **it already has out of it what the bank had not posted** (:func:`not_posted_by`): a
  purchase made by the day, and a bill paid by it whose line the bank dates later;
* **it knows nothing of what he spent after typing it** (:func:`left_out_since`), though
  what he enters later that day may as well be what it was missing.

**The moment a record was entered orders nothing but this comparison.**  A balance goes by
civil days alone (ruling **R-DH**: an instant partition cost production ``$4,001.42``), and
no figure here is one.

Boundary discipline (``CLAUDE.md``): no Flask symbol, no query, no write; all money is
:class:`~decimal.Decimal`.
"""

from collections.abc import Collection, Iterable, Sequence
from datetime import date
from decimal import Decimal
from itertools import chain

from app.services.cash_ledger import CashAnchorFact, CashLedgerWalk
from app.services.money_moved import Share
from app.utils.dates import to_display_date
from app.utils.money import ZERO, round_money


def _left_him_on(share: Share) -> date:
    """Return the day the owner spent or paid *share*, as far as anything says.

    A purchase records it.  A payment's day is the bank's
    (:attr:`app.services.money_moved.Share.happened`), and a line matched to it moves that
    past the day he pressed Paid, so the day its record was made stands where it is the
    earlier: a payment cannot have been recorded before it was made.  step#6238 keeps the
    paid day itself.

    Args:
        share: Money that moved, or is on its way.

    Returns:
        The day.
    """
    if share.is_purchase:
        return share.happened.day
    return min(share.happened.day, to_display_date(share.side.recorded_at))


def not_posted_by(
    walk: CashLedgerWalk, on_their_way: Iterable[Share],
    held: Collection[int], day: date,
) -> list[Share]:
    """Return what the owner had spent or paid by *day* that the bank had not posted by then.

    What an AVAILABLE balance typed for *day* leaves out and the records it holds do not
    have.  $40.00 bought Dec 20, $960.00 typed for Dec 21 and the purchase posted Dec 23:
    that purchase for Dec 21, before the 23rd and after it.  A $200.00 bill marked Paid on
    Dec 21 whose line is dated Dec 23 the same.  A purchase ticked as in the balance is
    dated by it (``reconcile_service``), so it is one of the records, and a later day its
    own line gives it ends that tick (``entry_service.update_entry``).

    **Left out**: a refund or a deposit still to come, which no bank has available, and a
    payment he said was not yet out of the day's balance or a later one (ruling#6763).

    Args:
        walk: The account's walk, carrying a balance typed for *day*.
        on_their_way: The account's purchases the bank has not been seen to take
            (:attr:`~._cash_plan._CashPlan.on_their_way`).
        held: The movements a balance typed by *day* holds already
            (:attr:`~._assertions.Held.movement_ids`).
        day: The day.

    Returns:
        The movements, each of a negative amount.
    """
    last = max(
        index for index, anchor in enumerate(walk.anchor_facts)
        if anchor.observed_on.civil <= day
    )
    said_not_out = {anchor.anchor_id for anchor in walk.anchor_facts[last:]}
    posted_since = (
        share for share in walk.moved if share.side.bank_day.civil > day
    )
    return [
        share for share in chain(on_their_way, posted_since)
        if share.amount < ZERO and _left_him_on(share) <= day
        and share.side.id not in held
        and share.side.after_balance_id not in said_not_out
    ]


def left_out_since(
    typed: CashAnchorFact, records: Decimal, counted: Iterable[Share],
) -> list[Share]:
    """Return what the owner spent after *typed* had matched his records, on its own day.

    What is entered for the day after its balance was typed may be what the balance was
    missing, or new spending, and nothing stored says which.  So each counts, in the order
    it was entered, **until the records agree with the balance**; from then on it is new:

    * $760.00 typed over records of $760.00, then a $40.00 purchase entered: the check had
      matched, so the purchase is left out;
    * $735.00 typed over $960.00, then a pending $200.00 bill marked Paid and a missing
      $25.00 entered: ``960 - 200 - 25 = 735``, and nothing is left out.

    Where they never agree, everything counts.  Money dated an earlier day, or ticked as in
    this balance, was the bank's by then and always counts.  A balance typed on a later day
    than the one it is for has no later that day.

    Args:
        typed: The balance.
        records: What it is compared with, everything counted.
        counted: The movements *records* counts beside the opening.

    Returns:
        The movements to leave out of *records*, in the order they were entered.
    """
    day = typed.observed_on.civil
    if to_display_date(typed.asserted_at) != day:
        return []
    since = sorted(
        (
            share for share in counted
            if share.side.recorded_at > typed.asserted_at and _left_him_on(share) == day
            and share.side.balance_id != typed.anchor_id
        ),
        key=lambda share: (share.side.recorded_at, share.side.id),
    )
    return _past_the_match(round_money(typed.anchor_balance), records, since)


def _past_the_match(
    typed: Decimal, records: Decimal, since: Sequence[Share],
) -> list[Share]:
    """Return the part of *since* entered once the records had come to *typed*.

    Args:
        typed: The balance typed.
        records: The records with all of *since* in them.
        since: What was entered after the balance was typed, in that order.

    Returns:
        Everything after the first point at which the two agree; empty where they never do.
    """
    so_far = records - sum((share.amount for share in since), ZERO)
    for index, share in enumerate(since):
        if round_money(so_far) == typed:
            return list(since[index:])
        so_far += share.amount
    return []
