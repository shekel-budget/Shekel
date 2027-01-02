"""
Shekel Budget App -- How a refused press is answered

ONE decision for the presses of a full-edit popover that name what it showed -- the
transaction popover's Delete (``routes/transactions``) and the transfer popover's
Save, Paid and Undo (``routes/transfers``): whether a refusal REDRAWS the popover or
is the surface's ordinary error.  A payment into a card nobody has been asked about
(**ruling#6698**) is one: Paid in its popover redraws it on the question, and the
one-click Paid opens it there (:func:`~app.routes.transfers.forms.open_the_question`).

**The redraw is ruling R-CC128's** (developer 2026-10-04, "Redraw all"): a
press refused because its page named other things than the press would take or
answer (:class:`~app.exceptions.PageOutOfDate`: the row delete over its dialog's
purchases, ruling **R-CC131**, or an answer about a typed balance that is no longer
the one asked about) is answered with the WHOLE popover drawn from what is true now,
the refusal above it, so every box and every caption on it -- and what it
posts back -- come from one moment, and pressing again goes ahead.  It is swapped into the card
the press came from (:func:`~app.utils.error_fragments.designed_error`'s
retarget, the shape ruling **R-SAL33** gave the readiness what-if), replacing
the card whole, so the popover stays open: the grid's ``afterSwap`` closes it
only when a card-issued request lands OUTSIDE it.

Every other refusal -- a refusal of any other kind, or an out-of-date press
from a surface with no popover to redraw -- is the door's own designed error,
unchanged.  What differs per package is only what the caller passes in: which
object is re-read and which template draws it, and which error fragment the
surface answers with.

**A popover opened from a phone's card says every other refusal itself**
(:func:`said_where_it_was_pressed`, step#6598).  The door's designed error is the grid
cell, which a phone hides, so the popup closed and the press said nothing.  **So does one
opened from a box of several** (step#6532), whose cell is the whole box's and could not say
which of its purchases was refused.  **So does the
Undo of the short message a press leaves behind** (step#7758), which stands in no cell: its
refusal joins the page's own messages.
"""

from typing import Callable, NamedTuple

from flask import Blueprint, render_template, request
from flask.typing import ResponseReturnValue
from sqlalchemy.orm.exc import ObjectDeletedError

from app.exceptions import PageOutOfDate, ShekelError
from app.extensions import db
from app.utils.error_fragments import designed_error, refused_with_a_message


# The header a press carries when its popup says its own refusals: one opened from a phone's
# card or from a box of several.  ``static/js/item_window.js`` adds it, since what opened the
# popup is a fact of the page and of no form in it -- the two names must stay in sync.
SAID_IN_THE_WINDOW_HEADER = "Shekel-Said-In-The-Window"

# The header the Undo of a short message carries (``templates/_act_said.html``): the two
# names must stay in sync.
UNDO_IN_A_MESSAGE_HEADER = "Shekel-Undo-In-A-Message"

# Where both popups say a refusal: the top of each, empty until one comes.
POPUP_REFUSAL_PLACE = "#popup-refusal"

# Brings the popup's top into view, its name and its X above the reason: the button
# pressed can stand a screen below them.
POPUP_REFUSAL_SWAP = "innerHTML show:.txn-full-edit-content:top"

# What a press is told when its item was changed after the popup was drawn.  The popup
# keeps the version it was drawn with, so pressing again is refused again.
CHANGED_ELSEWHERE_MSG = (
    "This was changed somewhere else after you opened it, so nothing was saved. "
    "Close this and open it again."
)

# The same, for the Undo of a short message, whose page may show the item as it was.
_CHANGED_SINCE_THE_MESSAGE = (
    "This was changed again since, so nothing was undone. Reload the page to see it."
)

# One sentence for a pick that is gone and one that was never the owner's.
PICK_NO_LONGER_EXISTS_MSG = (
    "The paycheck or category picked here no longer exists, so nothing was saved. "
    "Close this and open it again."
)


def _is_a_messages_undo() -> bool:
    """Whether the press is the Undo of the short message another press left behind."""
    return request.headers.get(UNDO_IN_A_MESSAGE_HEADER) == "1"


def said_where_it_was_pressed(message: str, status: int) -> ResponseReturnValue | None:
    """Say a refusal where its press can hear it, when that is no cell of the table.

    At the top of the popup a phone's card or a box of several opened, which stays open with
    everything typed in it: ``static/js/app.js`` closes it only for an answer that lands
    outside it.  Or among the page's own messages, for the Undo of a short message.  A caller
    whose press wrote anything has rolled it back.

    Args:
        message: The refusal, in the words the grid's cell would give.
        status: The HTTP status the door answers with.

    Returns:
        The designed error, or ``None`` when the press came from anywhere else, whose
        door answers on its own surface.
    """
    if _is_a_messages_undo():
        return refused_with_a_message(message, status)
    if request.headers.get(SAID_IN_THE_WINDOW_HEADER) != "1":
        return None
    return designed_error(
        render_template("grid/_popup_refusal.html", message=message), status,
        retarget=POPUP_REFUSAL_PLACE, reswap=POPUP_REFUSAL_SWAP,
    )


def said_it_changed_elsewhere() -> ResponseReturnValue | None:
    """Say that a press's item was changed since its page was drawn, where it can hear it.

    Returns:
        :func:`said_where_it_was_pressed`'s 409, or ``None`` as that gives it.
    """
    return said_where_it_was_pressed(
        _CHANGED_SINCE_THE_MESSAGE if _is_a_messages_undo() else CHANGED_ELSEWHERE_MSG,
        409,
    )


def not_found(message: str) -> ResponseReturnValue:
    """Answer a press on something gone, saying so where the press can hear it.

    Args:
        message: What a phone's popup says, or the page's messages.

    Returns:
        :func:`said_where_it_was_pressed`'s 404, or the bare ``("Not found", 404)`` every
        other surface gets, which htmx drops.
    """
    said = said_where_it_was_pressed(message, 404)
    return ("Not found", 404) if said is None else said


def answer_a_vanished_row(blueprint: Blueprint, gone_says: str) -> None:
    """Have *blueprint*'s doors answer "not found" when a save's own row is gone by its answer.

    Another tab's Delete waits for a save's commit, and the answer is drawn after it, in a
    transaction of its own (finding BAL-565).  When the Delete commits between the two,
    SQLAlchemy raises ``ObjectDeletedError`` at the first read of the row.  The save was
    recorded and the Delete took it off again, so the row no longer exists.  It answers for a
    repeating item's month as for a one-time row: since step#5217 a deleted month has no row.

    Args:
        blueprint: The blueprint whose doors draw the row they saved.
        gone_says: What a phone's popup says.
    """
    @blueprint.errorhandler(ObjectDeletedError)
    def gone_by_its_answer(_exc: ObjectDeletedError) -> ResponseReturnValue:
        return not_found(gone_says)


class RedrawnCard(NamedTuple):
    """A full-edit popover drawn again, and the id of its root element.

    Attributes:
        dom_id: The ``id`` the card's root carries -- the element the redraw
            replaces.
        body: The rendered card.
    """

    dom_id: str
    body: str


def answer_refused_press(
    exc: ShekelError,
    *,
    from_popup: bool,
    redraw: "Callable[[str], RedrawnCard | None]",
    refuse: "Callable[[], ResponseReturnValue]",
    gone_says: str,
) -> ResponseReturnValue:
    """Answer a press a service refused: the popover's redraw, or the door's error.

    Args:
        exc: What the service raised.
        from_popup: Whether the press came from a popover, which its form says.
        redraw: Re-reads the press's object and draws its popover with the
            refusal's facts above it, AFTER this has rolled the press back;
            ``None`` when there is no card to draw.
        refuse: The door's ordinary designed error for *exc*; it rolls back
            itself.
        gone_says: What a phone's popup is told when there is no card to draw.

    Returns:
        A designed 400 swapping the redrawn card into the card the press came
        from; :func:`not_found`'s answer -- the one both packages give a gone
        object, and the card's GET gives the same states -- when there is none
        to draw; or *refuse*'s answer.

    **On a computer the "not found" is bare, and that is a known cost, not a
    design**: it carries no designed-fragment header, so htmx drops it and the press reads
    as doing nothing.  It is reached by a press refused as out of date whose
    object another tab has ALSO changed -- deleted it, or moved the transfer
    endpoint a leg's card was drawn for -- on the owner's own data, moving no
    money; and by a crafted transfer press, ALSO refused as out of date, naming
    a leg that is not the transfer's (``_drawable_card`` refuses it where the
    leg resolver falls back; on a current page the press goes ahead), which no
    page renders.  Routing it through *refuse* instead was
    measured worse (the
    third review, 2026-10-04): the transaction door's refusal still answers a
    bare 404 (``_RowGone``), and the transfer door's would draw a soft-deleted
    transfer as live, which the card's own rule answers "not found"
    (``routes.transfers.forms._drawable_card``).
    """
    if not (isinstance(exc, PageOutOfDate) and from_popup):
        return refuse()
    db.session.rollback()
    db.session.expire_all()
    card = redraw(exc.facts)
    if card is None:
        return not_found(gone_says)
    return designed_error(
        card.body, 400, retarget=f"#{card.dom_id}", reswap="outerHTML",
    )
