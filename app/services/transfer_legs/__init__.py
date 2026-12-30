"""
Shekel Budget App -- A transfer's two LEGS, derived from its parent.

The PLAN half of ruling **R-BAL13** (plan step **X-bi-6a**), and since leaf
``X-bi-6-1`` (ruling **R-BAL87**) the GRID's view of a transfer as well: a
transfer's two legs are not rows in ``budget.transactions``.  A still-projected transfer is
ONE economic event, and what each account it touches will see is a
PROJECTION of the parent row -- the from-side an expense, the to-side an
income, each worth exactly what the parent resolves to.  This module states
that projection ONCE, as a value (:class:`TransferLeg`), so every reader of an
account's plan derives the same pair from the same parent.  Which transfers are
still planned is the read pass's to say (:func:`app.services.balance_at.unpaid`,
step#5219).

**A leg is planned exactly while its transfer is Projected**: the plan half reads the status
alone, and the settled half reads what moved.  The two never count one transfer twice, because a
transfer has an event exactly while it is settled and its money moved (step#7254).

**A leg is DERIVED and carries its parent, deliberately.**  It stores no
figure, no period and no date of its own: :attr:`~TransferLeg.due_date`
and :attr:`~TransferLeg.pay_period_id` read the parent's columns, and
what the leg is WORTH is
the amount model's answer for the parent
(:func:`app.services.cash_ledger._amount_source._resolve_transfer_amount`) --
the ONE producer ruling **R-BAL10** put a transfer's amount on.  A leg that
held a copy of any of those would be a shadow row in memory, the very shape
this step exists to stop reading.

**The same value is what the GRID draws in a transfer's cell** (leaf
``X-bi-6-1``, ruling **R-BAL87**): a leg's identity on a grid is the pair
``(transfer id, the account it is on)`` -- :attr:`~TransferLeg.cell_key` --
and its cell's doors are the transfer's own routes.  A leg answers one more
thing: its RECORD, the side of the transfer's event on its account
(:attr:`~TransferLeg.record`), read where it is stored since **ruling#1984**.  A loader whose
readers read many loads them in one statement (:func:`preload_side_records`; one transfer's two
legs, :func:`transfer_sides`), and one whose readers read none loads none.

**A leg's LABEL is composed here** (:func:`leg_label`), from the endpoints'
CURRENT names: "Transfer to <to-account>" on the from-side, "Transfer from
<from-account>" on the to-side, so a renamed account re-labels every leg it touches.

**Why a leaf module, below both readers.**  The cash ledger prices a leg on
either side of a transfer; the loan loaders need the legs INTO a loan (its
payments); and ``cash_ledger`` imports
``loan_loaders`` for its loan term primitives, so the loader cannot live in
the cash ledger without closing that cycle -- ``cyclic-import`` traces a
call-time import too.  A leaf both tiers reach is the shape
:mod:`app.services.row_valuation` and :mod:`app.utils.amount_relationships`
already take, for the same reason.  It names models, the shared status
predicates, the reference cache and the date arithmetic, and no service.

**The SETTLED half reads its legs here too** (leaf ``X-bi-6-4a``, ruling **R-BAL106**):
:func:`recorded_transfer_legs` hands the one reader of money that moved each paid transfer's
side as its leg, and :func:`movement_parent` names the plan of one side in hand.  Statement
match offers an unpaid transfer as its leg and asks one it is about to act on again
(:func:`unpaid_leg`).

**A database VIEW for this pair was refuted at the ruling**: a derive-mode loan
payment's leg cannot be priced without the amortization engine, so the pair
is Python.

**A package of two halves.**  :mod:`._leg` is the value, built from its parent --
:class:`TransferLeg`, its label (:func:`leg_label`), its identity (:func:`cell_key`,
:func:`key_order`, :func:`is_leg_key`), its parent (:func:`parent_of`, the one answer to which
row prices it, **ruling#1983**, and :func:`item_of`, the item a parent is priced as,
ruling#4123) and its construction (:func:`transfer_side_leg`, :func:`leg_of`,
:func:`side_legs`).  :mod:`._records` loads what moved.  ``_records`` imports ``_leg`` and never
the reverse.

Services-boundary discipline (``CLAUDE.md`` Architecture / B6-01): no Flask
symbol, no writes, no clock.  It takes and hands back ORM rows and frozen dataclasses.
"""

from app.services.transfer_legs._leg import (
    TRANSFER_FROM_PREFIX,
    TRANSFER_TO_PREFIX,
    PlanItem,
    PlanParent,
    TransferLeg,
    cell_key,
    expense_legs,
    held_records,
    is_leg_key,
    item_of,
    key_order,
    leg_label,
    leg_of,
    parent_of,
    side_legs,
    transfer_side_leg,
    was_out_by_then,
)
from app.services.transfer_legs._records import (
    grid_transfer_legs,
    movement_parent,
    movement_parent_loads,
    preload_side_records,
    recorded_transfer_legs,
    transfer_sides,
    unpaid_leg,
)

__all__ = [
    "PlanItem",
    "PlanParent",
    "TRANSFER_FROM_PREFIX",
    "TRANSFER_TO_PREFIX",
    "TransferLeg",
    "cell_key",
    "expense_legs",
    "grid_transfer_legs",
    "held_records",
    "is_leg_key",
    "item_of",
    "key_order",
    "leg_label",
    "leg_of",
    "movement_parent",
    "movement_parent_loads",
    "parent_of",
    "preload_side_records",
    "recorded_transfer_legs",
    "side_legs",
    "transfer_side_leg",
    "transfer_sides",
    "unpaid_leg",
    "was_out_by_then",
]
