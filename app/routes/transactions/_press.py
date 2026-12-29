"""How a transaction door answers a press the service refused.

**Split out of :mod:`.mutations` at plan step ``credit_card:CC-5-4a-5``**,
whose popover wiring pushed that module past ``max-module-lines`` -- the
shape :mod:`._gates` took at X-au-j.  What it holds is the designed error
fragment of the cell a refused save targeted (:func:`_refused`), a refused
delete's call of the ONE decision both route packages share
(:func:`app.routes._refused_press.answer_refused_press`), with the transaction
popover's redraw (:func:`~app.routes.transactions.forms.redraw_full_edit`),
the sentence a popup press on a deleted row is refused with
(:func:`_popup_press_on_a_gone_row`), and what the popup's Credit and Undo ask
for (:func:`read_asked`).
"""

from datetime import date
from functools import partial
from typing import NamedTuple

from app.exceptions import NotFoundError
from app.routes._popup_act import pressed_a_payment
from app.routes._refused_press import answer_refused_press
from app.schemas.validation import PopupAct
from app.services import status_seam
from app.routes.transactions._helpers import (
    _deleted_row_change_refusal,
    _error_transaction_response,
)
from app.routes.transactions.forms import redraw_full_edit
from app.utils.error_fragments import ROW_NO_LONGER_EXISTS_MSG
from app.utils.rendered_figure import as_rendered_field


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
        redraw=partial(redraw_full_edit, txn_id),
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
    """What the popup's Credit says beside the boxes every button saves.

    Attributes:
        card_account_id: The card picked, or ``None`` where the popup drew no
            picker (one card) or none was picked.
        day: The day shown in its "Money moved on" box, or ``None`` when the
            box was emptied.
    """

    card_account_id: int | None
    day: date | None


class Asked(NamedTuple):
    """What a popup's button asks for beside saving its boxes, for the save to do.

    Paid and Received are not here: each is a status, and the payload names it
    (:func:`app.routes._popup_act.take_act`).

    Attributes:
        undoes: Whether it is a paid row's Undo payment, Undo deposit or Reopen.
        credit: What Credit asks for, or ``None`` for any other button.
    """

    undoes: bool
    credit: CreditPress | None


def read_asked(data: dict, act: PopupAct | None) -> Asked:
    """Return what the pressed button asks the save for, taking its boxes out of *data*.

    Args:
        data: The schema-loaded payload, the act already taken out
            (:func:`app.routes._popup_act.take_act`).  Changed in place.
        act: The act the button named, or ``None`` for Save.

    Returns:
        The :class:`Asked`, both of whose answers are "no" for Save and Paid.
    """
    return Asked(undoes=act is PopupAct.UNDO, credit=take_credit(data, act))


def take_credit(data: dict, act: PopupAct | None) -> CreditPress | None:
    """Take the two boxes beside Credit out of a popup's payload.

    Every press of the form posts them (step#5160).  Credit reads both.  On any
    other act:

    * **the day is dropped unless somebody CHANGED it.**  Untouched it is the
      bill's due date, which says nothing about a payment from checking.  The
      popup posts the day it drew beside the box's, and the two are compared
      (ruling **R-JR**): the bill's day worked out again here would read a
      popup left open past midnight as changed.  A changed one stays in *data*
      for :func:`._gates._place_a_day_changed_beside_credit`, which knows
      whether the save records a payment;
    * **the card is dropped**: it says which card Credit puts the row on, and
      Credit asks again.

    **On Credit, two boxes the others read are dropped instead.**  Status,
    because the button outranks it, as Paid does; and "Paid from", because
    Credit names its own account and the picker posts the row's whether it was
    touched or not.

    Args:
        data: The schema-loaded payload, the act already taken out
            (:func:`app.routes._popup_act.take_act`).  Changed in place.
        act: The act the button named, or ``None`` for Save.

    Returns:
        The :class:`CreditPress`, or ``None`` for any other button, which
        leaves a changed day in *data* under ``credit_on``.
    """
    card_account_id = data.pop("credit_card_account_id", None)
    drawn = data.pop(as_rendered_field("credit_on"), None)
    if act is not PopupAct.CREDIT:
        if data.get("credit_on") == drawn:
            data.pop("credit_on", None)
        return None
    data.pop("status_id", None)
    data.pop("tender_account_id", None)
    return CreditPress(
        card_account_id=card_account_id, day=data.pop("credit_on", None),
    )
