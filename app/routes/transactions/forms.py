"""
Shekel Budget App -- Transaction route package: read-only HTMX partials.

The GET routes that return display / edit / create form fragments for the
grid: the display cell, the quick edit, an item's window (:mod:`._item_window`)
and an empty cell with the small box it opens.  None of these mutate state.
"""

from flask import render_template, request
from flask.typing import ResponseReturnValue

from app.models.account import Account
from app.models.transaction_template import TransactionTemplate
from app.utils.auth_helpers import require_owner
from app.utils.digit_strings import integer_arg
from app.routes._grid_cells import render_transaction_cell
from app.routes._render_helpers import fragment_basis, fragment_pass
from app.routes.transactions._bp import transactions_bp
from app.routes.transactions._box_window import render_box
from app.routes.transactions._helpers import (
    _get_owned_transaction,
    _resolve_owned_fks,
    _resolve_owned_period,
)
from app.routes.transactions._item_window import own_budget, render_window


@transactions_bp.route("/transactions/<int:txn_id>/cell", methods=["GET"])
@require_owner
def get_cell(txn_id):
    """HTMX partial: return the display-mode cell content for a transaction."""
    txn = _get_owned_transaction(txn_id)
    if txn is None:
        return "Not found", 404
    return render_transaction_cell(txn)


@transactions_bp.route("/transactions/<int:txn_id>/quick-edit", methods=["GET"])
@require_owner
def get_quick_edit(txn_id):
    """HTMX partial: return the minimal inline amount input."""
    txn = _get_owned_transaction(txn_id)
    if txn is None:
        return "Not found", 404
    own = own_budget(txn, fragment_basis(txn))
    return render_template(
        "grid/_transaction_quick_edit.html",
        txn=txn,
        # What the row's OWN figure is NOW, which is what the field must be
        # primed with (plan step X-au-c2b; its own rather than its total since
        # plan step balance:X-ax, :class:`OwnBudget`).  It read
        # ``txn.estimated_amount``, the COLUMN: on a derived row that is
        # empty, so the field would open BLANK and a save would book whatever
        # the user typed over a figure they never saw.  Priming it with the
        # resolved figure also makes the save honest -- typing the same number
        # back is a no-op, where accepting a blank would not be.
        #
        # A MAP the template indexes, not the scalar this first published: an
        # adversarial review measured that a missing scalar renders
        # ``value=""`` in SILENCE while a missing map raises, and these two
        # forms are the surfaces where an empty figure is POSTED BACK.  A
        # fallback that ships a blank into a save is the shape this whole step
        # exists to delete, so it may not survive on the edit doors.
        own_budgets=own.own,
        carried_in=own.carried,
    )


@transactions_bp.route("/transactions/<int:txn_id>/full-edit", methods=["GET"])
@require_owner
def get_full_edit(txn_id):
    """HTMX partial: return the window an amount on the grid opens.

    A transfer's window is the TRANSFER's door (``transfers.get_full_edit``)
    since leaf ``X-bi-6-1``: the grid draws a transfer as a leg read off its
    parent and the leg's cell asks that door with its ``leg_account_id``.
    This door answered the transfer form for a SHADOW row until then; a
    shadow is no row this blueprint admits now
    (:func:`~app.routes.transactions._helpers._get_owned_transaction`).
    """
    txn = _get_owned_transaction(txn_id)
    if txn is None:
        return "Not found", 404
    return render_window(txn)


@transactions_bp.route("/transactions/<int:txn_id>/box", methods=["GET"])
@require_owner
def get_box(txn_id):
    """HTMX partial: return the window a box of several opens, which lists what is in it.

    The box *txn_id* is in, in the paycheck of the cell pressed (ruling#7985).  Any plan in
    it names it: the cell sends the one it is drawn by, and a purchase's own window its own.
    """
    txn = _get_owned_transaction(txn_id)
    if txn is None:
        return "Not found", 404
    return render_box(txn, fragment_pass(txn))


# ---- an empty cell ---------------------------------------------------
#
# Blank, or the small box a press opens in it: both are drawn for one row of the grid in one
# paycheck, so they resolve it through one function.


def _empty_cell_asked() -> tuple[dict[str, object] | None, ResponseReturnValue | None]:
    """Return what the empty cell this request's query names is drawn from.

    The row's item, the column's paycheck and the account the page shows, each the requester's:
    one that is not there and one of another owner's get the same 404 (the security response
    rule), the paycheck by being absent from their own calendar.

    Returns:
        ``(context, None)``, or ``(None, response)`` where one of the three is not theirs.
    """
    objs, err = _resolve_owned_fks([
        (TransactionTemplate, request.args.get("item_id", type=integer_arg), "Not found"),
        (Account, request.args.get("account_id", type=integer_arg), "Not found"),
    ])
    if err is not None:
        return None, err
    period, err = _resolve_owned_period(
        request.args.get("period_id", type=integer_arg), "Not found",
    )
    if err is not None:
        return None, err
    return {
        "item": objs[TransactionTemplate],
        "period_id": period.period_id,
        "account_id": objs[Account].id,
    }, None


@transactions_bp.route("/transactions/new/quick", methods=["GET"])
@require_owner
def get_quick_create():
    """HTMX partial: the small box that adds to an empty cell's row.

    Query params: item_id, period_id, account_id.
    """
    cell, err = _empty_cell_asked()
    if err is not None:
        return err
    return render_template("grid/_transaction_quick_create.html", **cell)


@transactions_bp.route("/transactions/empty-cell", methods=["GET"])
@require_owner
def get_empty_cell():
    """HTMX partial: the blank cell, which takes the small box's place when it is left.

    Query params: item_id, period_id, account_id.
    """
    cell, err = _empty_cell_asked()
    if err is not None:
        return err
    return render_template("grid/_transaction_empty_cell.html", **cell)
