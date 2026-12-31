"""
Shekel Budget App -- What a press in an item's window asks for beside saving its boxes

A bill's window and a transfer's are each ONE form, and every button that saves what is
typed in it is a submit of that form (step#5160).  Save names nothing.  The others name what
they ask for in a field of their own, so a press sends every box beside it: Paid, a bill's
"Put on credit card" and a paid item's Undo in ``act``
(:class:`~app.schemas.validation.PopupAct`), and a paycheck to move to in ``move_to``.  They
were buttons outside the form that posted hand-picked lists to doors of their own, and an
amount typed over the drawn one was dropped with no word: ``$300.00`` typed over a payment
asking ``$800.00``, then Paid, recorded ``$800.00``.

**Neither is posted under the name of a box**: the box's value comes first in the request
and is the one read (measured 2026-12-23 at 13b5437f9, vendored htmx 2.0.10 in Chromium), so
a paycheck pressed under Move would lose to the one Edit's list still shows.

**One box holds the day for every button that records a payment** (step#7758).  It is drawn
with the day a press records, and empty where the buttons record different ones: a late bill
goes on a card on its due day and leaves checking today.  One nobody touched says nothing,
and each press uses the day it has of its own (:func:`take_day`).

Pure but for :func:`pressed_a_payment`, which reads the raw form for a door that answers
before any schema has loaded it.
"""

from datetime import date

from flask import request

from app.schemas.validation import PopupAct
from app.utils.rendered_figure import as_rendered_field

#: The field a window's button names its act in, declared on both windows' PATCH
#: schemas.
ACT_FIELD = "act"

#: The field a paycheck pressed under Move is named in, and the one the day a payment moved
#: is typed in, on the same two schemas.
_MOVE_FIELD = "move_to"
_DAY_FIELD = "moved_on"


def take_act(data: dict, *, settled_status_id: int) -> PopupAct | None:
    """Take what the pressed button names out of the payload: its act, or its paycheck.

    Called before any gate reads the payload.  Paid becomes the status it asks for, and a
    paycheck pressed under Move the one the item is saved in, over the one Edit's list
    shows.  Credit is no status, so the bill door that offers
    it reads the act returned here
    (:func:`app.routes.transactions._press.read_asked`).  Nor is Undo: it is a
    verb of each door's service (``transaction_service.undo_payment``,
    ``transfer_service.undo_transfer``), which refuses an item that is not paid.

    Args:
        data: The schema-loaded payload.  What the button named is REMOVED from it,
            because it names no column: the bill door's field loop writes every key it
            does not know, and the transfer door hands its payload to the service as
            keywords.
        settled_status_id: The settled status the row takes: Received for money
            coming in, Paid for a bill or a transfer.  The server's to say; the
            two labels post one act.

    Returns:
        The act the button named, or ``None`` for Save and Move.
    """
    act = data.pop(ACT_FIELD, None)
    move_to = data.pop(_MOVE_FIELD, None)
    if move_to is not None:
        data["pay_period_id"] = move_to
    if act is PopupAct.PAID:
        data["status_id"] = settled_status_id
    return act


def take_day(data: dict) -> date | None:
    """Take the day a payment moved out of the payload, where somebody CHANGED it.

    The window posts the day it drew beside the box's, and the two are compared (ruling
    **R-JR**): today worked out again here would read a window left open past midnight as
    changed.  An emptied box is a day nobody named, as an untouched one is, and any day is
    a change to a box drawn empty.

    Args:
        data: The schema-loaded payload, changed in place: neither day is a column.

    Returns:
        The day typed, or ``None``.
    """
    day = data.pop(_DAY_FIELD, None)
    drawn = data.pop(as_rendered_field(_DAY_FIELD), None)
    return None if day == drawn else day


def changed_day_records_nothing(name: str) -> str:
    """Return the sentence for a day typed beside a press that records no payment.

    Said in two places from here: on the day box, where ``static/js/popup_form.js`` holds
    such a press with the window open and everything typed still in it, and in the doors'
    refusal of one sent all the same.  Dropped with no word, the day would leave a later
    Paid dated the day it was pressed.

    Args:
        name: The item's.
    """
    return (
        f"{name} is not being marked paid, so the new day has nothing to record. Mark it "
        "paid to record the payment on that day, or put the day back as it was."
    )


def pressed_a_payment() -> bool:
    """Whether the request is a window's Paid, Received or Credit.

    For the door that answers a row deleted in another tab, which names what the
    press tried to do and has no row to load a schema for.  Each of the three
    records a payment, Credit's on the card.

    Returns:
        ``True`` when the raw form names one of those acts; ``False`` for Save,
        which records none.
    """
    return request.form.get(ACT_FIELD) in {
        PopupAct.PAID.value, PopupAct.CREDIT.value,
    }
