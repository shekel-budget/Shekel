"""
Shekel Budget App -- Transaction route package: mutation handlers.

Every state-changing transaction route on a single row: the PATCH inline
edit save, the DELETE soft/hard delete, and the status workflow
(mark-done, cancel).  Credit's own door is :mod:`.credit` since
task#3056.  A transfer's LEG is not a row
these doors admit (leaf ``balance:X-bi-6-1``, ruling **R-BAL87**): the grid
draws it off the parent and its cell calls the transfer's own routes, so the
three shadow branches this package carried (``_shadow_mutations``, which
re-expressed a request on a shadow row as a transfer update) are gone, and a
request naming a shadow row is a 404 at the ownership helper.

The edit and status concerns share this one module deliberately: their
paths are near-identical parallel code (the apply + commit body, the
``StaleDataError`` / ``IntegrityError`` tails, the ``RenderTarget`` response
handling).  Splitting those across modules would re-surface the intra-file
duplication the monolith hid (R0801 is cross-file only); co-locating them
keeps that intentional parallel code in one file.
"""

import logging

from flask import request
from flask_login import current_user
from marshmallow import ValidationError as MarshmallowValidationError
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm.exc import StaleDataError

from app import ref_cache
from app.enums import StatusEnum
from app.extensions import db
from app.models.ref import Status
from app.services import (
    state_machine,
    status_seam,
    transaction_service,
)
from app.services.match_press import Press
from app.services.money_writer import HandEdit
from app.exceptions import NotFoundError, ValidationError
from app.utils.auth_helpers import require_owner
from app.utils.balance_predicates import starts_or_stops_a_cancel
from app.routes.transactions._bp import transactions_bp
from app.routes.transactions._field_updates import (
    _apply_field_updates,
    _re_files_the_row,
)
from app.routes.transactions._gates import (
    _reject_leftovers_on_income,
    _place_a_day_changed_beside_credit,
    _reject_generated_due_date_edit,
    _reject_remaking_a_card_item,
    _resolve_status_change,
    _stale_form_conflict,
)
from app.routes.transactions._press import (
    Asked,
    _popup_press_on_a_gone_row,
    _refused,
    read_asked,
)
from app.routes._authored_figure import figure_was_authored
from app.routes._popup_act import take_act
from app.routes._refused_press import PICK_NO_LONGER_EXISTS_MSG, said_in_the_popup
from app.routes._typed_figure import typed_figure
from app.utils.rendered_figure import as_rendered_field
from app.routes._render_helpers import (
    refresh_after,
    render_carried_into_cells,
    render_transaction_cell,
)
from app.routes._shown_lines import read_posted
from app.routes.transactions._helpers import (
    _door_naming_a_gone_row,
    _error_transaction_response,
    _finalised_edit_response,
    _get_owned_transaction,
    _INVALID_REFERENCE_MSG,
    _mark_done_schema,
    _mark_done_success_response,
    _delete_dialog_schema,
    _RowGone,
    _stale_transaction_response,
    _update_schema_for,
    _verify_owned_fks_in_update,
)
from app.utils.error_fragments import flatten_schema_errors

logger = logging.getLogger(__name__)


def _apply_regular_update(txn, data, *, target_period, posted, asked: Asked):
    """Apply a PATCH update to a transaction (the inline edit save).

    Runs the six pre-mutation gates, writes the submitted fields
    (:func:`_apply_field_updates`) and applies the requested status through
    ``transaction_service.apply_requested_status`` -- the status FIRST where
    it lifts a finalised row's lock, the fields first otherwise (*unlock,
    edit, lock*, ruling **R-BAL58**; the comment at ``unlocks`` below) --
    and commits under the optimistic lock.  (A change reverting an old Credit
    row deleted its CC Payback here too, until step#1034 left no row in
    Credit.)  A ``pay_period_id`` change relocates the
    row across the grid, so it triggers a full ``gridRefresh`` instead of the
    in-place ``balanceChanged`` swap -- and so does a placed row's rename or
    re-category since plan step ``balance:X-bi-7b``, which moves it to
    another grid row (ruling **R-BAL34**), and an undo, a cancel or an undone
    cancel, each of which can re-price a card's payment or a later paycheck's
    envelope, another cell.

    **The popup's Credit lands here too** (step#5160): its boxes are saved as a
    Save's are and ``transaction_service.mark_as_credit`` then puts the row on
    the card, where a Save applies the Status box.  One press and one commit, so
    a refusal of either saves nothing.  The boxes go first, so the figure is the
    one typed: ``$64.12`` over ``$50.00`` puts ``$64.12`` on the card.  It
    answers ``gridRefresh``, as Credit's own door does.

    **And the paid page's Undo** (step#6229), the other way round:
    ``transaction_service.undo_payment`` runs first, so the boxes are written to
    a row that is planned again.  What was typed over the payment never reaches
    this handler (``schemas.validation``): the payment goes whole.

    **This handler does not know what a status change means, and that is plan
    step X-ap.**  It used to call the status SEAM -- the mechanics primitive --
    so picking Paid in the popover's Status dropdown flipped an envelope-tracked
    row into the settled band without ever consulting its purchases: a `$25`
    purchase against a `$400` estimate booked `$400` here and `$25` through the
    grid's own Mark Paid button, from two controls in the same card (finding
    **N-219**).

    Args:
        txn: The Transaction being edited.
        data: The schema-loaded PATCH payload (``version_id`` already
            popped by the caller).
        target_period: The submitted paycheck as the owner's calendar
            derived it, or ``None`` when the payload names none --
            :func:`_verify_owned_fks_in_update`'s answer, threaded so a
            one-off's move reads the paycheck's start off the derivation the
            FK probe already made.
        posted: What the card said about the bank lines this save frees
            (``routes._shown_lines.read_posted``), for the status verb's
            removal act and for answering its refusal (ruling **R-CC128**).
        asked: What the popup's Credit or Undo asks for beside the boxes
            (:func:`~app.routes.transactions._press.read_asked`).

    Returns:
        A Flask response tuple: the updated cell + ``gridRefresh`` (on a
        period move, a re-filed row, a row put on a card, an undone one, or
        one that starts or stops being cancelled) or ``balanceChanged`` on
        success, a 409 conflict
        cell on a concurrent commit, or a 400 on a rejected status
        change, a locked-field edit of a finalised row (#26), the income
        purchase-tracking guard, an amount the settle would discard, or a bad
        FK, a Credit the row or its card cannot take, or a day its card's
        opening balance already includes.
    """
    # Read before the save: a refusal's rollback expires the row.
    txn_id = txn.id
    # The six pre-mutation gates share ONE error exit, the shape
    # ``transfers.update_transfer`` already uses, so each refusal this arc adds
    # does not push the handler past pylint's too-many-returns threshold.
    # ``or`` preserves the precedence the guards depend on: an illegal status
    # change reports its own message BEFORE the finalised-field lock speaks, and
    # each returns ``None`` when it passes.
    #
    # Gate 1, ``_resolve_status_change``: the state-machine check of the posted
    # status, before any column moves.
    # Gate 2: a generated row's due date is its definition's, and since
    # plan step X-au-e it is also what prices the row (balance:X-au-e).  Ahead
    # of the lock, because it is true whatever the row's status: a paid one
    # told to undo its payment first would be refused again after it
    # (step#6229).
    # Gate 3, the finalised-row edit lock (#26): a Paid/Received/
    # Cancelled row's money/period/due-date fields, and a Cancelled one's
    # category, cannot be rewritten unless this same request reverts it to
    # Projected (a row on the card, drawn Credit, is stored Paid).
    # Gate 4, purchase tracking is expense-only.
    # (A CC payback's typed figure was refused after gate 4 until
    # step#1034's task#5693 deleted the paybacks, ruling#5552.)
    # The refusal this request answers with: the gates' here, the fields' below.
    refusal = (
        _resolve_status_change(txn, data)
        or _reject_generated_due_date_edit(txn, data)
        or _finalised_edit_response(txn, data)
        or _reject_leftovers_on_income(txn, data)
        # Gate 5: a card's Cash back row is its redemptions (step#1038).
        or _reject_remaking_a_card_item(txn, data)
        # Gate 6: a day changed beside Credit is the payment's (step#5160).
        or _place_a_day_changed_beside_credit(txn, data)
    )
    if refusal is not None:
        return refusal

    # Detect a period move before the setattr loop mutates the row.  A
    # move relocates the row to a different period in the grid, which an
    # in-place cell swap (hx-target="#txn-cell-<id>") cannot express --
    # the cell would re-render in its old position.  When the period
    # actually changes the response triggers a full grid refresh (see
    # the ``HX-Trigger`` selection at the end of the handler), matching
    # the ``gridRefresh`` pattern carry-forward uses for cross-period
    # moves.
    period_changed = (
        "pay_period_id" in data and data["pay_period_id"] != txn.pay_period_id
    )

    # Did a HUMAN type the figure in the Estimated box (ruling **R-JR**, plan
    # step X-au-h)?  It sits beside the period's question because they are the
    # two acts that make a row the owner's -- but only ``period_changed`` MUST
    # precede the setattr loop; this one reads the payload alone.
    #
    # **The door used to ask whether the field was PRESENT**, true of every
    # save that renders an amount box -- so a notes-only edit took ownership of
    # a figure nobody chose and the row stopped tracking its definition.  That
    # is finding **N-248**.
    #
    # The companion is popped because it is not a column, and
    # ``_apply_field_updates`` ``setattr``s every key it does not recognise.
    amount_authored = figure_was_authored(data, "estimated_amount")
    data.pop(as_rendered_field("estimated_amount"), None)

    # Apply the status and the settle day through the ONE status verb, in ONE
    # call, because they are ONE fact: a row is settled if and only if it
    # carries the day its money moved, and the seam underneath writes both in
    # the same statement.  The status is the SUBMITTED one when the PATCH
    # carried one, else the row's own -- a day-only edit is an identity
    # transition, exactly as the transfer side's day correction is
    # (:func:`transfer_service._status.apply_status_to_all_three`).
    # ``settle_day_for_status`` drops a day submitted alongside a revert out of
    # the settled band (ruling **R-EG**), so a page drawn before step#6229, whose
    # Status box undid a payment, is not refused for re-submitting the day the
    # row already carried.
    #
    # **This route does NOT decide what applying a status MEANS** --
    # ``transaction_service.apply_requested_status`` does.  Calling the seam
    # here instead is finding
    # **N-219**: the seam is the MECHANICS primitive, so a door that reaches for
    # it settles a row without ever asking what the row is worth.
    #
    # ``_resolve_status_change`` already pre-verified a SUBMITTED transition for
    # error precedence, and the identity transition a day-only edit performs is
    # always legal (``state_machine``'s module docstring) -- so the TRANSITION
    # arm never raises here for a recognised status.  The DAY arm can: ruling
    # **R-EJ** refuses a settle day that has not happened yet, and that is
    # ordinary user input from the correction box.  A day-only PATCH also
    # reaches the seam with NO prior ``verify_transition`` (that gate returns
    # early when no status was submitted), so a corrupt ``status_id`` surfaces
    # here too.  ``_error_transaction_response`` rolls the session back, which
    # discards the ``setattr`` loop's already-staged mutations above.
    #
    # ``settle_day_for_status`` itself can refuse too (ruling **R-EL** bounds a
    # forwarded day below at the schedule's start), so it shares the same
    # ``except``: both are ordinary input from the correction box, and both must
    # render as a designed 400 with the staged ``setattr`` mutations rolled back.
    new_status_id = data.get("status_id", txn.status_id)

    # Where this envelope's unspent budget was carried, read BEFORE the status
    # verb: setting the envelope back clears the link (ruling#3977), and
    # that next paycheck's cell is the one the save has to redraw.
    carried_into = txn.rolled_into

    # **UNLOCK, EDIT, LOCK** (plan step ``balance:X-bi-7c``, ruling **R-BAL58**,
    # developer 2026-09-16).  A finalised row's item fields are locked
    # (``state_machine.edit_is_locked``; its card draws them as text)
    # and a placed row's definition propagation rewrites Projected rows only.
    # A request that LIFTS the lock -- reverts the row to a mutable status
    # (``state_machine.lock_lifts``, the gate's own clause for the "revert and
    # correct" edit) -- applies the status transition FIRST, so the edits land
    # on an unlocked row; one that settles it edits first, so the settle reads
    # the final fields (the untick-and-settle save needs the definition's flag
    # before the lock).  Found by moving the suite's one-off fixtures onto the
    # producer: a revert + re-category in one PATCH landed the category on the
    # DEFINITION and the propagation skipped the still-settled row, so the
    # definition said Rent, the row still said Groceries, and the next settle
    # posted `$50.00` to Groceries -- every one-off's shape after the cutover.
    #
    # **The unlock order owed the row a second ledger reconcile until
    # task#3097.**  The status verb reconciled the stored ledger at the
    # transition, which in the unlock order read the PRE-edit row, so an edit
    # moving the period or the category of an envelope whose purchases were
    # posted re-filed nothing (found by 7c-1's adversarial review), and this
    # handler reconciled again after its field writes.  That task deleted both
    # reconciles with the stored ledger's transaction doors; the worked-out
    # ledger reads the final row whichever order the act ran in.
    unlocks = "status_id" in data and state_machine.lock_lifts(
        db.session.get(Status, txn.status_id),
        db.session.get(Status, data["status_id"]),
    )

    # **Does this save change a cell besides the row's own?**  Then the page is
    # reloaded (``gridRefresh``, app.js), because the answer swaps one cell.  A
    # period move, and a placed row renamed or re-categorised, whose name and
    # category are its definition's (plan step balance:X-bi-7b, ruling
    # R-BAL34), draw the row somewhere else.  A row put on a card, or undone
    # off one, re-prices the card's payment: `$800.00` of groceries taken off the
    # Visa left that cell reading `$800` under a payment of `$0` (measured
    # 2026-12-23, step#5160); and an undone envelope takes back what it carried
    # into a later paycheck.  So does a row that starts or stops being
    # cancelled, by the Status box or by Undo cancel (step#6583): it leaves or
    # joins the forecast a card's worked-out payment is priced from.  The
    # Cancel button's own door reloads too.  Asked BEFORE any write, as
    # ``period_changed`` is: each reads what the row was.
    reloads = (
        period_changed
        or _re_files_the_row(txn, data)
        or asked.undoes
        or asked.credit is not None
        or (unlocks and status_seam.settled_on_a_card(txn))
        or starts_or_stops_a_cancel(txn, new_status_id)
    )

    # **The three excepts cover the WHOLE tail, commit included, and they were
    # split by the order the phases were written in rather than by a
    # decision** -- the same unification :func:`mark_done_regular` records.
    # The status verb raises the designed ``ValidationError`` (a 400), and the
    # field write's autoflush (below) and the commit raise the concurrency
    # ``StaleDataError`` (a 409) and an ``IntegrityError``.  The verb's ledger
    # reconcile flushed inside it too until task#3097 deleted it;
    # measured over the whole suite at that task, a PATCH whose reconcile had
    # been its first flush flushes next at the commit below, inside the net.
    try:
        # ONE press for the save (R-CC135); a field refusal abandons it.  The day a
        # card's opening holds is asked of the row as every box leaves it: its date,
        # its paycheck, its answer for money left over and its status all have a say.
        # A field refusal has rolled back by then, and the row reads as it did.
        with (
            Press(posted.shown) as one_save,
            transaction_service.kept_out_of_the_opening(txn),
        ):
            if asked.undoes:
                transaction_service.undo_payment(txn, press=one_save)
            elif unlocks:
                _apply_status(txn, data, new_status_id, one_save)
            # Write the submitted fields, flag a template row as overridden, and
            # refuse an amount the settle would discard -- three acts whose ORDER is
            # load-bearing and is documented at the helper.  Extracted so this
            # handler keeps one exit per concern rather than one per rule.
            #
            # **INSIDE the net, because it FLUSHES.**  Its derived-amount guard asks
            # ``settles_from_entries``, which lazy-loads ``template`` (or
            # ``entries``) and so autoflushes the ``setattr`` loop's staged
            # mutations as the version-pinned UPDATE.  Left above the ``try`` that
            # was the request's FIRST flush sitting outside its own exception net: a
            # concurrent commit surfaced as a 500 instead of the designed 409, and a
            # period move whose ``is_override`` had not yet been written tripped
            # the generation index (then keyed on the paycheck, now
            # ``idx_transactions_template_scenario_undated`` for an undated row)
            # as an uncaught ``IntegrityError``.  Found by adversarial review; the comment below
            # claimed the three excepts covered the whole tail, and they covered the
            # tail while the first flush had moved above it.
            #
            # A change by hand is of these alone (step#7253): closing or reopening an
            # envelope changes nothing it holds.
            with HandEdit.before(txn):
                refusal = _apply_field_updates(
                    txn, data,
                    amount_authored=amount_authored, period_changed=period_changed,
                    target_period=target_period,
                )
            if refusal is not None:
                one_save.abandon()
                return refusal
            if asked.credit is not None:
                transaction_service.mark_as_credit(
                    txn, card_account_id=asked.credit.card_account_id,
                    day=asked.credit.day,
                )
            elif not (asked.undoes or unlocks):
                _apply_status(txn, data, new_status_id, one_save)
        db.session.commit()
    except (NotFoundError, ValidationError) as exc:
        # A "Paid from" account that is not the ROW's owner's (plan step
        # ``credit_card:CC-5-3``), or a Credit's card that is not, is the
        # security response rule's 404 (one answer for "not found" and "not
        # yours"), as the designed fragment; a domain
        # refusal is the 400 it always was, and a card out of date is
        # redrawn (ruling **R-CC128**).  One arm, because this handler is at
        # pylint's return ceiling.
        return _refused(txn_id, exc, posted)
    except StaleDataError:
        logger.info(
            "Stale-data conflict on update_transaction id=%d", txn_id,
        )
        return _stale_transaction_response(txn_id)
    except IntegrityError:
        return _error_transaction_response(txn_id, _INVALID_REFERENCE_MSG)
    logger.info("user_id=%d updated transaction %d", current_user.id, txn_id)

    # An in-place edit only needs the balance rows recomputed; one that
    # changes another cell reloads the page (``reloads``, above).
    # The returned cell still swaps first, which is harmless before reload.
    # A corrected amount restates what a carried envelope cost, and a save that
    # sets it back undoes its carry, so the rows its budget had rolled into are
    # redrawn with it (plan step balance:X-ax).
    return (
        render_transaction_cell(txn) + render_carried_into_cells(carried_into),
        200,
        {
            "HX-Trigger": "gridRefresh" if reloads else refresh_after(txn),
        },
    )


def _apply_status(txn, data, new_status_id, press: Press):
    """Apply the status the payload asks for, when it asks for one.

    The status half of :func:`_apply_regular_update`, in one place so the
    UNLOCK order there can run it before the field writes and the ordinary
    order after them.  A payload naming a status, a settle day, a settled
    figure or a tender goes through ``transaction_service.apply_requested_status``
    (the route layer's one status entry point, plan step X-ap); one naming
    none of them changes no status.  It reconciled the edited row's stored
    ledger in that case too until task#3097 deleted the arm.  Every
    comment below is the arm's own, moved with it.

    Args:
        txn: The Transaction being edited.
        data: The schema-loaded PATCH payload.
        new_status_id: The status the payload asks for, or the row's own.
        press: The save's open press, for the verb's removal act (R-CC135).
    """
    # ``recorded`` is what makes the reading ECHO-AWARE (plan step X-az):
    # this form prefills the settle-day box, so an untouched Save re-submits
    # the day the row already carries -- and without the stored pair the
    # rule would restamp that day's BASIS as the owner's own typing, which
    # is finding **N-332**'s own laundering arriving through the edit door.
    settle_day = status_seam.settle_day_for_status(
        current_user.id, new_status_id, data.get("settled_on"),
        status_seam.day_on_record(txn),
    )
    # **A submitted FIGURE is a third reason to enter the status arm**, and
    # without it the door never saw one (found by two independent
    # adversarial reviews, 2026-08-17).  ``apply_requested_status`` decides
    # what a figure MEANS -- a correction on a row already settled, a
    # dropped echo on the way out of the band, a refusal for a figure the
    # user CHANGED beside a revert -- but this dispatch reached it only when
    # a STATUS or a DAY arrived too, so a PATCH carrying ``settled_amount``
    # alone answered 200 having discarded it.  ``new_status_id`` defaults to
    # the row's CURRENT status (above), so such a request is an identity
    # move.  **The route no longer grades the figure itself** (2026-08-18):
    # it called ``settled_amount_for_status``, which read the STATUS alone
    # and so could not tell an untouched prefill from a number the user had
    # just retyped.  That rule needs the row, and the door has it.
    # **A figure out of the Actual box is a PERSON's statement**, and the
    # route says so with the figure (plan step X-bi-3e-1, ruling R-BAL61):
    # the door takes the amount and who wrote it as one value, and this is
    # the full-edit popover, never the bank.
    submitted_figure = typed_figure(data.get("settled_amount"))
    # **A submitted TENDER is a fourth reason** (plan step
    # ``credit_card:CC-5-3``), for the reason the figure is a third: the
    # popover posts its "Paid from" picker on every Save, and the door -- not
    # the route -- decides what it MEANS (an echo dropped, a re-point on a
    # settled row, a refusal beside a revert), which needs the row.
    tender_account_id = data.get("tender_account_id")
    if (
        "status_id" in data
        or settle_day is not None
        or submitted_figure is not None
        or tender_account_id is not None
    ):
        transaction_service.apply_requested_status(
            txn, new_status_id, settle_day=settle_day,
            stated=transaction_service.StatedRecord(
                figure=submitted_figure,
                tender_account_id=tender_account_id,
            ),
            press=press,
        )


@transactions_bp.route("/transactions/<int:txn_id>", methods=["PATCH"])
@require_owner
@_door_naming_a_gone_row(_popup_press_on_a_gone_row)
def update_transaction(txn, _target):
    """Update a transaction's fields: the inline edit's save and the popup's.

    Returns the updated cell fragment.  Sends an HX-Trigger header
    to refresh the balance row.

    **The popup's Paid and Received are this door too** (step#5160): submits of
    the popup's one form, so what is typed in it is saved and the row settles in
    one commit, as a Save with Status set to Paid does.  The button names its
    act and that picks the status (:func:`~app.routes._popup_act.take_act`).
    **So is its Credit**, which saves the boxes and then puts the row on the
    card, on the day and the card of the two boxes beside it
    (:func:`~app.routes.transactions._press.take_credit`).  **So is a paid
    row's Undo payment, Undo deposit and Reopen** (step#6229): the payment goes,
    with whatever was typed over it, and the item's own boxes are saved.

    Optimistic locking (commit C-18 / F-010) operates in two layers:

      1. Stale-form check: the cell ships ``version_id`` as a hidden
         input set to ``Transaction.version_id`` at render time.
         When the submitted value differs from the row's current
         counter, the handler short-circuits with a 409 + conflict
         cell partial and records nothing.  This catches the
         sequential Tab-1/Tab-2 race documented in C-17.

      2. SQLAlchemy ``version_id_col``: any concurrent flush that
         races past the stale-form check is still narrowed by
         ``WHERE version_id = ?`` at the database tier; the loser
         raises ``StaleDataError`` which the handler converts into
         the same 409 + conflict cell.  The two layers together
         close every interleaving the optimistic-lock contract is
         meant to cover.

    Route-boundary FK ownership (commit C-29 / F-029 of the
    2026-04-15 security remediation plan): when the schema accepts
    a user-scoped FK -- ``pay_period_id`` or ``category_id`` -- the
    submitted id is verified against ``current_user.id`` here,
    before any state-changing work runs.  Without this probe an
    authenticated owner could submit another user's
    ``pay_period_id`` or ``category_id`` and the unfiltered
    ``setattr`` loop would silently re-parent the transaction into
    the victim's namespace (the FK row exists, the FK constraint
    passes, and PostgreSQL never raises ``IntegrityError``).
    ``status_id`` is a reference table FK (not user-scoped) and so
    does not need an ownership check.  The probe runs before the
    stale-form check so the security response wins where one request
    triggers both -- matching the layered defense
    ``transfers.update_transfer`` received in commit C-27.  (It ran
    before the transfer-shadow branch as well, until leaf
    ``balance:X-bi-6-1`` deleted that branch.)

    **The door is** :func:`_door_naming_a_gone_row` (plan step
    ``credit_card:CC-5-4a-4``): a Save on a row deleted in another tab, or
    while this one waited, answers the red "Deleted" cell saying "Hotel was
    deleted: this change cannot be saved.  Reload the page." (rulings
    **R-CC101**, **R-CC102**, **R-CC104**, **R-CC105**) -- "Archived" and
    "was archived" for a row whose recurring item is archived (rulings
    **R-CC107**, **R-CC108**), and a Paid, Received or Credit says a payment
    cannot be recorded under it.  **It LOGS where the door it replaced was
    silent** (review 6, L7): ``_get_owned_transaction`` refused another
    user's id and a missing id without a record, where this door, through
    ``auth_helpers.get_accessible_transaction_or_deleted``, emits
    ``access_denied_cross_user`` at WARNING for the first and
    ``resource_not_found`` at INFO for the second -- the F-144 contract the
    other ownership doors keep.
    """
    # Parse and validate input.  WHICH schema is the row's shape's to say
    # (plan step balance:X-bi-7b): the flags are declared only for a row
    # whose item is editable here, so a recurring row's crafted flag is
    # dropped before any code could land it on the dead cell (BAL-484).
    schema = _update_schema_for(txn)
    errors = schema.validate(request.form)
    if errors:
        # Designed fragment (marker-header convention): the cell
        # re-rendered with the flattened field errors in its hint,
        # so a rejected card Save is visible instead of silently
        # dropped by the app-wide htmx config.
        return _error_transaction_response(
            txn.id, flatten_schema_errors(errors), status=422,
        )

    data = schema.load(request.form)
    # Taken out here: it names no column, and the field loop below
    # ``setattr``s every key it does not recognise.
    posted = read_posted(data)
    act = take_act(
        data, settled_status_id=transaction_service.settled_status_id(txn),
    )
    asked = read_asked(data, act)

    # Route-boundary FK ownership (commit C-29 / F-029).  Reject
    # cross-user ``pay_period_id`` / ``category_id`` before the
    # stale-form check so the
    # security response (404) takes precedence over the UX
    # response (409 conflict cell) when the same request triggers
    # both.  See :func:`_verify_owned_fks_in_update` for the
    # threat-model details.  The target paycheck it derived rides on to
    # the field write, which re-places a moved one-off on its start.
    target_period, fk_error = _verify_owned_fks_in_update(data)
    if fk_error is not None:
        return said_in_the_popup(PICK_NO_LONGER_EXISTS_MSG, 404) or fk_error

    # Stale-form check.  Performed before any mutation so audit-log
    # triggers record only successful edits.  Conditional on the
    # form having submitted a version (clients that omit it fall
    # through to the SQLAlchemy-tier check at flush time).  ONE pin per
    # home the card edits -- the row's, and a placed row's definition's --
    # decided by :func:`_stale_form_conflict`.
    conflict = _stale_form_conflict(txn, data)
    if conflict is not None:
        return conflict

    return _apply_regular_update(
        txn, data, target_period=target_period, posted=posted, asked=asked,
    )


@transactions_bp.route("/transactions/<int:txn_id>", methods=["DELETE"])
@require_owner
def delete_transaction(txn_id):
    """Remove a transaction from the books.

    **The HTTP shape only.**  What a delete MEANS -- which matches it
    withdraws and whether its item remembers the month -- is
    :func:`transaction_service.delete_transaction`, the verb this route and
    ``statement_match``'s undo now share (plan step ``bank_import:X-gb``).
    The sequence was spelled here and again there, and each of its four steps
    has an ORDER that is load-bearing.

    **This door has a SURFACE since X-gb** -- the delete control on the
    full-edit action card -- and finding **N-344** is that it did not: the
    route existed with full teardown logic and a census of every template and
    script found zero callers, so the 46 envelope shells one YTD statement pass
    minted could not be removed from the app at all.

    Responds with ``gridRefresh`` rather than ``balanceChanged`` because the
    row LEAVES the grid, which an in-place cell swap cannot express.  The body
    is empty: there is no cell left to render.

    Refusals (``deletion_refusal``) come back as the designed error fragment
    the card's other controls use, so a crafted request or a stale card is told
    why rather than swapping a bare string.  A dialog out of date -- it named
    other bank lines (ruling **R-CC127**) or other purchases (ruling
    **R-CC131**) than the row holds now -- redraws the popover instead (ruling
    **R-CC128**).

    Optimistic locking (commit C-18 / F-010): the DELETE is version-pinned by
    SQLAlchemy.  A concurrent
    commit that bumps the row's version raises ``StaleDataError``, which the
    handler converts to a 409 + conflict cell so the user can retry against
    fresh state -- or to a 404 when that commit deleted the row
    (``_stale_transaction_response`` re-fetches through the ownership door,
    which answers a deleted row "not found").
    """
    txn = _get_owned_transaction(txn_id)
    if txn is None:
        raise _RowGone()
    # What the card's dialog named, which htmx sends as a DELETE's query
    # string: the bank lines (ruling **R-CC127**) and the purchases (ruling
    # **R-CC131**).  A request without them named none.
    errors = _delete_dialog_schema.validate(request.values)
    if errors:
        return _error_transaction_response(
            txn_id, flatten_schema_errors(errors), status=422,
        )
    dialog = _delete_dialog_schema.load(request.values)
    purchases_named = dialog.pop("shown_purchases", None) or frozenset()
    posted = read_posted(dialog)

    try:
        with Press(posted.shown) as one_save:
            outcome = transaction_service.delete_transaction(
                txn, current_user.id, press=one_save,
                purchases_named=purchases_named,
            )
        db.session.commit()
    except ValidationError as exc:
        return _refused(txn_id, exc, posted)
    except StaleDataError:
        logger.info(
            "Stale-data conflict on delete_transaction id=%d", txn_id,
        )
        return _stale_transaction_response(txn_id)
    logger.info(
        "user_id=%d deleted transaction %d (month_remembered=%s, "
        "matches_withdrawn=%d)",
        current_user.id, txn_id, outcome.is_remembered,
        outcome.withdrawn.matches,
    )
    return "", 200, {"HX-Trigger": "gridRefresh"}


def mark_done_regular(txn, submitted, target):
    """Settle a transaction.

    **The rule this used to hold is now a SERVICE verb** --
    :func:`transaction_service.settle_transaction`, ruling **R-FA** -- because
    plan step X-f2-c2 gives the reconcile panel's tick the same settle, and
    two doors restating one money rule is this arc's own root cause 1.  What
    is left here is the HTTP shape: which surface renders, and which of the
    three designed responses a failure takes.

    **The three excepts now cover the WHOLE settle, and what that changes was
    MEASURED rather than argued.**  This handler used to run the
    amount-and-status phase under an ``except ValidationError`` and the
    reconcile-and-commit phase under ``except StaleDataError / IntegrityError``
    -- a split that came from the order the phases were written in, not from a
    decision, and one no caller of a single verb could be expected to
    reproduce.  It is unified here because an argument a caller can get wrong
    is a defect rather than a contract, and X-f2-c2's reconcile writer calls
    the same verb in a loop.

    **It fixes no live defect, and the first draft of this paragraph claimed it
    did.**  Reconstructing the pre-change route from git and running the new
    control against it shows the same 409 both ways: the settle's first flush
    sat inside the net under either topology.  That flush was the verb's
    ledger reconcile until task#3097 deleted it; measured over the
    whole suite at that task, a settle whose reconcile had been its first
    flush flushes next at the commit below, inside the net too.  Recorded at
    ``TestTransactionStaleFormPrevention.test_mark_done_catches_a_stale_settle_as_409``.

    Args:
        txn: The Transaction being settled.
        submitted: The figure a human typed for what moved.  ``None`` does NOT
            mean "leave the record alone": it means nobody typed one, and the
            settle then RECORDS what it resolved on the ``derived`` basis.  The
            verb ignores it for an envelope-tracked row with entries, whose
            entries ARE the record of what it cost.
        target: The :class:`~app.routes._mobile_card.RenderTarget` describing the response
            surface (mobile card vs desktop cell).

    Returns:
        A Flask response tuple: the success surface on commit, a 409
        conflict surface on a concurrent commit, or a 400 on a bad FK or a
        rejected transition.
    """
    # Read before the settle: a refusal's rollback expires the row.
    txn_id = txn.id
    try:
        # NO account is named, so the verb's seam books on its default, the
        # row's own (``status_seam.tender_account_id_of``).  Naming another is
        # the popover's "Paid from", at the PATCH door.
        transaction_service.settle_transaction(txn, submitted=submitted)
        db.session.commit()
    except ValidationError as exc:
        # A domain refusal -- the envelope branch's preconditions, the illegal
        # transition a stale surface can still reach (a Mark Paid tap on a card
        # another device just cancelled; grid audit D2, F-047 / F-161) -- is the
        # 400 fragment showing current state plus the reason.
        return _error_transaction_response(txn_id, str(exc), target)
    except StaleDataError:
        logger.info(
            "Stale-data conflict on mark_done id=%d", txn_id,
        )
        return _stale_transaction_response(txn_id, target)
    except IntegrityError:
        return _error_transaction_response(
            txn_id, _INVALID_REFERENCE_MSG, target,
        )
    # The status the row LANDED in, read off the row rather than from a value
    # the caller computed: the verb owns the income/expense pick now
    # (``transaction_service.settled_status_id``), and logging a requested id
    # beside a row that took a different one is how a log stops being
    # evidence.
    logger.info(
        "user_id=%d marked transaction %d status_id=%d",
        current_user.id, txn_id, txn.status_id,
    )

    return _mark_done_success_response(txn, target)


@transactions_bp.route("/transactions/<int:txn_id>/mark-done", methods=["POST"])
@_door_naming_a_gone_row(status_seam.deleted_row_payment_refusal)
def mark_done(txn, target):
    """Set a transaction's status to 'done' (expenses) or 'received' (income).

    **The one-click's door**: the grid cell's tick and the phone card's Mark
    Paid, a companion's on a bill among them; their envelope is closed by
    ``companion_envelope.close_envelope``, which asks first.  The popover's Paid
    and Received are its form's, saved with its boxes by
    :func:`update_transaction` (step#5160).

    Automatically picks the correct status based on transaction type.
    For entry-capable transactions with entries, the settle records the
    ``purchases`` basis and the entries state the figure.  For all others, it
    accepts an optional ``settled_amount`` from the form -- parsed via
    :class:`MarkDoneSchema` so a malformed numeric value returns a
    clean 422 with the Marshmallow per-field message instead of the
    legacy ``"Invalid actual amount"`` translation, and a negative
    value is rejected at the schema tier (commit C-27 / F-042 /
    F-162 of the 2026-04-15 security remediation plan).  422 (not 400)
    is the validation-error status the entry routes and
    ``coding-standards.md`` mandate (DH-#81).

    Optimistic locking (commit C-18 / F-010): the button-click path
    has no form-side ``version_id`` to compare, so the optimistic
    lock relies on SQLAlchemy's ``version_id_col`` race detection
    at flush time.  ``StaleDataError`` is converted to a 409 +
    conflict cell so the user retries against fresh state instead
    of seeing a 500.

    **The door is** :func:`_door_naming_a_gone_row` (plan step
    ``credit_card:CC-5-4a-4``), which also reads the rendering surface
    (``target``) off the form: a Mark Paid on a row deleted in another tab
    answers the cell's red
    "Deleted" or the card's banner saying "Hotel was deleted: a payment
    cannot be recorded under it.  Reload the page." (rulings **R-CC101**,
    **R-CC102**, **R-CC104**) -- "Archived" and "was archived" for a row
    whose recurring item is archived (rulings **R-CC107**, **R-CC108**).
    """
    # Validate the optional ``settled_amount`` form field once.
    # ``MarkDoneSchema`` strips empty
    # strings via its pre_load hook so the missing-field UX (a
    # button click with no body) yields it absent from the loaded
    # dict -- which means "nobody typed a figure", and the settle
    # then records what it resolved rather than leaving the row
    # unrecorded (plan step X-au-c3).
    try:
        mark_done_data = _mark_done_schema.load(request.form)
    except MarshmallowValidationError as exc:
        # Designed fragment: the requesting surface (cell or mobile
        # card) re-rendered with the per-field message in its hint /
        # banner instead of a JSON body the client silently drops.
        return _error_transaction_response(
            txn.id, flatten_schema_errors(exc.messages), target, status=422,
        )
    # The Mark Paid form's optional figure is a PERSON's (plan step
    # X-bi-3e-1, ruling R-BAL61), stated once here for both branches below.
    submitted = typed_figure(mark_done_data.get("settled_amount"))

    # The income/expense status pick is NOT made here.  It used to be, and
    # ``transaction_service.settle_from_entries`` re-derived the same id from
    # the same predicate with a comment saying it "mirrors" this line -- two
    # spellings of one rule that agreed by reading.  It is now
    # ``transaction_service.settled_status_id``, inside the verb.

    return mark_done_regular(txn, submitted, target)


@transactions_bp.route("/transactions/<int:txn_id>/cancel", methods=["POST"])
@require_owner
def cancel_transaction(txn_id):
    """Set a transaction's status to 'cancelled'.

    Optimistic locking: see
    :func:`~app.routes.transactions.credit.mark_credit`.
    """
    txn = _get_owned_transaction(txn_id)
    if txn is None:
        raise _RowGone()

    cancelled_id = ref_cache.status_id(StatusEnum.CANCELLED)

    # Route the cancel through the ONE status verb (state-machine check +
    # status_id + the day it was closed).  Cancelled is reachable
    # only from Projected (or the Cancelled identity edge for idempotent
    # re-submits); a direct done -> cancelled or settled -> cancelled would
    # erase the paid/archived audit trail and raises ValidationError -> 400,
    # and so does the cancel of a row that holds a purchase (ruling#2033).
    # Cancelled is non-settled, so the seam leaves the row no such day.  Audit
    # reference: F-047 / F-161 follow-up to commit C-21.
    #
    # Every flush of the act, the commit's included, is inside the
    # StaleDataError net, so a concurrent commit surfaces here as a 409, not a
    # 500.  The verb's ledger reconcile flushed first until task#3097
    # deleted it.
    try:
        transaction_service.apply_requested_status(txn, cancelled_id)
        db.session.commit()
    except ValidationError as exc:
        return _error_transaction_response(txn_id, str(exc))
    except StaleDataError:
        logger.info(
            "Stale-data conflict on cancel_transaction id=%d", txn_id,
        )
        return _stale_transaction_response(txn_id)
    logger.info("user_id=%d cancelled transaction %d", current_user.id, txn_id)

    response = render_transaction_cell(txn)
    return response, 200, {"HX-Trigger": "gridRefresh"}
