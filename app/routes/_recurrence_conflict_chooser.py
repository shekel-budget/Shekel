"""
Shekel Budget App -- Recurring-definition regeneration and its conflict chooser
(Loop B, P3)

The second half of a template edit.  :mod:`app.routes._recurrence_form_helpers`
resolves what the template's recurrence now IS; this module re-drives the rows
that recurrence already generated, and mediates the one case where doing so
would overwrite something the user changed by hand.

The flow, shared verbatim by the transaction-template and transfer-template
update routes (each supplying its own :class:`RecurrenceConflictKind`):

* :func:`~app.routes._recurrence_regenerate.regenerate_or_conflict_chooser` --
  the entry point, in :mod:`app.routes._recurrence_regenerate` since the merge
  of ``dev`` at task#5011 took this module past the 1,000-line ceiling.
  Applies the user's chooser decisions when the submit carries them, then
  regenerates the future instances the rule may rewrite, and on a collision
  nobody has answered decides between rendering the chooser and committing
  silently.  It asks this module for everything below.
* :func:`render_recurrence_conflict_chooser` -- renders the full-page chooser,
  echoing the submitted edit as hidden inputs so Apply re-runs it.
* :func:`parse_conflict_decisions` / :func:`apply_conflict_decisions` -- read
  the chooser's per-instance keep/use decisions back and act on them.
* :func:`choices_asked` -- which rows a save asks about, and what of each
  (:class:`SaveQuestions`): its price, its place on the schedule, its account.
* :func:`parse_account_decisions` / :func:`move_the_rows_asked` -- the ACCOUNT
  half of an edit (**ruling#3230**, task#3237, task#6540): a save that moves a
  bill to another account, or changes either of a transfer's two, asks, for each
  unpaid row changed by hand, "Move to <accounts>" or "Keep on <accounts>", on
  the same page as the price when both changed.  Which rows are asked is
  :mod:`app.routes._recurrence_account_question`'s.

Split out of ``_recurrence_form_helpers`` when that module reached the
1,000-line cap (plan step R2e-1).  The seam is the one that module's own
docstring already drew: resolving a rule from a form payload and regenerating a
template's instances are different jobs with different collaborators, sharing
only the two routes that call both.

Route-layer module (leading underscore = route-internal) rather than a service
because it renders the chooser with Flask's ``render_template``;
``CLAUDE.md::Architecture`` keeps services isolated from Flask globals.
"""
from collections.abc import Collection
from dataclasses import dataclass, replace
from datetime import date
from decimal import Decimal
from enum import Enum
from typing import Any, NamedTuple

from flask import render_template

from app.exceptions import RecurrenceConflict
from app.extensions import db
from app.routes._recurrence_account_question import (
    AccountQuestion,
    AskedAccount,
)
from app.services.amount_ownership import owns_its_amount
from app.services.balance_at import BalanceContext
from app.services.cash_ledger import own_amounts_by_key
from app.services.generation_schedule import TakesEffect
from app.services.pay_calendar import FiledRow
from app.services.recurrence import definition_recurs
from app.services.transfer_legs import cell_key, item_of
from app.services.use_the_template import PassAhead
from app.utils.digit_strings import parse_row_id


#
# When a template edit's regeneration collides with hand-edited upcoming
# instances, the update route shows a full-page chooser: keep each override
# or move it to the template's new value.  These helpers are shared by the
# transaction-template and transfer-template update routes; each passes its
# own model, engine functions and update endpoint, so the flow stays DRY
# across the two kinds.

_CONFLICT_APPLY_MARKER = "conflict_apply"
_CONFLICT_DECISION_PREFIX = "conflict_decision_"
# The account half's radios (ruling#3230) carry the SAME two values as
# the price half's, "use" meaning Move: the page's "Keep all" and "Follow the
# template for all" then set both halves of every row
# (``static/js/conflict_chooser.js`` selects radios by value).
_ACCOUNT_DECISION_PREFIX = "conflict_account_"
_DECISION_KEEP = "keep"
_DECISION_USE = "use"


class Follow(Enum):
    """What "follow the template" does to one conflicted row, so what the page calls it.

    * ``PRICE`` -- hands it back to its definition, which prices it on its own due date;
    * ``RESTORE`` -- brings a deleted one back;
    * ``REMOVE`` -- removes it: the schedule has none that day any more, and nothing but
      its owner's change keeps it (task#6204,
      :attr:`~app.exceptions.RecurrenceConflict.goes_if_followed`).
    """

    PRICE = "price"
    RESTORE = "restore"
    REMOVE = "remove"


class ShownAmount(NamedTuple):
    """What a row asked about comes to once the save is made, and whose figure that is.

    Attributes:
        figure: The row's OWN amount as the save leaves it (:func:`build_conflict_choices`).
        is_its_own: Whether the row has an amount of its own
            (:func:`~app.services.amount_ownership.owns_its_amount`): its owner typed it
            over.  **Only then is the figure one to keep** (step#5216's task#6440).  A row
            only moved is worth what its schedule makes it, so the page names that beside
            the row, as what it comes to once saved, and never on the "Keep" button.
    """

    figure: Decimal
    is_its_own: bool


@dataclass(frozen=True)
class ConflictChoice:
    """One conflicted upcoming instance, shaped for a chooser row.

    Attributes:
        row_id: The Transaction / Transfer id the decision applies to.
        due_date: The instance's due date, used to order and label the row
            chronologically.  Never ``None``: a row or transfer of a
            definition always shows a day, and only those are listed here.
        period_label: The owning pay period's DERIVED label (e.g.
            ``"02/21 - 03/06"``) -- ``DerivedPeriod.label``, off the pass's own
            calendar, since pay-calendar plan step C4-a-5.  It was
            ``row.pay_period.label``, the ORM accessor that formats the STORED
            ``end_date``, which no other screen in the application reads.
        name: The instance's own name.  A page asking about one definition
            names it once and shows this nowhere; a card's terms change can
            ask about several payments on one page, and says which each is.
        amount: What it comes to once saved, and whether that is an amount of its
            own, which the "Keep" side of the toggle then names (:class:`ShownAmount`).
        follow: What the "Use" side does to it (:class:`Follow`), or ``None``
            when the page asks only about its account.
        account: What the page asks about the row's ACCOUNTS when an
            edit moved its definition (**ruling#3230**, :class:`AskedAccount`), or
            ``None`` when it asks nothing about them -- every row of a page
            that is not an account move, and on one that is, a deleted
            row or a row already on the new accounts.
    """

    row_id: int
    due_date: date
    period_label: str
    name: str
    amount: ShownAmount
    follow: Follow | None
    account: AskedAccount | None = None

    @property
    def asks_follow(self) -> bool:
        """Whether the page asks to keep it or follow the template."""
        return self.follow is not None

    @property
    def is_deleted_conflict(self) -> bool:
        """Whether it is deleted: Keep leaves it so, and Use brings it back."""
        return self.follow is Follow.RESTORE

    @property
    def is_off_schedule(self) -> bool:
        """Whether the schedule has none that day any more, so Use removes it."""
        return self.follow is Follow.REMOVE


@dataclass(frozen=True)
class SaveQuestions:
    """What a definition's save asks about its rows changed by hand.

    Attributes:
        follows: The ids of the rows asked whether they are kept as their owner left them
            or handed back to the definition: about an amount of their own when the edit
            changed the price, or about staying when it takes them off the schedule
            (``_recurrence_regenerate._EditPass.asked_to_follow``).
        account: :func:`~app.routes._recurrence_account_question.account_question`'s
            answer (**ruling#3230**); ``None`` when the edit moved no definition.
    """

    follows: frozenset[int]
    account: AccountQuestion | None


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

    The account half of an edit (**ruling#3230**): ``"use"`` is
    "Move to <the new accounts>", ``"keep"`` is "Keep on <its
    accounts>".  Read only on an Apply (:func:`parse_conflict_decisions`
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
    conflict, kind: "RecurrenceConflictKind", ctx: BalanceContext,
) -> list[ConflictChoice]:
    """Load the conflicted rows and shape them for the chooser.

    ``conflict.overridden`` / ``conflict.deleted`` are ids of ``kind.model`` (a
    Transaction or Transfer).  Which of the two a row is in is not asked: one typed
    over and then deleted is in the first, and to its owner it is a deleted one.
    Rows are returned chronologically so the chooser reads
    top-to-bottom in time order.  A vanished id (deleted between the raise
    and this load) is skipped.

    **The "Keep $X" figure is RESOLVED, not read off the amount column** (plan
    step X-au-c2b, added when an adversarial review found this reader).  It read
    ``getattr(row, amount_attr)`` -- the very column a derived row does not
    carry -- and rendered it through ``money()`` on a live screen, so the
    chooser would have offered "Keep $" with nothing after it at the first
    per-kind cutover.

    **The rows are priced as ONE set, against the edit's read pass** (
    step#4093, ruling#4123): pricing one row is private to the
    amount model, so the conflicted rows go to
    :func:`~app.services.cash_ledger.own_amounts_by_key` together, each as its
    own plan item (:func:`~app.services.transfer_legs.item_of`: a
    transaction itself, a transfer its from-side leg, valued as the
    transfer), and the door loads what pricing them reads before it prices.
    **It is the row's OWN amount** (plan step balance:X-ax,
    ruling#3978): "Keep $X" is the figure the choice keeps or replaces, and
    money a carry-forward rolled into the row stays on top whichever is
    chosen, so offering the total would offer to drop it.  **And "Keep" names it only
    where the row states it** (:class:`ShownAmount`): a derived row's is what the save
    makes it, which its owner never had.
    The basis is the pass's (``ctx.amounts()``), the one the regeneration
    that raised ran under: every conflicted row is the pass's owner's and in
    the scenario the regeneration selected it from
    (``_recurrence_maintain._rows_in_periods`` filters on it), so the pass's
    basis prices each as a basis pinned off the row's own columns would.
    Each kind supplied a one-row resolver (``RecurrenceConflictKind
    .resolve_amount``) until then, building a basis per row, so N conflicted
    loan payments resolved their loan N times; the door asks one basis
    whatever the kind, so the kind supplies only the model the ids name.

    **The period LABEL comes off the CALENDAR** (pay-calendar plan step
    C4-a-5).  It was ``row.pay_period.label`` -- the ORM accessor, which formats
    the STORED ``end_date`` while every other screen formats the derived one,
    so on a period whose stored end has gone stale (findings **P12** / **P28**)
    this page and the grid named one paycheck two ways.  ``PayPeriod.label`` is
    deleted with this step, so the wrong source is unreachable rather than
    merely unused.

    **``require_period`` cannot refuse here, and it is the right twin anyway.**
    ``overridden_ids`` and ``deleted_ids`` are appended in ONE place --
    ``_recurrence_maintain._hold_back``, called from
    ``classify_maintain_work``'s ``for row in existing`` loop -- and BOTH
    engines build ``existing`` through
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

    **It takes the read PASS rather than its calendar**, because the pass
    holds both things the rows are drawn from: the calendar they are dated
    off and the basis they are priced against, so neither is a second
    derivation of what ``kind.regenerate_fn`` just resolved under.

    Args:
        conflict: The raised :class:`~app.exceptions.RecurrenceConflict`.
        kind: The per-kind config (:class:`RecurrenceConflictKind`); its
            ``model`` is read here.
        ctx: The edit's read pass, the one ``kind.regenerate_fn`` resolved
            against: its calendar dates the rows and its basis prices them.

    Returns:
        One :class:`ConflictChoice` per surviving conflicted row, oldest due
        date first.

    Raises:
        AmountUnresolvable: From the amount model, for a conflicted row whose
            rule cannot price it.  A refusal is never a fallback.
    """
    rows = [
        row for row in (
            db.session.get(kind.model, row_id)
            for row_id in (*conflict.overridden, *conflict.deleted)
        )
        if row is not None
    ]
    budgets = own_amounts_by_key((item_of(row) for row in rows), ctx.amounts())
    calendar = ctx.calendar()
    goes = conflict.goes_if_followed
    choices = [
        ConflictChoice(
            row_id=row.id,
            due_date=row.due_date,
            period_label=calendar.require_period(FiledRow.for_row(row)).label,
            name=row.name,
            amount=ShownAmount(budgets[cell_key(item_of(row))], owns_its_amount(row)),
            follow=_follow_of(row, goes),
        )
        for row in rows
    ]
    choices.sort(key=lambda choice: choice.due_date)
    return choices


def _follow_of(row: Any, goes: Collection[int]) -> Follow:
    """Return what following the template does to *row*, a conflicted one.

    Args:
        row: The Transaction or Transfer.
        goes: :attr:`~app.exceptions.RecurrenceConflict.goes_if_followed`.

    Returns:
        The :class:`Follow`.
    """
    if row.is_deleted:
        return Follow.RESTORE
    return Follow.REMOVE if row.id in goes else Follow.PRICE


@dataclass(frozen=True)
class RecurrenceConflictKind:
    """Per-kind config for the recurring-definition edit + conflict flow.

    The transaction-template and transfer-template update routes differ
    only in the row model and the engine functions and endpoint that
    regenerate, preview, resolve and re-edit it; bundling those five lets
    :func:`~app.routes._recurrence_regenerate.regenerate_or_conflict_chooser`
    and the chooser helpers stay one shared, kind-agnostic implementation.

    **What a row is worth is no longer a per-kind field**
    (step#4093).  A ``resolve_amount`` callable rode here, the kind's one-row
    amount rule, until pricing one row became private to the amount model
    (ruling#4123); the chooser prices its rows as one set through the
    amount model's door, which tells a transaction from a transfer itself
    (:func:`build_conflict_choices`).

    Attributes:
        model: The instance row model (Transaction / Transfer) whose ids the
            conflict carries.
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
            ahead)`` callable, returning the sentence naming the
            picked rows it left deleted, or ``None``.  Both kinds have the same
            shape since plan step X-au-f (ruling **R-JD**); the transfer side
            carried a ``new_amount=`` until then, and both took the owner's id
            rather than the read pass until ruling **R-BAL253**.
            Its actions are "keep", "update" (use) and "move"
            (**ruling#3230**).
        update_endpoint: The kind's update-route endpoint, resolved with the
            template id for the chooser's Apply action.
    """

    model: Any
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
        template: The edited definition, its edit applied: the framing sentence
            says its new name, and whether it repeats says what the page tells of
            its other rows.
        new_amount: The price the edit stated, as of ``takes_effect.amount_from``: the
            framing sentence's figure, because the definition's price did
            change and that is what the page is asking about.  It was the
            NEWEST stated price until plan step X-bp, which is a different
            figure whenever a later price is scheduled.  It is NOT the "Use"
            side's figure for either kind -- "use" hands a row back to its
            definition (ruling **R-JD**).  ``None`` when the edit stated no
            new price and the page asks only about the account
            (**ruling#3230**).
        moved_to: The account the edit moved a bill to, or the two it leaves a
            transfer between, as the page names them, when
            it asks whether the rows changed by hand move too
            (**ruling#3230**); ``None`` when it asks no account question.
            What is asked of each row is the row's own (:attr:`ConflictChoice.follow`,
            :attr:`ConflictChoice.account`), so no field here says it.
        takes_effect: The days the edit's changes do (framing sentence): the amount
            of a new schedule can start on another day than the account moves.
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
    template: Any
    new_amount: Decimal | None
    moved_to: str | None
    takes_effect: TakesEffect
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
            rows, where Apply and Cancel go, and the sentences around them.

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
        template_name=ctx.template.name,
        repeats=definition_recurs(ctx.template),
        new_amount=ctx.new_amount,
        moved_to=ctx.moved_to,
        takes_effect=ctx.takes_effect,
        action_url=ctx.action_url,
        cancel_url=ctx.cancel_url,
    )


def apply_conflict_decisions(
    *,
    kind: RecurrenceConflictKind,
    allowed: Collection[int],
    decisions: dict[int, str],
    ctx: BalanceContext,
    ahead: PassAhead,
) -> str | None:
    """Apply the chooser's per-instance keep/use decisions.

    Only *allowed* ids, the rows a pass genuinely holds back and the page asks about,
    are acted on; a submitted id outside them is ignored, so the chooser can never
    mutate an arbitrary owned row.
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
        ahead: The pass that follows, which says whether a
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
    stays_deleted = kind.resolve_fn(use_ids, "update", ctx, ahead=ahead)
    kind.resolve_fn(keep_ids, "keep", ctx)
    return stays_deleted


def choices_asked(
    conflict: RecurrenceConflict, kind: RecurrenceConflictKind,
    ctx: BalanceContext, questions: SaveQuestions,
) -> list[ConflictChoice]:
    """Return the chooser's rows for a definition's edit: what it asks of each.

    Listed are the rows asked to be kept or handed back and those the account question is
    asked of, each of which carries its :class:`AskedAccount`.

    Args:
        conflict: The regeneration's conflict.
        kind: The per-kind config.
        ctx: The edit's read pass (:func:`build_conflict_choices`).
        questions: What the save asks (:class:`SaveQuestions`).

    Returns:
        The rows, oldest due date first; none when the save has nothing to ask.
    """
    on_account = {} if questions.account is None else questions.account.asked
    asked = {*on_account, *questions.follows}
    # Only a row the page may ask about is priced.
    listed = RecurrenceConflict(
        overridden=[row_id for row_id in conflict.overridden if row_id in asked],
        deleted=[row_id for row_id in conflict.deleted if row_id in asked],
        retained=conflict.retained, off_schedule=conflict.off_schedule,
    )
    return [
        replace(
            choice, account=on_account.get(choice.row_id),
            follow=choice.follow if choice.row_id in questions.follows else None,
        )
        for choice in build_conflict_choices(listed, kind, ctx)
    ]


def move_the_rows_asked(
    kind: RecurrenceConflictKind, question: AccountQuestion | None,
    decisions: dict[int, str], ctx: BalanceContext, ahead: PassAhead,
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
        ahead: The pass that follows: a row goes to the accounts of the day it leaves it
            on.
    """
    if question is None:
        return
    movable = question.movable()
    moving = [
        row_id for row_id, choice in decisions.items()
        if choice == _DECISION_USE and row_id in movable
    ]
    if moving:
        kind.resolve_fn(moving, "move", ctx, ahead=ahead)


__all__ = [
    "ConflictChoice",
    "ConflictChooserContext",
    "Follow",
    "RecurrenceConflictKind",
    "SaveQuestions",
    "ShownAmount",
    "apply_conflict_decisions",
    "build_conflict_choices",
    "choices_asked",
    "move_the_rows_asked",
    "parse_account_decisions",
    "parse_conflict_decisions",
    "render_chooser_page",
    "render_recurrence_conflict_chooser",
]
