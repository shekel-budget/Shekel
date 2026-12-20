"""
Shekel Budget App -- Recurring-definition regeneration and its conflict chooser
(Loop B, P3)

The second half of a template edit.  :mod:`app.routes._recurrence_form_helpers`
resolves what the template's recurrence now IS; this module re-drives the rows
that recurrence already generated, and mediates the one case where doing so
would overwrite something the user changed by hand.

The flow, shared verbatim by the transaction-template and transfer-template
update routes (each supplying its own :class:`RecurrenceConflictKind`):

* :func:`regenerate_or_conflict_chooser` -- the entry point.  Applies the
  user's chooser decisions when the submit carries them, then regenerates the
  future instances the rule may rewrite, and on a collision nobody has answered
  decides between rendering the chooser and committing silently.
* :func:`render_recurrence_conflict_chooser` -- renders the full-page chooser,
  echoing the submitted edit as hidden inputs so Apply re-runs it.
* :func:`parse_conflict_decisions` / :func:`apply_conflict_decisions` -- read
  the chooser's per-instance keep/use decisions back and act on them.
* :func:`choices_asked` / :func:`parse_account_decisions` /
  :func:`move_the_rows_asked` -- the ACCOUNT half of a bill's edit (ruling
  **plan#3230**, task plan#3237): a save that moves a bill to another account
  asks, for each unpaid row changed by hand, "Move to <account>" or "Keep on
  <account>", on the same page as the price when both changed.  Which rows
  are asked is :mod:`app.routes._recurrence_account_question`'s.

Split out of ``_recurrence_form_helpers`` when that module reached the
1,000-line cap (plan step R2e-1).  The seam is the one that module's own
docstring already drew: resolving a rule from a form payload and regenerating a
template's instances are different jobs with different collaborators, sharing
only the two routes that call both.

Route-layer module (leading underscore = route-internal) rather than a service
because it consumes Flask ``flash`` / ``render_template`` / ``request`` /
``url_for``; ``CLAUDE.md::Architecture`` keeps services isolated from Flask
globals.
"""
from collections.abc import Callable, Collection
from dataclasses import dataclass, replace
from datetime import date
from decimal import Decimal
from typing import Any

from flask import Response, flash, render_template, request, url_for
from flask_login import current_user

from app.exceptions import RecurrenceConflict
from app.extensions import db
from app.routes._recurrence_account_question import (
    AccountQuestion,
    AskedAccount,
    account_question,
)
from app.routes._retained_notice import flash_retained_notice
from app.services import template_amount_service
from app.services.balance_at import BalanceContext
from app.services.cash_ledger import stated_price
from app.services.generation_schedule import GenerationSchedule
from app.services.pay_calendar import FiledRow, PayCalendar
from app.services.recurrence import RowsComeOn, definition_recurs
from app.utils.digit_strings import parse_row_id


#
# When a template edit's regeneration collides with hand-edited upcoming
# instances, the update route shows a full-page chooser: keep each override
# or move it to the template's new value.  These helpers are shared by the
# transaction-template and transfer-template update routes; each passes its
# own model, amount attribute, and ``resolve_conflicts`` callable, so the
# flow stays DRY across the two kinds.

_CONFLICT_APPLY_MARKER = "conflict_apply"
_CONFLICT_DECISION_PREFIX = "conflict_decision_"
# The account half's radios (ruling plan#3230) carry the SAME two values as
# the price half's, "use" meaning Move: the page's "Keep all" and "Follow the
# template for all" then set both halves of every row
# (``static/js/conflict_chooser.js`` selects radios by value).
_ACCOUNT_DECISION_PREFIX = "conflict_account_"
_DECISION_KEEP = "keep"
_DECISION_USE = "use"


@dataclass(frozen=True)
class ConflictChoice:
    """One conflicted upcoming instance, shaped for a chooser row.

    Attributes:
        row_id: The Transaction / Transfer id the decision applies to.
        due_date: The instance's due date (``None`` if unset), used to
            order and label the row chronologically.
        period_label: The owning pay period's DERIVED label (e.g.
            ``"02/21 - 03/06"``) -- ``DerivedPeriod.label``, off the pass's own
            calendar, since pay-calendar plan step C4-a-5.  It was
            ``row.pay_period.label``, the ORM accessor that formats the STORED
            ``end_date``, which no other screen in the application reads.
        name: The instance's own name.  A page asking about one definition
            names it once and shows this nowhere; a card's terms change can
            ask about several payments on one page, and says which each is.
        your_amount: The instance's current (hand-edited) amount -- the
            "Keep" side of the toggle.
        is_deleted_conflict: ``True`` when the conflict is a soft-deleted
            instance (Keep leaves it deleted; Use restores it), ``False``
            for an overridden one.
        account: What the page asks about the row's ACCOUNT when a bill's
            edit moved it (ruling **plan#3230**, :class:`AskedAccount`), or
            ``None`` when it asks nothing about it -- every row of a page
            that is not a bill's account move, and on one that is, a deleted
            row or a row already on the bill's new account.
    """

    row_id: int
    due_date: date | None
    period_label: str
    name: str
    your_amount: Decimal
    is_deleted_conflict: bool
    account: AskedAccount | None = None


def parse_conflict_decisions(form) -> dict[int, str] | None:
    """Parse the chooser's per-instance keep/use decisions from a POST form.

    Returns ``None`` for a first-time edit submit (no chooser marker), so
    the route knows to render the chooser; returns a ``{row_id: "keep" |
    "use"}`` map for the chooser's Apply submit.  Malformed ids or values
    are dropped -- every surviving id is re-checked against the real
    conflict set in :func:`apply_conflict_decisions` before any mutation,
    so a hand-crafted id cannot reach a row.

    Args:
        form: The request form (a ``MultiDict``).

    Returns:
        ``None`` when the form carries no chooser marker; otherwise the
        decision map (possibly empty).
    """
    if form.get(_CONFLICT_APPLY_MARKER) is None:
        return None
    return _decisions_under(form, _CONFLICT_DECISION_PREFIX)


def parse_account_decisions(form) -> dict[int, str]:
    """Parse the chooser's per-row ACCOUNT decisions from its Apply POST.

    The account half of a bill's edit (ruling **plan#3230**): ``"use"`` is
    "Move to <the bill's new account>", ``"keep"`` is "Keep on <its
    account>".  Read only on an Apply (:func:`parse_conflict_decisions`
    answered a map), and every surviving id is re-checked against the rows
    the question was asked of (:func:`move_the_rows_asked`) before any is
    moved, so a hand-crafted id cannot reach a row.

    Args:
        form: The request form (a ``MultiDict``).

    Returns:
        The ``{row_id: "keep" | "use"}`` map, possibly empty.
    """
    return _decisions_under(form, _ACCOUNT_DECISION_PREFIX)


def _decisions_under(form, prefix: str) -> dict[int, str]:
    """Return the well-formed ``{row_id: "keep" | "use"}`` decisions named under *prefix*.

    Malformed ids or values are dropped.

    Args:
        form: The request form (a ``MultiDict``).
        prefix: The radio group's name prefix.

    Returns:
        The decision map, possibly empty.
    """
    decisions: dict[int, str] = {}
    for key in form:
        if not key.startswith(prefix):
            continue
        value = form.get(key)
        if value not in (_DECISION_KEEP, _DECISION_USE):
            continue
        # The shared rule rather than a fourth local ``int()`` (plan step
        # X-ae): this one never crashed, but it read ``decision_١٠٦`` as row
        # 106 -- a spelling the chooser's own template cannot emit.
        row_id = parse_row_id(key[len(prefix):])
        if row_id is None:
            continue
        decisions[row_id] = value
    return decisions


def build_conflict_choices(
    conflict, kind: "RecurrenceConflictKind", calendar: PayCalendar,
) -> list[ConflictChoice]:
    """Load the conflicted rows and shape them for the chooser.

    ``conflict.overridden`` / ``conflict.deleted`` are ids of ``kind.model`` (a
    Transaction or Transfer).
    Rows are returned chronologically (undated last) so the chooser reads
    top-to-bottom in time order.  A vanished id (deleted between the raise
    and this load) is skipped.

    **The "Keep $X" figure is RESOLVED, not read off the amount column** (plan
    step X-au-c2b, added when an adversarial review found this reader).  It read
    ``getattr(row, amount_attr)`` -- the very column a derived row does not
    carry -- and rendered it through ``money()`` on a live screen, so the
    chooser would have offered "Keep $" with nothing after it at the first
    per-kind cutover.  The two kinds resolve through their own rule
    (:func:`~app.services.cash_ledger.resolve_transaction_amount` for a
    transaction, :func:`~app.services.cash_ledger.resolve_transfer_amount` for a
    transfer), which is why ``amount_attr`` is gone: the column NAME was only
    ever a way to spell "ask this kind what it is worth", and the amount model
    answers that question per kind already.

    **The period LABEL comes off the CALENDAR** (pay-calendar plan step
    C4-a-5).  It was ``row.pay_period.label`` -- the ORM accessor, which formats
    the STORED ``end_date`` while every other screen formats the derived one,
    so on a period whose stored end has gone stale (findings **P12** / **P28**)
    this page and the grid named one paycheck two ways.  ``PayPeriod.label`` is
    deleted with this step, so the wrong source is unreachable rather than
    merely unused.

    **``require_period`` cannot refuse here, and it is the right twin anyway.**
    ``overridden_ids`` and ``deleted_ids`` are appended in ONE place --
    ``_recurrence_maintain.classify_maintain_work``'s ``for row in existing``
    loop -- and BOTH engines build ``existing`` through
    ``_recurrence_maintain.rows_this_pass_may_maintain``
    (``recurrence_engine._maintain:167``, ``transfer_recurrence:455``), which
    filters ``pay_period_id`` to ``[p.period_id for p in
    schedule.calendar.saved()]``.  *calendar* below is that same calendar off
    the same read pass, so a conflicted row naming a period it does not hold is
    unconstructible: the precondition is carried by the QUERY, which is what
    ``require_period``'s own docstring says makes a total form honest.  The
    raising twin is still what this call site owes -- the id is read off a
    STORED row -- and it is what a future caller assembling the id set some
    other way would run into.

    **It also takes the KIND rather than two of its fields**, which is one
    fewer pairing for a caller to get wrong: the model a row is loaded from and
    the rule that prices it are per-kind facts that
    :class:`RecurrenceConflictKind` already bundles.

    Args:
        conflict: The raised :class:`~app.exceptions.RecurrenceConflict`.
        kind: The per-kind config (:class:`RecurrenceConflictKind`); its
            ``model`` and ``resolve_amount`` are read here.
        calendar: The pass's :class:`~app.services.pay_calendar.PayCalendar` --
            the one ``kind.regenerate_fn`` resolved against, never a second
            derivation.

    Returns:
        One :class:`ConflictChoice` per surviving conflicted row, oldest due
        date first with undated rows last.
    """
    choices = []
    for ids, is_deleted_conflict in (
        (conflict.overridden, False),
        (conflict.deleted, True),
    ):
        for row_id in ids:
            row = db.session.get(kind.model, row_id)
            if row is None:
                continue
            period = calendar.require_period(FiledRow.for_row(row))
            choices.append(ConflictChoice(
                row_id=row_id,
                due_date=row.due_date,
                period_label=period.label,
                name=row.name,
                your_amount=kind.resolve_amount(row),
                is_deleted_conflict=is_deleted_conflict,
            ))
    choices.sort(key=lambda choice: (choice.due_date is None, choice.due_date or date.min))
    return choices


@dataclass(frozen=True)
class RecurrenceConflictKind:
    """Per-kind config for the recurring-definition edit + conflict flow.

    The transaction-template and transfer-template update routes differ
    only in the row model, its amount column, and the engine functions /
    endpoint that regenerate, resolve, and re-edit it; bundling those five
    lets :func:`regenerate_or_conflict_chooser` and the chooser helpers stay
    one shared, kind-agnostic implementation.

    Attributes:
        model: The instance row model (Transaction / Transfer) whose ids the
            conflict carries.
        resolve_amount: The kind's amount rule -- a one-argument callable
            answering what one row's amount RESOLVES to.  It was the row's
            amount COLUMN NAME until plan step X-au-c2b; a derived row does not
            carry that column, and the chooser renders the figure as money.
        regenerate_fn: The kind's ``regenerate_for_template(template,
            schedule, scenario_id, effective_from=...)`` callable, where
            ``schedule`` is a
            :class:`~app.services.generation_schedule.GenerationSchedule`.
            Both engines' functions are stored here rather than called by
            name, so their shared signature moves in one commit or not at
            all.
        preview_fn: The kind's ``preview_regeneration_for_template`` -- what
            *regenerate_fn* would do to the existing rows, over the same
            arguments, decided and not written (plan step
            ``pay_calendar:C18-a``).  A chooser's Apply reads the rows it
            would hold back, and the edit door's stranded-row refusal
            reads it (``planned_rows_books.SaveRegeneration``) to grade each
            row as the save leaves it; stored beside *regenerate_fn* so the
            pair cannot come to name two engines.
        resolve_fn: The kind's ``resolve_conflicts(ids, action, ctx,
            effective_from=...)`` callable, returning the sentence naming the
            picked rows it left deleted, or ``None``.  Both kinds have the same
            shape since plan step X-au-f (ruling **R-JD**); the transfer side
            carried a ``new_amount=`` until then, and both took the owner's id
            rather than the read pass until ruling **R-BAL253**.
            Its actions are "keep", "update" (use) and, on the transaction
            side alone, "move" (ruling **plan#3230**): only a bill's edit asks
            the account question (:attr:`PreEditTemplateState.account_id`), so
            the transfer resolver is never handed it.
        update_endpoint: The kind's update-route endpoint, resolved with the
            template id for the chooser's Apply action.
    """

    model: Any
    resolve_amount: object
    regenerate_fn: Any
    preview_fn: Any
    resolve_fn: Any
    update_endpoint: str


@dataclass(frozen=True)
class ConflictChooserContext:
    """Everything the recurrence-conflict chooser page renders from.

    Bundled because :func:`render_recurrence_conflict_chooser` is a public
    route helper whose inputs are one cohesive concept: the pending edit, the
    rows it collided with, and where Apply / Cancel go.

    **It carries the CHOICES rather than the conflict and the kind it used to**
    (pay-calendar plan step C4-a-5).  Those two fields were on it for one
    reason -- ``render_recurrence_conflict_chooser`` turned them into a
    ``list[ConflictChoice]`` -- so the class named "everything the page renders
    from" carried two values the page renders nothing from, and building the
    rows was work hidden inside a function called ``render_``.  What forced the
    question was this step adding an EIGHTH field for the pay calendar and
    tripping ``too-many-instance-attributes`` at 8/7; the honest answer to that
    gate was not a smaller field but the TWO that should never have been here,
    and with them the calendar goes too -- the caller that HOLDS the read pass
    now builds the rows, which is where the pass's calendar already is.

    Attributes:
        choices: The conflicted rows, already shaped and ordered
            (:func:`build_conflict_choices`, :func:`choices_asked`).
        template_name: The edited template's new name (framing sentence).
        new_amount: The price the edit stated, as of *effective_from*: the
            framing sentence's figure, because the definition's price did
            change and that is what the page is asking about.  It was the
            NEWEST stated price until plan step X-bp, which is a different
            figure whenever a later price is scheduled.  It is NOT the "Use"
            side's figure for either kind -- "use" hands a row back to its
            definition (ruling **R-JD**).  ``None`` when the edit stated no
            new price and the page asks only about the account (ruling
            **plan#3230**).
        moved_to: The name of the account a bill's edit moved it to, when
            the page asks whether its rows changed by hand move too (ruling
            **plan#3230**); ``None`` when it asks no account question.
        effective_from: The edit's effective date (framing sentence).
        action_url: Where Apply posts (the same update endpoint).
        cancel_url: Where Cancel returns (the list), abandoning the edit.

    **A ``use_states_a_figure`` rode here until plan step X-au-f** (ruling
    **R-JD**).  The page said different and incompatible things in three places
    depending on it -- a transfer row moved to the new figure, a transaction
    row was handed back to its definition -- and saying the transfer's sentence
    about a transaction row would have promised a figure no writer writes.
    Neither generated row stores a figure now, so there is one sentence, and
    the flag, its three template branches and the resolver's ``new_amount``
    went together.
    """

    choices: "list[ConflictChoice]"
    template_name: str
    new_amount: Decimal | None
    moved_to: str | None
    effective_from: date
    action_url: str
    cancel_url: str


def render_chooser_page(page: str, form, **framing: Any) -> str:
    """Render a conflict chooser page, echoing the edit it is asking about.

    Echoes the submitted edit ``form`` as hidden inputs (minus the CSRF token,
    which the chooser re-issues) so Apply re-runs the identical edit before
    resolving.  Renders and returns HTML only -- no query, no mutation and no
    commit happen here; the caller loads the rows (:func:`build_conflict_choices`)
    and rolls the pending edit back after this returns.

    Args:
        page: The template to render: ``recurrence_conflict_chooser.html``,
            or a page extending it that frames another question.
        form: The submitted edit form, echoed so Apply reproduces it.
        **framing: What *page* renders besides the form's machinery: the
            rows, where Apply and Cancel go, the sentences around them, and
            ``asks_follow`` -- whether its rows carry the page's
            keep-or-follow question, which a bill's edit that moved only its
            account does not (ruling **plan#3230**).

    Returns:
        The rendered chooser page HTML.
    """
    echo = form.to_dict(flat=True)
    echo.pop("csrf_token", None)
    return render_template(
        page,
        echo=echo,
        apply_marker=_CONFLICT_APPLY_MARKER,
        decision_prefix=_CONFLICT_DECISION_PREFIX,
        account_prefix=_ACCOUNT_DECISION_PREFIX,
        decision_keep=_DECISION_KEEP,
        decision_use=_DECISION_USE,
        **framing,
    )


def render_recurrence_conflict_chooser(ctx: ConflictChooserContext, form) -> str:
    """Render the full-page conflict chooser for a pending template edit.

    Args:
        ctx: The pending-edit conflict context (see
            :class:`ConflictChooserContext`).
        form: The submitted edit form, echoed so Apply reproduces it.

    Returns:
        The rendered chooser page HTML (:func:`render_chooser_page`).
    """
    return render_chooser_page(
        "recurrence_conflict_chooser.html",
        form,
        choices=ctx.choices,
        template_name=ctx.template_name,
        new_amount=ctx.new_amount,
        moved_to=ctx.moved_to,
        # The price question is asked exactly when the edit stated a price.
        asks_follow=ctx.new_amount is not None,
        effective_from=ctx.effective_from,
        action_url=ctx.action_url,
        cancel_url=ctx.cancel_url,
    )


def apply_conflict_decisions(
    *,
    kind: RecurrenceConflictKind,
    allowed: Collection[int],
    decisions: dict[int, str],
    ctx: BalanceContext,
    effective_from: date | None,
) -> str | None:
    """Apply the chooser's per-instance keep/use decisions.

    Only *allowed* ids, the rows a pass genuinely holds back, are acted on; a
    submitted id outside them is ignored, so the chooser can never mutate an
    arbitrary owned row.
    "use" ids have their override / soft-delete cleared through
    ``kind.resolve_fn(..., "update", ...)``; "keep" ids are recorded through
    ``kind.resolve_fn(..., "keep", ...)`` for the audit trail (a
    regeneration leaves them untouched).  ``kind.resolve_fn``
    ownership-checks every id and, on the transaction side, refuses transfer
    shadows.

    **"Use" brings back only what un-archiving would** (ruling **R-BAL253**,
    developer 2026-10-09): a deleted row whose day sits inside its books
    stays deleted, and the page names it in the unarchive's words, which
    ``kind.resolve_fn`` returns and so does this.  The caller flashes them once
    nothing left can undo the answer.

    **"Use" states NO figure, for EITHER kind, since plan step X-au-f**
    (ruling **R-JD**).  It was the kind's own answer while a generated transfer
    still stored its amount: that resolver took a ``new_amount`` and the
    transaction's, cut over at X-au-e, did not.  Neither generated row stores a
    figure now, so "use" means the same thing on both tables -- hand this row
    back to its definition, and the definition's effective-dated series prices
    it as of the row's own due date -- and the ``use_states_a_figure`` field,
    the branch that read it and the chooser's figure arm went together.

    Args:
        kind: The row model / amount / resolver bundle; ``kind.resolve_fn``
            is read here.
        allowed: The ids a decision may act on.
        decisions: The ``{row_id: "keep" | "use"}`` map from
            :func:`parse_conflict_decisions`.
        ctx: A read pass of the edit's, built after its staged write -- passed
            through for the ownership checks and the books question inside
            ``kind.resolve_fn``.
        effective_from: The bound of the pass that follows, which says whether a
            row its owner put somewhere stays held there
            (:func:`~app.services.use_the_template.restored_by_use`).

    Returns:
        The sentence naming the picked rows left deleted, or ``None``.
    """
    use_ids = [
        rid for rid, choice in decisions.items()
        if choice == _DECISION_USE and rid in allowed
    ]
    keep_ids = [
        rid for rid, choice in decisions.items()
        if choice == _DECISION_KEEP and rid in allowed
    ]
    stays_deleted = kind.resolve_fn(
        use_ids, "update", ctx, effective_from=effective_from,
    )
    kind.resolve_fn(keep_ids, "keep", ctx)
    return stays_deleted


# The Recurring surface is the single list both kinds cancel back to.
_RECURRING_LIST_ENDPOINT = "templates.list_templates"


@dataclass(frozen=True)
class PreEditTemplateState:
    """What a template looked like BEFORE the edit now being applied.

    One cohesive concept -- the before-image an update route captures so the
    regeneration decision can ask what this edit CHANGED -- rather than a bag
    of flags.  Its fields are read by
    :func:`regenerate_or_conflict_chooser`, and each answers a "did X move"
    question that the template's post-edit state alone cannot: by the time
    that function runs, the amount's write door and
    :func:`resolve_recurrence_rule_for_update` have already overwritten both.

    Bundled rather than passed as two arguments because the second one takes
    the function past pylint's five-argument threshold, and because the next
    such gate belongs here rather than as a seventh parameter.

    **The amount half is the price HISTORY, not the newest price** (plan
    step X-bp, an edge case decided under ruling **R-BAL207**).  It was
    ``default_amount``, the newest stated price, and the newest price is not
    what an edit changes when a later one is already scheduled: a price
    stated under it reprices every row between the two dates and leaves the
    newest where it was, so the chooser stayed shut over hand-edited rows
    the edit had just repriced.  The doors that capture an image AFTER their
    write (the standing payment's sync, the unarchive) state no price, so
    their image is the series as it stands and the chooser never asks there.

    Attributes:
        series: The template's price history before the edit, as values
            (:func:`~app.services.template_amount_service.series_image`).
            The conflict chooser is offered only when the edit changed it:
            it asks whether hand-edited rows follow the definition's price,
            so an edit that stated no new price has nothing to ask about.
        had_recurrence_rule: Whether the template named a recurrence rule
            before the edit.  Distinguishes "the user just cleared the
            recurrence" -- which MUST re-drive the generated instances -- from
            "this template never recurred", which must not: a RULE-LESS
            transfer template's single generated Transfer is an ordinary
            auto-generated row, so sweeping on a rename would silently delete
            it.
        account_id: The account a TRANSACTION definition was paid from or
            into before the edit, which the account question compares with
            the one the edit leaves (ruling **plan#3230**,
            :func:`account_question`).  ``None`` at the transfer doors: a
            transfer definition names two accounts, and task plan#3237 asks
            no account question of one.
        comes_on: What the save says of the rows it adds to a card
            (:func:`~app.services.recurring_definition.rows_an_edit_adds`), or
            ``None`` from a door that edits no definition, an unarchive or a
            loan's sync.  Taken here because the save overwrites the stored start
            and the occurrences it is read against.
    """

    series: tuple[tuple[date, Decimal], ...]
    had_recurrence_rule: bool
    account_id: int | None
    comes_on: RowsComeOn | None


def choices_asked(
    conflict: RecurrenceConflict, kind: RecurrenceConflictKind,
    calendar: PayCalendar, question: AccountQuestion | None, *, asks_price: bool,
) -> list[ConflictChoice]:
    """Return the chooser's rows for a bill's edit: what it asks of each.

    When the edit stated a new price, every conflicted row is listed for the
    price question, as before ruling **plan#3230**; when it only moved the
    account, only the rows the account question is asked of are.  Each row
    the account question is asked of carries its :class:`AskedAccount`.

    Args:
        conflict: The regeneration's conflict.
        kind: The per-kind config.
        calendar: The pass's calendar (:func:`build_conflict_choices`).
        question: :func:`account_question`'s answer; when *asks_price* is
            ``False`` it is not ``None`` and asks about at least one row,
            since the page then asks nothing else.
        asks_price: Whether the edit changed the definition's price history.

    Returns:
        The rows, oldest due date first.
    """
    listed = conflict if asks_price else RecurrenceConflict(
        overridden=list(question.asked),
    )
    choices = build_conflict_choices(listed, kind, calendar)
    if question is None:
        return choices
    return [
        replace(choice, account=question.asked.get(choice.row_id))
        for choice in choices
    ]


def move_the_rows_asked(
    kind: RecurrenceConflictKind, question: AccountQuestion | None,
    decisions: dict[int, str], ctx: BalanceContext,
) -> None:
    """Move the rows the owner answered "Move to" for, through the kind's resolver.

    Only ids the question offered to move (:meth:`AccountQuestion.movable`)
    are acted on, so a crafted form can neither move a row the page did not
    ask about nor one the new account's books would count twice.  The move
    itself is the engine's (``resolve_fn(..., "move", ...)``), which
    ownership-checks each id and reads the account off the row's own
    definition.  Run BEFORE the price answers
    (:func:`apply_conflict_decisions`): a row moved and handed back for its
    price is then its definition's whole and drops its hold, while one kept
    where it is keeps its hold (``use_the_template.UseRestore``).

    Args:
        kind: The per-kind config.
        question: :func:`account_question`'s answer; ``None`` moves nothing.
        decisions: :func:`parse_account_decisions`' map.
        ctx: The edit's read pass.
    """
    if question is None:
        return
    movable = question.movable()
    moving = [
        row_id for row_id, choice in decisions.items()
        if choice == _DECISION_USE and row_id in movable
    ]
    if moving:
        kind.resolve_fn(moving, "move", ctx)


def _schedule_to_regenerate(
    template: Any, before: PreEditTemplateState,
) -> GenerationSchedule | None:
    """Open the read pass an edit's regeneration runs in, or ``None`` where it runs none.

    ONE read pass: it pins the owner, the day and the baseline scenario, and its
    calendar is the one derivation the regeneration resolves against (plan step
    R7d-c-1).  **Built afresh at each call**, so what an Apply writes between the
    answers and the pass is in the pass that reads it.

    Args:
        template: See :func:`regenerate_or_conflict_chooser`.
        before: The template's pre-edit state.

    Returns:
        The schedule, or ``None`` for an owner with no baseline scenario, and for
        a template that neither has nor had a recurrence rule.
    """
    ctx = BalanceContext.build(current_user.id)
    if ctx.scenario is None:
        return None
    if not template.recurs and not before.had_recurrence_rule:
        return None
    return GenerationSchedule.for_pass(ctx, comes_on=before.comes_on)


def _apply_the_answers(
    template: Any, before: PreEditTemplateState, effective_from: date,
    kind: RecurrenceConflictKind, decisions: dict[int, str],
) -> str | None:
    """Apply a chooser's answers to the rows the edit's regeneration would hold back.

    Which rows those are is the regeneration's own decision, read and not
    written (``kind.preview_fn``), so an answer reaches exactly the rows the page
    could ask about.  Each row answered "Move to" moves first
    (:func:`move_the_rows_asked`), then each is kept or handed back
    (:func:`apply_conflict_decisions`).

    Args:
        template: See :func:`regenerate_or_conflict_chooser`.
        before: The template's pre-edit state.
        effective_from: The edit's effective date.
        kind: The per-kind config.
        decisions: :func:`parse_conflict_decisions`' map.

    Returns:
        :func:`apply_conflict_decisions`' sentence, or ``None``.
    """
    schedule = _schedule_to_regenerate(template, before)
    if schedule is None:
        return None
    ctx = schedule.ctx
    held = kind.preview_fn(
        template, schedule, ctx.scenario_id, effective_from=effective_from,
    )
    move_the_rows_asked(
        kind,
        account_question(
            template, before.account_id, held.overridden_ids, kind.model, ctx,
        ),
        parse_account_decisions(request.form), ctx,
    )
    return apply_conflict_decisions(
        kind=kind, allowed={*held.overridden_ids, *held.deleted_ids},
        decisions=decisions, ctx=ctx, effective_from=effective_from,
    )


def regenerate_or_conflict_chooser(
    template: Any,
    before: PreEditTemplateState,
    effective_from: date,
    kind: RecurrenceConflictKind,
    *,
    refuse: Callable[[], Response | None] | None,
) -> Response | None:
    """Regenerate a template's future rows, diverting to the conflict chooser.

    Shared by the transaction-template and transfer-template update routes
    (each passes its own :class:`RecurrenceConflictKind`).  Three acts, in this
    order and nowhere else: the chooser's answers, on its Apply
    (:func:`_apply_the_answers`); the door's refusal of what the save would leave
    (*refuse*); and one regeneration of the future instances the rule may rewrite
    (``kind.regenerate_fn``), over the baseline scenario and the owner's whole
    pay-period schedule.

    **The answers go FIRST** (task plan#4809, finding plan#2849).  They ran after
    the pass, which had skipped each row while its owner held it, and nothing
    asked again what the definition gives a row handed back.  Measured: a $200.00
    transfer on the 3rd, Mar 3 typed over, re-dated to the 10th at $250.00 and
    answered "Follow the template" left Mar 3 and Mar 10 both live, so checking
    ended March at $250.00 where one payment leaves $500.00; and a name, category
    or destination changed with the price never reached the row.  They go before
    the refusal too, which grades the rows as the save leaves them, and which
    rolls the answers back with the rest of the edit.

    When the edit collides with
    hand-edited (override / soft-deleted) upcoming instances the regeneration
    raises; the branch then depends on the submit and on whether this edit
    changed the definition's PRICE HISTORY, or moved a bill's ACCOUNT (ruling
    **plan#3230**, :func:`~app.routes._recurrence_account_question.account_question`):
    the chooser asks a keep-vs-use AMOUNT question of every conflicted row
    when the price changed, and a move-vs-keep ACCOUNT question of each live
    row changed by hand that the move would leave behind, one page for both:

      * Apply (chooser decisions present): the rows still held are the ones
        answered "Keep", so nothing is asked, and ``None`` is returned so the
        caller commits the edit together with the answers.  What "use" DOES is the same for both
        kinds since plan step X-au-f: the row is handed back to its definition
        and priced from the series on its own due date (ruling **R-JD**), and
        the pass then keeps, moves or removes it as any other of its rows; a
        bill's row kept on another account keeps its hold while its date stands
        (ruling **plan#3230**, ``use_the_template.UseRestore``).
      * First submit of an edit that changed the price history (the template
        STILL recurs, and its series differs from ``before.series``) or moved
        a bill with rows changed by hand to ask about: render the chooser,
        naming the price the edit stated as of *effective_from* and the
        account it moved to, ROLL BACK the pending edit (nothing is
        persisted), and return the chooser :class:`~flask.Response` for the
        caller to return.
      * Any other conflicting edit -- a rename / rule / flag change, or an
        edit to a definition whose amount is WORKED OUT (a salary profile's
        paycheck, a derive-mode loan payment), whose series the amount's
        write door never writes -- leaves the overrides as the regeneration
        preserved them and returns ``None`` so the caller commits.  This
        keep-silently branch is deliberate: nothing the user can see changed
        for those instances, so no prompt and no flash (the service still
        logs the override / delete counts for forensics).

    **No flag says whether the amount drives the rows, since plan step X-bp**
    (an edge case decided under ruling **R-BAL207**).  The transaction route
    passed ``amount_drives_instances=False`` for a salary-linked template and
    the transfer doors passed ``True`` always, so a derive-mode loan
    payment's edit asked "You changed it to $X" over a hand-edited payment
    while every row of it reads the loan's own figure.  The series answers
    both kinds: an edit of a definition that does not own its amount states
    no price, because both update doors refuse a typed amount for one
    (``_amount_version_actions.refuse_a_typed_worked_out_amount``) before
    the write door, which raises for one
    (``template_amount_service.set_amount``).  So its edit never changes the
    series and the question is never asked.

    **A CLEARED recurrence regenerates too**, and the guard that skipped it
    was the second half of a live defect (see
    :func:`resolve_recurrence_rule_for_update` for the first).  The gate used
    to be "the template has a rule NOW"; a user who set the pattern to
    "Does not repeat" therefore left every future instance the deleted rule
    had already generated sitting on the grid.  The gate is now "the template
    IS or WAS recurring", and on a cleared recurrence the regeneration deletes
    the untouched projected DATED rows from ``effective_from`` forward and
    generates nothing, because there is no rule left to generate from.  **An
    untouched projected UNDATED row survives that sweep** since finding
    **REC-516**: it answers no occurrence, so no rule ever named it and none
    dropped it, and it is retained as a conflict rather than deleted.  Settled rows are
    immutable and overridden ones raise as conflicts exactly as they do for
    any other edit (``_recurrence_maintain.classify_maintain_work``), and since
    plan steps R10-a and R10-b a row carrying the owner's own records is
    RETAINED rather than removed -- so clearing a recurrence destroys neither
    history, nor a deliberate per-instance change, nor anything the owner
    recorded against a row.

    A template that neither has nor had a rule is still skipped, and the
    distinction is load-bearing: a RULE-LESS transfer template's single
    Transfer is an ordinary auto-generated row, so a rename would otherwise
    sweep it away.  **That gate is what closes defect D16.**  A transfer that
    does not repeat used to carry a ``Once`` RULE, so it reached the
    regeneration below: the sweep hard-deleted the row and the pattern's own
    suppression guard generated nothing back.  Measured on a rename, with the
    transfer in a future period: 1 transfer + 2 shadows -> 0 + 0.  Plan step
    R2e-3 retired the pattern, so such a template is rule-less and this gate
    covers it.

    **The chooser additionally requires that the template STILL recurs**
    (:func:`~app.services.recurrence.definition_recurs`, the predicate the
    engine resolves a plan by, so an ARCHIVED template reads as not recurring
    here exactly as its plan resolves to nothing -- plan step R7d-g-3).  It asks one
    question -- "should your hand-edited instances move to the new amount?"
    -- and that question presumes future instances will be regenerated AT
    that amount.  On a cleared recurrence none will be, so the prompt would
    offer an amount decision about rows that are being deleted:
    measured before this guard, a clear-plus-amount edit rendered "Your other
    upcoming instances move to $99.99" over five rows the same request then
    removed.  Without the prompt the edit takes the keep-silently branch, so
    the hand-edited rows survive untouched -- the conservative answer, and the
    one the user can still revise on the grid.

    **The sweep is BASELINE-SCOPED.**  Only the baseline scenario is
    regenerated (as for every other edit), so rows this template generated
    into a non-baseline scenario are left in place -- and once the rule is
    deleted no later edit can reach them, because there is no recurrence left
    to clear a second time.

    Args:
        template: The edited template (its field updates already applied).
        before: The template's pre-edit state
            (:class:`PreEditTemplateState`) -- its price history and whether
            it named a recurrence rule.  Both are already overwritten on
            *template* by the time this runs.
        effective_from: The edit's effective date.
        kind: The per-kind config (:class:`RecurrenceConflictKind`).
        refuse: The door's refusal of the state the save would leave
            (``_recurrence_form_refusals.refuse_stranding_save``), asked once the
            answers are in and before the regeneration.  It answers ``None`` to
            let the save through, or the response to short-circuit to, the
            session rolled back.  ``None`` from a door that edits no definition,
            an unarchive or a loan's sync.

    Returns:
        The chooser response or the refusal to short-circuit to, or ``None`` to
        proceed to commit (no scenario, a template that neither has nor had a
        recurrence rule, no conflict, an edit that stated no new price and moved
        no bill's account over a row changed by hand, an edit that cleared the
        recurrence, or an Apply).
    """
    decisions = parse_conflict_decisions(request.form)
    stays_deleted = None
    if decisions is not None:
        stays_deleted = _apply_the_answers(
            template, before, effective_from, kind, decisions,
        )
    refused = None if refuse is None else refuse()
    if refused is not None:
        return refused
    schedule = _schedule_to_regenerate(template, before)
    if schedule is None:
        return None
    ctx = schedule.ctx
    try:
        kind.regenerate_fn(
            template, schedule, ctx.scenario_id, effective_from=effective_from,
        )
    except RecurrenceConflict as conflict:
        # The account half (ruling plan#3230), asked of the rows the pass
        # held back.  An Apply has its answers, so it asks nothing.
        question = None if decisions is not None else account_question(
            template, before.account_id, conflict.overridden, kind.model, ctx,
        )
        # **A conflict is not automatically a QUESTION** (plan step R10-a,
        # adversarial review).  The price question asks one thing -- keep
        # this instance's amount or hand it back to the template -- and
        # ``build_conflict_choices`` builds its rows from ``overridden`` and
        # ``deleted`` alone.  A RETAINED row has no such question: the pass
        # already left it untouched.  Without the first operand a
        # retained-only conflict rendered the chooser over an EMPTY list and
        # then rolled the edit back below, so an ordinary amount change
        # silently did nothing and said "some upcoming instances were
        # hand-edited" over no instances.  The account question asks only
        # when it has a row to ask about; an empty one still names the move
        # on a page the price opens.
        asks_price = (
            decisions is None and bool(conflict.overridden or conflict.deleted)
            and template_amount_service.series_image(template) != before.series
        )
        asks_account = question is not None and bool(question.asked)
        if definition_recurs(template) and (asks_price or asks_account):
            chooser = render_recurrence_conflict_chooser(
                ConflictChooserContext(
                    # Built HERE, before the rollback below, because this is
                    # where the read pass is: the rows are dated off
                    # ``ctx.calendar()`` -- the SAME calendar
                    # ``kind.regenerate_fn`` just resolved against, never a
                    # second derivation of it (the shape of ledger row
                    # **P68**, closed by C2-f3c; **P69** is its open sibling).
                    choices=choices_asked(
                        conflict, kind, ctx.calendar(), question,
                        asks_price=asks_price,
                    ),
                    template_name=template.name,
                    # The price the edit STATED, as of the date it stated it
                    # from (plan step X-bp) -- not the newest, which a later
                    # scheduled price holds.  The series changed, which only
                    # the write door does and only for a definition owning
                    # its amount, so the rule answers rather than refusing.
                    new_amount=stated_price(
                        template, effective_from,
                        subject=(
                            f"{type(template).__name__} {template.id}'s price "
                            f"from {effective_from.isoformat()}"
                        ),
                    ) if asks_price else None,
                    moved_to=None if question is None else question.moved_to.name,
                    effective_from=effective_from,
                    action_url=url_for(
                        kind.update_endpoint, template_id=template.id,
                    ),
                    cancel_url=url_for(_RECURRING_LIST_ENDPOINT),
                ),
                request.form,
            )
            db.session.rollback()
            # No retained notice on this path: the rollback above discards the
            # whole pending edit, so telling the owner what a pass "kept" would
            # describe a pass that no longer happened.  The notice fires on the
            # two paths that reach the caller's commit, below.
            return chooser
        flash_retained_notice(conflict.retained)
    # Said only here, past the refusal and the pass: either would have rolled the
    # answer it reports back.
    if stays_deleted is not None:
        flash(stays_deleted, "warning")
    return None


__all__ = [
    "ConflictChoice",
    "ConflictChooserContext",
    "PreEditTemplateState",
    "RecurrenceConflictKind",
    "apply_conflict_decisions",
    "build_conflict_choices",
    "parse_conflict_decisions",
    "regenerate_or_conflict_chooser",
    "render_chooser_page",
    "render_recurrence_conflict_chooser",
]
