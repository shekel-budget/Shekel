"""
Shekel Budget App -- Transfer route package: instance mutations.

Every state-changing route on a single transfer instance: the inline amount
edit (PATCH), the delete (DELETE), and the mark-done / cancel status actions.
The edit and status concerns share this one module deliberately -- their
service-update + commit + stale/cell response code is near-identical parallel
code; co-locating it keeps that intentional parallelism intra-file (R0801 is
cross-file only) rather than re-surfacing the duplication the monolith hid.
Every URL and endpoint name is preserved verbatim from the pre-split
``app/routes/transfers.py``.  Four of the edit door's refusals are
:mod:`._gates`'s (task#3699), which names the ones that stay here.
"""

import logging

from flask import request
from flask_login import current_user
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm.exc import StaleDataError

from app.extensions import db
from app.models.amount_ownership import AmountOwnership
from app.models.category import Category
from app import ref_cache
from app.enums import StatusEnum
from app.schemas.validation import PopupAct
from app.services import (
    status_seam,
    template_amount_service,
    transfer_legs,
    transfer_service,
)
from app.services.item_receipt import ItemBefore, receipt_of
from app.services.money_writer import HandEdit
from app.services.one_time_transfer import remove_one_time_transfer
from app.exceptions import NotFoundError, ValidationError as ShekelValidationError
from app.utils.auth_helpers import require_owner
from app.utils.error_fragments import (
    INVALID_REFERENCE_MSG,
    TRANSFER_NO_LONGER_EXISTS_MSG,
    flatten_schema_errors,
)
from app.routes._authored_figure import (
    figure_was_authored,
    keep_only_a_typed_due_date,
)
from app.routes._popup_act import take_act, take_day
from app.routes._refused_press import (
    PICK_NO_LONGER_EXISTS_MSG,
    answer_refused_press,
    not_found,
)
from app.routes._render_helpers import transfer_side_boxes
from app.utils.rendered_figure import as_rendered_field
from app.routes.transfers._bp import transfers_bp
from app.routes.transfers._gates import (
    _place_the_day_moved,
    _reject_a_typed_amount_of_nothing,
    _reject_finalised_transfer_edit,
    _reject_generated_due_date_edit,
)
from app.routes.transfers._goal_boxes import take_an_updates_goals
from app.routes.transfers._helpers import (
    _error_transfer_response,
    _get_owned_transfer,
    _render_post_mutation_cell,
    _stale_transfer_response,
    _user_owns,
    _what_was_pressed,
    _xfer_update_schema,
)
from app.routes.transfers.forms import (
    ask_in_the_popup,
    open_the_question,
    redraw_full_edit,
)

logger = logging.getLogger(__name__)

#: What a save changes of a transfer that another cell of the grid shows too, or shows it in
#: another place.
_REDRAWS_ANOTHER_CELL = frozenset({"status_id", "pay_period_id", "category_id"})


@transfers_bp.route("/transfers/instance/<int:xfer_id>", methods=["PATCH"])
@require_owner
def update_transfer(xfer_id):
    """Update a transfer: the inline edit's save and the popup's.

    **The popup's Paid is this door too** (step#5160): a submit of the popup's
    one form, so what is typed in it is saved and the transfer settles in one
    commit, as a Save with Status set to Paid does
    (:func:`~app.routes._popup_act.take_act`).  **So is a paid transfer's Undo
    payment** (step#6229): both sides' payments go, with whatever was typed over
    them, and the transfer's category and notes are saved.

    Route-boundary FK ownership checks (commit C-27 / F-043 of the
    2026-04-15 security remediation plan): when the schema accepts
    a ``category_id``, it is verified against ``current_user.id``
    here, before the service is invoked.  This layered defense
    matches :func:`app.routes.transactions.create_inline`; the underlying
    ``transfer_service.update_transfer`` already runs the same
    ownership check via ``_get_owned_category``, but enforcing the
    rule at the route layer keeps the security boundary visible
    where requests arrive and protects against a future refactor
    that bypasses the service helper.  :class:`TransferUpdateSchema`'s
    other user-scoped FK, ``pay_period_id``, is checked by the service
    alone since plan step ``pay_calendar:C13-b`` (the comment at the
    probe below says why), and this route answers its ``NotFoundError``
    with the same 404.  ``status_id`` is a reference table FK (not
    user-scoped) and so does not need an ownership check.  Setting
    ``category_id`` to ``None`` (clearing the category) is permitted
    and skips the ownership probe per the schema's ``allow_none=True``
    policy.

    Optimistic locking (commit C-18 / F-010): the cell ships
    ``version_id`` as a hidden input set to ``Transfer.version_id``
    at render time.  When the submitted value differs from the
    row's current counter, the handler short-circuits with a 409 +
    conflict cell partial and records nothing.  ``StaleDataError``
    raised at flush time -- the truly-concurrent case the form-side
    check cannot see -- is caught and converted to the same 409 +
    conflict cell so the user retries against fresh state instead
    of seeing a 500.
    """
    xfer = _get_owned_transfer(xfer_id)
    if xfer is None:
        return not_found(TRANSFER_NO_LONGER_EXISTS_MSG)

    errors = _xfer_update_schema.validate(request.form)
    if errors:
        # Designed fragment (marker-header convention): the requesting
        # cell re-rendered with the flattened field errors in its hint
        # instead of a JSON body the client silently drops.
        return _error_transfer_response(
            xfer.id, flatten_schema_errors(errors), status=422,
        )

    data = _xfer_update_schema.load(request.form)
    undoes = PopupAct.UNDO is take_act(
        data, settled_status_id=ref_cache.status_id(StatusEnum.DONE),
    )
    day_moved = take_day(data)

    conflict = _stale_form_conflict(xfer, data)
    if conflict is not None:
        return conflict

    # --- Route-boundary FK ownership (commit C-27 / F-043) ---
    # ``category_id`` is verified only when present and non-``None`` --
    # ``allow_none=True`` on it means clearing it (NULL) is legitimate and the
    # service drops it through unchanged.  ``status_id`` references the ref
    # table and needs no ownership probe.  A failure is a 404 per the project
    # security response rule.
    #
    # **``pay_period_id`` is NOT here any more** (plan step
    # ``pay_calendar:C13-b``, developer 2026-09-03).  This probe carried it,
    # duplicating ``transfer_service._ownership._get_owned_period``, which
    # ``update_transfer`` reaches whenever ``pay_period_id`` is submitted (its
    # trigger, ``_validation._INSTALLMENT_RELEVANT_FIELDS``, names
    # the period with the due date and the to-account) and whose ``NotFoundError``
    # this route already turns into the identical ``"Not found", 404``.  The
    # duplicate was F-043's deliberate defence in depth, written when the two
    # tiers had no shared producer to point at; the service tier now asks the
    # owner's derived CALENDAR, one answer with no comparison in it, and one
    # walk is what this step is for.  ``category_id`` stays because no
    # derivation owns ``budget.categories``.
    category_id = data.get("category_id")
    if category_id is not None and not _user_owns(Category, category_id):
        return not_found(PICK_NO_LONGER_EXISTS_MSG)

    # A period move relocates the transfer, and both its legs, to another
    # period in the grid, which an in-place cell swap cannot express --
    # the response triggers a full grid refresh instead.  Computed before
    # the service call, while xfer.pay_period_id still holds the old value.
    period_changed = (
        "pay_period_id" in data and data["pay_period_id"] != xfer.pay_period_id
    )
    # Read here for the same reason: the write lands on the transfer.
    before = ItemBefore.read(xfer)
    # The transfer's SHAPE, read here before anything is graded so the
    # definition's lazy load happens with nothing staged; the flip below reads
    # this local, and the gates re-read the accessors off the loaded row.
    recurs = xfer.recurs

    # Auto-set is_override when a RECURRING definition's transfer's amount or
    # period actually CHANGES, so transfer_recurrence does not regenerate over
    # the edited instance (mirrors the transaction move in
    # transactions.update_transaction and the carry-forward transfer move).
    #
    # **Keyed on ``recurs`` since plan step ``balance:X-ci-1``, not on the
    # link** (ruling **R-BAL93**, finding **BAL-493**): a ONE-TIME transfer --
    # a rule-less definition's placed transfer -- is never overridden against
    # a cadence it does not have, and the flag only hid it from
    # ``transfer_recurrence.propagate_to_unruled_template`` for good, so the
    # definition's rename or re-price reached nothing (transfer 409 on the
    # 2026-09-20 restore).  Its typed figure RESTATES the definition instead
    # (:func:`_execute_transfer_update`, **R-BAL92**) and what its period move
    # leaves its date is the service door's (**R-BAL96**); an ad-hoc
    # transfer took no flag before and takes none now.  ``recurs`` is read
    # ABOVE, before the payload is graded, because the accessor lazy-loads the
    # definition.
    #
    # **It tested for the field's PRESENCE until plan step X-f2-c3, and the
    # difference was a money defect.**  This form renders the Amount input on
    # every editable row and an HTML form posts every input it renders, so
    # ``"amount" in data`` was true for EVERY save of a Projected
    # template-linked transfer -- including one that only moved the Status
    # dropdown.  Two consequences, both measured by this step's adversarial
    # review: every such save silently opted the row out of regeneration and
    # out of ``live_loan_transfer_amounts``; and because the flag is applied
    # before the settle dispatch and means "the OPERATOR owns this amount", it
    # SUPPRESSED the loan-payment freeze -- so a `$1,499.10` mortgage payment
    # settled through this door booked its stale `$1.00` estimate against a
    # `$1,000.00` interest + `$300.00` escrow split.  That is finding N-219's
    # own shape surviving inside the fix for it.
    #
    # **It compared against the STORED COLUMN until plan step X-au-h, and that
    # was finding N-448.**  ``data["amount"] != xfer.amount`` is right only
    # while the column holds what the form displayed.  Plan step X-au-f empties
    # ``budget.transfers.amount`` for a generated transfer, at which point
    # ``!= None`` is true for EVERY save -- so every notes-only or status-only
    # save through this door would have claimed a human re-priced the row and
    # detached it from its definition.  It fails by always answering YES, so no
    # test that expects the flag to be raised could have seen it.
    #
    # Ruling **R-JR**: the form posts the figure it RENDERED, and authorship is
    # that comparison rather than one against the database.  See
    # :mod:`app.routes._authored_figure` for why the payload carries it and why
    # a figure with no companion is refused.
    amount_authored = figure_was_authored(data, "amount")
    typed = data.get("amount") if amount_authored else None
    # Another amount typed, or Paid, asks whether the card's typed balance already
    # includes the payment (ruling#5127, ruling#6698): this says the page could
    # answer, and did not.
    data.setdefault("balance_answer", None)
    # The companion is popped HERE because it is not a field: ``update_transfer``
    # silently ignores unknown kwargs, so leaving it in the bag would let a key
    # this door is responsible for vanish without anyone noticing.
    #
    # **The unauthored AMOUNT is dropped later, in
    # :func:`_execute_transfer_update`, and the placement is deliberate.**
    # ``_reject_finalised_transfer_edit`` below intersects the payload's keys
    # against the locked-field set, so dropping the amount here would change
    # what that lock SEES -- a crafted request naming a finalised transfer's
    # amount would stop being refused and start being quietly ignored.  The row
    # is unharmed either way, but a lock that silently stops speaking is how the
    # next reader concludes it is not needed.  The gates grade what was
    # SUBMITTED; the service is handed what was MEANT.
    data.pop(as_rendered_field("amount"), None)
    # A card's payoff row takes no flag from a move: the service door cancels
    # it where it is and drops the flag with the paycheck (ruling#4910).
    if recurs and (amount_authored or period_changed):
        data["is_override"] = True

    # The typed figure's bound, the settle-day grading, the finalised-row edit
    # lock (#26) and the service call share ONE error exit so none of them
    # pushes the handler past pylint's too-many-returns threshold.  ``or``
    # preserves precedence: a typed $0.00 is the chain's first refusal
    # (task#3699; while the schema held the bound it was refused even ahead of
    # the stale-form and category checks above, so a stale form now hears its
    # 409 first); a settle day the schedule cannot hold is reported before the
    # lock speaks, because the day is not one of the fields the lock protects.
    # The Actual box's figure is graded by the SERVICE, not here: the rule is
    # echo-aware and the comparison needs the pair's own record, which only the
    # service has loaded.  A route-tier version read the STATUS alone and so
    # discarded a figure the user had just retyped (2026-08-18).
    error_response = (
        _reject_a_typed_amount_of_nothing(
            xfer, data, amount_authored=amount_authored,
        )
        or _place_the_day_moved(xfer, data, day_moved)
        or _grade_submitted_side_days(xfer, data)
        # BEFORE the finalised lock, and the order is stated rather than
        # incidental: ``due_date`` IS one of ``_LOCKED_EDIT_FIELDS``, and a paid
        # repeating transfer told to undo its payment first would be refused
        # again after it, because its date comes from its definition whatever
        # its status (step#6229).  The settle-day gate stays above both because
        # the day is not a field the lock protects, which its own comment says.
        or _reject_generated_due_date_edit(xfer, data)
        or _reject_finalised_transfer_edit(xfer, data)
        # After the lock: which goals a paid transfer was for is open (step#7072).
        or take_an_updates_goals(
            xfer, data, amount_authored=amount_authored, undoes=undoes,
        )
        or _execute_transfer_update(
            xfer, data, amount_authored=amount_authored, undoes=undoes,
        )
    )
    if error_response is not None:
        return error_response

    return _answer_a_save(
        xfer, before, typed=typed, moves_to=data.get("pay_period_id"),
    )


def _answer_a_save(xfer, before, *, typed, moves_to):
    """Answer a save of *xfer* with the cell it was made in, or have the page read again.

    When opened from a transfer leg's cell in the grid, that leg's cell is rendered so
    it remains interactive.  When opened from the transfer management page, the
    transfer cell is.

    A period move needs a full grid refresh so the relocated rows appear under the new
    period.  So does a new category, which moves the transfer to another grid row
    (``grid_view_service.RowKey``) and files every other transfer of a one-time item
    with it, and a status change, so the other side's cell is redrawn (step#5160: Save
    with Status set to Paid left it saying Projected).  Each is compared with what the
    save left: a Yes marks the payment Paid whichever button it goes with (ruling#6698),
    and an undo posts no status.  Any other edit only needs balances recomputed
    (gridRefresh reloads the page via app.js), but for a day corrected into another
    paycheck's (:func:`~app.routes.transfers._helpers._render_post_mutation_cell`).
    Both cell paths carry the same trigger here -- it is the edit, not the cell kind,
    that decides between a refresh and a balance recompute.

    Args:
        xfer: The transfer, after the commit.
        before: What it was (``item_receipt.ItemBefore``).
        typed: The amount somebody typed for it, or ``None``.
        moves_to: The paycheck the save asked to move it to, or ``None``.

    Returns:
        A Flask response tuple.
    """
    trigger = (
        "gridRefresh" if before.changed_in(xfer) & _REDRAWS_ANOTHER_CELL
        else "balanceChanged"
    )
    pressed = _what_was_pressed(xfer)
    return _render_post_mutation_cell(
        xfer, pressed, receipt_of(
            xfer, before, pressed.fragment.standing, typed=typed, moves_to=moves_to,
        ),
        leg_trigger=trigger, cell_trigger=trigger,
    )


@transfers_bp.route("/transfers/instance/<int:xfer_id>", methods=["DELETE"])
@require_owner
def delete_transfer(xfer_id):
    """Delete one transfer: a month of a repeating one, or a one-time one.

    A repeating transfer's item remembers the month
    (:func:`app.services.transfer_service.delete_a_month`), and a one-time transfer's item
    goes with it (:func:`~app.services.one_time_transfer.remove_one_time_transfer`).  Both go
    through ``transfer_service``, so the delete meets its
    refusals (the matched bank line's, answered below, among them).

    Optimistic locking (commit C-18 / F-010): the DELETE is version-pinned by SQLAlchemy.
    A concurrent commit that bumped the row's version raises
    ``StaleDataError`` which the handler converts into a 409 +
    conflict cell.
    """
    xfer = _get_owned_transfer(xfer_id)
    if xfer is None:
        return "Not found", 404

    try:
        if xfer.recurs:
            transfer_service.delete_a_month(xfer.id, current_user.id)
        else:
            remove_one_time_transfer(xfer, current_user.id)
        db.session.commit()
    except StaleDataError:
        logger.info(
            "Stale-data conflict on delete_transfer id=%d", xfer_id,
        )
        return _stale_transfer_response(xfer_id)
    except ShekelValidationError as exc:
        # A bank line is matched to a side of it, the one refusal a delete of a
        # transfer has.  No template renders this door, so a hand-built request alone
        # meets it, and the fragment's rollback takes back what the press staged.
        return _error_transfer_response(xfer_id, str(exc))
    logger.info("user_id=%d deleted transfer %d", current_user.id, xfer_id)
    return "", 200, {"HX-Trigger": "balanceChanged"}


@transfers_bp.route("/transfers/instance/<int:xfer_id>/mark-done", methods=["POST"])
@require_owner
def mark_done(xfer_id):
    """Mark a transfer as 'done' (settled).

    **The one-click's door**: the grid leg's tick, its phone card's Mark Paid.
    The popup's Paid is its form's, saved with its boxes by
    :func:`update_transfer` (step#5160).  A payment into a card that nobody has said
    is in its typed balance, or not, is not settled: the press opens the popup on that
    question (**ruling#6698**).

    Optimistic locking (commit C-18 / F-010): no form-side
    ``version_id`` is shipped with the button click; the SQLAlchemy
    ``version_id_col`` lock catches concurrent races at flush time
    and the handler converts ``StaleDataError`` into a 409 +
    conflict cell.
    """
    xfer = _get_owned_transfer(xfer_id)
    if xfer is None:
        return "Not found", 404
    before = ItemBefore.read(xfer)

    try:
        # **The named VERB, not a kwargs bag** (plan step X-f2-c3): this door
        # means "the bank took this transfer" and nothing else, so it says so.
        # ``settle_transfer`` owns what that costs -- the loan-payment freeze,
        # each side's settle day, and whether a submitted figure is a human's
        # correction -- and a door that assembled ``status_id`` itself is a
        # door that can be written without them.
        #
        # NO explicit settle day, and its absence is finding N-178's fix.
        # The day it was paid is still recorded, the user's today or, for a payment
        # repeating on a card's due dates, its due date; and each side's own day is
        # worked out from it as the money is read, a card's from the payment's own
        # date (rulings **R-BAL142**, ruling#2889 and ruling#4906; F-048 / C-22's
        # requirement, met by ``transfer_service`` and ``money_moved`` rather than by
        # this call site).
        # Passing one HERE defeated that: the explicit-day branch wrote both
        # shadows verbatim AFTER the seam had preserved, and ``done -> done``
        # is a legal transition this route does not gate -- so a replayed or
        # stale-page POST on an already-settled transfer re-stamped today, and
        # since plan step E1a that day IS the posted ``entry_date``.  Measured:
        # a transfer settled 7 days earlier moved 7.00 days, the ledger gaining
        # a reversal at its real settle day and a fresh posting at today.  That
        # is finding N-146 through a second door; the verb closes it twice over
        # now -- it passes no day, and an already-settled transfer is an
        # idempotent no-op that writes nothing at all.
        transfer_service.press_paid(xfer.id, current_user.id)
        db.session.commit()
    except StaleDataError:
        logger.info(
            "Stale-data conflict on transfer mark_done id=%d", xfer_id,
        )
        return _stale_transfer_response(xfer_id)
    except transfer_service.AskedBeforePaid:
        db.session.rollback()
        return open_the_question(xfer_id)
    except ShekelValidationError as exc:
        # The state machine rejecting an illegal transition (e.g. a
        # stale surface marking a settled/cancelled transfer done).
        # Previously UNCAUGHT here -- the rejection crashed the request
        # as a 500 instead of rendering a response (found during the
        # session-4 D2 sweep); now a designed 400 fragment.
        return _error_transfer_response(xfer_id, str(exc))
    except IntegrityError:
        return _error_transfer_response(xfer_id, INVALID_REFERENCE_MSG)
    logger.info("user_id=%d marked transfer %d as done", current_user.id, xfer_id)

    # A grid leg's cell re-renders with gridRefresh; the
    # transfer-management page renders the transfer cell with
    # balanceChanged (matches the transaction route pattern for status
    # changes).
    pressed = _what_was_pressed(xfer)
    return _render_post_mutation_cell(
        xfer, pressed, receipt_of(xfer, before, pressed.fragment.standing),
        leg_trigger="gridRefresh", cell_trigger="balanceChanged",
    )


@transfers_bp.route("/transfers/instance/<int:xfer_id>/cancel", methods=["POST"])
@require_owner
def cancel_transfer(xfer_id):
    """Mark a transfer as 'cancelled'.

    Optimistic locking: see :func:`mark_done`.
    """
    xfer = _get_owned_transfer(xfer_id)
    if xfer is None:
        return not_found(TRANSFER_NO_LONGER_EXISTS_MSG)
    before = ItemBefore.read(xfer)

    cancelled_id = ref_cache.status_id(StatusEnum.CANCELLED)
    try:
        transfer_service.update_transfer(
            xfer.id, current_user.id, status_id=cancelled_id,
        )
        db.session.commit()
    except StaleDataError:
        logger.info(
            "Stale-data conflict on cancel_transfer id=%d", xfer_id,
        )
        return _stale_transfer_response(xfer_id)
    except NotFoundError:
        # Archived since the popup was drawn: the row is kept, marked deleted, so
        # the read above finds it and the service does not.
        db.session.rollback()
        return not_found(TRANSFER_NO_LONGER_EXISTS_MSG)
    except ShekelValidationError as exc:
        # Same previously-uncaught state-machine rejection as
        # :func:`mark_done` -- e.g. cancelling a settled transfer from
        # a stale surface crashed as a 500; now a designed 400.
        return _error_transfer_response(xfer_id, str(exc))
    except IntegrityError:
        return _error_transfer_response(xfer_id, INVALID_REFERENCE_MSG)
    logger.info("user_id=%d cancelled transfer %d", current_user.id, xfer_id)

    # A grid leg's cell re-renders with gridRefresh; the
    # transfer-management page renders the transfer cell with
    # balanceChanged (matches the transaction route pattern for status
    # changes).
    pressed = _what_was_pressed(xfer)
    return _render_post_mutation_cell(
        xfer, pressed, receipt_of(xfer, before, pressed.fragment.standing),
        leg_trigger="gridRefresh", cell_trigger="balanceChanged",
    )


def _refused(xfer_id, exc, *, from_popup: bool):
    """Answer a press a service refused, on the surface the press came from.

    The transfer Save's call of the one decision
    (:func:`app.routes._refused_press.answer_refused_press`): a popover out
    of date is redrawn (ruling **R-CC128**), one that lacks what an account's opening
    balance had is told so with what was typed still in it, and every other refusal is the
    designed 400 fragment of the cell or card the press targeted.

    Args:
        xfer_id: The transfer the press named.
        exc: What the service raised.
        from_popup: Whether the press came from the popover, which its form says.

    Returns:
        A Flask response tuple.
    """
    if isinstance(exc, transfer_service.OpeningUnanswered) and from_popup:
        return ask_in_the_popup(xfer_id, exc)
    return answer_refused_press(
        exc, from_popup=from_popup,
        redraw=lambda _facts: redraw_full_edit(xfer_id, exc),
        refuse=lambda: _error_transfer_response(xfer_id, str(exc)),
        gone_says=TRANSFER_NO_LONGER_EXISTS_MSG,
    )


def _grade_submitted_side_days(xfer, data):
    """Resolve each submitted side's day against the status the PATCH leaves.

    Ruling **R-ED**'s correction door, one box per side since plan step
    ``balance:X-bi-6-4c-3`` (ruling **R-BAL108**), each graded by the ONE
    shared rule :func:`app.services.status_seam.settle_day_for_status` so this
    door and the two transaction-side doors cannot answer differently.
    Mutates *data* in place: both schema keys always go, and a day the rule
    KEEPS for a side comes back as that side's
    :class:`~app.services.transfer_service.SideDay`, under ``side_days`` -- the
    key the service reads (it silently ignores any other).

    **Each box is graded against what THAT box was prefilled with**
    (:func:`~app.routes._render_helpers.transfer_side_boxes`, the producer the
    popover rendered it from): an untouched box is an ECHO and states nothing,
    so an untouched Save re-dates no side and relabels no basis.  A box for a
    side whose day is WORKED OUT was rendered EMPTY and is graded against
    nothing (ruling **R-BAL164**), so any day typed there -- the worked-out one
    included -- is that side's own, ``entered``.

    **Why a drop rather than a refusal on a revert** (ruling **R-EG**): both
    full-edit forms re-submit the row's whole state, and a page drawn before
    step#6229 undid a payment by its own Status box -- so a revert arrives
    carrying the days the boxes held, which the rule drops.

    Args:
        xfer: The transfer being PATCHed, for its current status (the fallback
            when the form submitted none), its legs' records and its id (for
            the error fragment).
        data: The schema-loaded payload, mutated in place.

    Returns:
        A designed 400 error-fragment response when a submitted day precedes
        the budget's schedule (ruling **R-EL**), or ``None`` when the edit may
        proceed -- the shape this handler's other gates use, so they can share
        one error exit.  A day that has not happened yet (ruling **R-EJ**) is
        the seam's refusal, raised inside the service call and answered by
        :func:`_execute_transfer_update`.
    """
    transfer_legs.preload_side_records((xfer,))
    boxes = [
        box for box in transfer_side_boxes(xfer) if box.field in data
    ]
    side_days = []
    try:
        for box in boxes:
            day = status_seam.settle_day_for_status(
                current_user.id, data.get("status_id", xfer.status_id),
                data.pop(box.field), box.prefill,
            )
            if day is not None and day != box.prefill:
                side_days.append(transfer_service.SideDay(box.account_id, day))
    except ShekelValidationError as exc:
        return _error_transfer_response(xfer.id, str(exc))
    if side_days:
        data["side_days"] = tuple(side_days)
    return None


def _stale_form_conflict(xfer, data):
    """Return the 409 conflict cell when the page that posted *data* is stale.

    ``routes/transactions/_gates._stale_form_conflict``'s twin, on the
    transfer's own ``version_id`` (commit C-18 / F-010).

    Args:
        xfer: The Transfer being edited.
        data: The schema-loaded PATCH payload; ``version_id`` is removed from it.

    Returns:
        The conflict cell as a ``(html, 409)`` tuple, or ``None`` when the
        versions agree or the request named none.
    """
    submitted_version = data.pop("version_id", None)
    if not xfer.changed_since(submitted_version):
        return None
    logger.info(
        "Stale-form conflict on update_transfer id=%d "
        "(submitted=%d, current=%d)",
        xfer.id, submitted_version, xfer.version_id,
    )
    return _stale_transfer_response(xfer.id)


def _execute_transfer_update(xfer, data, *, amount_authored, undoes):
    """Apply an inline transfer edit via the service and commit it.

    Runs ``transfer_service.update_transfer`` (which writes the transfer, and
    its sides' records where the edit reaches them) and commits, translating
    each failure mode into the HTTP response :func:`update_transfer` would
    otherwise inline: a stale-form/flush race to a 409 conflict cell, a
    missing or unowned reference to 404, and a domain validation error or
    foreign-key ``IntegrityError`` to a designed 400 error fragment.

    Args:
        xfer: The owned Transfer being edited.
        data: The loaded TransferUpdateSchema payload (``is_override`` may
            already be set by the caller for a recurring definition's moves,
            and the rendered-figure companion already removed by it).  **Mutated in
            place here**: an ``amount`` no human authored, and the due date the form
            was drawn with, are dropped below, after the caller's gates have graded
            the payload as submitted.
        amount_authored: Whether the ``amount`` in *data*, if any, is a figure a
            HUMAN typed (ruling **R-JR**).  Passed rather than re-derived
            because the fact lives in the payload the caller already consumed.
            It is what this door TRANSLATES into the service's parameter:
            an authored figure becomes an ownership the pair OWNS -- or, on a
            one-time transfer, the definition's price to restate
            (``definition_price``, **R-BAL92**) -- and an echoed one becomes
            no statement about the amount at all.
        undoes: Whether the press was a paid transfer's Undo payment, whose verb
            (``transfer_service.undo_transfer``) runs first, in the one save, so
            the fields in *data* are written to a transfer that is planned again.

    Returns:
        ``None`` on success -- the caller renders the updated cell -- or a
        Flask response tuple describing the failure.
    """
    # An UNAUTHORED figure is not forwarded, the idiom
    # ``_update._grade_submitted_figure`` already applies to an echoed
    # ``settled_amount`` one box over: a figure nobody typed carries no
    # information, so it is not an update.  It matters beyond tidiness -- an
    # ownership stating a figure CLEARS the relation that prices the row, so
    # forwarding an echo would un-derive a generated transfer on a save that
    # touched only its notes.
    #
    # Dropped HERE rather than at the caller so the two gates above still grade
    # the payload as SUBMITTED; see the caller for why that ordering is
    # load-bearing.  ``data`` is the caller's dict and this mutates it, which
    # matches ``_grade_submitted_figure``'s documented in-place contract.
    #
    # **The TRANSLATION is this door's, since ruling R-BAL11** (plan step
    # X-au-f): the service takes ONE ``amount_ownership`` where it took a
    # figure plus a claim about who authored it.  A door is exactly the layer
    # that knows the difference -- it compares what came back against what it
    # rendered -- so it says *the pair OWNS this figure* rather than handing
    # down two facts for the service to combine.  Saying NOTHING is spelled by
    # omitting the key, which is why the echo is popped rather than sent as an
    # empty ownership.
    #
    # **A ONE-TIME transfer's typed figure RESTATES its definition's price in
    # place, and the pair stays priced by it** (plan step ``balance:X-ci-1``,
    # ruling **R-BAL92**, the twin of ``one_off.restate_price``): a rule-less
    # definition's one placed transfer IS the definition, so the figure is a
    # statement about the definition and not about one occurrence among many
    # -- which is why a RECURRING transfer's typed figure detaches that row
    # (OWN, ``is_override``) and this one never does.  The door says so with
    # the figure -- ``definition_price``, an explicit act the service performs
    # (``_placed.restate_definition_price``: the version the transfer's FINAL
    # due date reads is corrected, the transfer is declared priced by the
    # definition, the flag comes off) -- rather than a ``derived_ownership``
    # beside a restate of its own, because the service both RE-PLACES the
    # date the restate reads and SETTLES the pair on the price it reads, and
    # only inside the door can the act sit between the two (**R-BAL96** as
    # amended 2026-09-21: as first built the popover restated after the
    # door, and a figure typed beside Status = Paid booked the old price on
    # both legs).  A rule-less definition that owns no price series -- a
    # derive-mode loan payment, 0 on the 2026-09-20 restore -- keeps ruling
    # **R-JM**'s arm: the pair's OWN figure at the parent, with no flag, so
    # the definition's other fields still reach it.
    #
    # **The FLAG comes off with the figure, whatever it was** -- the twin's
    # R-BAL37 heal: a one-time transfer the pre-X-ci flip detached (OWN with
    # ``is_override`` beside it, transfer 409's state) is declared the ruled
    # shape on its next typed figure, so the propagation reaches it again;
    # on a transfer never detached the write is idempotent.  A rename, a
    # move or a date edit alone leaves a detached one as it stands, exactly
    # as on the transaction side; ``X-ci-3`` re-attaches the residue nobody
    # re-priced.  The service's ``restate_in_effect`` raises ``ValueError``
    # for a definition holding no first price, which every producer of one
    # states through ``open_series``: a state the app does not write, so it is not
    # caught here, as its twin does not catch it.
    figure = data.pop("amount", None)
    # The form posts its date box on every save, so what it was drawn with is no
    # date typed.
    keep_only_a_typed_due_date(data)
    typed_on_placed = amount_authored and figure is not None and xfer.is_placed
    if typed_on_placed and template_amount_service.owns_its_amount(xfer.template):
        data["definition_price"] = figure
    elif typed_on_placed:
        data["amount_ownership"] = AmountOwnership.own(figure)
        data["is_override"] = False
    elif amount_authored and figure is not None:
        data["amount_ownership"] = AmountOwnership.own(figure)
    # The Actual box's figure is what the bank took, and the service takes it as
    # ``figure``, the way it takes each side's day as ``side_days``.  The key is
    # REPLACED for the reason ``_grade_submitted_side_days`` gives: the service
    # would silently ignore a ``settled_amount`` kwarg.  An empty box loads as
    # ``None`` and is no statement, so no key.
    actual = data.pop("settled_amount", None)
    if actual is not None:
        data["figure"] = actual
    # Taken out of the bag the service reads as keywords: it says where the press
    # came from, and nothing of the transfer.
    from_popup = data.pop("from_popup", False)
    # And this: the day a matched payment was paid has a door of its own.
    paid_on = data.pop("paid_on", None)
    # Read before the write: a failed flush expires the row, and the session
    # answers no read until it is rolled back (finding#1532).
    xfer_id = xfer.id
    try:
        with HandEdit.before(xfer):
            if undoes:
                transfer_service.undo_transfer(xfer_id, current_user.id)
            transfer_service.update_transfer(xfer_id, current_user.id, **data)
            if paid_on is not None:
                transfer_service.correct_day_paid(xfer_id, current_user.id, paid_on)
        db.session.commit()
    except StaleDataError:
        logger.info("Stale-data conflict on update_transfer id=%d", xfer_id)
        return _stale_transfer_response(xfer_id)
    except NotFoundError:
        return not_found(PICK_NO_LONGER_EXISTS_MSG)
    except ShekelValidationError as exc:
        # State-machine and domain rejections (e.g. an illegal status
        # transition from the grid transfer card) render as designed
        # fragments so the reason is visible (grid audit D2); a popover out
        # of date is redrawn (ruling **R-CC128**).
        return _refused(xfer_id, exc, from_popup=from_popup)
    except IntegrityError:
        return _error_transfer_response(xfer_id, INVALID_REFERENCE_MSG)
    logger.info("user_id=%d updated transfer %d", current_user.id, xfer_id)
    return None
