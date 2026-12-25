"""
Shekel Budget App -- Transaction Entry Service

CRUD operations, validation, and computation for individual purchase
entries on entry-capable transactions.

**The OUTSTANDING SET left this module at plan step X-f2-c1** for
:mod:`app.services.reconcile_service`: "which of these had the bank taken by
the day you asserted a balance for" stopped being a question about ENTRIES
when ruling R-EW widened it to bills, envelope closes and transfer shadows.
That module carries the rule and the measurement that forced the cut.

**It became a PACKAGE at plan step X-f3b**, when ruling **R-FM**'s write-door
work took the module past pylint's 1,000-line ceiling.  That ceiling is a
forcing function rather than a budget (findings **N-152**, **N-201**,
**N-270**): the answer is a shape, not a fourth round of shaved prose.  The
shape was already there --

* :mod:`._doors` -- what a user may DO to one purchase: the guards a mutation
  must pass, create / update / delete, and the re-derivation every door
  triggers.  It writes;
* :mod:`._sums` -- what a SET of purchases adds up to, for the grid's cell and
  the phone card.  It does not;
* :mod:`._lines` -- the purchase list: one whole line per purchase and what
  stands around them (step#6232).  It does not;
* :mod:`._removals` -- what removing each purchase would withdraw from the
  statement matches, the purchase list's captions (plan step
  ``credit_card:CC-5-4a-5``).  It reads and never writes;
* :mod:`._details` -- what one new purchase says, and which account that
  names (the CC tick's card since task#2930).  It reads and never
  writes.

-- and the arrow runs ONE way, ``_doors`` reading the reductions in
:mod:`._sums` and ``_sums`` reading nothing back.  What a plan's purchases come
to in all is :func:`app.services.money_moved.spent_on`'s.

**Every public name is re-exported here**, so the split moved no call site:
``entry_service.create_entry`` and ``entry_service.entry_list_view`` resolve
exactly as they did.  That is the property that makes a package the cheap
answer to the ceiling and a sibling module the expensive one.

Architecture:
  - No Flask imports.  Receives plain data, returns ORM objects or
    raises exceptions.
  - All monetary arithmetic uses Decimal.
  - Flushes to the session but does NOT commit.  The caller owns the
    database transaction boundary.
"""

from ._details import EntryDetails
from ._doors import (
    _resolve_owner_id,
    create_entry,
    delete_entry,
    get_entries_for_transaction,
    resolve_owner_id,
    update_entry,
)
from ._lines import (
    PurchaseLine,
    PurchaseList,
    build_entry_lists_dict,
    entry_list_view,
)
from ._refusals import (
    closed_purchases_refusal,
    deleted_row_purchase_refusal,
    hand_purchase_refusal,
    purchases_are_closed,
)
from ._removals import (
    PurchaseControls,
    purchase_controls,
    purchase_removals,
)
from ._sums import (
    build_entry_sums_dict,
    CHARGE,
    REFUND,
    pct_complete,
    purchase_amount,
    spent_on_a_card,
)

__all__ = [
    "EntryDetails",
    "build_entry_lists_dict",
    "build_entry_sums_dict",
    "closed_purchases_refusal",
    "purchases_are_closed",
    "CHARGE",
    "REFUND",
    "create_entry",
    "delete_entry",
    "deleted_row_purchase_refusal",
    "entry_list_view",
    "get_entries_for_transaction",
    "hand_purchase_refusal",
    "pct_complete",
    "purchase_amount",
    "PurchaseControls",
    "PurchaseLine",
    "PurchaseList",
    "purchase_controls",
    "purchase_removals",
    "resolve_owner_id",
    "spent_on_a_card",
    "update_entry",
]
