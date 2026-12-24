"""
Shekel Budget App -- Which button of a full-edit popup was pressed

The bill popup and the transfer popup are each ONE form, and every button that
saves what is typed in it is a submit of that form (step#5160).  Save names
nothing; Paid, Received and the bill's Credit and Undo CC name their act in a
field of its own, ``act`` (:class:`~app.schemas.validation.PopupAct`), so a press
sends every box beside what it asks for.  Until then they were buttons outside the form
that posted hand-picked lists to doors of their own, and an amount typed over
the drawn one was dropped with no word: ``$300.00`` typed over a payment asking
``$800.00``, then Paid, recorded ``$800.00``.

**The act is not posted as ``status_id``**, which the Status box posts too: the
box's value comes first in the request and is the one read, so the row stayed
Projected (measured 2026-12-23 at 13b5437f9, vendored htmx 2.0.10 in Chromium).

Pure but for :func:`pressed_a_payment`, which reads the raw form for a door that
answers before any schema has loaded it.
"""

from flask import request

from app import ref_cache
from app.enums import StatusEnum
from app.schemas.validation import PopupAct

#: The field a popup's button names its act in, declared on both popups' PATCH
#: schemas.
ACT_FIELD = "act"


def take_act(data: dict, *, settled_status_id: int) -> PopupAct | None:
    """Take the pressed button's act out of the payload, and turn it into its status.

    Called before any gate reads the payload, so the button outranks the Status
    box posted beside it: Paid pressed on a popup whose Status box still reads
    Projected pays the row, and Undo CC sets a row whose box still says Credit
    back to Projected, the same act as picking Projected there and pressing Save.
    Credit is no status, so the bill door that offers
    it reads the act returned here
    (:func:`app.routes.transactions._press.take_credit`), as that door's refusal
    of an Undo CC on a row not on a card does
    (:func:`app.routes.transactions._gates._reject_undo_off_a_card`).

    Args:
        data: The schema-loaded payload.  The act is REMOVED from it, because it
            names no column: the bill door's field loop writes every key it does
            not know, and the transfer door hands its payload to the service as
            keywords.
        settled_status_id: The settled status the row takes: Received for money
            coming in, Paid for a bill or a transfer.  The server's to say; the
            two labels post one act.

    Returns:
        The act the button named, or ``None`` for Save.
    """
    act = data.pop(ACT_FIELD, None)
    if act is PopupAct.PAID:
        data["status_id"] = settled_status_id
    elif act is PopupAct.UNDO_CREDIT:
        data["status_id"] = ref_cache.status_id(StatusEnum.PROJECTED)
    return act


def pressed_a_payment() -> bool:
    """Whether the request is a popup's Paid, Received or Credit.

    For the door that answers a row deleted in another tab, which names what the
    press tried to do and has no row to load a schema for.  Each of the three
    records a payment, Credit's on the card.

    Returns:
        ``True`` when the raw form names one of those acts; ``False`` for Save
        and Undo CC, which record none.
    """
    return request.form.get(ACT_FIELD) in {
        PopupAct.PAID.value, PopupAct.CREDIT.value,
    }
