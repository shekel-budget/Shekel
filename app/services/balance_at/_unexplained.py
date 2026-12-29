"""Balance-at-T seam -- what a card's typed balances leave unexplained.

A balance typed lower than the records come to says money reached the card that Shekel
does not know of: a payment sent and not marked Paid, or a refund nobody recorded.  This
reads how much, and what each payment the card works out asked before those balances, so
every place that asks about such a payment asks from one answer (step#7183,
**ruling#7208**).

**It is worked out from what is stored, whenever it is asked.**  A purchase nobody has
ticked is on top of a typed balance (ruling#5060), so it can hide a payment until a tick,
or an imported line, says it posted.  Checking $1,000.00 and $200.00 typed for the card on
Jan 17; $400.00 bought Jan 20, $600.00 sent Jan 27 and $250.00 bought that day; $250.00
typed for Jan 28.  Before the ticks the records come to $200.00 and nothing is
unexplained; after them, $850.00, and $600.00 is.  *Only the save asked until then, before
the ticks, and checking read $750.00 where $150.00 is right.*

**The rule**, over the balances in their one order from the first after the last one whose
drop he has answered for::

    drop = max(drop + what the balance typed is lower than its records by,
               the purchases it left out, taken as negative)

* **A later rise takes a drop back**, so a typo put right leaves nothing.
* **An earlier rise hides nothing of a later drop**: a balance typed $50.00 above the
  records, for a purchase nobody recorded, leaves a $600.00 payment sent later $600.00.
* **Except up to the purchases the balance left out**, which can be what made it rise.
  Above, ticked only after a second $250.00 for Jan 29: Jan 28's balance is $50.00 above
  its records with $650.00 waiting, and Jan 29's $650.00 below, so $600.00 is unexplained.

**It can be counted from one balance on**, for a payment that could be in none before it.
Where $30.00 of Jan 28's was a refund nobody entered, it stands open once he has said how
much was the payment, and $220.00 sent and typed off the card on Feb 10 is $220.00 to that
payment, planned for Feb 13, and not $250.00.  What stood open before that balance is set
aside.  A later one so much higher than its records that it takes some of that back too
makes one figure of what is left: which of the two it puts right, nobody has said.

The sum of every correction (ruling#4178) reads $400.00 there in each order, and the last
balance alone $600.00, $0.00 or $650.00 by when he ticked.

**What a balance is lower than is what the records come to without it**
(:func:`~._cash_fold_what_if.fold_as_the_records_say`), the figure the form shows as he
types.  A balance is also evidence of whether a payment nobody marked had gone, and so of
interest: $800.00 due Jan 27 and unmarked, and $800.00 typed Feb 10, charges $19.94 for the
payment it shows was missed.  He typed what the form showed him, so nothing is unexplained.
Interest the records held without it still counts: typed under $819.94, it is asked about.

Boundary discipline (``CLAUDE.md``): no Flask symbol, no writes; all money is
:class:`~decimal.Decimal`.  Seam-PRIVATE.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from functools import partial
from itertools import pairwise
from typing import TYPE_CHECKING

from app.models.account import Account
from app.services.unpaid_item import ItemKey
from app.utils.money import ZERO, round_money

from ._assertions import purchases_waiting_when_typed
from ._cash_fold import AssembledCashFold, assembled_fold
from ._cash_fold_what_if import fold_as_the_records_say

if TYPE_CHECKING:
    # Type-only: the read pass imports the seam, never the reverse
    # (``_context``'s docstring, task#4520).
    from ._context import BalanceContext


@dataclass(frozen=True)
class UnexplainedDrop:
    """How much lower a card's typed balances are than its records explain.

    Attributes:
        on: The day of the last balance typed for the card, which the drop stands as of.
        by: How much, above zero, cent-quantized.
        carried: Whether the last balance alone does not say it: it is lower or higher than
            its records by another figure, and the ones before it make up the rest.
        balances: The balances it stands on, by id, from the one it began at to the last.
        asked_before: What each unpaid payment the card works out asked with the balances
            since the drop began left out, by which item it is: the most that payment can
            explain of it.  ``0.00`` for one that had nothing to send.
    """

    on: date
    by: Decimal
    carried: bool
    balances: "tuple[int, ...]"
    asked_before: dict[ItemKey, Decimal]


def unexplained_drop(
    account: Account, ctx: "BalanceContext", answered: "int | None" = None,
    *, since: "int | None" = None,
) -> "UnexplainedDrop | None":
    """Return what *account*'s typed balances leave unexplained (the module docstring).

    Args:
        account: The account.  Any but a card leaves nothing unexplained here.
        ctx: The read pass.
        answered: The last balance he has said no payment explains
            (``UnexplainedDropAnswer``); ``None`` with none.  Nothing up to it counts.
        since: The first balance whose drop counts, as the module docstring says; ``None``
            for every one.

    Returns:
        The :class:`UnexplainedDrop`; ``None`` where the records explain every balance.

    Raises:
        ForeignAccountError: The account belongs to another owner than the pass.
        ValueError: *answered* or *since* names no balance typed for the account.
    """
    folded = assembled_fold(account, ctx)
    if folded.card_lines is None:
        return None
    lower_by = [correction.delta for correction in folded.corrections]
    start = 0 if answered is None else _position_of(folded, answered) + 1
    drop_since = partial(
        _drop_since, folded, lower_by,
        start if since is None else _position_of(folded, since),
    )
    began, _by = drop_since(start)
    while began is not None:
        balances = tuple(
            correction.anchor.anchor_id for correction in folded.corrections[began:]
        )
        before = fold_as_the_records_say(account, ctx, set(balances))
        lower_by[began:] = _lower_than(before, folded, began)
        stands_from, by = drop_since(began)
        if stands_from == began:
            return UnexplainedDrop(
                on=folded.corrections[-1].observed_on.civil,
                by=round_money(by),
                carried=lower_by[-1] != by,
                balances=balances,
                asked_before={
                    row.credit.item_key: row.credit.amount
                    for row in before.card_payments.priced_rows
                },
            )
        # What the balance it began at was lower by was only interest it brought about, or
        # is set aside, so any drop left began at a later one.
        began = stands_from
    return None


def _lower_than(
    before: AssembledCashFold, folded: AssembledCashFold, began: int,
) -> "list[Decimal]":
    """Return what each balance from *began* on lowered the card by that its records do not.

    Each is measured against what the records come to with none of them typed, less what the
    one before it was already lower by: $600.00 lower on Jan 28 and still $600.00 lower on
    Jan 29 is $600.00, then $0.00.

    Args:
        before: The card's fold with the balances from *began* on left out.
        folded: The card's fold.
        began: The position of the first.

    Returns:
        One figure a balance, positive where it lowered what the card owes.
    """
    lower = [
        typed.anchor.anchor_balance - records.balance_before
        for typed, records in zip(
            folded.corrections[began:], before.corrections[began:], strict=True,
        )
    ]
    return [now - then for then, now in pairwise((ZERO, *lower))]


def _position_of(folded: AssembledCashFold, balance_id: int) -> int:
    """Return the position of the balance *balance_id* names among the fold's corrections.

    Args:
        folded: The card's fold.
        balance_id: The balance.

    Returns:
        The position.

    Raises:
        ValueError: It names no balance typed for the card.
    """
    ids = [correction.anchor.anchor_id for correction in folded.corrections]
    if balance_id not in ids:
        raise ValueError(
            f"balance {balance_id} is not one typed for account {folded.account_id}, "
            f"so nothing says which of its balances to read from"
        )
    return ids.index(balance_id)


def _drop_since(
    folded: AssembledCashFold, lower_by: "Sequence[Decimal]", counts_from: int, start: int,
) -> "tuple[int | None, Decimal]":
    """Return the balance the standing drop began at, and the drop (the module docstring).

    **It began at the first balance since nothing was carried**, a rise carried for the
    purchases a balance left out among them: that rise is less than it would be by the
    payment the drop is.  Ticked only on Jan 29's balance, the $600.00 began at Jan 28's,
    so both are left out of what Jan 30 asked: $850.00, where leaving out Jan 29's alone
    says $900.00.

    Args:
        folded: The card's fold.
        lower_by: What each of its balances lowered the card by that its records do not.
        counts_from: The position of the first whose drop counts.
        start: The position of the first balance that is read.

    Returns:
        ``(position, drop)``; ``(None, 0.00)`` where nothing is unexplained.
    """
    began, drop = None, ZERO
    # What stood open before *counts_from*, set aside.
    older_began, older = None, ZERO
    for position, correction in enumerate(folded.corrections[start:], start):
        if position == counts_from and drop > ZERO:
            older_began, older = began, drop
            began, drop = None, ZERO
        drop += lower_by[position]
        if drop < ZERO < older:
            began, drop = older_began, drop + older
            older_began, older = None, ZERO
        if drop < ZERO:
            drop = max(drop, min(ZERO, purchases_waiting_when_typed(
                folded.walk, folded.card_lines, correction.anchor,
            )))
        if drop == ZERO:
            began = None
        elif began is None:
            began = position
    return (began, drop) if drop > ZERO else (None, ZERO)


__all__ = ["UnexplainedDrop", "unexplained_drop"]
