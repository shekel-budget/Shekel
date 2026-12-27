"""What removing a transaction MEANS: the one sequence, and its order.

Plan step ``bank_import:X-gb``.  This sequence existed TWICE -- once in
``routes.transactions.mutations.delete_transaction`` and once in
``statement_match._release._remove``, whose own docstring says it "takes the
transaction delete sequence WHOLE" -- and a third caller would have made three.
Each step of it is a money rule with an ORDER that is load-bearing, so two
copies is two places for that order to drift.

**The order, and why each step is where it is.**  ``0`` is OWNERSHIP and it
is numbered from zero because it is not part of the sequence -- it is the
door's own precondition, asked before the sequence starts.

0. **Reconcile the ``owner_id`` the caller states against the row it hands in**
   (finding **N-373**, landed at plan step ``pay_calendar:C13-b``).  This door
   took an owner for its EVENTS and checked it against the row nowhere, while
   its sibling ``entry_service.delete_entry`` re-validated -- so of the two
   doors ``statement_match._release._remove`` calls, one asked and one
   trusted, and it was that asymmetry that let the by-id refetch look safe.
   It is one comparison because the owner is a COLUMN since plan step
   ``pay_calendar:C13-a``; before that it was a join walk through the paycheck
   and the finding was SEQUENCED behind the key for exactly that reason.
   FIRST, ahead of ``deletion_refusal``, so a caller naming the wrong owner is
   told nothing about the row -- the ordering ``entry_service._doors`` states
   for the same pair of guards.  Nothing here locks the row: since plan step
   ``balance:X-bn`` (ruling **R-CC106**) the request's transaction took its
   owner's write lock before it read any of the owner's data, so a purchase
   another tab added either committed before this delete read the row, or
   waits for the delete to commit.  Until that step the row's own lock did it
   (ruling **R-CC96**, plan step ``credit_card:CC-5-4a-4``).  **One that
   committed first is not deleted unnamed** (ruling **R-CC131**, developer
   2026-10-04, "Refuse and redraw", fulfilling R-CC96's clause "a later step
   makes Delete refuse when it would remove more than its dialog said"): the
   dialog sends back the purchases it named, and a row holding others is
   refused before anything is written, its popover redrawn under ruling
   **R-CC128**.
1. **The postings were reversed here until task#3097**, while
   ``journal_entries.transaction_entry_id`` still linked them to their
   movements (``ON DELETE SET NULL``, the movements deleted next).  From
   task#2557 (**ruling#2564**) the one removal act of step 2 did it
   for every movement it was handed, then re-checked the anchor corrections
   once the records were gone; task#3097 deleted the reversal and
   the re-check with the stored ledger's transaction doors, so no step here
   writes a ledger.  The worked-out ledger reads the records, and a movement
   this act deletes is gone from it.
2. **Take the movements off the books through the ONE act**
   (:func:`app.services.money_writer.remove`, plan step ``credit_card:CC-5-4a-3``,
   ruling **R-CC54**) -- the row's purchases and payment, because all of them
   go in this one commit.  The act
   takes them out of every match, withdrawing one left naming no app row
   (developer ruling 2026-08-25): a match asserts that a bank line IS these
   rows, and when the last of them stops existing the line is unexplained
   again.  Over the WHOLE set in one call, so the dialog's figure and the
   receipt's are one derivation.  A month of a repeating item gives up what it
   held exactly as a one-off does (ruling **R-CC75**).
3. **The row's live CC payback chain went down here until step#1034's
   task#5693**, with its movements in step 2's set and its names in the
   dialog.  The cutover's migration converted every payback and its source
   into the card's history (ruling#5552), and since task#5585 no door writes
   one, so no row carries a chain to take down.
4. **Remember the month, and remove the row** (step#5217).  A repeating item's
   row is one of the months its schedule names, so the ITEM records that this
   one is deleted (:func:`~app.services.deleted_occurrences.remember`) and no
   walk of the schedule plans it again.  A row nothing regenerates -- one whose
   definition has no rule, a one-off (ruling **R-BAL20**, asked as
   ``Transaction.recurs``) -- answers to nobody, and leaves nothing to record.
   The row leaves the table either way.  Until step#5217 a repeating item's
   stayed as a hidden row, which its item's archive hides too: an un-archive
   brought the deleted month back, and it was forgotten with its paycheck.

   Its CARRY goes with it (plan step ``balance:X-ax``, **ruling#3979**).  A
   settled envelope's unspent budget may have rolled into the next paycheck's
   row (``Transaction.rolled_into``); deleting the envelope clears that link, so
   the next row drops to what is its own.  What other envelopes rolled INTO this
   row is let go of (:func:`~app.services.carry_link.release_carries_into`), and
   they stay paid at what they spent.
5. **Dispose of the definition the row was the LAST of** (plan step
   ``balance:X-bi-7b``, rulings **R-BAL23** / **R-BAL27**): a one-off is a
   rule-less definition plus its placed row, and a rule-less definition with
   no row defines nothing -- so its series and it go, through
   ``definition_delete.permanently_delete_definition``, the ONE act both
   definition doors already call.  AFTER the row, and asked of the row's
   definition rather than assumed: a definition holding any other row (a
   bank-born envelope's other paychecks, a cleared cadence's survivors, a
   soft-deleted one-off) stays.  Where a standing merchant rule names the
   definition the delete never gets here -- ``deletion_refusal`` refused it
   at step 0's neighbour, because the rule would cascade away with it.

Boundary discipline (``CLAUDE.md`` Architecture): an ORM row in, a frozen
dataclass out, no Flask import.  It MUTATES and does NOT commit -- the caller
owns the unit of work.
"""

from __future__ import annotations

from dataclasses import dataclass

from app.exceptions import NotFoundError, PageOutOfDate, ValidationError
from app.extensions import db
from app.models.transaction import Transaction
from app.services import (
    carry_link,
    definition_delete,
    match_withdrawal,
    money_writer,
)
from app.services.deleted_occurrences import remember
from app.services.match_press import Press
from app.services.match_withdrawal import MatchWithdrawal
from app.services.money_moved import purchases_of, recorded_for
from app.services.transaction_service._row_rules import deletion_refusal


@dataclass(frozen=True)
class RowDeletion:
    """What deleting one row takes with it -- READ or DONE, one shape.

    **The dialog prints this and the press performs it**, which is the shape
    :func:`~app.services.statement_match.planned_removals` already has one door
    over: two derivations would let a destructive control promise one thing and
    do another.  A first build derived the dialog from the ROW alone while the
    press also tore down the row's CC-payback chain -- measured at a `$200.00`
    card payment silently un-explained, over a dialog that named no bank line
    at all and a log line reading ``matches_withdrawn=0`` (adversarial review,
    2026-08-25).

    Attributes:
        is_remembered: Whether the row is a month of a repeating item
            (``Transaction.recurs``), which its item remembers as deleted while the
            schedule goes on with the others.  Asked of the row before it goes.
        withdrawn: The matches withdrawn across the row's movements
            (:class:`~app.services.match_withdrawal.MatchWithdrawal`), so a
            receipt can name the bank lines that are unexplained again without
            asking a relation the delete has already destroyed.
        purchase_ids: The row's own PURCHASES that go with it
            (``Transaction.purchases``, the one reading of them) -- what the
            dialog's question counts and posts back, and what the press
            compares that against (ruling **R-CC131**).
        disposes_definition: Whether the row's DEFINITION goes with it --
            a one-off's, of which this row is the last (step 5 of the module
            docstring's order; rulings **R-BAL23** / **R-BAL27**, plan step
            ``balance:X-bi-7b``).  Carried so the dialog can say the ITEM
            goes and not only the row, off the same answer the press acts
            on (``definition_delete.is_last_row_of_its_definition``).
    """

    is_remembered: bool
    withdrawn: MatchWithdrawal
    purchase_ids: "frozenset[int]"
    disposes_definition: bool


def preview_deletion(
    txn: Transaction, *, last_row_of_definition: "bool | None" = None,
) -> RowDeletion:
    """Return what deleting *txn* WOULD take, without taking any of it.

    The read half of :func:`delete_transaction`, over the same row, for the
    confirm dialog on a delete control.  Writes nothing.

    Args:
        txn: The row a screen is offering to delete.
        last_row_of_definition: Whether deleting *txn* would leave a
            rule-less definition with no row, when the caller has already
            asked (the card render asks once for this and for
            :func:`~._row_rules.deletion_refusal`); ``None`` asks here.

    Returns:
        Its :class:`RowDeletion`.
    """
    if last_row_of_definition is None:
        last_row_of_definition = definition_delete.is_last_row_of_its_definition(txn)
    return RowDeletion(
        is_remembered=txn.recurs,
        withdrawn=match_withdrawal.pending_for_rows([txn]),
        purchase_ids=_purchase_ids(txn),
        disposes_definition=last_row_of_definition,
    )


def _purchase_ids(txn: Transaction) -> "frozenset[int]":
    """Return the ids of *txn*'s own purchases -- the set a delete dialog names.

    Args:
        txn: The row being deleted, or offered for it.

    Returns:
        The ids the purchase list names them by.
    """
    return frozenset(purchase.side.id for purchase in purchases_of(txn))


def _refuse_unnamed_purchases(
    txn: Transaction, purchases_named: "frozenset[int]",
) -> "frozenset[int]":
    """Refuse a delete whose row holds other purchases than its dialog named.

    Ruling **R-CC131** (developer 2026-10-04, "Refuse and redraw"):
    *"The dialog also sends back the purchases it named. At 10:02 they
    differ, so nothing is deleted and the popover redraws under your 'Redraw
    all' ruling ... You decide with it in view."*  Equality both ways, as the
    bank-line comparison is (ruling **R-CC127**): a purchase added since the
    dialog was drawn would leave the books unnamed, and one named and gone was
    removed elsewhere.

    **What the refusal says.**  It opens with ruling **R-CC128**'s banner
    words ("nothing was saved because the page was out of date") as every
    out-of-date press does, then names the purchases the page did not -- by
    description and day, never an id (ruling **R-CC98**), and only those, so
    a swap reads as what changed -- and counts the named ones that are gone.
    Their figures are not spelled here: the redrawn card's purchase list
    prints each through the app's one money formatter (the ``money`` macro),
    and a second spelling of it in a sentence would print a refund as
    ``$-28.29``.

    Args:
        txn: The row being deleted.
        purchases_named: The purchase ids its dialog posted back -- owner
            input, compared as a set and never used as a scope.

    Returns:
        The row's purchase ids, as read once for the comparison -- what the
        press then reports it took.

    Raises:
        PageOutOfDate: When the two sets differ.
    """
    purchase_ids = _purchase_ids(txn)
    if purchase_ids == purchases_named:
        return purchase_ids
    facts = "Nothing was saved: this page was out of date."
    unnamed = [
        purchase for purchase in purchases_of(txn)
        if purchase.side.id not in purchases_named
    ]
    if unnamed:
        listed = "; ".join(
            f"{purchase.name}, {purchase.happened.day.month}/"
            f"{purchase.happened.day.day}"
            for purchase in unnamed
        )
        facts += (
            f" {txn.name} now holds {len(unnamed)} purchase"
            f"{'' if len(unnamed) == 1 else 's'} the page did not name "
            f"({listed})."
        )
    gone = len(purchases_named - purchase_ids)
    if gone:
        facts += (
            f" {gone} purchase{'' if gone == 1 else 's'} the page named "
            f"{'is' if gone == 1 else 'are'} no longer under {txn.name}."
        )
    raise PageOutOfDate(facts)


def delete_transaction(
    txn: Transaction, owner_id: int, *, press: Press | None = None,
    purchases_named: "frozenset[int]" = frozenset(),
) -> RowDeletion:
    """Remove *txn* from the books, with everything it holds.

    The module docstring carries the order and why each step is where it is.

    Does NOT commit -- the caller owns the session boundary, which is what lets
    the whole sequence land atomically with whatever else that request writes.

    Args:
        txn: The row to delete.  Must still be flushed (``txn.id`` set) so its
            movements' match members can be read back.
        owner_id: The user the caller proved owns it, recorded on the events
            AND reconciled against the row (step 0 of the module docstring's
            order, finding **N-373**).
        press: The save's :class:`~app.services.match_press.Press` (ruling **R-CC135**), over
            the bank lines the delete dialog named
            (:func:`preview_deletion`'s ``withdrawn``), posted back with it;
            the act refuses a press freeing other lines (plan step
            ``credit_card:CC-5-4a-5``, ruling **R-CC127**).  The match
            Undo's ``_release`` passes the default, ``None``: it deletes and
            flushes the act before it reaches here, so nothing is left to
            free.
        purchases_named: The row's purchases the dialog named
            (:func:`preview_deletion`'s ``purchase_ids``), posted back with
            the press (ruling **R-CC131**).  The default names none, which is
            the match Undo's truth too: it removes a created container's own
            purchases first and never reaches here for one holding another's
            (``statement_match._release._remove``).

    Returns:
        What the delete did, as :class:`RowDeletion` -- the same shape
        :func:`preview_deletion` returned for the same row.

    Raises:
        NotFoundError: When *owner_id* is not *txn*'s owner.  Both callers
            prove ownership before reaching here -- the route through its own
            helper, ``_release`` through a ``StatementMatch`` filtered on
            ``user_id`` AND ``account_id`` -- so this is defence in depth and
            not a live defect (finding **N-373** measured ``$0.00``).  What it
            stops being is a PERMISSION a third caller inherits.  The message
            is the row's id and nothing else, per the security response rule:
            "not yours" and "not found" read alike.
            **NEITHER caller catches it, deliberately** (CLAUDE.md rule 13): the
            route's own helper reads the SAME attribute off the SAME instance
            one line earlier with no write between, so an arm here would be
            handling a state that cannot occur.  A third caller that has not
            proved ownership gets a loud 500, which is the right answer to a
            bug in a door that deletes budget rows.
        ValidationError: When :func:`~._row_rules.deletion_refusal` names a
            reason this row may not be deleted -- a standing merchant rule
            naming the definition it is the last row of.  It fires BEFORE
            anything is written, so a refused delete leaves the database
            exactly as it was.  Also when the
            lines the press frees differ from what its page named (ruling **R-CC127**):
            that one is raised inside the removal act, and the route's
            rollback undoes whatever the save had written before it.  And as
            :class:`~app.exceptions.PageOutOfDate` when the row holds other
            purchases than *purchases_named* (ruling **R-CC131**), before
            anything is written.
    """
    if txn.user_id != owner_id:
        raise NotFoundError(f"Transaction {txn.id} not found.")

    # Asked ONCE and threaded: the refusal's third arm and step 5 below want
    # the same answer, and one request asks a producer once.
    last_row_of_definition = definition_delete.is_last_row_of_its_definition(txn)
    refusal = deletion_refusal(
        txn, last_row_of_definition=last_row_of_definition,
    )
    if refusal is not None:
        raise ValidationError(refusal)
    purchase_ids = _refuse_unnamed_purchases(txn, purchases_named)

    is_remembered = txn.recurs
    # The definition is read off the row BEFORE the row is deleted: the
    # relationship may not be loaded yet, and a lazy load on an instance the
    # session has already deleted is not a read this door may rely on.
    definition = txn.template if last_row_of_definition else None
    withdrawn = money_writer.remove(
        [share.side.id for share in recorded_for(txn)], owner_id,
        because=money_writer.LEFT_THE_BOOKS, press=press, plans_leaving=[txn],
    )

    if is_remembered:
        remember(txn)
    txn.rolled_into = None
    carry_link.release_carries_into(Transaction.id == txn.id)
    db.session.delete(txn)
    if definition is not None:
        # Step 5.  The act's own read autoflushes the row's DELETE first, so
        # its scan of the definition's non-settled rows finds none and what
        # is left to remove is the definition and its series.
        definition_delete.permanently_delete_definition(definition)
    return RowDeletion(
        is_remembered=is_remembered, withdrawn=withdrawn,
        purchase_ids=purchase_ids,
        disposes_definition=last_row_of_definition,
    )
