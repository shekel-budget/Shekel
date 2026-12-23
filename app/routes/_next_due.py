"""
Shekel Budget App -- The edit doors' half of the "Next due" box

What the date typed in a bill's or a transfer's edit form does to its schedule is
:func:`app.services.next_due.settle_next_due`'s to say.  This module is the one call both
update routes make for it, before anything else reads the submission, and it tells the
owner what they need to hear: why a date is refused, or that one changed nothing.

Route-layer because it flashes (``CLAUDE.md`` Architecture); the leading underscore marks
the module as route-internal.
"""
from typing import Any

from flask import Response, flash

from app.models.transaction_template import TransactionTemplate
from app.models.transfer_template import TransferTemplate
from app.routes._recurrence_form_refusals import (
    a_move_gives_its_dates_to_a_loan,
    bounds_are_the_loans,
)
from app.routes._redirect_target import RedirectTarget
from app.services.balance_at import BalanceContext
from app.services.next_due import settle_next_due
from app.services.recurrence import RecurrenceSubmission
from app.utils.dates import display_today


def settle_next_due_for_update(
    template: TransactionTemplate | TransferTemplate,
    data: dict[str, Any],
    submission: RecurrenceSubmission,
    *,
    pass_ctx: BalanceContext,
    redirect: RedirectTarget,
) -> RecurrenceSubmission | Response:
    """Return *submission* with its typed date settled, or the refusal's redirect.

    **The loan's own payment is handed back as it came**: the loan sets its dates, its form
    renders the box disabled, and a submission stating one anyway is refused by
    :func:`~app.routes._recurrence_form_refusals.refuse_recurrence_update`, which has to
    see it.  **So is a transfer this save moves onto a loan that will set its dates**: the
    loan's replace whatever was typed, so no date typed is refused for where it falls
    (:func:`~app.routes._loan_destination.settle_destination_for_update` answers for it).

    Args:
        template: The definition being edited, owner-checked by the route, before any
            write.
        data: The validated payload, read for the account a transfer is moved to.  Every
            account in it must already be ownership-checked: a repeat on a card's due
            dates reads that card's terms.
        submission: What the edit form stated about the recurrence.
        pass_ctx: The read pass the route built before any write.
        redirect: Where a refusal sends the owner (the edit form).

    Returns:
        The settled :class:`~app.services.recurrence.RecurrenceSubmission`, or the
        redirect the caller returns verbatim.
    """
    pays_into = data.get("to_account_id", getattr(template, "to_account_id", None))
    if bounds_are_the_loans(template, pass_ctx) or a_move_gives_its_dates_to_a_loan(
        template, pays_into,
    ):
        return submission
    settled = settle_next_due(
        template, submission,
        pays_into=pays_into,
        ctx=pass_ctx, today=display_today(),
    )
    if settled.refusal is not None:
        flash(settled.refusal, "danger")
        return redirect.to_response()
    if settled.notice is not None:
        flash(settled.notice, "info")
    return settled.submission


__all__ = ["settle_next_due_for_update"]
