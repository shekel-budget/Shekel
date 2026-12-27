"""
Shekel Budget App -- Transaction Service: an ENVELOPE'S CLOSE from its purchases

:func:`settle_from_entries`, the primitive that closes a purchase-tracked row at
what its purchases came to.  It is reached two ways: every DOOR settles through
:func:`._settle.settle_transaction`, the verb that decides what a settle books
and calls this when the row holds purchases, while ``carry_forward_service``
calls it directly for a batch, naming the row each envelope's unspent budget
rolls into, or none for one whose money goes back to checking (step#6530).

It was the last function of :mod:`._settle` until plan step ``balance:X-ax``
gave it that name to write and took the module past the 1000-line cap.  The cut
is the one that module's docstring already drew, the verb against the primitive
underneath it: the verb prices a row and grades what a door submitted, and this
does neither.

No Flask imports.  Does not flush or commit: the caller owns the session
boundary, so a close can take part in a larger atomic act.
"""

import logging

from app.exceptions import ValidationError
from app.models.transaction import Transaction
from app.services.money_moved import spent_on
from app.services.settle_day import SettleDay
from app.services.status_seam import Settlement, apply_status_change
from app.services.transaction_service._status_rules import settled_status_id
from app.utils.log_events import (
    BUSINESS,
    EVT_TRANSACTION_SETTLED_FROM_ENTRIES,
    log_event,
)

from ._row_rules import reject_unsettleable, settles_from_entries

logger = logging.getLogger(__name__)


def settle_from_entries(
    txn: Transaction, *, settle_day: SettleDay | None = None,
    rolled_into: Transaction | None = None,
) -> None:
    """Settle a tracked-envelope transaction at sum(entries).

    The envelope PRIMITIVE: the writes an envelope's close needs --
    ``status_id``, the settle day, the settlement RECORD and, for a carry, the
    link naming the row its unspent budget rolled into -- as a single
    source of truth.  It is reached two ways, and the split is
    :func:`~._settle.settle_transaction`'s docstring: every DOOR settles through that
    verb, which chooses this branch when the row holds purchases (ruling
    **R-BAL78**: whatever its definition's flag says), while
    ``carry_forward_service._execute`` calls this directly
    because it settles a batch whose unspent budgets roll forward, or go back
    to checking (see ``docs/carry-forward-aftermath-design.md`` Option F, and
    ruling **R-FJ** below).

    **An EMPTY entry list settles at ``Decimal("0")`` here and at the row's own
    estimate through :func:`~._settle.settle_transaction`, and that difference is RULED
    rather than incidental** (ruling **R-FJ**, finding **N-230**).  The two are
    answering different questions, and **what each writes tells them apart**: a
    door's close books a payment, and Carry Forward's books none.  A
    carried envelope's unspent budget is the next paycheck's: the close
    records which row it rolled into (*rolled_into*, plan step
    ``balance:X-ax``, **ruling#3973**), and that row's amount counts whatever
    this one did not spend, derived from this row each time it is read -- so
    booking the estimate here would count the same dollars twice.  One whose
    money goes back to checking spent nothing and is linked to nothing, so
    booking the estimate would take money out that never left (step#6530).  A DOOR
    relocates nothing: pressing Paid on an envelope says the budget is
    finished, and booking ``$0.00`` would record that no money left the
    account while marking the row Paid.  So the choice is the CALLER's act
    and :func:`~._settle.settle_transaction` gates its entries branch on
    ``txn.purchases``; what the act was is on the row afterwards, where until
    that step the discriminator was recorded nowhere.

    Production carries both signatures, which is how the difference was found:
    of 9 settled entry-less envelopes, 8 were booked at their estimate
    (`$794.79`) through a door and 1 -- ``Kayla's Spending Money``, `$157.60` --
    at `$0.00` through carry-forward.

    Effect on *txn* (in place):
      - **NO figure is stored at all** (plan step X-au-c3).  The record is
        ``Settlement(None, None)`` and the seam writes no covering movement
        for it, because the row's own entries ARE the record:
        ``row_valuation.settled_figure`` sums them on demand.  It USED to set
        ``actual_amount = sum(entries)``, and dropping that copy is what deleted
        ``entry_service``'s re-derivation of a settled envelope's figure -- with
        one copy there is nothing for a reconciler to keep in step, and a
        purchase corrected later moves the close by exactly its own difference.
        What the close BOOKS is still ``sum(e.amount for e in txn.purchases)``
        -- which is ``Decimal("0")`` when the row holds no purchase -- see the
        ruling above.
      - ``status_id`` is set to the settled status of the row's type
        (:func:`~._status_rules.settled_status_id`): ``DONE``, or
        ``RECEIVED`` for income.
      - ``closed_on`` is *settle_day*'s day when the caller supplied one, else the
        status seam's own rule: the user's today on the first entry into a
        settled status, preserved on a re-settle.  The row says it itself, since
        an envelope closed on its purchases holds no payment to.
      - ``rolled_into`` is *rolled_into* when the caller named one, written
        beside that day.

    **The day parameter is BACK, and this time it has a caller** -- the
    reconcile panel's envelope close, which knows the statement's date and must
    not date the money to the day the user got round to reconciling.  Ruling
    **R-EC** deleted the previous one (``paid_at``) because NO call site passed
    it and its docstring named a caller that never had; the test rule 13 sets is
    a real caller, not a plausible one, and :func:`~._settle.settle_transaction` now
    threads this from ``reconcile_service``.  ``carry_forward_service`` still
    passes nothing, which is correct: a carried-forward envelope settles today,
    not on some statement's day.

    **It took an explicit ``paid_at`` until plan step X-f1, and that parameter
    was DEAD** (ruling R-EC, rule 13).  Its docstring named the carry-forward
    envelope branch as the caller that supplied it;
    ``carry_forward_service._execute`` calls this with no such argument and
    always has.  Measured across ``app/``: zero call sites passed it.  A knob
    with no caller and a false justification is exactly the speculative
    flexibility the coding standards forbid, so it went rather than being
    renamed -- the seam owns the day, and a caller that genuinely means "this
    settled on a different day" corrects it on the row afterwards (ruling
    R-ED).

    The function does NOT flush or commit -- the caller owns the
    session boundary so the settlement can participate in a larger
    atomic operation (e.g. the carry-forward batch).

    Preconditions (defensively validated, not assumed):

      1. Neither a row naming a transfer (one the database refuses to store)
         nor a soft-deleted row (:func:`reject_unsettleable`).  Both rules
         are shared with the two other public settle surfaces rather than
         restated here -- this
         helper's own wording of the transfer rule was a SECOND spelling of
         it (finding **N-233**).
      2. The row is an envelope (``txn.tracks_purchases``: its definition takes
         purchases in the row's paycheck) OR holds purchases
         (:func:`~._row_rules.settles_from_entries`, ruling **R-BAL78**):
         one that holds some closes at what they come to, whatever its
         definition says.  Until step#6230 the first half alone was asked
         here, and Paid was refused on such a row; since step#6530 no door
         makes one, because a change that would hide purchases is refused
         (``leftover_setting_service.save_answer``).  A row that is neither has
         nothing for this helper to close from: a programming error, which
         surfaces as a ``ValidationError``.
      3. ``txn.status`` is mutable (``status.is_immutable`` is False).
         The only mutable status in the current schema is ``Projected``;
         settling a row that is already Paid, Received or Cancelled is
         meaningless and indicates a caller bug.

    Args:
        txn: The Transaction to settle.  Must be attached to the
            current SQLAlchemy session so the entries relationship
            resolves correctly.
        settle_day: The civil day the money moved and HOW that day is known
            (:class:`app.services.settle_day.SettleDay`), when the caller knows
            it.  ``None`` leaves the seam to derive it -- the owner's today on
            the ``entered`` basis.  Passed straight through -- every refusal
            that guards it (a future day, a day beside a non-settled status) is
            the seam's, so this helper adds no second opinion about a value it
            does not own.
        rolled_into: The row *txn*'s unspent budget rolls into, or ``None``
            for a close that carries nothing (the statement matcher's, the
            reconcile panel's, the Paid button's, and Carry Forward's of an
            envelope whose money goes back to checking).  ``carry_forward_service``
            is the one caller that names one, and it names one for a FULLY
            SPENT envelope that carries over too (**ruling#3976**), so a purchase removed
            later still rolls forward.  A row of *txn*'s own definition and
            scenario, as ``fk_transactions_rolled_into`` requires.

    Raises:
        ValidationError: If any precondition is violated.  The error
            message names the txn ID and the specific violated rule
            so the route layer can surface an actionable message.

    Returns:
        None.  Mutations are applied in place; the caller is
        responsible for committing the surrounding transaction.
    """
    # Preconditions are checked cheap-first so an early bailout never
    # triggers an autoflush of pending mutations on the txn.  Column
    # checks come before relationship accesses (which lazy-load and
    # therefore autoflush) to keep the failure path side-effect-free.
    # The shared pair reads two columns (and, for a deleted row's sentence,
    # one more read), none of which flushes, so it belongs at the front.
    reject_unsettleable(txn)
    # The definition's answer first, so an envelope's entries are not read here.
    if not (txn.tracks_purchases or settles_from_entries(txn)):
        raise ValidationError(
            f"Transaction {txn.id} is not envelope-tracked and holds no "
            "purchase; settle_from_entries closes a row at what its "
            "purchases come to.",
        )
    # Guard against settling an already-finalised row.  ``status`` may
    # be unloaded if the caller passed a detached or freshly-constructed
    # transaction; treat the missing relationship as a precondition
    # violation rather than silently coercing it to mutable.
    if txn.status is None or txn.status.is_immutable:
        status_label = (
            txn.status.name if txn.status is not None else "<unset>"
        )
        raise ValidationError(
            f"Transaction {txn.id} has an immutable status "
            f"({status_label!r}); settle_from_entries requires a "
            "mutable status (Projected).",
        )

    new_status_id = settled_status_id(txn)

    # Route the status mechanics (transition check, status_id, the settlement
    # record, status expire) through the single seam so this helper cannot drift
    # from the manual mark-done / PATCH / credit paths.  The day is the caller's
    # when it has one -- the reconcile tick's statement date -- and otherwise
    # None, which is the seam's "stamp the user's today on entering the settled
    # status and preserve an existing one".
    #
    # The record STORES NO FIGURE (plan step X-au-c3): its basis is
    # ``purchases``, and the row's own entries are what state the amount.  That
    # is what deleted ``entry_service``'s re-derivation of a settled envelope's
    # figure -- with one copy there is nothing for a reconciler to keep in step,
    # and a purchase corrected next week moves the close by exactly its own
    # difference with no second write.
    apply_status_change(
        txn, new_status_id, settle_day=settle_day,
        settlement=Settlement(amount=None, source=None, rolled_into=rolled_into),
    )

    log_event(
        logger, logging.INFO,
        EVT_TRANSACTION_SETTLED_FROM_ENTRIES, BUSINESS,
        "Envelope transaction settled at sum(entries)",
        # The owner, read off the ROW (plan step ``pay_calendar:C13-b``).  It
        # was ``txn.pay_period.user_id``, and the note here said the
        # relationship was already loaded by the caller so the read triggered
        # no autoflush -- true, and true of a load this site no longer needs.
        # ``reconcile_service._rows.outstanding_rows``' eager
        # ``joinedload(Transaction.pay_period)`` was KEPT for this one line;
        # its docstring carries what removing it now costs and what has still
        # not been established.  It is a read that STAMPS a log event rather
        # than one that refuses, so it was never one of finding **P75**'s
        # nineteen -- that census excludes it by name.
        user_id=txn.user_id,
        transaction_id=txn.id,
        new_status_id=new_status_id,
        # What the close BOOKS, computed for the log rather than read back off
        # the row: a ``purchases`` settlement stores nothing to read.
        # ``spent_on`` answers ``Decimal("0")`` where nothing is recorded, which
        # is the carry-forward "no spend, full rollover" case.
        settled_amount=str(spent_on(txn)),
        settled_on=txn.closed_on.isoformat(),
    )
