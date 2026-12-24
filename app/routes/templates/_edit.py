"""
Shekel Budget App -- Recurring route package: the one act that saves a change to an item

:func:`save_the_edit` takes what a door states about a recurring item and saves all of
it or none: its schedule, what happens to money left over, its amount and its other
fields, then the rows that follow from them.  Two doors call it, each with the part it
states: the edit form (:func:`~app.routes.templates.crud.update_template`) and the
words under an expense's name on the Recurring page
(:func:`~app.routes.templates.surface.set_leftover_answer`, step#6530), so an answer
changed there reaches the same rows and meets the same refusals as one saved from the
form.

Split out of :mod:`app.routes.templates.crud` when the second door came.  Route-tier:
its refusals ``flash`` and redirect.
"""

import logging
from datetime import date

from flask import Response, flash, redirect, url_for
from flask.typing import ResponseReturnValue
from flask_login import current_user

from app.exceptions import ValidationError
from app.extensions import db
from app.models.transaction import Transaction
from app.models.transaction_template import TransactionTemplate
from app.routes._commit_helpers import (
    STALE_EDITING_MESSAGE,
    StaleConflictContext,
    commit_or_handle_stale,
)
from app.routes._edit_form_amount import refuse_a_typed_worked_out_amount
from app.routes._recurrence_conflict_chooser import RecurrenceConflictKind
from app.routes._recurrence_form_helpers import resolve_recurrence_rule_for_update
from app.routes._recurrence_form_refusals import (
    RecurrenceFormContext,
    StrandingCheck,
    refuse_stranding_save,
)
from app.routes._recurrence_regenerate import (
    EditStarts,
    PreEditTemplateState,
    regenerate_or_conflict_chooser,
)
from app.routes._redirect_target import RedirectTarget
from app.routes.templates._instances import propagate_to_non_repeating_rows
from app.routes.templates._leftover import stated_answer
from app.routes.templates._validation import validate_template_form
from app.schemas.validation import RECURRENCE_SUBMISSION_KEY
from app.services import (
    definition_edit,
    leftover_setting_service,
    recurrence_engine,
    template_amount_service,
)
from app.services.balance_at import BalanceContext
from app.services.card_cash_back_item import is_a_cash_back_item
from app.services.recurring_definition import rows_an_edit_adds
from app.utils.dates import display_today

logger = logging.getLogger(__name__)


# The transaction-template kind for the shared regenerate-or-chooser flow:
# how to regenerate, resolve, load, and re-edit an expense / income row.  What
# a conflicted row is worth is not the kind's to say: the chooser prices its
# rows as one set through the amount model (step#4093).
TXN_TEMPLATE_KIND = RecurrenceConflictKind(
    model=Transaction,
    regenerate_fn=recurrence_engine.regenerate_for_template,
    preview_fn=recurrence_engine.preview_regeneration_for_template,
    resolve_fn=recurrence_engine.resolve_conflicts,
    update_endpoint="templates.update_template",
)


#: Why the definition's own doors refuse a card's Cash back item (step#1038,
#: ruling#5568).  Formatted with the item's name, which the owner may have
#: changed.  The item is what every redemption on its card is an entry under,
#: so it stays on its card, stays spending whose entries are money back
#: (ruling#5812) and never repeats, and it goes with its last row (ruling
#: R-BAL27); what may change about it, its name and category, changes from one
#: of its rows on the grid (ruling R-BAL23).
CASH_BACK_ITEM_HAS_NO_FORM = (
    "'{name}' is your card's Cash back item, which holds the cash back the "
    "card has redeemed, so it stays on its card, never repeats, and goes when "
    "its last row is deleted. Rename it or give it a category from one of its "
    "rows on the grid."
)


def cash_back_item_refusal(template: TransactionTemplate) -> "Response | None":
    """Return the refusal of this door for a card's Cash back item, else ``None``.

    Asked first by every door here that could move the item off its card,
    make it income, give it a repeat or archive it (step#1038): its edit
    form and save, its archive, and its delete, which would archive an item
    holding history.  The grid's popover offers no *Make this repeat* for one
    of its rows, so this is reached only by a typed address or a stale page.

    Args:
        template: The definition, owner-checked by the route.

    Returns:
        A redirect to the grid carrying :data:`CASH_BACK_ITEM_HAS_NO_FORM`, or
        ``None`` when *template* is no card's Cash back item.
    """
    if not is_a_cash_back_item(template.id):
        return None
    flash(CASH_BACK_ITEM_HAS_NO_FORM.format(name=template.name), "warning")
    return redirect(url_for("grid.index"))


def _write_the_fields(
    template: TransactionTemplate, data: dict, pass_ctx: BalanceContext,
    effective_from: date,
) -> "Response | EditStarts":
    """Check and write everything an edit states but its recurrence.

    Three writes in one order, so the edit's flushes advance the item's
    optimistic-lock counter once: what happens to money left over, the amount,
    then the fields.

    Args:
        template: The item, its recurrence already written.
        data: The schema-loaded payload, its recurrence, version and amount's day
            taken out.
        pass_ctx: The route's pre-write read pass, for the owner's schedule.
        effective_from: The day the amount takes effect.

    Returns:
        The days the edit starts from, for the regeneration that follows; or the
        redirect that refuses the edit, nothing of it saved.
    """
    # Read before the refusal's rollback expires the row.
    template_id = template.id
    invalid = validate_template_form(
        data,
        on_invalid=RedirectTarget(
            "templates.edit_template", {"template_id": template.id},
        ),
        template=template,
    )
    if invalid is not None:
        return invalid

    # What happens to money left over, and the type it belongs to, from the
    # paycheck the form names (step#6530).  Before the amount and the fields: its
    # refusal reads the rows, and a read flushes whatever is already staged.
    try:
        answered = stated_answer(data, template, pass_ctx.calendar(), display_today())
        if answered is not None:
            leftover_setting_service.save_answer(template, answered)
    except ValidationError as exc:
        db.session.rollback()
        flash(str(exc), "danger")
        return redirect(url_for("templates.edit_template", template_id=template_id))

    # State the amount as a change to the dated series (plan
    # step X-au-a).  ``effective_from`` is the
    # form's "Amount effective from" date, which also bounds the regeneration
    # that follows -- ONE value, though the two apply it with different predicates: the
    # series answers by a row's own DUE date and the sweep selects by its pay
    # PERIOD's end.  **That divergence used to let an edit REWRITE a row whose
    # due date preceded the date it states (finding N-247); plan step X-au-e
    # dissolved it** -- the sweep writes a DECLARATION rather than a figure, so
    # which rows it reaches decides nothing about money and every row resolves
    # by its own due date whether the sweep touched it or not.  Absent from a
    # partial update means the amount was not restated, and the series is
    # untouched.
    #
    # **BEFORE the field loop, because that loop can FLUSH.**  A rename issues a
    # bulk UPDATE over this template's instances, which autoflushes whatever is
    # dirty; stating the amount afterwards would leave a second dirty write for
    # the commit and bump the optimistic-lock counter twice for one edit.
    if "amount" in data:
        template_amount_service.set_amount(
            template, data["amount"], effective_on=effective_from,
        )

    # Apply allowlisted field updates, propagating any rename to existing
    # instances -- the ONE act both definition doors call since plan step
    # balance:X-bi-7b (``definition_edit.apply_fields`` carries the rationale).
    definition_edit.apply_fields(template, data)

    # The rows from the earlier of the two days: a card counts a bill's row from
    # its date and an envelope's never, so the rows of every paycheck whose answer
    # changed are dated again.
    return EditStarts(
        rows=(
            effective_from if answered is None
            else min(effective_from, answered.payday)
        ),
        price=effective_from,
    )


def stale_edit(template_id: int) -> StaleConflictContext:
    """Return what an edit of an item answers when another save got there first.

    Asked before the write, of the version the form was drawn with
    (:func:`~app.routes.templates.crud.update_template`), and at the commit.
    """
    return StaleConflictContext(
        logger=logger,
        log_label="update_template",
        log_id=template_id,
        flash_message=STALE_EDITING_MESSAGE.format(
            noun="recurring transaction",
        ),
        redirect=RedirectTarget(
            "templates.edit_template", {"template_id": template_id},
        ),
    )


def save_the_edit(
    template: TransactionTemplate, data: dict, effective_from: date,
) -> "PreEditTemplateState | ResponseReturnValue":
    """Save what a door states about *template*, and commit, or refuse all of it.

    Args:
        template: The stored item, the owner's own.
        data: The payload :class:`~app.schemas.validation.TemplateUpdateSchema`
            loaded, its version and its amount's day taken out.  A field it does not
            carry is left as it is stored.
        effective_from: The day the amount takes effect, and the earliest the item's
            unpaid rows follow the edit from.  An answer for money left over starts
            from the first day of its own paycheck.

    Returns:
        What the item was before (:class:`PreEditTemplateState`), once saved.
        Anything else is what to answer with, nothing saved: a refusal, its reason
        flashed, or the page that asks about rows changed by hand.
    """
    # Read before a refusal's rollback expires the row.
    template_id = template.id
    # ``start_period_id`` needs no pop here since plan step R7b-4: the
    # transaction-template schema no longer declares it, so no submission can
    # carry it into the field-update loop below.  It used to be popped
    # because the field was on the shared recurrence mixin and this form
    # collected it only at creation.
    # What the form stated about the recurrence, which the schema's
    # ``@post_load`` consumed every recurrence control into (plan step R7e):
    # each field stated, cleared or not mentioned -- a disabled control, or a
    # partial update, which the helpers read as "leave the stored one alone".
    submission = data.pop(RECURRENCE_SUBMISSION_KEY)

    # The before-image, the recurrence and the refusals below run in the order
    # ``transfers.update_transfer_template`` runs them for a transfer.  Each step is
    # already one shared helper; what repeats is the ORDER, and folding that into a
    # further one would couple two kinds of definition that differ in every step
    # between (coding-standards rule 13).
    # Pylint: ``duplicate-code`` -- one-sided disable; only the call sequence
    # is shared with ``transfers.update_transfer_template`` per the R0801
    # mechanics in ``docs/audits/pylint-cleanup/plan.md`` (Phase 2 working
    # notes).
    # pylint: disable=duplicate-code
    # The PRE-WRITE pass the before-images and the refusals read (plan step
    # R7d-f); regeneration below builds its own after the write.
    pass_ctx = BalanceContext.build(current_user.id)
    # The template's before-image, captured BEFORE anything overwrites it
    # (plan step R2e-1).  ``had_recurrence_rule`` is what lets the
    # regeneration below tell "the user just cleared the recurrence" -- which
    # must sweep the instances the deleted rule generated -- from "this
    # template never recurred", which must not; ``series`` is what lets the
    # chooser ask only when the edit changed the price history (plan step
    # X-bp).
    before = PreEditTemplateState(
        series=template_amount_service.series_image(template),
        had_recurrence_rule=template.recurs,
        # The account the bill is on before the save: the chooser asks
        # whether its rows changed by hand move when the save moves it
        # (ruling#3230).
        account_id=template.account_id,
        category_id=template.category_id,
        # What this save says of the rows it adds to a card, handed to the
        # refusal and the regeneration alike (task#4849).
        comes_on=rows_an_edit_adds(
            template, pass_ctx,
            submission.rows_come_on(template.recurrence_rule, display_today()),
        ),
    )

    # What the stranded-row refusal below reads of the definition as it
    # STANDS -- the rows its unarchive would restore -- asked before the edit
    # touches it (rulings R-PC93, R-PC95).
    stranding = StrandingCheck.before_the_edit(
        template, pass_ctx, before.comes_on,
    )
    # Re-point, rebuild, or clear the recurrence rule from the submission
    # (F-24).  The helper dispatches the existing-rule (mutate in place) vs
    # no-existing-rule (build + link) branches; no recurrence key is left in
    # ``data`` for the field-update loop below to see.
    # A salary profile's definition states no price and its form shows no
    # Amount box (ruling#2694), so a typed amount is refused FIRST,
    # before the recurrence step below writes the rule.
    redirect_response = refuse_a_typed_worked_out_amount(
        template, data,
        RedirectTarget("templates.edit_template", {"template_id": template_id}),
    ) or resolve_recurrence_rule_for_update(
        template,
        ctx=RecurrenceFormContext(
            submission=submission,
            redirect=RedirectTarget(
                "templates.edit_template",
                {"template_id": template_id},
            ),
        ),
        pass_ctx=pass_ctx,
    )
    if redirect_response is not None:
        return redirect_response
    # pylint: enable=duplicate-code

    # Everything else the form states, or the refusal of it.
    starts = _write_the_fields(template, data, pass_ctx, effective_from)
    if isinstance(starts, Response):
        return starts

    # A definition that neither has nor had a rule does not regenerate at all
    # (the gate inside ``regenerate_or_conflict_chooser`` returns before
    # touching a row -- that is what closes defect D16), so the rows it holds
    # are reached HERE or nowhere (plan step balance:X-bi-7a; the transfer
    # twin's ``_regenerate_and_commit_template`` takes the same fork).  On
    # this door that is a one-off's definition being given a cadence (*make
    # this repeat*) or edited before one: a cadence can no longer be CLEARED
    # here (balance:X-bi-7b, R-BAL23), so the "cleared cadence" sweep the
    # regeneration below performs is reached from the transfer twin alone.
    if not before.had_recurrence_rule and not template.recurs:
        propagate_to_non_repeating_rows(
            template, refiled=template.category_id != before.category_id,
        )

    # Regenerate future transactions, diverting to the conflict chooser when
    # an amount change would overwrite hand-edited upcoming instances (the
    # chooser rolls the pending edit back; its Apply re-runs this same edit)
    # -- unless the save would leave a still-projected row answering an
    # occurrence its books drop, or sitting inside the books of the account
    # it sits on, whatever field changed (rulings R-PC90 / R-PC91 / R-PC99),
    # which is refused first: the edit is whole now, and the regeneration
    # (from ``starts.rows``) is part of the state the save leaves, so the
    # refusal reads that pass's own preview of it.  The chooser's answers are
    # part of it too, so the refusal is handed in to be asked after them
    # (task#4809).
    diverted = regenerate_or_conflict_chooser(
        template, before, starts, TXN_TEMPLATE_KIND,
        refuse=lambda: refuse_stranding_save(
            template, stranding,
            RedirectTarget("templates.edit_template", {"template_id": template_id}),
            kind=TXN_TEMPLATE_KIND, effective_from=starts.rows,
        ),
    )

    # The chooser short-circuits (its pending edit is already rolled back);
    # otherwise commit the edit, subject to the stale-version guard.
    return diverted or commit_or_handle_stale(stale_edit(template_id)) or before


__all__ = [
    "CASH_BACK_ITEM_HAS_NO_FORM",
    "TXN_TEMPLATE_KIND",
    "cash_back_item_refusal",
    "save_the_edit",
    "stale_edit",
]
