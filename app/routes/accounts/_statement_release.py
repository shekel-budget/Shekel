"""The UNDO's route half, stated once for the two pages that render it.

Plan step ``bank_import:X-gf-2``.  Undoing a match is ONE act with one
refusal story, and it is offered from two places: the RECONCILE page's Done,
where every answered line is listed (ruling#7756); and the bank-statements
page, which lists what imports filed (ruling **R-GH**).  What
differs between them is only WHERE THE OWNER WAS -- so the target is the
parameter and the door is written once.

**A door returns the owner to the page they pressed it on**, which is why the
target is a parameter at all rather than a constant.

**The URL is what says which surface**, and nothing on the wire does.  A hidden
field naming a destination would be a client-chosen redirect and an allowlist
to keep; the routes over this one function make the routing table the closed
set, whatever their number: no submitter can spell a target at all, since
every call site passes an endpoint as a literal.
What a caller may add is which VIEW of its own page to come back to
(``**target_args``), and it hands those over already graded
(:func:`~._reconcile_query.asked_view`), never as the string that arrived.

**It asks before it undoes** (step#7253, ruling#7558): the door is
:mod:`._undo_doors`', which the statement page's Delete and one bank line's
Remove go through too, and what is said is :mod:`._undo_words`'.

Route-layer module (leading underscore = route-internal), beside
:mod:`._statement_doors` and for the same reason: it consumes ``url_for`` and
hands the service plain ids.
"""

import logging

from flask import url_for
from flask_login import current_user

from app.exceptions import ValidationError
from app.routes.accounts._statement_doors import StatementDoorContext
from app.routes.accounts._undo_doors import UndoPress, became, run_undo_door
from app.routes.accounts._undo_words import (
    Question,
    came_to,
    lines_are_back,
    undo_question,
)
from app.schemas.validation.statements import StatementMatchReleaseSchema
from app.services.statement_match import UndoPlan, release_match

_logger = logging.getLogger(__name__)

#: One schema instance, constructed at import like every sibling's.
_release_schema = StatementMatchReleaseSchema()


def _release_report(undone: UndoPlan, question: Question) -> "tuple[str, str]":
    """Return the flash for one undone match: what became of each item, and of its lines.

    Args:
        undone: What the undo did.
        question: The question it answered.

    Returns:
        ``(message, category)``.
    """
    return (
        f"Match undone.{came_to(question, undone.removed_cash)}  "
        f"{lines_are_back(undone.lines)}",
        "info",
    )


def release_and_return(account, target_endpoint: str, **target_args):
    """Ask before the submitted match is undone, or undo it and go back to *target_endpoint*.

    Args:
        account: The owned, attached account, proved by the calling route.
        target_endpoint: The endpoint to return to -- the page the control was
            pressed on.  Takes ``account_id``, which every statement surface
            does.
        **target_args: What else names the VIEW the owner was looking at, for
            a target that has more than one (plan step ``bank_import:X-gj-1c``).
            The Reconcile page passes which answered lines its Done lists;
            the bank-statements page passes nothing.  **Route-supplied and never read off
            the wire here**: the caller has already graded whatever it took
            from the request, so nothing a submitter can spell reaches
            ``url_for`` through this -- which is the property the module
            docstring's "no client-chosen redirect" rests on, kept rather than
            widened.

    Returns:
        The question, or a redirect to that page carrying the receipt or the
        refusal (:func:`~._undo_doors.run_undo_door`).
    """
    return run_undo_door(UndoPress(
        word="Undo",
        schema=_release_schema,
        field="match_id",
        act=lambda match_id: release_match(
            match_id, current_user.id, account.id,
        ),
        question=lambda undone: undo_question(undone, became(undone)),
        report=_release_report,
        door=StatementDoorContext(
            logger=_logger,
            refusal=ValidationError,
            log_message="user_id=%d failed to release a match on account %d",
            log_args=(current_user.id, account.id),
            flash_message=(
                "Something went wrong undoing that match.  Nothing was "
                "changed."
            ),
            target=url_for(target_endpoint, account_id=account.id, **target_args),
        ),
    ))
