"""
Shekel Budget App -- Carry Forward Service

Processes the user's "Carry Forward Unpaid" action on a past pay period
(scope doc section 4.6).  Splits the source period's projected
transactions into four categories and applies the right semantic to
each:

  * **Envelopes that carry over** (``Transaction.tracks_purchases``, the row's item
    read for the paycheck the row is in, and ``Transaction.leftover_outcome_id``,
    the owner's choice for that paycheck or else the item's setting) --
    settle the source row at ``sum(entries)`` and LINK it to the row its
    unspent budget rolls into (``Transaction.rolled_into``, plan step
    ``balance:X-ax``, **ruling#3973**): an existing mutable row, the
    engine-generated canonical, or -- when neither exists (an inactive
    template like a yearly envelope, or a destination whose only row is
    finalised or soft-deleted) -- a freshly created ``is_override`` row of
    no amount of its own.  The money is never written on the target: the
    amount model adds the source's unspent budget to it whenever it is
    priced (``cash_ledger.amounts_by_key``), so a purchase changed on the
    source afterwards moves both.  A fully spent envelope is linked too
    (**ruling#3976**).  See ``docs/carry-forward-aftermath-design.md``
    Option F for why the source settles rather than moves.  **One envelope
    does move: an EMPTY row**, stating `$0.00`, recording nothing and worth
    `$0.00`, wherever the carry would otherwise create a row
    (**ruling#4902**), so a spent envelope is followed by one empty row and not
    by one more each payday.

    **Where the item is a bill in the target paycheck**, the money waits there on
    a line of its own beside the bill and is never added to it (step#6530).

  * **Envelopes whose money goes back to checking** (step#6530) -- settle the
    source row at ``sum(entries)`` and link it to nothing, so what it did not
    spend is in no plan.  Nothing is asked of the target paycheck.

  * **Discrete rows** (everything that is not a recurring envelope) -- the
    pre-existing 33cd21e behaviour: relocate the row to the target period
    and set ``is_override = True`` if its definition RECURS, so the
    recurrence engine does not regenerate over the moved row.  Envelope rows
    no rule generated -- ad-hoc, or a rule-less definition's (plan step
    balance:X-bi-7a, ``Transaction.recurs``) -- land here too: they move
    whole and carry their entries, because there is no recurring canonical
    to roll an unspent leftover into.

  * **Transfers** (the source period's still-Projected ``budget.transfers``
    rows, walked as transfers since plan step balance:X-bi-6-4c-2, where the
    shadow rows were walked and de-duplicated) -- delegate to
    ``transfer_service.update_transfer``, which every write of a transfer
    goes through (CLAUDE.md, Architecture): the move writes the transfer's
    period, and each side's leg reads it there.

The whole batch is atomic.  A refusal is a ``ValidationError``, and
``carry_forward_unpaid`` names each one.  The route catches it and rolls back the
session, so no source is settled and no row is linked or created on failure.

The module also exposes ``preview_carry_forward`` -- a read-only
inspection that returns one ``CarryForwardPlan`` per source row,
labelling each with the action that ``carry_forward_unpaid`` would
take (settle-and-roll, defer, transfer-move) or the reason it would
be blocked.  The carry-forward modal route renders this preview so
the user can confirm before any database writes happen (Phase 5 of
``docs/carry-forward-aftermath-implementation-plan.md``).

This package keeps the shared period-validate + four-way partition in
``_context``, the date each carried row is left with in ``_carried_dates``,
the read-only preview vocabulary, DTOs, and plan builders
in ``_preview``, and the mutating execution in ``_execute``, whose branch for
the rows that move whole is ``_discrete``.  The public
surface (the two entry points, the ``CarryForwardPlan`` / ``CarryForwardPreview``
DTOs, and the ``PLAN_KIND_*`` / ``BLOCK_*`` constants) is re-exported
here so ``from app.services import carry_forward_service`` and every
``carry_forward_service.X`` access keep working verbatim.
"""

from ._execute import carry_forward_unpaid
from ._preview import (
    BLOCK_AMBIGUOUS_TARGETS,
    BLOCK_CLOSED_TARGET,
    BLOCK_EARLIER_PAYCHECK,
    BLOCK_NOWHERE_TO_LAND,
    PLAN_KIND_DISCRETE,
    PLAN_KIND_EMPTY_ENVELOPE,
    PLAN_KIND_ENVELOPE,
    PLAN_KIND_PAYOFF,
    PLAN_KIND_RETURNING,
    PLAN_KIND_TRANSFER,
    CarryForwardPlan,
    CarryForwardPreview,
    preview_carry_forward,
)

__all__ = [
    "carry_forward_unpaid",
    "preview_carry_forward",
    "CarryForwardPlan",
    "CarryForwardPreview",
    "PLAN_KIND_ENVELOPE",
    "PLAN_KIND_EMPTY_ENVELOPE",
    "PLAN_KIND_RETURNING",
    "PLAN_KIND_DISCRETE",
    "PLAN_KIND_TRANSFER",
    "PLAN_KIND_PAYOFF",
    "BLOCK_AMBIGUOUS_TARGETS",
    "BLOCK_CLOSED_TARGET",
    "BLOCK_EARLIER_PAYCHECK",
    "BLOCK_NOWHERE_TO_LAND",
]
