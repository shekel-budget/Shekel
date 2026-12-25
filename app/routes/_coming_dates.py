"""
Shekel Budget App -- The list of what is due next, on a recurring definition's edit page

The fragment an edit form fetches as its owner changes it (step#5216, **ruling#5860**,
**ruling#6161**): the next occurrences still to be paid, each with the day it is due now
and the day the save would leave it, a dot on the one that takes the date typed and a dot
on each other one that could.

**It reads the form as the save reads it.**  The request carries what the browser would
post from the form's recurrence rows and its accounts, and the definition's own update
schema loads it, so a cleared box and a disabled one mean here what they mean there.  What
the dates then become is :func:`~app.services.coming_dates.coming_dates`' to say.

**The dots are the form's own control** (``next_due_taken_by``), so what the save posts is
what the list marks.

It writes nothing.  Route-layer because it reads ``request``; the leading underscore marks
the module as route-internal.
"""
import logging
from typing import Any

from flask import render_template, request
from flask_login import current_user
from marshmallow import Schema
from marshmallow import ValidationError as FormError

from app import ref_cache
from app.enums import TxnTypeEnum
from app.exceptions import ValidationError
from app.models.transaction_template import TransactionTemplate
from app.models.transfer_template import TransferTemplate
from app.routes._leftover_answer import setting_left
from app.routes._loan_destination import left_to_its_loan
from app.routes._recurrence_form_refusals import (
    a_move_gives_its_dates_to_a_loan,
    bounds_are_the_loans,
)
from app.routes._recurrence_preview import (
    NOTHING_TO_PREVIEW,
    muted,
    owned_account_id,
)
from app.schemas.validation import RECURRENCE_SUBMISSION_KEY
from app.services.balance_at import BalanceContext
from app.services.coming_dates import (
    COMING_DATES_LISTED,
    ComingDate,
    ComingDates,
    coming_dates,
)
from app.services.line_places import DefinitionLine
from app.services.recurrence import RecurrenceResolutionError
from app.services.recurring_definition import UnsavedDefinition
from app.utils.dates import display_today

logger = logging.getLogger(__name__)

#: How many a long list shows before the ones it folds away.
_SHOWN_BEFORE_THE_FOLD = 2

#: How few are folded away between the first ones shown and the last with a dot.
_FEWEST_FOLDED = 2


def coming_dates_fragment(
    template: TransactionTemplate | TransferTemplate, update_schema: Schema,
) -> str:
    """Return the list for *template*'s edit form, as the request has it filled in.

    Args:
        template: The definition being edited, owner-checked by the route.
        update_schema: The schema its save loads the form with.

    Returns:
        The fragment: the list, the reason the save would be refused, or one muted line
        where the form does not say how the definition repeats.  A half-filled form is
        that last case ("On a date" with no date yet), as it is on a create form.

    Raises:
        BaselineMissingError: See
            :func:`~app.routes._recurrence_preview.recurrence_preview_fragment`.
    """
    try:
        data = update_schema.load(request.args)
    except FormError as refused:
        logger.info(
            "The coming dates of %s %d were not listed: its form does not load: %s",
            type(template).__name__, template.id, refused.messages,
        )
        return muted(NOTHING_TO_PREVIEW)
    ctx = BalanceContext.build(current_user.id)
    try:
        definition = _named_definition(template, data, ctx)
    except ValidationError as refused:
        return muted(str(refused))
    line = DefinitionLine.of(template, ctx, display_today())
    submission = data[RECURRENCE_SUBMISSION_KEY]
    if line is None or submission.named_cadence is None:
        return muted(NOTHING_TO_PREVIEW)
    moved_onto_a_loan = a_move_gives_its_dates_to_a_loan(
        template, definition.to_account_id,
    )
    try:
        listed = coming_dates(
            line, left_to_its_loan(submission) if moved_onto_a_loan else submission,
            definition,
            dated_by_its_loan=moved_onto_a_loan or bounds_are_the_loans(template, ctx),
        )
    except RecurrenceResolutionError as refused:
        logger.info(
            "The coming dates of %s %d were not listed: %s",
            type(template).__name__, template.id, refused,
        )
        return muted(NOTHING_TO_PREVIEW)
    shown, folded, after = _folded(listed)
    return render_template(
        "_coming_dates.html", listed=listed, shown=shown, folded=folded, after=after,
        noun=_noun(template),
    )


def _named_definition(
    template: TransactionTemplate | TransferTemplate, data: dict[str, Any],
    ctx: BalanceContext,
) -> UnsavedDefinition:
    """Return what the save would leave *template* as, its accounts owner-checked, or abort 404.

    Args:
        template: The definition being edited.
        data: What the form stated.  An account it does not mention stays the stored one:
            a transfer pinned to its loan posts no destination.
        ctx: The request's read pass, for its owner's schedule.

    Returns:
        The :class:`~app.services.recurring_definition.UnsavedDefinition`.

    Raises:
        ValidationError: The form's "Starting with" names a paycheck its owner has not got
            (:func:`~app.routes._leftover_answer.stated_answer`), which the save refuses in
            the same words.
    """
    named = {
        field: owned_account_id(data.get(field, getattr(template, field, None)))
        for field in ("to_account_id", "account_id", "from_account_id")
    }
    return UnsavedDefinition(
        **named,
        leftover_setting=setting_left(template, data, ctx.calendar(), display_today()),
    )


def _folded(
    listed: ComingDates,
) -> tuple[tuple[ComingDate, ...], tuple[ComingDate, ...], tuple[ComingDate, ...]]:
    """Split a long list so the one that takes a date far ahead is seen without scrolling.

    Args:
        listed: The list.

    Returns:
        ``(shown, folded, after)``.  Where the one that takes the date is past the first
        :data:`~app.services.coming_dates.COMING_DATES_LISTED`, the first two are shown and
        the rest are folded away up to the one before it.  Where it is among them and the
        last that could take the date is further on, as with a yearly bill made monthly from
        this year's, those between are folded, two or more of them.  Nothing is folded
        otherwise.
    """
    dates, taking = listed.dates, listed.taking
    at = 0 if taking is None else dates.index(taking)
    if at < COMING_DATES_LISTED:
        last_dot = max(
            (index for index, one in enumerate(dates) if one.could_take_the_date), default=0,
        )
        if last_dot < COMING_DATES_LISTED + _FEWEST_FOLDED:
            return dates, (), ()
        return (
            dates[:COMING_DATES_LISTED], dates[COMING_DATES_LISTED:last_dot],
            dates[last_dot:],
        )
    return (
        dates[:_SHOWN_BEFORE_THE_FOLD],
        dates[_SHOWN_BEFORE_THE_FOLD:at - 1],
        dates[at - 1:],
    )


def _noun(template: TransactionTemplate | TransferTemplate) -> str:
    """Return what the list calls one of *template*'s: a bill, a transfer, or just one."""
    if isinstance(template, TransferTemplate):
        return "transfer"
    if template.transaction_type_id == ref_cache.txn_type_id(TxnTypeEnum.EXPENSE):
        return "bill"
    return "one"


__all__ = ["coming_dates_fragment"]
