"""
Shekel Budget App -- What the Conflict Chooser's "Use the Template" Hands Back

Which of the rows its owner picked "use" for go back to their definition, and which keep
their hold (:func:`handed_back_by_use`), asked by both engines' ``resolve_conflicts``;
and whether a row sits on other accounts than its definition
(:func:`sits_off_its_definitions_accounts`), which every reader of the account half of an
edit asks (**ruling#3230**), with the ones a definition that does not repeat keeps for their
owner (:func:`changed_by_hand`); and whether it takes its definition's price at all
(:func:`takes_its_definitions_price`), which the price half asks (step#6530).

**None of them is hidden** (step#5217): a month its owner deleted has no row and comes back
from its item's page alone (:mod:`app.services.deleted_month_return`), and which rows an
unarchive restores is :mod:`app.services.definition_unarchive`'s.

Services-boundary discipline (``CLAUDE.md`` Architecture): ORM rows in, an answer out; no
Flask symbol, no write.
"""

from collections.abc import Mapping, Sequence
from datetime import date
from types import MappingProxyType
from typing import NamedTuple

from sqlalchemy import select

from app.extensions import db
from app.models.transaction import Transaction
from app.models.transaction_template import TransactionTemplate
from app.models.transfer import Transfer
from app.models.transfer_template import TransferTemplate
from app.services._line_dates import LineDates
from app.services._occurrence_claims import answer_key, occurrence_keys, plans_nothing
from app.services._template_rows import row_selector_for
from app.services.balance_at import BalanceContext
from app.services.card_today import date_left_by_a_move
from app.services.definition_accounts import accounts_of, accounts_on
from app.services.generation_schedule import GenerationSchedule
from app.services.recurring_definition import read_definition
from app.utils.balance_predicates import is_projected_clause


class PassAhead(NamedTuple):
    """What an answer reads of the save's pass, which runs once the answers are applied.

    Attributes:
        effective_from: Its bound, as ``regenerate_for_template`` takes it
            (:meth:`~app.services.generation_schedule.GenerationSchedule.writes_into`), or
            ``None`` for none.
        re_dated: ``{row id: the day it will be due with no card dating it later}`` for the
            rows it moves to another date.  Which account a row belongs on turns on the day
            it is due (step#5218), and these are still on the day they leave.
    """

    effective_from: date | None = None
    re_dated: Mapping[int, date] = MappingProxyType({})

    def day_of(self, row: Transaction | Transfer) -> date:
        """Return the day *row* is due once the pass has run, with no card dating it later."""
        return self.re_dated.get(row.id, row.day_off_a_card)


class HandedBack(NamedTuple):
    """What the conflict chooser's "use the template" does with the rows it is handed.

    **The partition is stated HERE, once**, so neither engine's resolver
    spells "which picked rows go back to the definition" for itself.

    Attributes:
        rows: The picked rows it hands back, in the order given: every one that names a
            definition.
        orphaned: The ids of the picked transfers that name NO definition, left
            untouched (ledger row **N-440**): there is no definition to hand them
            back to.
        keep_their_hold: The ids of the handed-back rows that take back their figure
            and keep their hold, because the owner put them where they are and the page
            asked about an amount: a row a move left on a card
            (:func:`~app.services.card_today.date_left_by_a_move`, **ruling#2991**)
            and one on other accounts than its definition's
            (:func:`sits_off_its_definitions_accounts`, **ruling#3230**).  Without the
            hold the next pass re-dates the one and moves the other, unasked.  **Only
            while a pass would keep the row** (:func:`_keeps_its_place`): one whose date
            the edit took away loses its hold, and the pass that follows removes it
            beside the new date's row (finding#2849).  Decided under R-BAL207.
    """

    rows: tuple
    orphaned: tuple
    keep_their_hold: frozenset = frozenset()


def handed_back_by_use(
    rows: Sequence[Transaction | Transfer], ctx: BalanceContext,
    ahead: PassAhead = PassAhead(),
) -> HandedBack:
    """Return which of *rows* the conflict chooser's "use the template" hands back.

    **A transfer that names NO definition is never handed back** (ledger row
    **N-440**; the guard the transaction resolver spelled for itself until it
    moved here, and the transfer resolver lacked): a transfer can outlive its
    definition (``transfer_template_id`` is ON DELETE SET NULL) or never have
    had one (an ad-hoc transfer).  A transaction always names one
    (``Transaction.recurs`` says why).  Declaring
    such a row derived would write the one state no rule can price --
    ``ck_transfers_adhoc_owns_amount`` refuses it outright -- so it keeps
    what it owns and is reported as :attr:`HandedBack.orphaned`.
    UNREACHABLE from the route -- the conflict set is built by selecting on
    the definition, and its hard delete 404s the Apply -- so this is defence
    in depth for a published service entry.

    Args:
        rows: The owner-checked rows the owner picked "use" for --
            :class:`~app.models.transaction.Transaction` or
            :class:`~app.models.transfer.Transfer`, each read through its
            ``template``.
        ctx: A read pass of the edit's own: the books, the rule and the calendar
            the save leaves.  Built after the edit is staged
            (``routes._recurrence_regenerate.regenerate_or_conflict_chooser``
            builds it on entry, which both edit routes reach only after writing the
            edit's fields), so nothing it memoises predates the edit.
        ahead: The pass that follows: which rows it would keep, and where it dates them.

    Returns:
        The :class:`HandedBack`.

    Raises:
        RecurrenceResolutionError: From the definition's reading, for a stored rule the
            recurrence package cannot resolve.
        RecurrenceGenerationError: The same, for one it cannot walk.
    """
    handed_back = tuple(row for row in rows if row.template is not None)
    return HandedBack(
        rows=handed_back,
        orphaned=tuple(row.id for row in rows if row.template is None),
        keep_their_hold=frozenset(
            row.id for row in handed_back
            if (
                sits_off_its_definitions_accounts(row, ahead.day_of(row))
                or date_left_by_a_move(row, ctx.calendar())
            )
            and _keeps_its_place(row, ctx, ahead.effective_from)
        ),
    )


def _keeps_its_place(
    row: Transaction | Transfer, ctx: BalanceContext, effective_from: date | None,
) -> bool:
    """Whether *row* still has a place of its own once the edit's pass has run.

    Asked of a row its owner put on a card's date or on another account, to settle
    whether "use" leaves it held there.  It has none only where the pass would delete it:
    its line names it no more, and a paycheck the pass writes into funded it.

    * **It is asked by the key it holds** (step#5216,
      :func:`~app.services._occurrence_claims.answer_key`): its place in its schedule's
      line, so a row whose line's dates moved is still its line's, and one with no place is
      not (:mod:`app.services.line_start`).
    * **One on a day of its own is asked by that day**
      (:meth:`~app.services._line_dates.LineDates.is_on_its_own_day`), as the pass asks it.
    * **An occurrence the definition's books drop is still named.**  Such a row stays where it
      is because that is why the page offers it no move (ruling **R-PC99**).
    * **A row left over from an ended paycheck stays whatever the rule names**
      (:meth:`~app.services.generation_schedule.GenerationSchedule.is_left_over`,
      **ruling#4960**), so it stays where its owner put it.  Handed back without its hold,
      the pass would keep it and move it.
    * **A row answering no date** has none to lose.

    Args:
        row: The row, its definition's edit applied.
        ctx: The edit's read pass.
        effective_from: The pass's bound.

    Returns:
        ``False`` when the pass would delete it.
    """
    if row.occurs_on is None:
        return True
    reading = read_definition(row.template, ctx)
    dates = LineDates.of(reading, ctx.calendar(), ctx.as_of)
    if dates is not None and dates.is_on_its_own_day(row.place_in_line, row.occurs_on):
        if dates.names(row.place_in_line, row.occurs_on):
            return True
    elif any(
        answer_key(row) in occurrence_keys(placement)
        for placement in (*reading.placements, *reading.below_the_books)
    ):
        return True
    return GenerationSchedule.for_pass(ctx).is_left_over(row, effective_from)


def sits_off_its_definitions_accounts(row: Transaction | Transfer, due: date) -> bool:
    """Whether *row* sits on other accounts than its definition gives one due *due*.

    **The one statement of it, for a bill's one account and a transfer's two**
    (**ruling#3230**, task#3237, task#6540), read by every reader of the account half of an
    edit: the rows the chooser asks about (``routes._recurrence_account_question``), the
    rows "move" moves and the hidden ones an unarchive puts back on the definition's accounts
    (``recurrence_engine._conflicts``), and the rows "use" leaves held where the owner kept
    them (:attr:`HandedBack.keep_their_hold`).  The accounts are those its item is on the
    day the row is due, so one due before the item was moved is not off them where it stayed.

    Args:
        row: A row of the owner's.
        due: The day it is due with no card dating it later: its own
            (:attr:`~app.models._due_date.DueDatedMixin.day_off_a_card`), or the one a save's
            pass still to run gives it (:meth:`PassAhead.day_of`).

    Returns:
        ``True`` where either account differs.  ``False`` for a transfer that names no
        definition, which has nothing to be off.
    """
    return (
        row.template is not None
        and accounts_on(row) != accounts_of(row.template).on(due)
    )


def changed_by_hand(
    template: TransactionTemplate | TransferTemplate, ctx: BalanceContext,
) -> list[int]:
    """Return which rows a save of *template*, which does not repeat, leaves to their owner.

    A definition with no rule regenerates nothing, so no pass reports what it held back.
    Its save writes the unpaid, live rows its owner has not changed by hand
    (``definition_edit.unruled_live_rows``, ``transfers._instances
    .non_repeating_live_transfers``), and these are the unpaid, live ones it leaves: the
    save asks whether they take its new account (**ruling#3230**, task#6540).

    Args:
        template: The definition.
        ctx: The save's read pass, whose scenario's rows are read; it has one.

    Returns:
        Their ids.
    """
    rows = row_selector_for(template, ctx.scenario_id)
    return list(db.session.scalars(select(rows.model.id).where(
        rows.template_fk_col == template.id,
        rows.model.scenario_id == ctx.scenario_id,
        is_projected_clause(rows.model),
        rows.model.is_override.is_(True),
        rows.model.is_deleted.is_(False),
    )))


def takes_its_definitions_price(row: Transaction | Transfer) -> bool:
    """Whether *row* is one its definition could price.

    ``False`` for one kind: the line where money left over waits beside a bill (two
    Decisions on step#6530).  It answers no day of the schedule and states no amount
    (:func:`~app.services._occurrence_claims.plans_nothing`), so a new price is no
    question to ask of it, and given that price it would be a second bill with the
    carried money added to it.  In a paycheck where its item is an envelope the same row
    is that paycheck's envelope, which takes the budget with the carried money on top
    (ruling#3978).

    Args:
        row: A row of the definition.
    """
    if isinstance(row, Transfer):
        return True
    return row.tracks_purchases or not plans_nothing(row)


__all__ = [
    "HandedBack",
    "PassAhead",
    "changed_by_hand",
    "handed_back_by_use",
    "sits_off_its_definitions_accounts",
    "takes_its_definitions_price",
]
