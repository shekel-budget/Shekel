"""
Shekel Budget App -- How a refused press is answered

ONE decision for the doors of a full-edit popover that can free a bank line or
delete a purchase -- the transaction popover's Save, Delete and Undo
(``routes/transactions``) and the transfer popover's Save and Undo
(``routes/transfers``): whether a refusal REDRAWS the popover or is the
surface's ordinary error.  Their Paid and Received free nothing (step#6229),
so a refusal of one is the ordinary error, but for a payment into a card nobody
has been asked about (**ruling#6698**): Paid in its popover redraws it on the
question, and the one-click Paid opens it there
(:func:`~app.routes.transfers.forms.open_the_question`).

**The redraw is ruling R-CC128's** (developer 2026-10-04, "Redraw all"): a
press refused because its page named other things than the press would take
(:class:`~app.exceptions.PageOutOfDate`: the removal act over the bank lines,
ruling **R-CC127**, or the row delete over its dialog's purchases, ruling
**R-CC131**) is answered with the WHOLE popover drawn from what is true now,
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
(:func:`said_in_the_popup`, step#6598).  The door's designed error is the grid
cell, which a phone hides, so the popup closed and the press said nothing.
"""

from typing import Callable, NamedTuple

from flask import Blueprint, render_template, request
from flask.typing import ResponseReturnValue
from sqlalchemy.orm.exc import ObjectDeletedError

from app.exceptions import PageOutOfDate, ShekelError
from app.extensions import db
from app.routes._shown_lines import Posted
from app.utils.error_fragments import designed_error


# The header a press carries when its popup was opened from a phone's card.
# ``static/js/grid_edit.js`` adds it, since what opened the popup is a fact of the
# page and of no form in it -- the two names must stay in sync.
POPUP_OVER_CARD_HEADER = "Shekel-Popup-Over-Card"

# Where both popups say a refusal: the top of each, empty until one comes.
_POPUP_REFUSAL_PLACE = "#popup-refusal"

# Brings the popup's top into view, its name and its X above the reason: the button
# pressed can stand a screen below them.
_POPUP_REFUSAL_SWAP = "innerHTML show:.txn-full-edit-content:top"

# What a press is told when its item was changed after the popup was drawn.  The popup
# keeps the version it was drawn with, so pressing again is refused again.
CHANGED_ELSEWHERE_MSG = (
    "This was changed somewhere else after you opened it, so nothing was saved. "
    "Close this and open it again."
)

# One sentence for a pick that is gone and one that was never the owner's.
PICK_NO_LONGER_EXISTS_MSG = (
    "The paycheck or category picked here no longer exists, so nothing was saved. "
    "Close this and open it again."
)


def said_in_the_popup(message: str, status: int) -> ResponseReturnValue | None:
    """Say a refusal at the top of the popup it came from, when a phone's card opened that.

    The popup stays open with everything typed in it: ``static/js/app.js`` closes it
    only for an answer that lands outside it.  A caller whose press wrote anything
    has rolled it back.

    Args:
        message: The refusal, in the words the grid's cell would give.
        status: The HTTP status the door answers with.

    Returns:
        The designed error, or ``None`` when the press came from anywhere else, whose
        door answers on its own surface.
    """
    if request.headers.get(POPUP_OVER_CARD_HEADER) != "1":
        return None
    return designed_error(
        render_template("grid/_popup_refusal.html", message=message), status,
        retarget=_POPUP_REFUSAL_PLACE, reswap=_POPUP_REFUSAL_SWAP,
    )


def not_found(message: str) -> ResponseReturnValue:
    """Answer a press on something gone, saying so where its popup can show it.

    Args:
        message: What a phone's popup says.

    Returns:
        :func:`said_in_the_popup`'s 404, or the bare ``("Not found", 404)`` every other
        surface gets, which htmx drops.
    """
    in_popup = said_in_the_popup(message, 404)
    return ("Not found", 404) if in_popup is None else in_popup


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
    posted: Posted,
    *,
    redraw: "Callable[[str], RedrawnCard | None]",
    refuse: "Callable[[], ResponseReturnValue]",
    gone_says: str,
) -> ResponseReturnValue:
    """Answer a press a service refused: the popover's redraw, or the door's error.

    Args:
        exc: What the service raised.
        posted: What the request said about its page (``read_posted``).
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
    if not (isinstance(exc, PageOutOfDate) and posted.from_popover):
        return refuse()
    db.session.rollback()
    db.session.expire_all()
    card = redraw(exc.facts)
    if card is None:
        return not_found(gone_says)
    return designed_error(
        card.body, 400, retarget=f"#{card.dom_id}", reswap="outerHTML",
    )
