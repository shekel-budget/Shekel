"""
Shekel Budget App -- a Recurring definition's edit re-drives its rows, or asks

The entry point of a template edit's second half, shared verbatim by the
transaction-template and transfer-template update routes (each supplying its
own :class:`~app.routes._recurrence_conflict_chooser.RecurrenceConflictKind`):

* :func:`regenerate_or_conflict_chooser` -- applies the user's chooser
  decisions when the submit carries them, then regenerates the future
  instances the rule may rewrite, and on a collision nobody has answered
  decides between rendering the chooser and committing silently.
* :class:`PreEditTemplateState` -- what the template looked like before the
  edit, which the update route captures so that decision can ask what this
  edit CHANGED.

And beside it the same pass for a definition nobody is editing:

* :func:`regenerate_unedited` -- an unarchive's rows, or a loan payment's whose
  start its loan moved, brought into line with the definition as it stands.

The chooser itself -- the page, and reading and acting on its per-row price
and account answers -- is :mod:`app.routes._recurrence_conflict_chooser`'s;
this module asks it and acts on what it reads.  Split out of that module when
the merge of ``dev`` at task#5011 took it past the 1,000-line ceiling.
The seam is the one that module's docstring already drew between its entry
point and the chooser's helpers, so the dependency runs one way: the chooser
names nothing here.

Route-layer module (leading underscore = route-internal) rather than a service
because it consumes Flask ``flash`` / ``request`` / ``url_for`` and
``current_user``; ``CLAUDE.md::Architecture`` keeps services isolated from
Flask globals.
"""
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from types import MappingProxyType
from typing import Any, NamedTuple

from flask import Response, flash, request, url_for
from flask_login import current_user

from app.exceptions import RecurrenceConflict
from app.extensions import db
from app.routes._recurrence_account_question import account_question
from app.routes._recurrence_conflict_chooser import (
    ConflictChooserContext,
    RecurrenceConflictKind,
    SaveQuestions,
    apply_conflict_decisions,
    choices_asked,
    move_the_rows_asked,
    parse_account_decisions,
    parse_conflict_decisions,
    render_recurrence_conflict_chooser,
)
from app.routes._retained_notice import flash_retained_notice
from app.services.amount_ownership import owns_its_amount
from app.services.balance_at import BalanceContext
from app.services.cash_ledger import DefinitionDay, stated_prices
from app.services.definition_accounts import MoneyAccounts
from app.services.generation_schedule import (
    GenerationSchedule,
    TakesEffect,
    an_edits_reach,
)
from app.services.period_population import retained_by_the_unedited_pass
from app.services.recurrence import RowsComeOn, definition_recurs
from app.services.recurrence_engine import RegenerationPreview
from app.services.template_amount_service import current_series
from app.services.use_the_template import (
    PassAhead,
    changed_by_hand,
    takes_its_definitions_price,
)
from app.utils.by_day import ByDay
from app.utils.dates import display_today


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
    A door that edits no definition captures none
    and asks nothing (:func:`regenerate_unedited`).

    Attributes:
        series: The template's price history before the edit, as values
            (:func:`~app.services.template_amount_service.series_image`; the
            first price's date is ``None``), which the save names what it dropped from
            (``_edit_form_amount.say_which_later_entry_went``).
        series_number: Which of its price series that was
            (:func:`~app.services.template_amount_service.current_series`).  Another one
            afterwards says the save began a schedule, by adding one or changing how
            often it repeats (step#5216's task#6205 and task#6441), which the amount's
            write door asks: the amount is then the new schedule's.
        had_recurrence_rule: Whether the template named a recurrence rule
            before the edit.  Distinguishes "the user just cleared the
            recurrence" -- which MUST re-drive the generated instances -- from
            "this template never recurred", which must not: a RULE-LESS
            transfer template's single generated Transfer is an ordinary
            auto-generated row, so sweeping on a rename would silently delete
            it.
        accounts: The accounts it moved money in before the edit, by day
            (:func:`~app.services.definition_accounts.accounts_of`): a bill's one, a
            transfer's two.  The account question compares them with those the edit
            leaves (**ruling#3230**, :func:`account_question`).
        category_id: The category it was filed under before the edit.  A
            definition that does not repeat takes every row it holds to a new
            one, paid ones too (``definition_edit``, step#6229), and only
            when the edit changed it.
        comes_on: What the save says of the rows it adds to a card
            (:func:`~app.services.recurring_definition.rows_an_edit_adds`).  Taken
            here because the save overwrites the stored start and the occurrences
            it is read against.
        by_hand_off_schedule: The ids of the unpaid rows changed by hand its schedule had
            nothing for before the edit
            (:func:`~app.services.off_schedule.by_hand_off_schedule`).  The save asks about
            the others it has nothing for (task#6204), so one an earlier save's "Keep" left
            off the schedule is not asked about again.
    """

    series: tuple[tuple[date | None, Decimal], ...]
    series_number: int
    had_recurrence_rule: bool
    accounts: ByDay[MoneyAccounts]
    category_id: int | None
    comes_on: RowsComeOn
    by_hand_off_schedule: frozenset[int]


class _RowsHeld(NamedTuple):
    """The rows a pass holds back for their owner, and where those it moves will be.

    Attributes:
        model: The row model *held*'s ids name.
        held: What the pass holds back.
        goes_to: ``{row id: the id of the paycheck the pass puts it in}`` for those it moves
            to their new date, before it has.  None once it has run, as when the page is
            drawn: a row is then where the save leaves it.
    """

    model: Any
    held: RecurrenceConflict
    goes_to: Mapping[int, int] = MappingProxyType({})

    @property
    def rows(self) -> tuple:
        """The rows changed by hand that :attr:`held` names, vanished ones left out."""
        rows = (
            db.session.get(self.model, row_id)
            for row_id in (*self.held.overridden, *self.held.deleted)
        )
        return tuple(row for row in rows if row is not None)


class _EditPass(NamedTuple):
    """The pass an edit's regeneration runs in.

    Attributes:
        schedule: Its :class:`~app.services.generation_schedule.GenerationSchedule`, told the
            day the edit takes effect.
        reach: The first day whose paycheck it adds rows to and removes them from
            (:func:`~app.services.generation_schedule.an_edits_reach`), which every act of
            the pass is bounded by: its preview, the answers and the regeneration.
        regenerates: Whether the definition repeats, or did before the edit.  One that
            does neither is regenerated by no save, whose sweep would delete its rows
            (defect **D16**); the update doors write them, all but those changed by hand.
    """

    schedule: GenerationSchedule
    reach: date
    regenerates: bool

    @property
    def ctx(self) -> BalanceContext:
        """The read pass, whose scenario, calendar and prices the page reads."""
        return self.schedule.ctx

    def decided(
        self, template: Any, kind: RecurrenceConflictKind,
    ) -> RegenerationPreview:
        """Return what the edit's pass would do to the rows there are, unwritten.

        Args:
            template: The edited definition.
            kind: The per-kind config.

        Returns:
            The kind's preview; for a definition that does not regenerate, one that holds
            back the rows its save leaves to their owner and does nothing else.
        """
        if self.regenerates:
            return kind.preview_fn(
                template, self.schedule, self.ctx.scenario_id, effective_from=self.reach,
            )
        by_hand = changed_by_hand(template, self.ctx)
        return RegenerationPreview(
            rewrites={}, retires=frozenset(), kept=frozenset(by_hand),
            held=RecurrenceConflict(overridden=by_hand),
        )

    def run(
        self, template: Any, kind: RecurrenceConflictKind,
    ) -> RecurrenceConflict | None:
        """Run the edit's pass, and return what it held back for the owner, if anything.

        Args:
            template: See :meth:`decided`.
            kind: See :meth:`decided`.

        Returns:
            The conflict it raised, or ``None``.
        """
        if not self.regenerates:
            return self.decided(template, kind).held
        try:
            kind.regenerate_fn(
                template, self.schedule, self.ctx.scenario_id, effective_from=self.reach,
            )
        except RecurrenceConflict as conflict:
            return conflict
        return None

    def repriced(self, template: Any, asked: _RowsHeld) -> frozenset[int]:
        """Return which rows changed by hand a price the edit stated is a question about.

        **Those the edit's own day reaches** (step#5216, its task#6205): it changes no price
        for a row it leaves in a paycheck that ends before the day it takes effect.  The pass
        holds such a row back all the same, since the edit may take it off the schedule or
        move it to another account.  A definition that does not regenerate has no such day:
        its save writes every unpaid row it holds.

        **And that read the series the price was stated in.**  One left by
        an older schedule keeps that schedule's price (step#5216's task#6205,
        **ruling#4960**), so "Follow the template" would offer it a figure it never costs.

        **And, of the live ones, only one with an amount of its own**
        (:func:`~app.services.amount_ownership.owns_its_amount`, step#5216's task#6440).
        ``is_override`` says a row is its owner's, which moving it to another paycheck
        makes it as surely as typing over its amount.  One only moved has no amount to
        keep: it costs what its definition does on its due date whichever way it is
        answered, and it stays in the paycheck its owner chose (**ruling#5682**).

        **Nor is the line where money left over waits beside a bill**, live or deleted
        (:func:`~app.services.use_the_template.takes_its_definitions_price`, step#6530):
        the money on it is no price of its definition's.

        Args:
            template: The edited definition, its rule written and its price stated.
            asked: The rows the pass holds back.

        Returns:
            Their ids, live and deleted ones alike and a vanished one left out; none when
            the edit stated no price.
        """
        if self.schedule.takes_effect.amount_from is None:
            return frozenset()
        current = current_series(template)
        calendar = self.ctx.calendar()

        def _before_the_edit(row):
            """Whether *row* is left in a paycheck this price does not reach."""
            goes_to = asked.goes_to.get(row.id)
            return self.regenerates and self.schedule.is_before_the_edit(
                row, None if goes_to is None else calendar.period_by_id(goes_to),
            )

        return frozenset(
            row.id for row in asked.rows
            if row.series_number == current
            and not _before_the_edit(row)
            and (row.is_deleted or owns_its_amount(row))
            and takes_its_definitions_price(row)
        )

    def asked_to_follow(
        self, template: Any, before: PreEditTemplateState, asked: _RowsHeld,
    ) -> frozenset[int]:
        """Return which rows changed by hand the save asks to keep or hand back.

        **The one statement of it, read by the page and by its Apply**, so an answer
        reaches a row the page asked and no other: those whose price is a question
        (:meth:`repriced`), and those the saved schedule has nothing for that no earlier
        save left off it (task#6204, **ruling#5684**), whichever way their owner changed
        them.

        **A deleted row the schedule no longer names is not one** (task#6204): the pass
        would remove it if it were brought back, so either answer leaves it gone.

        **None is asked where the definition no longer repeats**
        (:func:`~app.services.recurrence.definition_recurs`): there is no schedule to hand
        a row back to.  Its account is still a question (:func:`account_question`).

        Args:
            template: See :meth:`repriced`.
            before: Its pre-edit state.
            asked: See :meth:`repriced`.

        Returns:
            Their ids.
        """
        if not definition_recurs(template):
            return frozenset()
        questions = self.repriced(template, asked) | (
            asked.held.goes_if_followed - before.by_hand_off_schedule
        )
        return questions - {
            row.id for row in asked.rows
            if row.is_deleted and row.id in asked.held.off_schedule
        }


def _pass_of(
    template: Any, before: PreEditTemplateState, takes_effect: TakesEffect,
) -> _EditPass | None:
    """Open the read pass an edit's regeneration runs in, or ``None`` where it runs none.

    ONE read pass: it pins the owner, the day and the baseline scenario, and its
    calendar is the one derivation the regeneration resolves against (plan step
    R7d-c-1).  **Built afresh at each call**, so what an Apply writes between the
    answers and the pass is in the pass that reads it.

    Args:
        template: See :func:`regenerate_or_conflict_chooser`.
        before: The template's pre-edit state.
        takes_effect: When the edit does.

    Returns:
        The :class:`_EditPass`, or ``None`` for an owner with no baseline scenario.
    """
    ctx = BalanceContext.build(current_user.id)
    if ctx.scenario is None:
        return None
    return _EditPass(
        GenerationSchedule.for_pass(
            ctx, comes_on=before.comes_on, takes_effect=takes_effect,
        ),
        reach=an_edits_reach(template, ctx, takes_effect.on),
        regenerates=template.recurs or before.had_recurrence_rule,
    )


def _apply_the_answers(
    template: Any, before: PreEditTemplateState, takes_effect: TakesEffect,
    kind: RecurrenceConflictKind, decisions: dict[int, str],
) -> str | None:
    """Apply a chooser's answers to the rows the edit's regeneration would hold back.

    Which rows those are is the regeneration's own decision, read and not
    written (:meth:`_EditPass.decided`), and which of them the save asked about is the page's
    own rule (:meth:`_EditPass.asked_to_follow`), so an answer reaches exactly the rows
    the page could ask about.  Each row answered "Move to" moves first
    (:func:`move_the_rows_asked`), then each is kept or handed back
    (:func:`apply_conflict_decisions`).

    Args:
        template: See :func:`regenerate_or_conflict_chooser`.
        before: The template's pre-edit state.
        takes_effect: When the edit does.
        kind: The per-kind config.
        decisions: :func:`parse_conflict_decisions`' map.

    Returns:
        :func:`apply_conflict_decisions`' sentence, or ``None``.
    """
    edit = _pass_of(template, before, takes_effect)
    if edit is None:
        return None
    ctx = edit.ctx
    preview = edit.decided(template, kind)
    held = preview.held
    ahead = PassAhead(edit.reach, preview.days_left)
    asked_to_follow = edit.asked_to_follow(template, before, _RowsHeld(
        kind.model, held,
        {row_id: left.pay_period_id for row_id, left in preview.rewrites.items()},
    ))
    move_the_rows_asked(
        kind,
        account_question(
            template, before.accounts,
            {row_id: preview.rewrites.get(row_id) for row_id in held.overridden},
            kind.model, ctx,
        ),
        parse_account_decisions(request.form), ctx, ahead,
    )
    return apply_conflict_decisions(
        kind=kind, allowed=asked_to_follow,
        decisions=decisions, ctx=ctx, ahead=ahead,
    )


def _stated_from(template, amount_from: date) -> Decimal:
    """Return the price an edit STATED, as of the day it stated it from.

    The chooser's new price (plan step X-bp): not the newest, which a later
    scheduled price holds.  The series changed, which only the write door
    does and only for a definition owning its amount, so rule 3 answers
    rather than refusing.  Asked of the amount model's set door for a stated
    price (``cash_ledger.stated_prices``, ruling#4162), a set of the one
    definition the edit changed: it is the series the edit wrote, not the
    cash a row of a manual loan payment would cost with its standing extra.

    Args:
        template: The edited definition, its new series staged.
        amount_from: The first day the edit's price is in effect.

    Returns:
        The definition's stated price on *amount_from*.

    Raises:
        AmountUnresolvable: The definition does not own its price, or its
            series is empty -- neither reachable once the series changed.
    """
    ask = DefinitionDay(template, amount_from)
    return stated_prices({
        ask: (
            f"{type(template).__name__} {template.id}'s price "
            f"from {amount_from.isoformat()}"
        ),
    })[ask]


class _Held(NamedTuple):
    """What a pass held back, and the pass that did.

    Attributes:
        conflict: The regeneration's :class:`~app.exceptions.RecurrenceConflict`.
        edit: The :class:`_EditPass` it ran in.
    """

    conflict: RecurrenceConflict
    edit: _EditPass


def _asked_or_none(
    template: Any, before: PreEditTemplateState, takes_effect: TakesEffect,
    kind: RecurrenceConflictKind, held: _Held,
) -> str | None:
    """Return the chooser page for a first submit, or ``None`` when it asks nothing.

    **A conflict is not automatically a QUESTION** (plan step R10-a, adversarial
    review).  A row held back for its records alone has none: the pass already left it
    untouched, and a page over an empty list rolled the edit back, so an ordinary amount
    change silently did nothing.  So the page opens for the rows it lists
    (:func:`~app.routes._recurrence_conflict_chooser.choices_asked`) and for nothing else.

    Rendered HERE, before the caller's rollback, because this is where the read pass is:
    the rows are dated off ``ctx.calendar()`` -- the SAME calendar
    ``kind.regenerate_fn`` just resolved against, never a second derivation of it (the
    shape of ledger row **P68**, closed by C2-f3c; **P69** is its open sibling) -- and
    priced against ``ctx.amounts()``.

    Args:
        template: See :func:`regenerate_or_conflict_chooser`.
        before: Its pre-edit state.
        takes_effect: When the edit does.
        kind: The per-kind config.
        held: What the pass held back.

    Returns:
        The page, the pending edit not yet rolled back, or ``None``.
    """
    conflict, edit = held
    ctx = edit.ctx
    amount_from = takes_effect.amount_from
    questions = SaveQuestions(
        follows=edit.asked_to_follow(template, before, _RowsHeld(kind.model, conflict)),
        account=account_question(
            template, before.accounts,
            dict.fromkeys(conflict.overridden), kind.model, ctx,
        ),
    )
    choices = choices_asked(conflict, kind, ctx, questions)
    if not choices:
        return None
    return render_recurrence_conflict_chooser(
        ConflictChooserContext(
            choices=choices,
            template=template,
            new_amount=(
                None if amount_from is None else _stated_from(template, amount_from)
            ),
            moved_to=(
                None if questions.account is None else questions.account.moved_to
            ),
            takes_effect=takes_effect,
            action_url=url_for(kind.update_endpoint, template_id=template.id),
            cancel_url=url_for(_RECURRING_LIST_ENDPOINT),
        ),
        request.form,
    )


def regenerate_or_conflict_chooser(
    template: Any,
    before: PreEditTemplateState,
    takes_effect: TakesEffect,
    kind: RecurrenceConflictKind,
    *,
    refuse: Callable[[], Response | None],
) -> Response | None:
    """Regenerate a template's future rows, diverting to the conflict chooser.

    Shared by the transaction-template and transfer-template update routes
    (each passes its own :class:`RecurrenceConflictKind`).  Three acts, in this
    order and nowhere else: the chooser's answers, on its Apply
    (:func:`_apply_the_answers`); the door's refusal of what the save would leave
    (*refuse*); and one regeneration of the future instances the rule may rewrite
    (``kind.regenerate_fn``), over the baseline scenario and the owner's whole
    pay-period schedule.

    **The answers go FIRST** (task#4809, finding#2849).  They ran after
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
    raises; the branch then depends on the submit and on what this edit changed.
    One page asks up to three things (:class:`~app.routes._recurrence_conflict_chooser
    .SaveQuestions`): a keep-vs-use AMOUNT question of each conflicted row that
    has an amount of its own, or is deleted, when the PRICE changed
    (:meth:`_EditPass.repriced`); a keep-or-remove question of each row changed
    by hand the SCHEDULE saved has nothing for, one added, repeating at another rhythm or
    ending sooner (task#6204, task#6441, **ruling#5684**); and, when a bill's ACCOUNT or
    either of a transfer's moved
    (**ruling#3230**, :func:`~app.routes._recurrence_account_question.account_question`),
    a move-vs-keep question of each live row changed by hand that the move
    would leave behind:

      * Apply (chooser decisions present): the rows still held are the ones
        answered "Keep", so nothing is asked, and ``None`` is returned so the
        caller commits the edit together with the answers.  What "use" DOES is the same for both
        kinds since plan step X-au-f: the row is handed back to its definition
        and priced from the series on its own due date (ruling **R-JD**), and
        the pass then keeps, moves or removes it as any other of its rows; a
        row kept on other accounts keeps its hold while its date stands
        (**ruling#3230**, ``use_the_template.UseRestore``).
      * First submit of an edit that changed the price (the template
        STILL recurs, and ``takes_effect.amount_from`` says from when), took a row
        changed by hand off the schedule, or moved
        a definition with rows changed by hand to ask about: render the chooser,
        naming the price the edit stated and the
        accounts it moved to, ROLL BACK the pending edit (nothing is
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
    while every row of it reads the loan's own figure.  Whether the save stated a
    price answers both kinds: an edit of a definition that does not own its amount states
    no price, because both update doors refuse a typed amount for one
    (``_edit_form_amount.refuse_a_typed_worked_out_amount``) before
    the write door, which raises for one
    (``template_amount_service.set_amount``).  So its edit states no price
    and the question is never asked.

    **A CLEARED recurrence regenerates too**, and the guard that skipped it
    was the second half of a live defect (see
    :func:`resolve_recurrence_rule_for_update` for the first).  The gate used
    to be "the template has a rule NOW"; a user who set the pattern to
    "Does not repeat" therefore left every future instance the deleted rule
    had already generated sitting on the grid.  The gate is now "the template
    IS or WAS recurring", and on a cleared recurrence the regeneration deletes
    the untouched projected DATED rows from today, or a later day typed, forward and
    generates nothing, because there is no rule left to generate from.  **A row
    left over from an ended paycheck survives that sweep**
    (**ruling#4960**, task#5092): it is still owed, and it takes the rest of
    the edit.  **An untouched projected UNDATED row survives it** since finding
    **REC-516**: it answers no occurrence, so no rule ever named it and none
    dropped it, and it is retained as a conflict rather than deleted.  Settled rows are
    immutable and overridden ones raise as conflicts exactly as they do for
    any other edit (``_recurrence_maintain.classify_maintain_work``), and since
    plan steps R10-a and R10-b a row carrying the owner's own records is
    RETAINED rather than removed -- so clearing a recurrence destroys neither
    history, nor a deliberate per-instance change, nor anything the owner
    recorded against a row.

    A template that neither has nor had a rule is still not regenerated, and the
    distinction is load-bearing: a RULE-LESS transfer template's single
    Transfer is an ordinary auto-generated row, so a rename would otherwise
    sweep it away.  **That gate is what closes defect D16.**  A transfer that
    does not repeat used to carry a ``Once`` RULE, so it reached the
    regeneration below: the sweep hard-deleted the row and the pattern's own
    suppression guard generated nothing back.  Measured on a rename, with the
    transfer in a future period: 1 transfer + 2 shadows -> 0 + 0.  Plan step
    R2e-3 retired the pattern, so such a template is rule-less and this gate
    covers it.  **What it is asked is where its rows changed by hand go when its
    accounts move** (task#6540): the update doors write the others and leave
    those, so without the question one stayed on the old account in silence.

    **The amount and the schedule are asked about only where the template STILL
    recurs** (:meth:`_EditPass.asked_to_follow`;
    :func:`~app.services.recurrence.definition_recurs`, the predicate the
    engine resolves a plan by, so an ARCHIVED template reads as not recurring
    here exactly as its plan resolves to nothing -- plan step R7d-g-3).
    "Should your hand-edited instances move to the new amount?" presumes
    future instances will be regenerated AT that amount.  On a cleared
    recurrence none will be, so the prompt would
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
            (:class:`PreEditTemplateState`), already overwritten on
            *template* by the time this runs.
        takes_effect: When the edit does (``_edit_form_amount.state_the_typed_amount``):
            the price and the account wait for it, and the schedule does not
            (:func:`~app.services.generation_schedule.an_edits_reach`).
        kind: The per-kind config (:class:`RecurrenceConflictKind`).
        refuse: The door's refusal of the state the save would leave
            (``_recurrence_form_refusals.refuse_stranding_save``), asked once the
            answers are in and before the regeneration.  It answers ``None`` to
            let the save through, or the response to short-circuit to, the
            session rolled back.

    Returns:
        The chooser response or the refusal to short-circuit to, or ``None`` to
        proceed to commit (no scenario, no conflict, an edit that stated no new
        price and took no row changed by hand off its schedule or its accounts,
        or an Apply).
    """
    decisions = parse_conflict_decisions(request.form)
    stays_deleted = None
    if decisions is not None:
        stays_deleted = _apply_the_answers(
            template, before, takes_effect, kind, decisions,
        )
    refused = refuse()
    if refused is not None:
        return refused
    edit = _pass_of(template, before, takes_effect)
    if edit is None:
        return None
    conflict = edit.run(template, kind)
    if conflict is not None:
        # An Apply has its answers, so it asks nothing.
        if decisions is None:
            chooser = _asked_or_none(
                template, before, takes_effect, kind, _Held(conflict, edit),
            )
            if chooser is not None:
                # No retained notice on this path: the rollback discards the whole
                # pending edit, so telling the owner what a pass "kept" would
                # describe a pass that no longer happened.  The notice fires on the
                # two paths that reach the caller's commit, below.
                db.session.rollback()
                return chooser
        flash_retained_notice(conflict.retained)
    # Said only here, past the refusal and the pass: either would have rolled the
    # answer it reports back.
    if stays_deleted is not None:
        flash(stays_deleted, "warning")
    return None


def regenerate_unedited(template: Any, kind: RecurrenceConflictKind) -> None:
    """Bring *template*'s rows into line from today, where no edit changed it.

    What an unarchive runs over the rows it brought back, and a loan's sync over
    those of the payment whose start it moved.  The engine's maintain pass
    (ruling **R-R19**): a row whose place in the schedule has a new date moves to it,
    today or later (**ruling#5204**), missing rows are written, and one the schedule no
    longer names is removed unless it holds the owner's records.

    **It asks nothing.**  The chooser's questions are about what an edit changed.  A row
    changed by hand is held back by the pass, so it stays as its owner left it: a
    price typed over moves with its place and is kept, one put in another paycheck stays
    there (**ruling#5682**), and one on an account its definition has since left stays
    on it, since none moves without being asked about (**ruling#3230**).

    **It states no price** (``GenerationSchedule.is_an_edit``), so a planned paycheck left
    by a deactivated salary profile keeps the amount it was given.

    The rows kept for their records are named to the owner, as an edit names them.

    Args:
        template: The definition as it stands, its writes flushed.  One that does not
            repeat has no rows to bring into line, and nor does an owner with no
            baseline scenario.
        kind: The per-kind config (:class:`RecurrenceConflictKind`).
    """
    flash_retained_notice(retained_by_the_unedited_pass(
        template, kind.regenerate_fn, BalanceContext.build(current_user.id),
        display_today(),
    ))


__all__ = [
    "PreEditTemplateState",
    "regenerate_or_conflict_chooser",
    "regenerate_unedited",
]
