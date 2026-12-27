"""
Shekel Budget App -- The months deleted from a recurring definition, on its edit page

The "You deleted:" list under "Due next", and its "Bring it back" (step#5217, **ruling#7230**,
finding#1572): each month its owner deleted that can still come back, with the day it was due and
what it comes back at.  It is not there when nothing is deleted.

**The list is what is stored, not what the form says**, so it is drawn with the page and again by
each press, and typing in the form leaves it alone.  A press sends nothing of the form
(``hx-params="none"``) and changes nothing typed in it.

Its two routes are each kind's own (``templates.bring_back_a_month`` and
``transfers.bring_back_a_month``); this is what they both do.  Route-layer because it answers with
a fragment; the leading underscore marks the module as route-internal.
"""
import logging
from datetime import date
from typing import NamedTuple

from flask import render_template
from flask.typing import ResponseReturnValue
from flask_login import current_user

from app.exceptions import NotFoundError, ValidationError
from app.extensions import db
from app.models.transaction_template import TransactionTemplate
from app.models.transfer_template import TransferTemplate
from app.services.balance_at import BalanceContext
from app.services.deleted_month_return import BroughtBack, OfferedMonth, bring_back, offered
from app.utils.error_fragments import designed_error

logger = logging.getLogger(__name__)

#: The event a press answers with, on which ``recurrence_form.js`` asks for "Due next" again.
_BACK_EVENT = {"HX-Trigger": "deletedMonthBack"}

#: What a press reads when its month is not deleted any more: brought back in another tab, or
#: forgotten by a new schedule.  Another item's gets the same words.
NO_LONGER_DELETED_MSG = "That one is no longer deleted, so nothing was changed."


class DeletedMonths(NamedTuple):
    """What ``_deleted_months.html`` draws.

    Attributes:
        months: The months that can come back, by date.
        endpoint: The kind's route that brings one back.
        template_id: The definition's.
        says: What the press before this drew it says, or ``None`` with the page.
        is_refusal: Whether *says* is why the press changed nothing.
    """

    months: tuple[OfferedMonth, ...]
    endpoint: str
    template_id: int
    says: str | None = None
    is_refusal: bool = False


def deleted_months(
    template: TransactionTemplate | TransferTemplate, ctx: BalanceContext,
) -> DeletedMonths:
    """Return *template*'s list for its edit page.

    Args:
        template: The definition being edited, owner-checked by the route.
        ctx: The page's one read pass.

    Returns:
        The :class:`DeletedMonths`, empty for one with nothing to bring back.
    """
    kind = "transfers" if isinstance(template, TransferTemplate) else "templates"
    return DeletedMonths(offered(template, ctx), f"{kind}.bring_back_a_month", template.id)


def bring_back_a_month(
    template: TransactionTemplate | TransferTemplate, record_id: int,
) -> ResponseReturnValue:
    """Bring one deleted month of *template* back, commit, and answer with the list as it is now.

    Args:
        template: The definition, owner-checked by the route.
        record_id: The deletion's, from the button pressed.

    Returns:
        The list, saying which month is back; or a designed error drawing it as it is, with why
        nothing was changed: a 404 for a month that is not *template*'s to bring back, a 400 for
        one that cannot come back as things stand.
    """
    try:
        back = bring_back(template, record_id, BalanceContext.build(current_user.id))
    except NotFoundError:
        return _refused(template, NO_LONGER_DELETED_MSG, 404)
    except ValidationError as refused:
        return _refused(template, str(refused), 400)
    db.session.commit()
    logger.info(
        "Brought back a deleted month of %s %d, due %s",
        type(template).__name__, template.id, back.due_on,
    )
    return _drawn(template, _is_back(back), is_refusal=False), 200, _BACK_EVENT


def _refused(
    template: TransactionTemplate | TransferTemplate, why: str, status: int,
) -> ResponseReturnValue:
    """Return the list as it stands under *why*, nothing having been written."""
    db.session.rollback()
    body, status, headers = designed_error(
        _drawn(template, why, is_refusal=True), status,
    )
    return body, status, {**headers, **_BACK_EVENT}


def _drawn(
    template: TransactionTemplate | TransferTemplate, says: str, *, is_refusal: bool,
) -> str:
    """Return the list drawn again from what is stored now, under *says*."""
    listed = deleted_months(template, BalanceContext.build(current_user.id))
    return render_template(
        "_deleted_months.html",
        deleted=listed._replace(says=says, is_refusal=is_refusal),
    )


def _is_back(back: BroughtBack) -> str:
    """Return the sentence saying *back* is planned again, and its day where that is a new one."""
    if back.due_on == back.was_due:
        return f"{_day(back.was_due)} is back."
    return f"{_day(back.was_due)} is back, due {_day(back.due_on)}."


def _day(day: date) -> str:
    """Return *day* as the page's lists write it: "Feb 1, 2027"."""
    return day.strftime("%b %-d, %Y")


__all__ = ["DeletedMonths", "bring_back_a_month", "deleted_months"]
