"""
Shekel Budget App -- Card route package: the unpaid payments follow a switch of the payment.

Plan step **credit_card:CC-6**, its task#2679: switching a card's payment between payoff
rows and a payment scheduled with the card company rewrites its repeat, from each payday to
each statement's due date or back, and the rows it wrote follow.  The payment's door calls
:func:`follow_the_switch_or_ask` with its write pending, and where the owner had changed
some of the payments the switch moves by hand, it asks first.  A change of the card's terms moves
the same payments and asks nothing (:mod:`app.routes.card._terms_follow`).

**A switch is a change of how often the payment repeats** (step#5216, **ruling#5684**), so a
payment here is not re-dated.  Those from today's paycheck on leave the old repeat's line
(:func:`app.services.new_rhythm.end_the_old_line`), and the new one's takes in the one that
answers each of its dates (:func:`app.services.line_start.begin_the_line`).  Then the
maintain pass (:func:`~app.services.transfer_recurrence.regenerate_for_template`) keeps
those, retires the others, and writes each new date its row.  A row holding the owner's
notes is retained where it is and reported, as at every other door that regenerates.

**One with no amount typed on it is never asked about** (step#4601, finding#4927): beside the
new repeat's own it asks for the same money, so a switch takes it off before this runs
(:func:`~app.services.card_payoff.switch_payment`), and the page says which it took, and which
an earlier switch had left cancelled it planned again (:func:`_flash_the_old_ones`).  Kept, a
typed one is money of its own, on its own day.

**Asked of the rows this switch moved, and of no others**: those that left the line and the
new repeat's did not take in (:func:`_rows_moved`).  The pass reports every row changed by hand or
deleted in its window as a conflict, and which of them its repeat no longer names.  One
left over from an earlier paycheck stays in the line, and one an earlier switch's "keep"
left is in no line, so neither is asked about.  One changed by hand holding the owner's records
stays whatever they answer, so it is reported and not asked about (task#6204).

**The answers go first, then one pass** (task#4963), the order the edit
pages take (:mod:`app.routes._recurrence_conflict_chooser`, task#4809).  The
pass skips a row while its owner holds it, so a "move" applied after it left two
payments for one statement, and a second pass had to retire the old one.  On the
page's Apply the rows a pass would hold back are read off its own decision,
unwritten (``transfer_recurrence.preview_regeneration_for_template``), each row
answered "move" is handed back (``transfer_recurrence.resolve_conflicts``), and
the one pass then treats it as any other row of the payment's.

**"Keep" leaves the row where it is, and the new date still gets a row.**  The page says
so, and the later worked-out amounts subtract a kept payment from the payment after it
(ruling **R-CC22**).  A deleted row gets no decision at all: its date is not one of the
payment's any more, so the new date gets a payment either way, and a choice with
one outcome would decide nothing (``accounts/card_payments_chooser.html``).

Route-layer module (leading underscore = route-internal) because it consumes
``flash``, ``render_template`` and ``request``.
"""

from dataclasses import dataclass
from datetime import date

from flask import Response, flash, request, url_for

from app.exceptions import (
    NotFoundError,
    RecurrenceConflict,
    ValidationError as ShekelValidationError,
)
from app.extensions import db
from app.models.transfer import Transfer
from app.models.transfer_template import TransferTemplate
from app.routes._recurrence_conflict_chooser import (
    apply_conflict_decisions,
    build_conflict_choices,
    parse_conflict_decisions,
    render_chooser_page,
)
from app.routes._redirect_target import RedirectTarget
from app.routes._retained_notice import flash_retained_notice
from app.routes._transfer_creation_helpers import TRANSFER_TEMPLATE_KIND
from app.services.balance_at import BalanceContext
from app.services.card_payoff import OldPayments, RepeatChange
from app.services.generation_schedule import GenerationSchedule
from app.services.recurrence import definition_recurs, follows_card_due_dates
from app.services.use_the_template import PassAhead

#: The chooser page framing a switch of a card's payment.
_PAYMENTS_CHOOSER_PAGE = "accounts/card_payments_chooser.html"


@dataclass(frozen=True)
class _Framing:
    """What the pages call the change and the dates the payments go to.

    Attributes:
        page_title: The chooser page's title.
        new_dates: Where the payments go, in the plural ("the new due dates").
        new_date: The one date a payment goes to ("the new due date").
        pays_now: The sentence saying what pays the card from now on, after those saying
            what became of the old payments.
    """

    page_title: str
    new_dates: str
    new_date: str
    pays_now: str


#: A switch to a payment scheduled with the card company.
_SCHEDULED_FRAMING = _Framing(
    "Confirm change of card payment", "each statement's due date",
    "the due date", "The card is now paid on each statement's due date.",
)

#: A switch back to payoff rows.
_PAYOFF_FRAMING = _Framing(
    "Confirm change of card payment", "each payday", "the payday",
    "Each payday's payment asks for what the card owes now.",
)


@dataclass(frozen=True)
class PaymentsDoor:
    """The door whose pending write the payments are following.

    Attributes:
        change_sentence: What the owner just did, in their terms; the chooser
            page opens with it.
        action_url: Where the chooser's Apply posts: the door itself, which
            makes the same write again.
        back: Where a refusal, and the chooser's Cancel, return.
    """

    change_sentence: str
    action_url: str
    back: RedirectTarget


def _maintained(
    template: TransferTemplate, ctx: BalanceContext,
) -> RecurrenceConflict | None:
    """Run the maintain pass for *template*, returning what it held back.

    The row window opens at today's paycheck: a paycheck already over is history, and no
    switch reaches into it.

    Args:
        template: The card's payment.
        ctx: The read pass built with the door's write pending.

    Returns:
        The pass's :class:`~app.exceptions.RecurrenceConflict`, or ``None``
        when it held nothing back.
    """
    try:
        TRANSFER_TEMPLATE_KIND.regenerate_fn(
            template, GenerationSchedule.for_pass(ctx), ctx.scenario_id,
            effective_from=ctx.as_of,
        )
    except RecurrenceConflict as conflict:
        return conflict
    return None


def _rows_moved(
    held: RecurrenceConflict, left: frozenset[int],
) -> RecurrenceConflict:
    """Narrow what a pass holds back to the rows this switch's question is about.

    Args:
        held: What the pass holds back, changed by hand or deleted.
        left: The ids of the rows the switch took out of the old repeat's line and left
            out of the new one's (:attr:`~app.services.card_payoff.RepeatChange.left`).

    Returns:
        The rows of *left* the pass finds off the schedule, as the conflict the
        chooser's helpers read, parted by whether each is deleted rather than
        by the pass's lists: a row typed over and then deleted is held as
        typed over, and it is a deleted payment to the owner.  Nothing
        retained: a retained row is reported, never asked about.
    """
    moved = [
        db.session.get(Transfer, row_id)
        for row_id in (*held.overridden, *held.deleted)
        if row_id in left & held.goes_if_followed
    ]
    return RecurrenceConflict(
        overridden=[row.id for row in moved if not row.is_deleted],
        deleted=[row.id for row in moved if row.is_deleted],
        off_schedule=[row.id for row in moved],
    )


def _apply_the_answers(
    template: TransferTemplate, left: frozenset[int],
    decisions: dict[int, str], ctx: BalanceContext,
) -> None:
    """Apply the owner's answers to the rows the payment's pass would hold back.

    Which rows those are is the pass's own decision, read and not written, then
    narrowed as the question was (:func:`_rows_moved`), so an answer
    reaches only a row the page could ask about.

    Only the rows changed by hand are answerable: the allow-list handed down leaves
    a deleted row out, so a crafted form cannot restore one, and no row can be
    left deleted to report.

    Args:
        template: The card's payment, its pass not yet run.
        left: See :func:`_rows_moved`.
        decisions: The chooser's ``{row_id: "keep" | "use"}``.
        ctx: The door's read pass.
    """
    preview = TRANSFER_TEMPLATE_KIND.preview_fn(
        template, GenerationSchedule.for_pass(ctx), ctx.scenario_id,
        effective_from=ctx.as_of,
    )
    apply_conflict_decisions(
        kind=TRANSFER_TEMPLATE_KIND,
        allowed=_rows_moved(preview.held, left).overridden,
        decisions=decisions,
        ctx=ctx,
        ahead=PassAhead(ctx.as_of, preview.days_left),
    )


def _days_said(days: tuple[date, ...]) -> str:
    """Return *days* as a sentence names them: "Jan 5", "Jan 5 and Jan 27"."""
    named = [f"{day:%b} {day.day}" for day in days]
    return named[0] if len(named) == 1 else f"{', '.join(named[:-1])} and {named[-1]}"


def _flash_the_old_ones(old: OldPayments, framing: _Framing) -> None:
    """Tell the owner what the switch did with the payments of the schedules before it.

    Args:
        old: What :func:`~app.services.card_payoff.switch_payment` says of them.  Nothing
            is flashed where it names none.
        framing: What the page calls the switch.
    """
    said = []
    if old.removed:
        one = len(old.removed) == 1
        said.append(
            f"The unpaid {_days_said(old.removed)} payment{'' if one else 's'} "
            f"{'was' if one else 'were'} removed."
        )
    if old.cancelled:
        one = len(old.cancelled) == 1
        said.append(
            f"The unpaid {_days_said(old.cancelled)} payment{'' if one else 's'} "
            f"{'was' if one else 'were'} cancelled, to keep "
            f"{'its note' if one else 'their notes'}."
        )
    if old.planned_again:
        one = len(old.planned_again) == 1
        said.append(
            f"The {_days_said(old.planned_again)} payment{'' if one else 's'} "
            f"{'was' if one else 'were'} cancelled, and "
            f"{'is' if one else 'are'} planned again."
        )
    if said:
        flash(f"{' '.join(said)} {framing.pays_now}", "info")


def _maintain_or_ask(
    template: TransferTemplate, change: RepeatChange, framing: _Framing,
    door: PaymentsDoor, ctx: BalanceContext,
) -> str | None:
    """Apply the owner's answers, run the payment's pass once, then ask.

    An Apply has its answers, so it asks nothing: what its pass still holds
    back is what the owner kept, or was never asked about.

    Args:
        template: The card's payment, its repeat rewritten.
        change: The switch, and the payments it left or took off.
        framing: What the page calls the switch.
        door: The door whose write is pending.
        ctx: The door's read pass.

    Returns:
        The chooser page, its pending write rolled back, or ``None`` when the
        caller should commit.
    """
    decisions = parse_conflict_decisions(request.form)
    if decisions is not None:
        _apply_the_answers(template, change.left, decisions, ctx)
    held = _maintained(template, ctx)
    if held is None:
        _flash_the_old_ones(change.old, framing)
        return None
    asked = _rows_moved(held, change.left)
    if decisions is None and (asked.overridden or asked.deleted):
        page = render_chooser_page(
            _PAYMENTS_CHOOSER_PAGE,
            request.form,
            choices=sorted(
                build_conflict_choices(asked, TRANSFER_TEMPLATE_KIND, ctx),
                key=lambda choice: choice.due_date,
            ),
            change_sentence=door.change_sentence,
            page_title=framing.page_title,
            new_dates=framing.new_dates,
            new_date=framing.new_date,
            action_url=door.action_url,
            cancel_url=url_for(door.back.endpoint, **door.back.kwargs),
        )
        db.session.rollback()
        return page
    _flash_the_old_ones(change.old, framing)
    flash_retained_notice(held.retained)
    return None


def follow_the_switch_or_ask(
    template: TransferTemplate, change: RepeatChange, door: PaymentsDoor,
    ctx: BalanceContext,
) -> Response | str | None:
    """Move the card's unpaid payments onto the repeat a switch just wrote.

    Called by the payment door (:mod:`app.routes.card.payment`) with
    :func:`app.services.card_payoff.switch_payment`'s write made and
    uncommitted, when it rewrote the repeat, so a refusal or a question rolls
    the switch back with everything else.  The pass is the door's own, built
    before its write: it memoizes a rule's resolution by what the rule says
    (``switch_payment``'s docstring), so it walks the rewritten repeat.

    Args:
        template: The card's payment.
        change: The repeat it wrote, the payments that left the old one, and those it
            took off the plan.
        door: The door (:class:`PaymentsDoor`).
        ctx: The door's read pass.

    Returns:
        The chooser page or a refusal's redirect, each with the write rolled
        back; or ``None`` when the caller should commit.
    """
    # No baseline scenario: no pass can run, as at every door that
    # regenerates; and a payment that does not recur (archived) has no rows
    # for one to write.
    if ctx.scenario is None or not definition_recurs(template):
        return None
    framing = (
        _SCHEDULED_FRAMING if follows_card_due_dates(change.after.unit)
        else _PAYOFF_FRAMING
    )
    try:
        return _maintain_or_ask(template, change, framing, door, ctx)
    except (NotFoundError, ShekelValidationError) as exc:
        db.session.rollback()
        flash(f"Could not move this card's payments: {exc}", "danger")
        return door.back.to_response()
