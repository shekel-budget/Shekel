"""What a transaction door's press declares, and how its refusal is answered.

**Split out of :mod:`.mutations` at plan step ``credit_card:CC-5-4a-5``**,
whose popover wiring pushed that module past ``max-module-lines`` -- the
shape :mod:`._gates` took at X-au-j.  What it holds is the transaction
package's call of the ONE decision both route packages share
(:func:`app.routes._refused_press.answer_refused_press`): only what differs
here is spelled here -- the transaction popover's redraw
(:func:`~app.routes.transactions.forms.redraw_full_edit`) and the designed
error fragment of the cell or card the press targeted
(:func:`~app.routes.transactions._helpers._error_transaction_response`) --
and Mark Paid's declaration, the one door a companion presses
(:func:`_mark_paid_posted`), the sentence a popup press on a deleted row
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
from app.routes._shown_lines import Posted, read_posted
from app.schemas.validation import PopupAct
from app.services import status_seam
from app.services.match_press import MARK_PAID, OwnerOnly
from app.routes.transactions._helpers import (
    _deleted_row_change_refusal,
    _error_transaction_response,
)
from app.routes.transactions.forms import redraw_full_edit


def _refused(txn_id, exc, posted: Posted, target=None):
    """Answer a press a service refused, on the surface the press came from.

    The transaction doors' call of the one decision
    (:func:`app.routes._refused_press.answer_refused_press`): a popover out
    of date is redrawn (ruling **R-CC128**), and every other refusal is the
    designed error fragment it always was -- the 404 for a "Paid from"
    account that is not the row owner's (plan step ``credit_card:CC-5-3``),
    else a 400.

    Args:
        txn_id: The row the press named.
        exc: What the service raised.
        posted: What the request said about its page.
        target: The
            :class:`~app.routes._mobile_card.RenderTarget`, or
            ``None`` for the desktop cell.

    Returns:
        A Flask response tuple.
    """
    return answer_refused_press(
        exc, posted,
        redraw=partial(redraw_full_edit, txn_id),
        refuse=lambda: _error_transaction_response(
            txn_id, str(exc), target,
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


def _mark_paid_posted(txn, data):
    """Return what a Mark Paid request declares about the bank lines it frees.

    Three presses reach the door.  The popover's Paid / Received posts the
    lines its caption named; the OWNER's one-click -- the grid's cell and its
    phone card -- posts nothing and withdraws silently (ruling **R-CC56**);
    and a COMPANION's (ruling **R-CC11**: a companion settles the owner's
    row) may free no line at all, refused with its own sentence when it would
    (ruling **R-CC130**, developer 2026-10-04, "Companion refuses").  Who
    pressed is the request's, so it is read here; what a press that frees a
    line it may not means is the removal act's
    (:class:`~app.services.match_press.OwnerOnly`).

    **A companion's posted field is dropped, not read**: no companion surface
    renders it, so a request carrying one is crafted, and the owner's
    statement is never the companion's to name.

    Args:
        txn: The row pressed, on a request the door has already admitted.
        data: The schema-loaded payload; its ``shown_lines`` is taken out.

    Returns:
        The :class:`~app.routes._shown_lines.Posted`.
    """
    posted = read_posted(data, absent=MARK_PAID)
    if txn.user_id == current_user.id:
        return posted
    act = "received" if txn.is_income else "paid"
    return Posted(
        shown=OwnerOnly(
            refusal=(
                f"{txn.name} is matched to a line on the bank statement, so "
                f"only the account owner can mark it {act}."
            ),
        ),
        from_popover=False,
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
    """Take Credit's own two boxes out of a popup's payload, for Credit alone.

    Every press of the form posts them (step#5160), and on any other act they
    are dropped here: the day is the bill's due date until somebody changes it,
    which is no statement about a payment from checking.

    **On Credit, two boxes the others read are dropped instead.**  Status,
    because the button outranks it, as Paid does; and "Paid from", because
    Credit names its own account and the picker posts the row's whether it was
    touched or not.

    Args:
        data: The schema-loaded payload, the act already taken out
            (:func:`app.routes._popup_act.take_act`).  Changed in place.
        act: The act the button named, or ``None`` for Save.

    Returns:
        The :class:`CreditPress`, or ``None`` for any other button.
    """
    asked = CreditPress(
        card_account_id=data.pop("credit_card_account_id", None),
        day=data.pop("credit_on", None),
    )
    if act is not PopupAct.CREDIT:
        return None
    data.pop("status_id", None)
    data.pop("tender_account_id", None)
    return asked
