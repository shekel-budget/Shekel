"""The UNDO's route half, stated once for the two surfaces that render it.

Plan step ``bank_import:X-gf-2``.  Releasing a match is ONE act with one
refusal story, and it is offered from two places: the RECONCILE page's two
settled tabs, where every applied act is listed (plan step
``bank_import:X-gj-1c``, ruling **R-HU**); and the bank-statements page, where
the acts a standing rule filed at import are receipted (ruling **R-GH**).  What
differs between them is only WHERE THE OWNER WAS -- so the target is the
parameter and the door is written once.  *It said THREE until plan step
``bank_import:X-gi-2`` deleted the register, and the count matters below rather
than being decoration.*

**A door returns the owner to the page they pressed it on**, which is why the
target is a parameter at all rather than a constant.  Both surfaces used to
post to one route that redirected to the review screen, so undoing an act from
the import receipt threw the reader onto a different page mid-receipt -- and
after this step that page does not list accepted matches at all, which would
have made the redirect land nowhere near the act.

**The URL is what says which surface**, and nothing on the wire does.  A hidden
field naming a destination would be a client-chosen redirect and an allowlist
to keep; the routes over this one function make the routing table the closed
set, whatever their number.  **The ARGUMENT is the closure and not the
count** -- it was written as *three routes* and survived the deletion that made
it two only because no submitter can spell a target at all: every call site
passes an endpoint as a literal.  A premise quoted for a SECURITY property is
the one to state so it cannot go stale.
What a caller may add is which VIEW of its own page to come back to
(``**target_args``), and it hands those over already graded -- the Reconcile
page's tab is a :class:`~app.services.statement_match.Tab` member or a 404,
never the string it arrived as.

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
            The Reconcile page passes which tab is open and whether the bound
            on settled acts is lifted; the import receipt passes nothing and
            gets the URL it always got.  **Route-supplied and never read off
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
