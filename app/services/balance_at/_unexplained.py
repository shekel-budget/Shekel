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

The sum of every correction (ruling#4178) reads $400.00 there in each order, and the last
balance alone $600.00, $0.00 or $650.00 by when he ticked.

Boundary discipline (``CLAUDE.md``): no Flask symbol, no writes; all money is
:class:`~decimal.Decimal`.  Seam-PRIVATE.
"""

from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import TYPE_CHECKING

from app.models.account import Account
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
        asked_before: What each unpaid payment the card works out asked with the balances
            since the drop began left out, by transfer id: the most that payment can
            explain of it.  ``0.00`` for one that had nothing to send.
    """

    on: date
    by: Decimal
    asked_before: dict[int, Decimal]


def unexplained_drop(
    account: Account, ctx: "BalanceContext", answered: "int | None" = None,
) -> "UnexplainedDrop | None":
    """Return what *account*'s typed balances leave unexplained (the module docstring).

    Args:
        account: The account.  Any but a card leaves nothing unexplained here.
        ctx: The read pass.
        answered: The last balance whose drop he has answered for, by saying a payment the
            card works out is not in it (``Transfer.after_balance_id``); ``None`` with
            none.  Nothing up to it counts.

    Returns:
        The :class:`UnexplainedDrop`; ``None`` where the records explain every balance.

    Raises:
        ForeignAccountError: The account belongs to another owner than the pass.
        ValueError: *answered* names no balance typed for the account.
    """
    folded = assembled_fold(account, ctx)
    if folded.card_lines is None:
        return None
    began, by = _drop_since(folded, _first_after(folded, answered))
    if began is None:
        return None
    before = fold_as_the_records_say(account, ctx, began)
    return UnexplainedDrop(
        on=folded.corrections[-1].observed_on.civil,
        by=round_money(by),
        asked_before={
            row.credit.transfer_id: row.credit.amount
            for row in before.card_payments.priced_rows
        },
    )


def _first_after(folded: AssembledCashFold, answered: "int | None") -> int:
    """Return the position of the first balance after the one *answered* names.

    Args:
        folded: The card's fold.
        answered: As :func:`unexplained_drop`.

    Returns:
        The position among the fold's corrections, ``0`` with none answered.

    Raises:
        ValueError: *answered* names no balance typed for the card.
    """
    if answered is None:
        return 0
    ids = [correction.anchor.anchor_id for correction in folded.corrections]
    if answered not in ids:
        raise ValueError(
            f"balance {answered} is not one typed for account {folded.account_id}, "
            f"so nothing says which of its balances are already answered for"
        )
    return ids.index(answered) + 1


def _drop_since(folded: AssembledCashFold, start: int) -> "tuple[int | None, Decimal]":
    """Return the balance the standing drop began at, and the drop (the module docstring).

    **It began at the first balance since nothing was carried**, a rise carried for the
    purchases a balance left out among them: that rise is less than it would be by the
    payment the drop is.  Ticked only on Jan 29's balance, the $600.00 began at Jan 28's,
    so both are left out of what Jan 30 asked: $850.00, where leaving out Jan 29's alone
    says $900.00.

    Args:
        folded: The card's fold.
        start: The position of the first balance that counts.

    Returns:
        ``(position, drop)``; ``(None, 0.00)`` where nothing is unexplained.
    """
    began, drop = None, ZERO
    for position, correction in enumerate(folded.corrections[start:], start):
        drop += correction.delta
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
