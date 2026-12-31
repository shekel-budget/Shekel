"""
Shekel Budget App -- The short message after a press on a grid item, and where it is shown

What it says and whether one press takes it back are
:mod:`app.services.item_receipt`'s.  This puts it in front of the owner: beside the changed
cell where the page stays, and kept for the next page where the press has this one load again,
which most do (step#7758's Decision).  ``templates/_act_said.html`` draws both.

**Its Undo is a press of the door the item's window posts to**, with the version the act left,
so an item changed since is refused; and it stands in no cell and no window, so a refusal of it
is said among the page's own messages (:func:`~app.routes._refused_press
.said_where_it_was_pressed`).
"""

from flask import render_template, url_for
from flask.typing import ResponseReturnValue

from app import ref_cache
from app.enums import StatusEnum
from app.models.transaction import Transaction
from app.models.transfer import Transfer
from app.schemas.validation import PopupAct
from app.services.item_receipt import Receipt, TakenBackBy, WayBack
from app.utils.next_page import keep_for_the_next_page

#: The event on which ``static/js/app.js`` loads the page again.
_PAGE_LOADS = "gridRefresh"


def say_what_was_done(
    body: str, trigger: str, receipt: Receipt, item: Transaction | Transfer | None = None,
) -> ResponseReturnValue:
    """Answer a press that went through, with the message that says what it did.

    Args:
        body: The changed cells, or the row of a phone.
        trigger: The event the page is told of: whether it loads again or draws its figures
            again.
        receipt: What the press did.
        item: The row or transfer after the press, or ``None`` where it is gone.

    Returns:
        A Flask ``(html, status, headers)`` response tuple.
    """
    said = {
        "says": receipt.says,
        "undo": None if receipt.way_back is None else _undo_press(item, receipt.way_back),
    }
    if trigger == _PAGE_LOADS:
        keep_for_the_next_page(said)
    else:
        body += render_template("_act_said_beside.html", said=said)
    return body, 200, {"HX-Trigger": trigger}


def _undo_press(item: Transaction | Transfer, back: WayBack) -> dict[str, object]:
    """Return the door a message's Undo posts to and what it sends.

    Args:
        item: The row or transfer, as the act left it.
        back: Which press takes the act back.
    """
    if back.by is TakenBackBy.UNDO:
        asks = {"act": PopupAct.UNDO.value}
    elif back.by is TakenBackBy.PUT_BACK:
        asks = {"status_id": ref_cache.status_id(StatusEnum.PROJECTED)}
    else:
        asks = {"move_to": back.paycheck_id}
    if isinstance(item, Transfer):
        url = url_for("transfers.update_transfer", xfer_id=item.id)
    else:
        url = url_for("transactions.update_transaction", txn_id=item.id)
    return {"url": url, "sends": {**asks, "version_id": item.version_id}}
