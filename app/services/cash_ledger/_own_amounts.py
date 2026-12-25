"""
Shekel Budget App -- Cash ledger: a row's OWN amount, and the money carried into it.

A row's amount is its own amount plus the unspent budget of every envelope a
carry-forward rolled into it (plan step ``balance:X-ax``, **ruling#3973**,
:func:`._amount_source._resolve_transaction_amount`).  Almost every reader wants
that TOTAL and asks :func:`._amount_source.amounts_by_key` for it.  **What lives
here is the two parts**: the figure the row itself states or its definition
prices (:func:`own_amounts_by_key`), and what each envelope carries into it
(:func:`carries_by_key`).

**Who asks for the own figure** is a reader that offers or writes it: the amount
box of the grid's edit forms and the recurrence chooser's "Keep $X"
(**ruling#3978**: an amount the owner types on a row holding carried money is its
own budget, the carry staying on top), and a writer that turns a derived figure
into a stated one, which would count the carried money twice if it stated the
total.  The carries are for those same edit forms, which say beside the box what
sits on top of it.  :func:`carried_on` looks the other way along the links, for
the edit card's delete dialog: what a settled envelope still adds to a later
paycheck, which is what deleting it takes out.

Each is a set door like its siblings (**ruling#4123**: a caller prices a
set, one row being a set of one).  The own figure reads the rules' own inputs
(:data:`._input_graph.OWN_PRICING`), so asking it never loads a carry.  They are
a module of their own because :mod:`._amount_source` is near its line cap.

Boundary discipline (``CLAUDE.md`` Architecture / B6-01): plain data and ORM
rows in, ``Decimal`` out; no Flask import, no writes.
"""

from __future__ import annotations

from collections.abc import Iterable
from decimal import Decimal
from typing import NamedTuple

from app.models.transaction import Transaction
from app.models.transfer import Transfer
from app.services.money_moved import spent_on
from app.services.planned_and_spent import PlannedAndSpent, planned_and_spent
from app.services.transfer_legs import PlanItem, PlanParent
from app.utils.balance_predicates import is_balance_contributing, is_projected

from ._amount_basis import AmountBasis
from ._amount_source import (
    _own_transaction_amount,
    _resolve_transaction_amount,
    _resolve_transfer_amount,
    amounts_by_key,
)
from ._carry import Carry, _carries_into
from ._input_graph import OWN_PRICING, PRICING
from ._inputs import _first_refusal_raised, _priced_each, _refusals_as_none


def _own_amount(parent: PlanParent, basis: AmountBasis) -> Decimal:
    """Return what *parent*'s own amount is, by its table's rule set.

    The own-amount twin of :func:`._amount_source._resolve_amount`.  A transfer
    is never carried into, so its own amount is its amount.

    Args:
        parent: The plan row or transfer to price.
        basis: The read pass's :class:`AmountBasis`.

    Returns:
        The parent's own amount as a ``Decimal``.

    Raises:
        AmountUnresolvable: When the rule that owns *parent* cannot answer.
        UnsupportedStateError: From the salary rule's pricer.
    """
    if isinstance(parent, Transfer):
        return _resolve_transfer_amount(parent, basis)
    return _own_transaction_amount(parent, basis)


def own_amounts_by_key(
    items: Iterable[PlanItem], basis: AmountBasis,
) -> "dict[int | tuple[int, int], Decimal]":
    """Return ``{cell_key(item): its parent's OWN amount}`` for *items*.

    :func:`._amount_source.amounts_by_key` without the money carried into a
    row, for a reader that offers or writes the row's own figure (module
    docstring).  The two answer one figure for every item nothing was carried
    into, and for every transfer.

    Args:
        items: The rows and transfer legs to price, as ``amounts_by_key`` takes
            them.
        basis: The read pass's :class:`AmountBasis`.

    Returns:
        ``{cell_key: Decimal}`` covering every item; a row's key is its id.

    Raises:
        AmountUnresolvable: For the first parent in item order whose rule
            cannot answer; the set is refused whole.
        UnsupportedStateError: From the salary rule's pricer.
    """
    return _first_refusal_raised(
        _priced_each(items, basis, OWN_PRICING, _own_amount),
    )


def own_amounts_by_key_or_none(
    items: Iterable[PlanItem], basis: AmountBasis,
) -> "dict[int | tuple[int, int], Decimal | None]":
    """Return :func:`own_amounts_by_key`'s map, ``None`` for an item it cannot price.

    Its per-item form (ruling#4557), as
    :func:`._amount_source.amounts_by_key_or_none` is its sibling's: for the
    salary archive, which states each derived paycheck's own figure and leaves
    one it cannot price declared.

    Args:
        items: As :func:`own_amounts_by_key` takes them.
        basis: The read pass's :class:`AmountBasis`.

    Returns:
        ``{cell_key: Decimal | None}`` covering every item.

    Raises:
        UnsupportedStateError: From the salary rule's pricer: no caller
            answers it per item.
    """
    return _refusals_as_none(
        _priced_each(items, basis, OWN_PRICING, _own_amount),
    )


def _carries(parent: PlanParent, basis: AmountBasis) -> tuple[Carry, ...]:
    """Return what each envelope carries into *parent*; nothing, for a transfer.

    Args:
        parent: The plan row or transfer asked about.
        basis: The read pass's :class:`AmountBasis`, which prices each source.

    Returns:
        One :class:`~._carry.Carry` per envelope linked into it.

    Raises:
        AmountUnresolvable: When the rule that owns a source cannot answer.
        UnsupportedStateError: From the salary rule's pricer.
    """
    if isinstance(parent, Transfer):
        return ()
    return tuple(_carries_into(
        parent, lambda source: _resolve_transaction_amount(source, basis),
    ))


def carries_by_key(
    items: Iterable[PlanItem], basis: AmountBasis,
) -> "dict[int | tuple[int, int], tuple[Carry, ...]]":
    """Return ``{cell_key(item): what each envelope carries into its parent}``.

    The other part of an item's amount (module docstring):
    :func:`own_amounts_by_key` plus the sum of these is
    :func:`._amount_source.amounts_by_key`, which sums the same carries
    (:func:`._carry._carries_into`).

    Args:
        items: As :func:`own_amounts_by_key` takes them.
        basis: The read pass's :class:`AmountBasis`.

    Returns:
        ``{cell_key: carries}`` covering every item: ``()`` for one nothing
        rolled into, and for every transfer.  An envelope that spent its whole
        budget is there, carrying zero.

    Raises:
        AmountUnresolvable: For the first parent in item order holding a source
            whose rule cannot answer; the set is refused whole.
        UnsupportedStateError: From the salary rule's pricer.
    """
    return _first_refusal_raised(_priced_each(items, basis, PRICING, _carries))


class CarriedOn(NamedTuple):
    """What a settled envelope still adds to a later paycheck's plan.

    Attributes:
        target: The still-planned row the money sits in.
        amount: How much of that row's amount is there because of the
            envelope, above zero.
    """

    target: Transaction
    amount: Decimal


def carried_on(source: Transaction, basis: AmountBasis) -> CarriedOn | None:
    """Return what *source* still adds to a later row's plan, and which row.

    What deleting *source* takes out of the projection besides itself
    (**ruling#3979**).  The row is usually the one it rolled into.  Where that one
    has settled too, its own record stands whatever its budget was, and what
    changes is what IT carried on, so the links are followed to the first row
    still planned.

    **The amount can shrink on the way.**  A settled row carries on only what
    it did not spend, floored at zero, so one that overspent its own budget
    absorbs some of what was carried into it.  Worked: `$60.00` rolls into a
    `$100.00` envelope that spent `$130.00`, and it carries on
    ``160 - 130 = $30.00``; without the `$60.00` it would carry on
    ``max(100 - 130, 0) = $0.00``, so `$30.00` leaves the next paycheck.

    Args:
        source: The row asked about.
        basis: The read pass's :class:`AmountBasis`.

    Returns:
        The :class:`CarriedOn`, or ``None`` when *source* carried nothing
        forward, when what it carried was spent on the way, or when the links
        end in a row that left the plan or has settled.

    Raises:
        AmountUnresolvable: For a row on the way whose rule cannot answer.
        UnsupportedStateError: From the salary rule's pricer.
    """
    path = [source]
    while path[-1].rolled_into is not None:
        path.append(path[-1].rolled_into)
    if len(path) == 1:
        return None
    budgets = amounts_by_key(path, basis)
    amount = planned_and_spent(source, budgets[source.id]).left
    for row in path[1:]:
        if amount == 0 or not is_balance_contributing(row):
            return None
        if is_projected(row):
            return CarriedOn(row, amount)
        budget, spent = budgets[row.id], spent_on(row)
        amount = (
            PlannedAndSpent(budget, spent).left
            - PlannedAndSpent(budget - amount, spent).left
        )
    return None
