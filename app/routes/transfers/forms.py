"""
Shekel Budget App -- Transfer route package: grid-cell GET partials.

Read-only HTMX partials that return a transfer's grid cell in display,
quick-edit, or full-edit mode.  Every URL and endpoint name is preserved
verbatim from the pre-split ``app/routes/transfers.py``.
"""

import json

from flask import render_template, request
from flask_login import current_user

from app.extensions import db
from app.models.ref import Status
from app.services import (
    category_service,
    pay_period_service,
    planned_rows_books,
    transfer_legs,
    transfer_service,
)
from app.services.balance_at import BalanceContext
from app.services.card_today import date_left_by_a_move
from app.services.pay_calendar import FiledRow
from app.services.state_machine import allowed_transitions
from app.utils.auth_helpers import require_owner
from app.utils.balance_predicates import is_cancelled, is_projected
from app.utils.dates import display_today
from app.routes._paid_panel import transfer_undo
from app.routes._period_options import period_move_options
from app.routes._refused_press import (
    POPUP_REFUSAL_PLACE,
    POPUP_REFUSAL_SWAP,
    RedrawnCard,
    not_found,
)
from app.routes._render_helpers import (
    paycheck_shown,
    render_transfer_cell,
    transfer_budgets,
    transfer_settled_amount,
    transfer_side_boxes,
)
from app.routes.transfers._bp import transfers_bp
from app.routes.transfers._goal_boxes import popup_boxes
from app.routes.transfers._helpers import _get_owned_transfer, _transfer_as_stored
from app.utils.digit_strings import parse_row_id
from app.utils.error_fragments import TRANSFER_NO_LONGER_EXISTS_MSG, designed_error

#: The query argument that opens the popup on the question Paid waits for.
PAID_WAITS = "paid_waits"


@transfers_bp.route("/transfers/cell/<int:xfer_id>", methods=["GET"])
@require_owner
def get_cell(xfer_id):
    """HTMX partial: return the display-mode cell for a transfer."""
    xfer = _get_owned_transfer(xfer_id)
    if xfer is None:
        return "Not found", 404
    return render_transfer_cell(xfer)


@transfers_bp.route("/transfers/quick-edit/<int:xfer_id>", methods=["GET"])
@require_owner
def get_quick_edit(xfer_id):
    """HTMX partial: return the inline amount edit form for a transfer."""
    xfer = _get_owned_transfer(xfer_id)
    if xfer is None:
        return "Not found", 404
    return render_template(
        "transfers/_transfer_quick_edit.html",
        xfer=xfer, budgets=transfer_budgets(xfer),
    )


@transfers_bp.route("/transfers/<int:xfer_id>/full-edit", methods=["GET"])
@require_owner
def get_full_edit(xfer_id):
    """HTMX partial: return the full edit popover form for a transfer.

    **Reached from two surfaces, and the form says which** (leaf
    ``X-bi-6-1``, ruling **R-BAL87**): the transfers page, and a transfer
    LEG's grid cell, which asks with ``?leg_account_id=<the account the leg
    is on>`` so the popover's form and quick buttons target that cell and
    post the id back for the leg's re-render.  Until this leaf the grid
    reached the same popover through ``transactions.get_full_edit`` on the
    SHADOW row, which returned this template with ``source_txn_id``; the leg
    has no row, so the cell asks the transfer's own door.  Whether the card
    may be drawn at all is :func:`_drawable_card`'s, which its redraw asks too.

    **A press of Paid that had to ask opens it with ``?paid_waits``**
    (:func:`open_the_question`), saying so where the question still stands.
    """
    card = _drawable_card(
        xfer_id, parse_row_id(request.args.get("leg_account_id")),
    )
    if card is None:
        return "Not found", 404
    waits = transfer_service.AskedBeforePaid() if PAID_WAITS in request.args else None
    return render_full_edit(*card, refusal=waits)


def open_the_question(xfer_id):
    """Answer a one-click Paid that must first be told if a balance holds the payment.

    Nothing on the page is replaced: the ``askBeforePaid`` event reaches the button
    pressed, and ``static/js/grid_edit.js`` opens the transfer's popup from it, the one
    :func:`get_full_edit` draws for :data:`PAID_WAITS`.

    Args:
        xfer_id: The transfer the press named, not marked paid.

    Returns:
        A designed 400 that swaps nothing and carries the event.
    """
    body, status, headers = designed_error("", 400, reswap="none")
    asked = {
        "xferId": xfer_id,
        "legAccountId": parse_row_id(request.form.get("leg_account_id")),
    }
    headers["HX-Trigger"] = json.dumps({"askBeforePaid": asked})
    return body, status, headers


def _drawable_card(xfer_id, leg_account_id):
    """Return the transfer and leg a full-edit card is drawn for, or ``None``.

    **ONE rule for the popover's GET and its REDRAW** (ruling **R-CC128**;
    review finding L8: the redraw fell back to the transfers page's
    ``#xfer-cell-`` target, absent on the grid, for the stale leg the GET
    refuses).  Two states have no card:

    * a transfer that is not the requester's, is missing, or was hidden by its item's
      archive -- one "not found" (:func:`~app.routes.transfers._helpers._get_owned_transfer`);
    * a ``leg_account_id`` that is neither endpoint, which names a leg that
      does not exist (a stale page whose transfer was re-pointed meanwhile).

    Args:
        xfer_id: The transfer the request named.
        leg_account_id: The account of the grid leg the card is for, as the
            request carried it, or ``None`` for the transfers page.

    Returns:
        ``(transfer, leg_account_id)`` -- :func:`render_full_edit`'s first two
        arguments -- or ``None`` when there is no card to draw.
    """
    xfer = _get_owned_transfer(xfer_id)
    if xfer is None:
        return None
    if leg_account_id is not None and leg_account_id not in (
        xfer.from_account_id, xfer.to_account_id,
    ):
        return None
    return xfer, leg_account_id


def render_full_edit(xfer, leg_account_id, *, refusal):
    """Render the transfer full-edit popover from the pair's current state.

    **ONE render for the popover's GET and for its REDRAW** (plan step
    ``credit_card:CC-5-4a-5``, ruling **R-CC128**, developer 2026-10-04,
    "Redraw all"): a Save or Paid refused as out of date
    answers with this same card, drawn from what is true now, the refusal
    above it -- the transaction popover's
    (:func:`app.routes.transactions.forms.render_full_edit`) twin over the
    one decision both share (:mod:`app.routes._refused_press`).

    Args:
        xfer: The live transfer, owner-established by the caller.
        leg_account_id: The account of the grid leg the popover was opened
            from, validated as one of the transfer's endpoints, or ``None``
            for the transfers page.
        refusal: What refused the press a redraw answers
            (:class:`~app.exceptions.PageOutOfDate`), else ``None``.

    Returns:
        The rendered ``transfers/_transfer_full_edit.html``.
    """
    statuses = db.session.query(Status).all()
    # Its own category too when that is archived: the browser posts "None" for a
    # category the list lacks, and every button of the popup saves the list.
    categories = category_service.list_categories_for_edit(
        current_user.id, xfer.category,
    )
    # Current + future periods power the in-popover period-move selector,
    # always including the transfer's own period so a transfer sitting in
    # a past period stays selected.  The service re-validates ownership of
    # the submitted id and moves the transfer; both legs read its period.
    ctx = BalanceContext.build(current_user.id)
    calendar = ctx.calendar()
    periods = period_move_options(calendar, xfer.pay_period_id)
    question = transfer_service.balance_question(xfer, ctx)
    # The sides' records, loaded ONCE for their readers below -- what an opening
    # balance is asked, the two day boxes and what an undo takes away (ledger row
    # **BAL-530**: two readers each loaded them) -- into the transfer's own lists,
    # which each side's record is read off (**ruling#1984**).  The figures read none
    # since plan step ``balance:X-bi-6-4d-2``: both are the transfer's.
    transfer_legs.preload_side_records((xfer,))
    # What each account was opened with, by account (step#7251).
    openings = {
        one.account.id: one for one in transfer_service.opening_questions(xfer, calendar)
    }
    # Paid was pressed and waits on an answer (ruling#6698), unless it was given
    # since, on another page.
    paid_waits = isinstance(refusal, transfer_service.AskedBeforePaid)
    if paid_waits and (question is None or not question.holds_paid):
        refusal = _waiting_on_openings(xfer, openings.values())
        paid_waits = refusal is not None
    # What the pair RECORDED and what a re-settle would RE-BOOK (plan step
    # X-au-c3), through the one helper, so the popover opened from the
    # transfers page and the one opened from a grid leg's cell cannot show
    # different figures for the same transfer.
    return render_template(
        "transfers/_transfer_full_edit.html",
        card_id=full_edit_dom_id(xfer.id),
        # A date a move left on a card opens its box (ruling#2991).
        date_left_by_a_move=date_left_by_a_move(xfer, calendar),
        # Its own words where the question below is what was wrong; the page's
        # being out of date otherwise.
        refusal=refusal,
        answer_refused=isinstance(refusal, transfer_service.AnswerRefused),
        paid_waits=paid_waits,
        openings=openings,
        # What a paid transfer's popover says of undoing it (step#6229), with the bank
        # line each side is matched to, which locks the amount, that side's day and the
        # undo (ruling#7314, ruling#7558), and ``None`` for one that is not paid, whose
        # body is the planned one.
        undo=transfer_undo(xfer, ctx),
        # Why a cancelled one may not be planned again, or ``None``: the
        # transaction card's rule (ruling#6686).
        set_back_refusal=(
            planned_rows_books.revert_refusal(xfer)
            if is_cancelled(xfer) else None
        ),
        # Its own paycheck, named on a paid or a cancelled one's context line.
        period=calendar.require_period(FiledRow.for_row(xfer)),
        xfer=xfer, statuses=statuses, categories=categories, periods=periods,
        # What picking each paycheck does to a card's payoff row, which a move
        # cancels (ruling#4910): empty for every other transfer.
        payoff_moves=transfer_service.payoff_moves(xfer, periods, ctx),
        leg_account_id=leg_account_id,
        # The paycheck whose cell opened it, so its Save lands there; the
        # transfers page draws no paycheck's cell.
        shown_in=(
            None if leg_account_id is None
            else paycheck_shown(transfer_legs.leg_of(xfer, leg_account_id), ctx)
        ),
        budgets=transfer_budgets(xfer),
        # Whether the card's typed balance already includes this payment
        # (ruling#5127, ruling#6698), and the day it is planned for, which names it
        # where the balance is lower than the records come to (step#7183).
        balance_question=question,
        dated=transfer_service.dated_from(xfer),
        # And, under a Yes, whether the paying account's bank had taken it by the last
        # balance typed for that account (ruling#6763).
        paying_question=(
            None if question is None else transfer_service.paying_question(xfer)
        ),
        settled=transfer_settled_amount(xfer, current_user.id),
        # One date box per side (ruling **R-BAL108**), each prefilled with
        # its side's OWN day or left empty for a side borrowing the other's
        # (ruling **R-BAL164**) -- the same producer the PATCH grades by.
        side_boxes=transfer_side_boxes(xfer),
        # Which goals of each account it is for, where the account has more than one
        # (step#7072).
        goal_boxes=popup_boxes(xfer),
        # The settle-day corrections' bounds -- ``max`` from ruling R-EJ,
        # ``min`` from ruling R-EL.  The USER's today via ``display_today()``,
        # never the process's UTC day: the input must not refuse a day
        # ``status_seam.reject_future_settle_day`` accepts.  The floor calls the
        # SAME function ``reject_settle_day_before_the_schedule`` refuses below,
        # so the browser bound and the server bound cannot drift.
        today=display_today(),
        settle_day_min=pay_period_service.earliest_recordable_day(
            current_user.id,
        ),
        # Pre-hint (grid audit D2): the status dropdown disables
        # transitions the state machine would reject.
        allowed_status_ids=allowed_transitions(xfer),
    )


def _waiting_on_openings(xfer, questions):
    """Return why Paid waits on what an account was opened with, or ``None``.

    Args:
        xfer: The transfer.
        questions: What its popup says or asks of its accounts' openings.

    Returns:
        The :class:`~app.services.transfer_service.OpeningUnanswered`; ``None`` where each is
        answered, or the transfer is marked Paid already.
    """
    waiting = [one for one in questions if one.waits]
    if not waiting or not is_projected(xfer):
        return None
    return transfer_service.OpeningUnanswered(waiting)


def ask_in_the_popup(xfer_id, refusal):
    """Answer a popup's save that lacks what an account's opening balance had.

    Said at the popup's top, with everything typed in it still there, and beside it each
    question it was not drawn with: a date typed with Paid can put the transfer by the day the
    account opened.  :func:`redraw_full_edit` would draw the date stored.

    Args:
        xfer_id: The transfer the press named.
        refusal: The :class:`~app.services.transfer_service.OpeningUnanswered`.

    Returns:
        A designed 400, or "not found".
    """
    xfer = _transfer_as_stored(xfer_id)
    if xfer is None:
        return not_found(TRANSFER_NO_LONGER_EXISTS_MSG)
    drawn = {
        one.balance_id for one in transfer_service.opening_questions(
            xfer, BalanceContext.build(current_user.id).calendar(),
        )
    }
    return designed_error(
        render_template(
            "transfers/_openings_unanswered.html", xfer=xfer, refusal=refusal,
            raised=[one for one in refusal.questions if one.balance_id not in drawn],
        ),
        400, retarget=POPUP_REFUSAL_PLACE, reswap=POPUP_REFUSAL_SWAP,
    )


def full_edit_dom_id(xfer_id):
    """Return the ``id`` of a transfer's full-edit card -- what a redraw replaces.

    Args:
        xfer_id: The transfer's id.

    Returns:
        The DOM id, spelled once for the card's root and its redraw.
    """
    return f"xfer-full-edit-{xfer_id}"


def redraw_full_edit(xfer_id, refusal):
    """Re-read a transfer after a refused press and draw its card again (ruling **R-CC128**).

    The transfer popover's half of
    :func:`app.routes._refused_press.answer_refused_press`, which has rolled
    the press back before calling this.  The popover posts its leg's account
    with every press (``leg_account_id``), so the card is redrawn for the
    same surface it was opened from -- or not at all, by the GET's own rule
    (:func:`_drawable_card`).

    Args:
        xfer_id: The transfer the press named.
        refusal: The :class:`~app.exceptions.PageOutOfDate` drawn above the card.

    Returns:
        The :class:`~app.routes._refused_press.RedrawnCard`, or ``None`` where
        :func:`get_full_edit` answers "not found".
    """
    card = _drawable_card(
        xfer_id, parse_row_id(request.form.get("leg_account_id")),
    )
    if card is None:
        return None
    return RedrawnCard(
        full_edit_dom_id(xfer_id), render_full_edit(*card, refusal=refusal),
    )
