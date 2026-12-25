"""
Shekel Budget App -- The edit doors' half of the "Next due" box

What the date typed in a bill's or a transfer's edit form does to its schedule is
:func:`app.services.next_due.settle_next_due`'s to say.  This module is the one call both
update routes make for it, before anything else reads the submission, and it tells the
owner what they need to hear: why a date is refused, or that one changed nothing.

A payment whose loan sets its dates has none typed.  The transfer route settles those here
too (:func:`settle_loan_dates_for_update`), once it knows which account the save leaves it
paying into.

Route-layer because it flashes (``CLAUDE.md`` Architecture); the leading underscore marks
the module as route-internal.
"""
from typing import Any

from flask import Response, flash

from app.exceptions import ValidationError
from app.models.transaction_template import TransactionTemplate
from app.models.transfer_template import TransferTemplate
from app.routes._leftover_answer import setting_left
from app.routes._recurrence_form_refusals import (
    a_move_gives_its_dates_to_a_loan,
    bounds_are_the_loans,
    refuse_a_bound_the_loan_states,
)
from app.routes._redirect_target import RedirectTarget
from app.services.balance_at import BalanceContext
from app.services.line_places import DefinitionLine
from app.services.loan_next_due import settle_on_its_loan
from app.services.new_rhythm import is_a_new_rhythm
from app.services.next_due import settle_next_due
from app.services.recurrence import RecurrenceSubmission
from app.services.recurring_definition import UnsavedDefinition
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

    **The loan's own payment is handed back as it came**: the loan sets its dates, and its
    form renders the box disabled.  **So is a transfer this save moves onto a loan that will
    set its dates**: the loan's replace whatever was typed, so no date typed is refused for
    where it falls.  :func:`settle_loan_dates_for_update` answers for both, once
    :func:`~app.routes._loan_destination.settle_destination_for_update` has said whether the
    transfer may move at all.

    Args:
        template: The definition being edited, owner-checked by the route, before any
            write.
        data: The validated payload, read for the account a transfer is moved to and for
            what it says of a bill's money left over, which makes it an envelope or not in
            each paycheck.  That account must already be ownership-checked: a repeat on a
            card's due dates reads that card's terms.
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
    today = display_today()
    try:
        leftover = setting_left(template, data, pass_ctx.calendar(), today)
    except ValidationError as refused:
        flash(str(refused), "danger")
        return redirect.to_response()
    settled = settle_next_due(
        template, submission,
        definition=UnsavedDefinition(to_account_id=pays_into, leftover_setting=leftover),
        ctx=pass_ctx, today=today,
    )
    if settled.refusal is not None:
        flash(settled.refusal, "danger")
        return redirect.to_response()
    if settled.notice is not None:
        flash(settled.notice, "info")
    return settled.submission


def settle_loan_dates_for_update(
    template: TransferTemplate,
    data: dict[str, Any],
    submission: RecurrenceSubmission,
    *,
    pass_ctx: BalanceContext,
    redirect: RedirectTarget,
) -> RecurrenceSubmission | Response:
    """Return *submission* with the loan's date stated where the save changes the rhythm.

    A change of how often a loan's own payment repeats ends its line in the act that writes
    its rule (**ruling#5684**), so the loan's date and its place are settled before that,
    as a bill's are.  An archived payment is settled the same way, and comes back on the
    dates its edit left it.

    **One that repeats as often as it did is left as it came**: where its dates have to
    move, the sync that follows the save writes them, as it does at every other door
    (:func:`~app.routes._standing_payment.sync_loan_payment_start_or_refuse`).

    Args:
        template: The transfer being edited, owner-checked by the route, before any write.
        data: The validated payload, read for the accounts the save leaves, each of them
            ownership-checked already.
        submission: What the edit form stated, settled for the account it pays into.
        pass_ctx: The read pass the route built before any write.
        redirect: Where a refusal sends the owner (the edit form).

    Returns:
        The submission the recurrence step applies, or the redirect the caller returns
        verbatim: its owner stated a date that is the loan's to set, or an end already
        behind the new schedule's first date.
    """
    refused = refuse_a_bound_the_loan_states(
        template, submission, pass_ctx=pass_ctx, redirect=redirect,
    )
    if refused is not None:
        return refused
    if submission.named_cadence is None:
        return submission
    line = DefinitionLine.of(template, pass_ctx, display_today())
    if line is None or not is_a_new_rhythm(
        line, submission.applied_to(template.recurrence_rule),
    ):
        return submission
    leaves = UnsavedDefinition(
        to_account_id=data.get("to_account_id", template.to_account_id),
        from_account_id=data.get("from_account_id", template.from_account_id),
    )
    if not (
        bounds_are_the_loans(template, pass_ctx)
        or a_move_gives_its_dates_to_a_loan(template, leaves.to_account_id)
    ):
        return submission
    settled = settle_on_its_loan(line, submission, leaves)
    if settled.refusal is not None:
        flash(settled.refusal, "danger")
        return redirect.to_response()
    return settled.submission


__all__ = ["settle_loan_dates_for_update", "settle_next_due_for_update"]
