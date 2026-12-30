"""
Shekel Budget App -- Cash ledger: what one envelope CARRIES into another.

Carry Forward Unpaid splits one envelope's budget across two paychecks: the
source settles at what it spent and the rest rolls into the next paycheck's row
of the same definition (plan step ``balance:X-ax``, **ruling#3973**).  The
rollover is RECORDED as a link on the source (``Transaction.rolled_into_id``,
task#3985) and its amount is DERIVED from the source every time it is read,
never stored, so money added to, removed from or re-costed on the source later
moves the target's figure with nothing to keep in step (``CLAUDE.md`` rule 14).

**What an envelope carries is what it has left**, which is
:class:`app.services.planned_and_spent.PlannedAndSpent`'s (step#6232), the
figure a still-projected envelope holds back from its account
(:func:`._amount_source._open_envelope`) and the carry-forward confirmation shows.
This module says WHICH envelopes carry into a row (:func:`_carries_into`).  It is
apart from :mod:`._amount_source`, the rule dispatch, because a carry is not a
fifth rule but a composition over them.

**Where a carry's inputs come from is the row, not the pass**
(**ruling#4052**).  The sources carried into a row are a relation of that row
(``Transaction.carried_from``), an input of the amount model's declared graph
(:data:`._input_graph.PRICING`) loaded by each set door with the row's
definition and price history, so no per-request cache holds a link or a
purchase, and one written in the same request reaches the next price.
A first build held the owner's links in a per-request snapshot on the
:class:`~._amount_basis.AmountBasis`; the developer ruled it a fence.

**One input is the pass's**: what one-time expenses took from an envelope set
aside for them (step#6129), which is a fact of other rows and is kept once read
(:class:`~._set_aside.TakenOut`).  A price asked after one of those expenses is
written needs a pass opened after the write.

Boundary discipline (``CLAUDE.md`` Architecture / B6-01): plain data and ORM
rows in, ``Decimal`` out; no Flask import, no writes.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator
from decimal import Decimal
from typing import NamedTuple

from app.models.transaction import Transaction
from app.services.planned_and_spent import PlannedAndSpent


class Carry(NamedTuple):
    """What one settled envelope carries into the row it rolled into.

    Attributes:
        source: The envelope the money comes from.
        amount: What it has left (:attr:`app.services.planned_and_spent
            .PlannedAndSpent.left`), never negative; zero for one that spent its
            whole budget.
    """

    source: Transaction
    amount: Decimal


def _carries_into(
    row: Transaction, money_of: Callable[[Transaction], PlannedAndSpent],
) -> Iterator[Carry]:
    """Yield what each envelope linked into *row* carries into it.

    What each source has left of its budget, one that carries nothing included.
    **Everything recorded for it counts as spent**, not its purchases alone: an
    envelope carried with none can later be given a typed figure, and one that
    spent `$20.00` that way would otherwise carry its whole `$100.00` beside it,
    one budget paying out `$120.00`.  So does what one-time expenses took from
    one set aside for them (step#6129).  A deleted envelope is none of them: its
    link went with it (``ck_transactions_carry_not_from_a_deleted_row``).
    Two readers: the composition sums the amounts
    (:func:`._amount_source._resolve_transaction_amount`) and the edit forms
    name them (:func:`._own_amounts.carries_by_key`), so the money a form says
    was carried in is the money the row's amount counts.

    Args:
        row: The row the envelopes rolled into, its carry inputs loaded by the
            door that asks (:data:`._input_graph.PRICING`).
        money_of: What a source was to cost, carried money included, beside
            what was spent of it (:func:`._amount_source._money_of`).  Handed
            in, because that is the amount resolver's, which reads this module.

    Yields:
        One :class:`Carry` per source, in the relation's own order.
    """
    for source in row.carried_from:
        yield Carry(source, money_of(source).left)
