"""
Shekel Budget App -- Recurring route package: the one act that saves a change to an item

:func:`save_the_edit` takes what a door states about a recurring item and saves all of
it or none: its schedule, what happens to money left over, its amount and its other
fields, then the rows that follow from them.  Three doors call it, each with the part it
states: the edit form (:func:`~app.routes.templates.crud.update_template`), the
words under an expense's name on the Recurring page
(:func:`~app.routes.templates.surface.set_leftover_answer`, step#6530) and the amount
suggested on Analytics' Budgets tab (:func:`~app.routes.templates.budgets.use_suggested`,
step#7650), so what is changed there reaches the same rows and meets the same refusals as
what is saved from the form.

Split out of :mod:`app.routes.templates.crud` when the second door came.  Route-tier:
its refusals ``flash`` and redirect.
"""

import logging
from dataclasses import dataclass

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
    flush_or_handle_stale,
)
from app.routes._edit_form_amount import (
    refuse_a_typed_worked_out_amount,
    state_the_typed_amount,
)
from app.routes._leftover_answer import stated_answer
from app.routes._next_due import settle_next_due_for_update
from app.routes._recurrence_conflict_chooser import RecurrenceConflictKind
from app.routes._recurrence_form_helpers import resolve_recurrence_rule_for_update
from app.routes._recurrence_form_refusals import (
    RecurrenceFormContext,
    StrandingCheck,
    refuse_stranding_save,
)
from app.routes._recurrence_regenerate import (
    PreEditTemplateState,
    regenerate_or_conflict_chooser,
)
from app.routes._redirect_target import RedirectTarget
from app.routes.templates._instances import propagate_to_non_repeating_rows
from app.routes.templates._join import settle_the_name
from app.routes.templates._validation import validate_template_form
from app.schemas.validation import RECURRENCE_SUBMISSION_KEY
from app.services import (
    definition_edit,
    leftover_setting_service,
    recurrence_engine,
    tax_return_items,
    template_amount_service,
    unplanned_expense,
)
from app.services.balance_at import BalanceContext
from app.services.card_item import CARD_ITEM_WORDS, item_kind_of
from app.services.definition_accounts import accounts_of
from app.services.generation_schedule import TakesEffect
from app.services.money_writer import HandEdit
from app.services.off_schedule import by_hand_off_schedule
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


#: Why a one-time item made to repeat is refused with no amount (step#6532): each of its
#: purchases has one of its own, and the schedule would write bills at none.
_REPEATS_AT_NO_AMOUNT = (
    "Type an amount for '{name}'. Once it repeats, each new bill is planned at it."
)

#: Why the definition's own doors refuse one of a card's own items (step#1038,
#: ruling#5568; step#1247).  Formatted with the item's name, which the owner
#: may have changed, and its kind's words (``CARD_ITEM_WORDS``).  The item is
#: what the card's money of that kind is entries under, so it stays on its
#: card, stays spending (ruling#5812) and never repeats, and it goes with its
#: last row (ruling R-BAL27); what may change about it, its name and category,
#: changes from one of its rows on the grid (ruling R-BAL23).
CARD_ITEM_HAS_NO_FORM = (
    "'{name}' is your card's {item} item, which holds the {money} the card "
    "has {done}, so it stays on its card, never repeats, and goes when its "
    "last row is deleted. Rename it or give it a category from one of its rows "
    "on the grid."
)


def card_item_refusal(template: TransactionTemplate) -> "Response | None":
    """Return the refusal of this door for one of a card's own items, else ``None``.

    Asked first by every door here that could move the item off its card,
    make it income, give it a repeat, change what happens to its money left
    over or archive it (step#1038): its edit form and save, the words under an
    expense's name on the Recurring page, its archive, and its delete, which
    would archive an item holding history.  The grid's popover offers no *Make
    this repeat* for one of its rows, so this is reached only by a typed address
    or a stale page.

    Args:
        template: The definition, owner-checked by the route.

    Returns:
        A redirect to the grid carrying :data:`CARD_ITEM_HAS_NO_FORM`, or
        ``None`` when *template* is no card's own item.
    """
    kind = item_kind_of(template.id)
    if kind is None:
        return None
    words = CARD_ITEM_WORDS[kind]
    flash(
        CARD_ITEM_HAS_NO_FORM.format(
            name=template.name, item=words.name, money=words.money,
            done=words.done,
        ),
        "warning",
    )
    return redirect(url_for("grid.index"))


@dataclass(frozen=True)
class SavedEdit:
    """What :func:`save_the_edit` saved.

    Attributes:
        before: What the item was before.
        takes_effect: When its changes do.
    """

    before: PreEditTemplateState
    takes_effect: TakesEffect


def _refused(template_id: int, why: str) -> Response:
    """Roll an edit back whole, and return its edit form saying *why*."""
    db.session.rollback()
    flash(why, "danger")
    return redirect(url_for("templates.edit_template", template_id=template_id))


def _refusal_of_no_amount(template: TransactionTemplate) -> str | None:
    """Return why *template* may not repeat as the save leaves it, or ``None``.

    The form's Amount box is required, so this is a page sent some other way: written, the
    schedule's bills would be ones no price answers, and every screen that adds them up
    would refuse.
    """
    if (
        template.recurs and not template.amount_versions
        and template_amount_service.owns_its_amount(template)
    ):
        return _REPEATS_AT_NO_AMOUNT.format(name=template.name)
    return None


def _write_the_fields(
    template: TransactionTemplate, data: dict, pass_ctx: BalanceContext,
    before: PreEditTemplateState,
) -> "Response | TakesEffect":
    """Write everything an edit states but its recurrence.

    Three writes in one order, so the edit's flushes advance the item's
    optimistic-lock counter once: what happens to money left over, the amount,
    then the fields.

    Args:
        template: The item, its recurrence already written.
        data: The schema-loaded payload, its recurrence and version taken out.
        pass_ctx: The route's pre-write read pass, for the owner's schedule.
        before: What the item was before the edit.

    Returns:
        When the edit takes effect, once written; else the redirect that refuses it,
        nothing of it saved.
    """
    # Read before the refusal's rollback expires the row.
    template_id = template.id
    # What happens to money left over, and the type it belongs to, from the
    # paycheck the form names (step#6530).  Before the amount and the fields: its
    # refusal reads the rows, and a read flushes whatever is already staged.
    try:
        answered = stated_answer(data, template, pass_ctx.calendar(), display_today())
        if answered is not None:
            leftover_setting_service.save_answer(template, answered)
    except ValidationError as exc:
        return _refused(template_id, str(exc))

    # State the amount as a change to the dated series (plan step X-au-a), a new
    # schedule's own where this save changes how often it repeats (task#6205).  Which rows
    # the regeneration that follows reaches decides nothing about money: it writes a
    # DECLARATION, and every row reads the series it names on its own due date
    # (plan step X-au-e, finding N-247).
    #
    # **BEFORE the field loop, because that loop can FLUSH.**  A rename issues a
    # bulk UPDATE over this template's instances, which autoflushes whatever is
    # dirty; stating the amount afterwards would leave a second dirty write for
    # the commit and bump the optimistic-lock counter twice for one edit.
    takes_effect = state_the_typed_amount(template, data, before)

    # Apply allowlisted field updates, propagating any rename to existing
    # instances -- the ONE act both definition doors call since plan step
    # balance:X-bi-7b (``definition_edit.apply_fields`` carries the rationale).
    definition_edit.apply_fields(template, data)
    # Asked of the item as the whole save leaves it, its schedule written before this.
    cannot_be = (
        _refusal_of_no_amount(template)
        or unplanned_expense.refusal_of(template)
        or tax_return_items.refusal_of(template, pass_ctx)
    )
    return takes_effect if cannot_be is None else _refused(template_id, cannot_be)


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
    template: TransactionTemplate, data: dict,
) -> "SavedEdit | ResponseReturnValue":
    """Save what a door states about *template*, and commit, or refuse all of it.

    Args:
        template: The stored item, the owner's own.
        data: The payload :class:`~app.schemas.validation.TemplateUpdateSchema`
            loaded, its version taken out.  A field it does not carry is left as it is
            stored, and the amount and the account take effect today where it names no
            day for them.  An answer for money left over starts from the first day of its
            own paycheck, and dates the rows it turns itself
            (``leftover_setting_service.save_answer``), so the two days are never mixed.

    Returns:
        The :class:`SavedEdit`, once saved.  Anything else is what to answer with,
        nothing saved: a refusal, its reason flashed, the page that asks about rows
        changed by hand, or the one that asks about a name another item has.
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

    by_hand = HandEdit.before(template)

    # Before anything is worked out from the form: settling the date below reads the
    # account it names and can name that account back (step#5216, task#6738), so whose
    # it is comes first, as it does for a transfer.
    invalid = validate_template_form(
        data,
        on_invalid=RedirectTarget("templates.edit_template", {"template_id": template_id}),
        template=template,
    )
    if invalid is not None:
        return invalid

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
    # What the date typed in "Next due" does to the bills there are, settled before
    # anything below reads the submission (ruling#5860).
    submission = settle_next_due_for_update(
        template, data, submission, pass_ctx=pass_ctx,
        redirect=RedirectTarget("templates.edit_template", {"template_id": template_id}),
    )
    if isinstance(submission, Response):
        return submission
    # The template's before-image, captured BEFORE anything overwrites it
    # (plan step R2e-1).  ``had_recurrence_rule`` is what lets the
    # regeneration below tell "the user just cleared the recurrence" -- which
    # must sweep the instances the deleted rule generated -- from "this
    # template never recurred", which must not; ``series`` is what the save says it
    # dropped an entry from, and which one it was says whether the amount below is a
    # new schedule's (task#6205).
    before = PreEditTemplateState(
        series=template_amount_service.series_image(template),
        series_number=template_amount_service.current_series(template),
        had_recurrence_rule=template.recurs,
        # The account the bill is on before the save: the chooser asks
        # whether its rows changed by hand move when the save moves it
        # (ruling#3230).
        accounts=accounts_of(template),
        category_id=template.category_id,
        # What this save says of the rows it adds to a card, handed to the
        # refusal and the regeneration alike (task#4849).
        comes_on=rows_an_edit_adds(template, pass_ctx, submission, display_today()),
        # The save asks about none of these again (task#6204).
        by_hand_off_schedule=by_hand_off_schedule(template, pass_ctx),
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
    # A salary profile's definition, and a tax return's, states no price and its form
    # shows no Amount box (ruling#2694), so a typed amount is refused FIRST,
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
    takes_effect = _write_the_fields(template, data, pass_ctx, before)
    if not isinstance(takes_effect, TakesEffect):
        return takes_effect

    # The rows no schedule wrote are reached HERE or nowhere (plan step
    # balance:X-bi-7a, task#8006): a one-time item does not regenerate at all
    # (the gate inside ``regenerate_or_conflict_chooser`` returns before
    # touching a row -- that is what closes defect D16), and the pass of one
    # that repeats reads none of what was added to it.  Before the
    # refusal below, which grades each where this leaves it.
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
    # is part of the state the save leaves, so the
    # refusal reads that pass's own preview of it.  The chooser's answers are
    # part of it too, so the refusal is handed in to be asked after them
    # (task#4809).
    diverted = regenerate_or_conflict_chooser(
        template, before, takes_effect, TXN_TEMPLATE_KIND,
        refuse=lambda: refuse_stranding_save(
            template, stranding,
            RedirectTarget("templates.edit_template", {"template_id": template_id}),
            kind=TXN_TEMPLATE_KIND, takes_effect=takes_effect,
        ),
    )

    # The chooser short-circuits (its pending edit is already rolled back);
    # otherwise commit the edit, subject to the stale-version guard.  A name another
    # item has is asked about in between, and sends the chooser's answers back with the
    # rest (step#6532).
    stale = stale_edit(template_id)
    diverted = diverted or flush_or_handle_stale(stale) or settle_the_name(template)
    if diverted is None:
        by_hand.record()
        diverted = commit_or_handle_stale(stale)
    return diverted or SavedEdit(before, takes_effect)


__all__ = [
    "CARD_ITEM_HAS_NO_FORM",
    "SavedEdit",
    "TXN_TEMPLATE_KIND",
    "card_item_refusal",
    "save_the_edit",
    "stale_edit",
]
