"""How a transaction door answers a press the service refused.

**Split out of :mod:`.mutations` at plan step ``credit_card:CC-5-4a-5``**,
whose popover wiring pushed that module past ``max-module-lines`` -- the
shape :mod:`._gates` took at X-au-j.  What it holds is the designed error
fragment of the cell a refused save targeted (:func:`_refused`), a refused
delete's call of the ONE decision both route packages share
(:func:`app.routes._refused_press.answer_refused_press`), with the transaction
window's redraw (:func:`~app.routes.transactions._item_window.redraw_window`),
the sentence a window's press on a deleted row is refused with
(:func:`_popup_press_on_a_gone_row`), and what its "Put on credit card" and Undo ask
for (:func:`read_asked`).
"""

from datetime import date
from functools import partial
from typing import NamedTuple

from app.exceptions import NotFoundError
from app.routes._popup_act import pressed_a_payment, take_day
from app.routes._refused_press import answer_refused_press
from app.schemas.validation import PopupAct
from app.services import status_seam
from app.routes.transactions._helpers import (
    _deleted_row_change_refusal,
    _error_transaction_response,
)
from app.routes.transactions._item_window import redraw_window
from app.utils.error_fragments import ROW_NO_LONGER_EXISTS_MSG


def _refused(txn_id, exc):
    """Answer a press a service refused with the designed error fragment of its cell.

    Args:
        txn_id: The row the press named.
        exc: What the service raised.

    Returns:
        A Flask response tuple: the 404 for a "Paid from" account that is not the
        row owner's (plan step ``credit_card:CC-5-3``), else a 400.
    """
    return _error_transaction_response(
        txn_id, str(exc), status=404 if isinstance(exc, NotFoundError) else 400,
    )


def _refused_delete(txn_id, exc, *, from_popup: bool):
    """Answer a delete a service refused, on the surface the press came from.

    A popover whose question counted other purchases than the row holds now is drawn
    again (rulings **R-CC128** / **R-CC131**), and every other refusal is
    :func:`_refused`'s.

    Args:
        txn_id: The row the press named.
        exc: What the service raised.
        from_popup: Whether the press came from the popover's own question.

    Returns:
        A Flask response tuple.
    """
    return answer_refused_press(
        exc, from_popup=from_popup,
        redraw=partial(redraw_window, txn_id),
        refuse=lambda: _refused(txn_id, exc),
        gone_says=ROW_NO_LONGER_EXISTS_MSG,
    )


def _popup_press_on_a_gone_row(gone):
    """Return the sentence a popup's press on a hidden row is refused with.

    *"Each button names what it tried to do"* (ruling **R-CC105**), and since
    step#5160 the popup's Save, Paid, Credit and Undo are one door: Paid's
    sentence is Mark Paid's own, and Credit's too, being a payment on the card;
    Save's is :func:`._helpers._deleted_row_change_refusal`, and Undo's too,
    which records no payment.

    Args:
        gone: The :class:`~app.utils.hidden_row.HiddenRow`.

    Returns:
        The refusal, naming the row.
    """
    if pressed_a_payment():
        return status_seam.deleted_row_payment_refusal(gone)
    return _deleted_row_change_refusal(gone)


class CreditPress(NamedTuple):
    """What "Put on credit card" says beside the boxes every button saves.

    Attributes:
        card_account_id: The card picked, or ``None`` where the window drew no
            picker (one card) or none was picked.
        day: The day typed for the payment, or ``None`` where nobody typed one,
            which puts the bill on the card on the day it had of its own as the window
            was drawn (``transaction_service.credit_day``).
    """

    card_account_id: int | None
    day: date | None


class Asked(NamedTuple):
    """What a window's button asks for beside saving its boxes, for the save to do.

    Paid and Received are not here: each is a status, and the payload names it
    (:func:`app.routes._popup_act.take_act`).

    Attributes:
        undoes: Whether it is a paid row's Undo or Reopen.
        credit: What "Put on credit card" asks for, or ``None`` for any other button.
        day: The day typed for the payment another button records, or ``None``
            (:func:`._gates._place_the_day_moved`).
    """

    undoes: bool
    credit: CreditPress | None
    day: date | None


def read_asked(data: dict, act: PopupAct | None) -> Asked:
    """Return what the pressed button asks the save for, taking its boxes out of *data*.

    Every press of the form posts the day and the card (step#5160).  The card says which
    one "Put on credit card" uses, so any other button drops it.

    **On that button two boxes the others read are dropped instead.**  Status, because
    the button outranks it, as Paid does; and the account a payment comes from, because
    the button names its own and the picker posts the row's whether it was touched or not.

    Args:
        data: The schema-loaded payload, the act already taken out
            (:func:`app.routes._popup_act.take_act`).  Changed in place.
        act: The act the button named, or ``None`` for Save and Move.
    """
    card_account_id = data.pop("credit_card_account_id", None)
    day = take_day(data)
    if act is not PopupAct.CREDIT:
        return Asked(undoes=act is PopupAct.UNDO, credit=None, day=day)
    data.pop("status_id", None)
    data.pop("tender_account_id", None)
    return Asked(
        undoes=False, credit=CreditPress(card_account_id=card_account_id, day=day), day=None,
    )
