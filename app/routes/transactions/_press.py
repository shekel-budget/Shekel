"""What a transaction door's press declares, and how its refusal is answered.

**Split out of :mod:`.mutations` at plan step ``credit_card:CC-5-4a-5``**,
whose popover wiring pushed that module past ``max-module-lines`` -- the
shape :mod:`._gates` took at X-au-j.  What it holds is the transaction
package's call of the ONE decision both route packages share
(:func:`app.routes._refused_press.answer_refused_press`): only what differs
here is spelled here -- the transaction popover's redraw
(:func:`~app.routes.transactions.forms.redraw_full_edit`) and the designed
error fragment of the cell the press targeted
(:func:`~app.routes.transactions._helpers._error_transaction_response`) --
and Mark Paid's declaration, the one door a companion presses
(:func:`_mark_paid_shown`), the sentence a popup press on a deleted row
is refused with (:func:`_popup_press_on_a_gone_row`), and what the popup's
Credit asks for (:func:`take_credit`).
"""

from datetime import date
from functools import partial
from typing import NamedTuple

from flask_login import current_user

from app.exceptions import NotFoundError
from app.routes._popup_act import pressed_a_payment
from app.routes._refused_press import answer_refused_press
from app.routes._shown_lines import Posted
from app.schemas.validation import PopupAct
from app.services import status_seam
from app.services.match_press import MARK_PAID, OwnerOnly, Silent
from app.routes.transactions._helpers import (
    _deleted_row_change_refusal,
    _error_transaction_response,
)
from app.routes.transactions.forms import redraw_full_edit
from app.utils.rendered_figure import as_rendered_field


def _refused(txn_id, exc, posted: Posted):
    """Answer a press a service refused, on the surface the press came from.

    The popover's doors' call of the one decision
    (:func:`app.routes._refused_press.answer_refused_press`): a popover out
    of date is redrawn (ruling **R-CC128**), and every other refusal is the
    designed error fragment it always was -- the 404 for a "Paid from"
    account that is not the row owner's (plan step ``credit_card:CC-5-3``),
    else a 400.

    Args:
        txn_id: The row the press named.
        exc: What the service raised.
        posted: What the request said about its page.

    Returns:
        A Flask response tuple.
    """
    return answer_refused_press(
        exc, posted,
        redraw=partial(redraw_full_edit, txn_id),
        refuse=lambda: _error_transaction_response(
            txn_id, str(exc),
            status=404 if isinstance(exc, NotFoundError) else 400,
        ),
    )


def _popup_press_on_a_gone_row(gone):
    """Return the sentence a popup's press on a hidden row is refused with.

    *"Each button names what it tried to do"* (ruling **R-CC105**), and since
    step#5160 the popup's Save, Paid and Credit are one door: Paid's sentence is
    Mark Paid's own, and Credit's too, being a payment on the card; Save's is
    :func:`._helpers._deleted_row_change_refusal`.

    Args:
        gone: The :class:`~app.utils.hidden_row.HiddenRow`.

    Returns:
        The refusal, naming the row.
    """
    if pressed_a_payment():
        return status_seam.deleted_row_payment_refusal(gone)
    return _deleted_row_change_refusal(gone)


def _mark_paid_shown(txn) -> Silent | OwnerOnly:
    """Return what a Mark Paid press declares about the bank lines it frees.

    Two one-clicks reach the door, and no page names a line beside either.  The
    OWNER's -- the grid's cell and its phone card -- withdraws silently (ruling
    **R-CC56**); a COMPANION's (ruling **R-CC11**: a companion settles the
    owner's row) may free no line at all, refused with its own sentence when it
    would (ruling **R-CC130**, developer 2026-10-04, "Companion refuses").  Who
    pressed is the request's, so it is read here; what a press that frees a
    line it may not means is the removal act's
    (:class:`~app.services.match_press.OwnerOnly`).  The popover's Paid, which
    names its lines, is the PATCH door's since step#5160.

    Args:
        txn: The row pressed, on a request the door has already admitted.

    Returns:
        :data:`~app.services.match_press.MARK_PAID`, or the companion's
        :class:`~app.services.match_press.OwnerOnly`.
    """
    if txn.user_id == current_user.id:
        return MARK_PAID
    act = "received" if txn.is_income else "paid"
    return OwnerOnly(
        refusal=(
            f"{txn.name} is matched to a line on the bank statement, so "
            f"only the account owner can mark it {act}."
        ),
    )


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
