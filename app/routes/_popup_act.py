"""
Shekel Budget App -- Which button of a full-edit popup was pressed

The bill popup and the transfer popup are each ONE form, and every button that
saves what is typed in it is a submit of that form (step#5160).  Save names
nothing; Paid and Received name their act in a field of its own, ``act``
(:class:`~app.schemas.validation.PopupAct`), so a press sends every box beside
what it asks for.  Until then the two were buttons outside the form that posted
a hand-picked list to Mark Paid's own door, and an amount typed over the drawn
one was dropped with no word: ``$300.00`` typed over a payment asking
``$800.00``, then Paid, recorded ``$800.00``.

**The act is not posted as ``status_id``**, which the Status box posts too: the
box's value comes first in the request and is the one read, so the row stayed
Projected (measured 2026-12-23 at 13b5437f9, vendored htmx 2.0.10 in Chromium).

Pure but for :func:`pressed_paid`, which reads the raw form for a door that
answers before any schema has loaded it.
"""

from flask import request

from app.schemas.validation import PopupAct

#: The field a popup's button names its act in, declared on both popups' PATCH
#: schemas.
ACT_FIELD = "act"


def take_act(data: dict, *, settled_status_id: int) -> None:
    """Turn the pressed button's act, if one was named, into the status it asks for.

    Called before any gate reads the payload, so the button outranks the Status
    box posted beside it: Paid pressed on a popup whose Status box still reads
    Projected pays the row.

    Args:
        data: The schema-loaded payload.  The act is REMOVED from it, because it
            names no column: the bill door's field loop writes every key it does
            not know, and the transfer door hands its payload to the service as
            keywords.
        settled_status_id: The settled status the row takes: Received for money
            coming in, Paid for a bill or a transfer.  The server's to say; the
            two labels post one act.
    """
    if data.pop(ACT_FIELD, None) is PopupAct.PAID:
        data["status_id"] = settled_status_id


def pressed_paid() -> bool:
    """Whether the request is a popup's Paid or Received.

    For the door that answers a row deleted in another tab, which names what the
    press tried to do and has no row to load a schema for.

    Returns:
        ``True`` when the raw form names the act; ``False`` for Save.
    """
    return request.form.get(ACT_FIELD) == PopupAct.PAID.value
