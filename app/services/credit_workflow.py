"""
Shekel Budget App -- Credit Card Workflow Service: the CC Payback rows.

The pre-card spelling of "this went on the card": a row in status Credit with
an auto-generated CC Payback expense in the next pay period, and an envelope's
card purchases each repaid the same way (``entry_credit_workflow``).  Since
task#2929 a Credit press writes no payback: it puts the row on the card
(``transaction_service._credit``, ruling#2887 and ruling#2888), and the
card's own payment pays it off.  What stays here is what the rows ALREADY
holding a payback needed until step#1034's migration converted them: finding a
row's live payback, Undo CC deleting it (:func:`unmark_credit`), and a deleted
source taking its chain down.  No door writes a payback any more: the envelope
purchases' sync (``entry_credit_workflow``) went at step#1034's task#5585.
"""

import logging

from sqlalchemy.orm import selectinload

from app.extensions import db
from app.models.transaction import Transaction
from app import ref_cache
from app.enums import StatusEnum
from app.services import (
    match_press,
    match_withdrawal,
    movement_removal,
    status_seam,
)
from app.services.owned_transaction import load_owned_transaction
from app.exceptions import ValidationError
from app.utils.balance_predicates import is_credit
from app.utils.log_events import (
    BUSINESS,
    EVT_CREDIT_UNMARKED,
    EVT_PAYBACK_DELETED_WITH_SOURCE,
    log_event,
)

logger = logging.getLogger(__name__)


def get_active_payback(source_txn_id: int) -> Transaction | None:
    """Return the live (non-soft-deleted) CC payback for a source txn.

    The single definition of "the payback for this transaction," shared
    by the unmark and source-delete paths so they cannot disagree on
    which row counts.  The ``is_deleted == False`` filter mirrors the
    partial unique index ``uq_transactions_credit_payback_unique``
    (partial on ``credit_payback_for_id IS NOT NULL AND is_deleted =
    FALSE``) and the binding soft-delete query rule: a soft-deleted
    payback is kept for the audit trail but must never be treated as the
    live payback, so a re-mark after a soft-delete legally creates a
    fresh active row instead of resurrecting the dead one.

    Args:
        source_txn_id: The ``id`` of the credit source transaction.

    Returns:
        The active payback :class:`Transaction`, its ``entries`` loaded, or
        ``None`` when no live payback exists for the source.  At most one:
        ``uq_transactions_credit_payback_unique`` holds it.
    """
    return (
        db.session.query(Transaction)
        .filter(
            Transaction.credit_payback_for_id == source_txn_id,
            Transaction.is_deleted.is_(False),
        )
        .options(selectinload(Transaction.entries))
        .one_or_none()
    )


def pending_for_credit_revert(
    txn: Transaction,
) -> "match_withdrawal.MatchWithdrawal | None":
    """Return what reverting Credit row *txn* would withdraw, or ``None``.

    The read twin of :func:`delete_payback_on_credit_revert`, for the full-edit
    card's Undo CC and its Status leaving Credit (plan step
    ``credit_card:CC-5-4a-5``, ruling **R-CC80**: *"all three card-payback
    buttons name the bank line before you press, using the same data the
    button acts on, as the popovers do"*).  The SAME payback and the SAME
    rows-leaving read the removal act makes over it
    (:func:`~app.services.match_withdrawal.pending_for_rows`), so the caption
    names exactly the lines the press frees.

    Args:
        txn: The Credit row the card is drawn for.

    Returns:
        A :class:`~app.services.match_withdrawal.MatchWithdrawal`, or
        ``None`` when the row has no live payback to delete.
    """
    payback = get_active_payback(txn.id)
    if payback is None:
        return None
    return match_withdrawal.pending_for_rows([payback])


def delete_payback_on_credit_revert(
    txn: Transaction, user_id: int, *,
    press: match_press.Press | None = None,
) -> None:
    """Delete the live auto-generated payback for a reverted credit row.

    The single cleanup rule for "a Credit transaction returned to
    Projected": the live payback (if any) is hard-deleted and the
    reversion is logged with ``EVT_CREDIT_UNMARKED``.  Shared by
    :func:`unmark_credit` and the transaction PATCH route's
    status-revert path so a credit reversion can never orphan its
    payback regardless of which endpoint performed it.  A soft-deleted
    prior payback stays in place for the audit trail (the
    :func:`get_active_payback` contract).

    The caller owns the status flip itself and must already have
    verified ownership and the transition's legality; this helper does
    not commit -- the deletion joins the caller's transaction so the
    status change and the payback removal land atomically.

    Args:
        txn: The credit transaction being reverted to Projected.
        user_id: The owning user's ID, recorded on the audit event.
        press: The save's :class:`~app.services.match_press.Press` (ruling **R-CC135**), over
            the bank lines the card's caption named
            (:func:`pending_for_credit_revert`), posted back by Undo CC and
            by the Save that sets Status back to Projected.  A caller whose
            page names none passes ``None``, which refuses a press that would
            free a line (ruling **R-CC127**).

    Raises:
        PageOutOfDate: When the lines deleting the payback frees differ from
            what *press*'s page named (``match_withdrawal.take_out_of_matches``).
    """
    payback = get_active_payback(txn.id)
    deleted_payback_id = None
    if payback:
        deleted_payback_id = payback.id
        # Its movements off the books through the ONE act (plan step
        # ``credit_card:CC-5-4a-3``, ruling **R-CC54**), which reversed their
        # stored postings before it deleted them until task#3097.
        # A payback a bank line
        # was matched to stops existing here, so an act it was the last app row
        # of is withdrawn and that line is unexplained again (developer ruling
        # 2026-08-25, plan step ``bank_import:X-gb``).  Measured on the
        # developer's own dev database at 4 matched paybacks, every one of them
        # reachable from the Undo CC button on the grid card.  Both doors say
        # so first since plan step ``credit_card:CC-5-4a-5`` (ruling
        # **R-CC80**, closing finding **CC-367**): the card's caption names
        # the lines, and the press sends them back for the act to compare.
        movement_removal.remove_movements(
            list(payback.entries), user_id,
            because=match_withdrawal.LEFT_THE_BOOKS,
            press=press, rows_leaving=[payback],
        )
        db.session.delete(payback)

    log_event(
        logger, logging.INFO, EVT_CREDIT_UNMARKED, BUSINESS,
        "Credit reverted to Projected; payback deleted",
        user_id=user_id,
        transaction_id=txn.id,
        deleted_payback_id=deleted_payback_id,
    )


def live_payback_chain(txn: Transaction) -> "list[Transaction]":
    """Return every live payback that goes down with *txn*, nearest first.

    **The walk, published, because THREE things need it and one of them may not
    write** (plan step ``bank_import:X-gb``).  A payback can itself be marked
    Credit, so a source can carry a chain rather than a single row:
    :func:`delete_payback_on_source_delete` takes the whole chain down, the
    delete verb withdraws the statement matches naming every row in it, and the
    confirm dialog on the delete control has to NAME them before the owner
    presses anything.  A read that could not see the chain would print a dialog
    the press then exceeds, which is the one thing a destructive dialog may not
    do.

    **It replaced a RECURSION inside the teardown**, which was the same walk
    expressed where nothing else could reach it.

    **Bounded against a cycle** by the ids it has already seen.  ``ck_transactions
    _one_pricing_link`` does not forbid one and the FK points at this same
    table, so a corrupt ``A repays B repays A`` is expressible; the recursion
    this replaced would have exhausted the stack on it.

    Args:
        txn: The row whose live paybacks to walk.

    Returns:
        The chain, nearest first -- ``[]`` for the ordinary row that has none.
        A soft-deleted prior payback is not in it (the
        :func:`get_active_payback` contract).
    """
    chain: "list[Transaction]" = []
    seen = {txn.id}
    current = txn
    while True:
        payback = get_active_payback(current.id)
        if payback is None or payback.id in seen:
            return chain
        chain.append(payback)
        seen.add(payback.id)
        current = payback


def delete_payback_on_source_delete(txn: Transaction, user_id: int) -> None:
    """Delete the live auto-generated payback chain when its source is deleted.

    The deletion-side sibling of :func:`delete_payback_on_credit_revert`:
    where that helper cleans up after a Credit row returning to
    Projected, this one cleans up after the source transaction being
    deleted outright (soft or hard) -- the strongest possible withdrawal
    of the credit assertion.  Without it a SOFT delete, which never fires
    ``credit_payback_for_id``, leaves the projected payback surviving its
    hidden source and silently inflating the next period with no offsetting
    credit row; a HARD delete would be REFUSED by that key, which is
    ``ondelete="RESTRICT"`` since plan step ``balance:X-bi-7d-2`` (finding
    **CC-352**).

    **It reverses no posting**: the one caller's removal act has deleted
    every level's movements before this runs, and a level still holding a
    movement could not be deleted here at all -- the movement's key is NO
    ACTION (ruling **R-CC64**).  It called
    ``posting_service.reverse_postings_before_delete`` per level, a no-op
    for a row holding nothing, until task#2557 deleted that door.

    Keyed on :func:`get_active_payback` rather than Credit status
    because entry-level credit sources carry a live payback while their
    own ``status_id`` is NOT Credit -- a status guard would miss them.
    **It severs no entry link, because none is left to sever**: the one
    caller has taken every movement of the source and of each level off
    the books through the one removal act first, on both of its arms
    (plan step ``credit_card:CC-5-4a-4``; ruling **R-CC75**: a soft-deleted
    source no longer keeps its entries).  A link a direct caller leaves
    in place is ``TransactionEntry.credit_payback_id``'s ``ON DELETE SET
    NULL`` to clear.  No-op
    (and no log event) when no live payback exists -- the common case for
    every ordinary delete.

    **It walks :func:`live_payback_chain` where it used to RECURSE**, and
    the order is unchanged: DEEPEST FIRST, so each level is deleted before
    the level above it, which ``fk_transactions_credit_payback_for``
    (``ON DELETE RESTRICT``) requires: a level deleted while the one below
    it still names it is refused.  The order carries nothing for the
    ledger, because the one caller took every movement off the books before
    this runs.
    The walk is published because the delete verb and its confirm dialog
    need the same chain and neither may write to get it (plan step
    ``bank_import:X-gb``).

    **It does NOT withdraw the statement matches naming the chain**, and
    that is the caller's job on purpose: ``transaction_service
    .delete_transaction`` takes the movements of the source AND its whole
    chain off the books in ONE act (``movement_removal.remove_movements``,
    plan step ``credit_card:CC-5-4a-3``) before it calls this, so the figure
    its confirm dialog printed and the figure its receipt reports are one
    derivation, and the rows this takes down hold no movement.  Withdrawing here as well would
    make the verb's own report exclude the chain it took down -- measured
    at a ``$200.00`` card payment silently un-explained while the dialog
    said nothing and the log line read ``matches_withdrawn=0`` (adversarial
    review, 2026-08-25).

    This helper does not commit -- the deletions join the caller's
    transaction so the source delete and the payback removal land
    atomically.

    Args:
        txn: The source transaction about to be deleted.
        user_id: The owning user's ID, recorded on the audit events.
    """
    chain = live_payback_chain(txn)
    for depth in range(len(chain) - 1, -1, -1):
        payback = chain[depth]
        parent = txn if depth == 0 else chain[depth - 1]
        db.session.delete(payback)

        log_event(
            logger, logging.INFO, EVT_PAYBACK_DELETED_WITH_SOURCE, BUSINESS,
            "Source transaction deleted; live payback deleted with it",
            user_id=user_id,
            transaction_id=parent.id,
            deleted_payback_id=payback.id,
        )


def unmark_credit(
    transaction_id, user_id, *,
    press: match_press.Press | None = None,
):
    """Revert a transaction from 'credit' back to 'projected' and delete its payback.

    Two precondition checks layered for clarity and defense-in-depth:

      1. **Bespoke source-state guard.** The action only makes sense
         on a row that is currently in ``Credit`` status -- that is
         the row that has an auto-generated payback to clean up.
         Calling on any other status would silently rewrite
         ``status_id`` to ``Projected`` (dropping a Paid row back to
         Projected, for example) and attempt to delete a non-existent
         payback.  The previous implementation had no such guard;
         this fixes that latent bug.

      2. **State-machine verification.** ``verify_transition`` is
         called as a final policy choke point so any future caller
         that adds a new ``Status`` row -- or any code path that
         skips the bespoke guard -- still cannot push a row through
         an illegal transition.  **After plan step balance:X-am this
         verifier can no longer refuse any RECOGNISED status here**, and that
         is worth stating rather than leaving a reader to find: this call site
         only ever asks for ``Projected``, and every state in the transaction
         map now has an edge to it.  What the check still catches is a corrupt
         current ``status_id``, and a future status added without that edge --
         which is what defense in depth is for.  It named
         ``Settled -> Projected`` until X-am deleted that status, and that
         refusal really did fire here.

    Args:
        transaction_id: The ID of the credited transaction.
        user_id: The ID of the user who owns the transaction.
            Defense-in-depth: ownership is verified against the row's own
            ``user_id`` column.
        press: The save's press over the bank lines Undo CC's caption named
            (:func:`delete_payback_on_credit_revert`).

    Raises:
        NotFoundError: If the transaction doesn't exist or doesn't
            belong to *user_id*.
        ValidationError: If the transaction is not currently in
            ``Credit`` status, or if the transition (in the unlikely
            case the bespoke guard is bypassed) is not allowed by
            the state machine.
        PageOutOfDate: When deleting the payback would free other bank
            lines than *press*'s page named.
    """
    # Defense-in-depth: ownership on the row's own owner column.
    txn = load_owned_transaction(transaction_id, user_id)

    projected_id = ref_cache.status_id(StatusEnum.PROJECTED)

    # Bespoke source-state guard.  Friendly user-facing message that
    # names the offending status.  The route layer surfaces this as
    # the response body on a 400.  Routed through the centralized
    # ``is_credit`` predicate (D6-09 / MED-02); the ``projected_id``
    # local binding above is for the state-machine call and the
    # post-guard status assignment below.
    if not is_credit(txn):
        current_name = txn.status.name if txn.status is not None else "<unset>"
        raise ValidationError(
            f"Cannot unmark credit on a '{current_name}' transaction.  "
            "Only Credit transactions can be unmarked."
        )

    # Revert the original transaction's status through the single status seam.
    # The seam runs the same state-machine verification (defense-in-depth,
    # redundant with the bespoke ``is_credit`` guard above except when a future
    # StatusEnum addition makes that guard incomplete) before assigning
    # ``status_id``; Projected is non-settled, so it also clears ``settled_on``.
    status_seam.apply_status_change(txn, projected_id)

    # Delete the live payback + write the audit event.  Shared with the
    # transaction PATCH route's status-revert path via the single
    # cleanup helper so the two endpoints cannot disagree.
    delete_payback_on_credit_revert(txn, user_id, press=press)
