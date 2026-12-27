"""
Shekel Budget App -- Recurrence Engine: applying the owner's conflict decisions

:func:`apply_the_answers`, called by the route layer through each engine's
``resolve_conflicts`` after the owner answers the chooser a
:class:`~app.exceptions.RecurrenceConflict` raised.

**One body for both engines** (task#6540), as a regeneration is
(:func:`~app.services.recurrence_engine.regenerate_definition`): which rows an answer
reaches, what each answer does to them and in what order is said once here, and
an engine states only the two acts that differ by table (:class:`AnswerActs`):
how a row is put on its definition's accounts, and how it is handed back.  A
transfer's go through ``transfer_service``, as every write of one does.  The two
engines had a body each until a transfer's save asked about its accounts too.

**Nothing here deletes, and nothing brings a deleted month back** (step#5217): one its
owner deleted has no row, and its item's page is where it comes back
(:mod:`app.services.deleted_month_return`).  "Keep" leaves the row untouched, "use" clears
the override and hands the row back to its definition, and
"move" puts a row changed by hand on its definition's accounts and keeps
everything else about it.  **The edit's regeneration runs next and treats a row
handed back as any other of its definition's** (finding#2849): it takes the
new name, category and accounts, and one whose date the edit took away goes,
since the new date has a row.  The answers ran after it until task#4809, so
the pass skipped the row while it was held and both dates stood.

**A row a move left on a card takes its figure back and keeps its hold**
(**ruling#2991**; :attr:`~app.services.use_the_template.HandedBack.keep_their_hold`),
**and so does a row the owner kept on other accounts than its definition's**
(**ruling#3230**): "use" answers the price, and the row stays where he put
it, so no later pass moves it unasked, while its date stands.

**"Move" is the account half of an edit** (**ruling#3230**, task#3237; a
transfer's two accounts, task#6540): a save that changes where a bill or a
transfer moves money asks, for each unpaid row changed by hand, whether it moves
too, and a row he moves takes the definition's accounts, a transfer's both, and
keeps its hand change -- its figure, its paycheck, its hold.  The accounts are
the DEFINITION's, read off the row's own template, never a value from the form.
**A row its item's archive hid goes on them too, before the unarchive brings it back**
(:func:`put_hidden_rows_on`), so the books are asked about the account it will sit on.

**"Use" WRITES NO FIGURE, and that is plan step X-au-e** (ruling **R-JD**; a
transfer's, X-au-f).  Every generated row is derived now, so "move this instance to the
template's amount" has no amount to move it to: the act is to stop overriding,
and the definition's own effective-dated series then prices the row as of its
OWN due date.  That is what closes finding **N-244** -- the old "use" wrote the
template's CURRENT ``default_amount`` onto a row whose due date could precede
the edit and cleared the flag that would have marked it, so a $100 history with
one row resolved to $120 read as THREE price changes where one occurred.  A
figure it does not write is a figure it cannot back-date.

**The DECISION survives even though the collision it once mediated cannot
occur** (ruling **R-JD**, developer 2026-09-03).  X-au-e's specification had it
deleted outright, on the ground that a hand-edited month owns its figure and a
regeneration that writes no figure cannot overwrite one.  Both halves of that
are true and neither reaches the offer: :func:`_hand_a_row_back` is the
only writer in ``app/`` that clears ``is_override`` on a TEMPLATE-LINKED
transaction.  Deleting the decision would have stranded every
overridden row permanently OWN, 40 of them on the 2026-09-03 production clone,
with no route back to the definition until plan step X-au-h reworks the flag.

**It answers the OVERRIDDEN conflicts only, never a RETAINED one.**
``RecurrenceConflict.retained`` (plan step R10-a) names rows a maintain
pass left untouched because the owner has records against them, and there is no
keep-vs-use question to put to the owner about such a row: the pass already
took the only safe outcome.  The route reports them with
``flash_retained_notice`` and does not render the chooser for them, and
``apply_conflict_decisions`` allow-lists the rows the page asked about, so a
retained id cannot reach this module even from a crafted form.
"""
import logging
from collections.abc import Callable, Sequence
from datetime import date
from typing import Any, NamedTuple

from app.enums import AmountSourceEnum
from app.extensions import db
from app.models.account import Account
from app.models.transaction import Transaction
from app.models.transfer import Transfer
from app.services.amount_ownership import declare_derived
from app.services.balance_at import BalanceContext
from app.services.card_row_dates import RowDating
from app.services._recurrence_common import log_resource_access_denied
from app.services._recurrence_maintain import BLOCK_OVERRIDE, owner_hold_on
from app.services.definition_accounts import accounts_of
from app.services.use_the_template import (
    PassAhead,
    handed_back_by_use,
    sits_off_its_definitions_accounts,
    takes_its_definitions_price,
)
from app.utils.log_events import (
    BUSINESS,
    EVT_RECURRENCE_CONFLICTS_RESOLVED,
    log_event,
)

logger = logging.getLogger(__name__)


class ConflictReporting(NamedTuple):
    """How ONE engine's resolution announces itself.

    The logger and the three strings the event still differs by between the
    engines -- the shape :class:`~app.services.recurrence_engine.PassReporting`
    gives a regeneration -- so what the event REPORTS is stated once.

    Attributes:
        logger: The ENGINE's own logger: the structured-log controls capture
            by logger NAME (``tests/test_services/test_service_log_events/_helpers.py``).
        event: The ``EVT_*`` constant the engine's resolution emits.
        subject: What the human sentence beside it opens with.
        kept_count: The field a "keep" reports its count under.
    """

    logger: logging.Logger
    event: str
    subject: str
    kept_count: str


class AnswerActs(NamedTuple):
    """What applying an answer does that belongs to ONE engine.

    Stated once by each engine, at module level, and performed by
    :func:`apply_the_answers`: the seam
    :class:`~app.services.recurrence_engine.MaintainActs` cuts for a regeneration.

    Attributes:
        reporting: The engine's :class:`ConflictReporting`.
        model: Its row model, whose ids the answers name.
        put_on_its_accounts: ``(row, due) -> None``: put an unpaid row, showing or hidden with
            its archived item, on the accounts its definition gives one due *due*, dated for a
            card it arrives on, everything else about it kept.  *due* is the day it is due
            once the save's pass has run (:meth:`~app.services.use_the_template.PassAhead.day_of`).
        hand_back: ``(row, keeps_its_hold) -> None``: make its definition price it, and
            clear its hold unless it keeps it.
    """

    reporting: ConflictReporting
    model: type[Transaction] | type[Transfer]
    put_on_its_accounts: Callable[[Any, date], None]
    hand_back: Callable[[Any, bool], None]


def apply_the_answers(
    acts: AnswerActs, row_ids: Sequence[int], action: str, ctx: BalanceContext,
    ahead: PassAhead = PassAhead(),
) -> None:
    """Resolve the rows a regeneration would hold back, by the owner's answers.

    Called by the route layer after the user responds to the conflict prompt,
    and BEFORE the edit's regeneration, which then takes each row as the answer
    leaves it (finding#2849).
    Each row is ownership-checked against its own ``user_id`` column
    before any modification -- one the pass's owner does not own
    is silently skipped (defense-in-depth against IDOR).

    **It takes no figure** (ruling **R-JD**): "use" hands the row back to
    its definition and the definition prices it.  Each engine took a
    ``new_amount`` until plan steps X-au-e and X-au-f, which would now declare
    the row its owner's.

    **It takes the edit's READ PASS rather than an owner id**: which rows keep
    their hold is asked of the rule and the calendar the save leaves -- the pass its
    regeneration resolves against
    (:func:`~app.services.use_the_template.handed_back_by_use`) -- and the
    owner is that pass's, never an id beside it (developer ruling
    2026-08-16).

    Args:
        acts: The engine's :class:`AnswerActs`.
        row_ids: The ids of its rows to resolve.
        action:          'update' -- clear the override and hand the row
                         back to its definition; the line where money left
                         over waits beside a bill is left as it is.
                         'keep' -- leave the row unchanged.
                         'move' -- put a live, unpaid row changed by hand on
                         its definition's accounts, keeping its hand change
                         (**ruling#3230**, :func:`_move`).
        ctx:             The edit's read pass; its ``user_id`` is the
                         requesting owner's, and rows it does not own are
                         skipped.
        ahead:           The pass that follows
                         (:class:`~app.services.use_the_template.PassAhead`):
                         "move" puts a row on the accounts of the day that pass
                         leaves it on, and "use" leaves a
                         row its owner put somewhere held there only where
                         that pass would keep it
                         (:func:`~app.services.use_the_template.handed_back_by_use`).
    """
    if action == "keep":
        # Nothing to do -- the user wants to keep their overrides.
        _log(
            acts, ctx, action, "kept (no mutation)",
            **{acts.reporting.kept_count: len(row_ids)},
        )
        return
    if action not in ("move", "update"):
        return
    picked, skipped_count = _owned(acts, row_ids, ctx)
    if action == "move":
        _move(acts, picked, ctx, skipped_count, ahead)
    else:
        _hand_back(acts, picked, ctx, skipped_count, ahead)


def _log(
    acts: AnswerActs, ctx: BalanceContext, action: str, outcome: str, **counts: int,
) -> None:
    """Emit one resolution's event.

    Args:
        acts: The engine's :class:`AnswerActs`.
        ctx: The edit's read pass; its ``user_id`` is logged.
        action: The answer applied, as :func:`apply_the_answers` takes it.
        outcome: How the human sentence ends.
        **counts: What the event counts.
    """
    log_event(
        acts.reporting.logger, logging.INFO, acts.reporting.event, BUSINESS,
        f"{acts.reporting.subject} {outcome}",
        user_id=ctx.user_id, action=action, **counts,
    )


def _owned(
    acts: AnswerActs, row_ids: Sequence[int], ctx: BalanceContext,
) -> tuple[list[Any], int]:
    """Return the rows among *row_ids* the pass's owner owns, and how many were skipped.

    The ownership check every mutating action runs first, stated once.  Each
    row is checked against its own ``user_id`` column.  A
    row of another owner is skipped and logged as an IDOR probe
    (ACCESS-category: the requester does not own the row, though the skip is
    silent to them), and a vanished id is skipped too.

    Args:
        acts: The engine's :class:`AnswerActs`.
        row_ids: The picked ids.
        ctx: The edit's read pass; its ``user_id`` is the requesting owner's.

    Returns:
        ``(rows, skipped_count)``: the owner's rows in the order given, and
        the ids that were gone or not theirs.
    """
    skipped_count = 0
    picked = []
    for row_id in row_ids:
        row = db.session.get(acts.model, row_id)
        if row is None:
            skipped_count += 1
            continue
        if row.user_id != ctx.user_id:
            log_resource_access_denied(
                acts.reporting.logger,
                user_id=ctx.user_id,
                model=acts.model.__name__,
                pk=row_id,
                owner_id=row.user_id,
            )
            skipped_count += 1
            continue
        picked.append(row)
    return picked, skipped_count


def _hand_back(
    acts: AnswerActs, picked: Sequence[Any], ctx: BalanceContext, skipped_count: int,
    ahead: PassAhead,
) -> None:
    """Hand the owner's "use" picks back to their definition.

    Args:
        acts: The engine's :class:`AnswerActs`.
        picked: The owner's picked rows (:func:`_owned`).
        ctx: The edit's read pass.
        skipped_count: The ids :func:`_owned` skipped.
        ahead: See :func:`apply_the_answers`.
    """
    # **Money waiting beside a bill takes nothing from the bill** (step#6530's
    # Decision).  The page asks no price of it, so only a crafted answer names it.
    picked = [row for row in picked if takes_its_definitions_price(row)]
    # A row that names no definition is left as it is (ledger row **N-440**).
    use = handed_back_by_use(picked, ctx, ahead)
    for row in use.rows:
        acts.hand_back(row, row.id in use.keep_their_hold)
    db.session.flush()
    _log(
        acts, ctx, "update", "resolved (update)",
        resolved_count=len(use.rows), skipped_count=skipped_count + len(use.orphaned),
    )


def put_hidden_rows_on(acts: AnswerActs, rows: Sequence[Any]) -> None:
    """Put each of an archived definition's hidden *rows* on its accounts, still hidden.

    What an unarchive does first (``routes._unarchive_act``): the books are then asked about
    the account the row comes back on.

    Args:
        acts: The engine's :class:`AnswerActs`.
        rows: The hidden rows that would come back, less any that keeps its own accounts.
    """
    for row in rows:
        due = row.day_off_a_card
        if sits_off_its_definitions_accounts(row, due):
            acts.put_on_its_accounts(row, due)
    db.session.flush()


def _move(
    acts: AnswerActs, rows: Sequence[Any], ctx: BalanceContext, skipped_count: int,
    ahead: PassAhead,
) -> None:
    """Put each unpaid row changed by hand on its definition's accounts.

    **The account half of an edit** (**ruling#3230**, task#3237, task#6540): the
    owner answered "Move to <accounts>" for these rows, so each takes the ones its
    definition gives its occurrence and keeps everything else -- its figure, its paycheck and
    its hold (``is_override`` stays), because the hand change is still his.

    **Only a row the question can be asked of moves**: one held by its owner's
    hand change (``_recurrence_maintain.owner_hold_on`` answers
    ``BLOCK_OVERRIDE``), and on other accounts than its definition's
    (:func:`~app.services.use_the_template.sits_off_its_definitions_accounts`).
    A settled row is history and never moves ("Paid rows never move"); this refuses
    one whatever ids it is handed.  **It does not ask the books question**: whether the new
    accounts' books would hold the row's day (ruling **R-PC99**) is the
    caller's, asked where the page is built
    (``routes._recurrence_account_question.AccountQuestion.movable``, which
    is the only list of ids the chooser hands here).  A caller handing ids it
    has not asked that of can place a row inside those books.

    A purchase stays on the account it was paid from (ruling **R-CC36**):
    only the row's own account moves.

    Args:
        acts: The engine's :class:`AnswerActs`.
        rows: The owner's picked rows (:func:`_owned`).
        ctx: The edit's read pass; its ``user_id`` is logged.
        skipped_count: The ids :func:`_owned` skipped; those this declines
            are added.
        ahead: The pass that follows, which says the day each is left due.
    """
    moved = [
        row for row in rows
        if owner_hold_on(row) == BLOCK_OVERRIDE
        and sits_off_its_definitions_accounts(row, ahead.day_of(row))
    ]
    for row in moved:
        acts.put_on_its_accounts(row, ahead.day_of(row))
    db.session.flush()
    _log(
        acts, ctx, "move", "moved to the definition's accounts",
        moved_count=len(moved), skipped_count=skipped_count + len(rows) - len(moved),
    )


def _put_on_its_definitions_account(txn: Transaction, due: date) -> None:
    """Put *txn* on the account of one due *due*, column and relationship together.

    **The relationship is assigned, not only the column** (the adversarial
    review of task#3237, M1): a reader of ``txn.account`` later in the
    same request -- the card-move hold in
    :func:`~app.services.use_the_template.handed_back_by_use` reads it -- would
    otherwise see the account the row left until the session expired it.  The
    account is the one its definition is on the day it is due
    (:func:`~app.services.definition_accounts.accounts_of`).

    **Onto a card its dates move with it** (ruling#2965, **ruling#4836**): no pass
    re-dates a row its owner holds, so it is dated here, today where its own date has
    passed (:meth:`~app.services.card_row_dates.RowDating.of_a_row_put_here`).  Left on
    Jan 16 under a Jan 20 true-up, the card would take it for money already counted and
    never pay it.

    Args:
        txn: The owner's row naming a definition.
        due: See :attr:`AnswerActs.put_on_its_accounts`.
    """
    dates = RowDating.of(txn.template).of_a_row_put_here(txn, due)
    txn.account = db.session.get(
        Account, accounts_of(txn.template).on(due).account_id,
    )
    txn.stated_due_date = dates.due_date
    txn.on_card_from = dates.on_card_from


def _hand_a_row_back(txn: Transaction, keeps_its_hold: bool) -> None:
    """Hand *txn* back to its definition, priced by it.

    **The whole of "use the template's amount"** since plan step X-au-e: the row stops
    owning a figure and DECLARES the definition that prices it, which is the same statement
    ``_amounts._derive_row_fields`` makes about a row generation writes.  One producer of
    "what ownership does a row of this definition take", so generation, the maintain splat
    and this chooser cannot come to disagree (``CLAUDE.md`` rule 14).

    Args:
        txn: The row.
        keeps_its_hold: Whether it stays its owner's
            (:attr:`~app.services.use_the_template.HandedBack.keep_their_hold`).
    """
    txn.is_override = keeps_its_hold
    declare_derived(txn, AmountSourceEnum.TEMPLATE)


#: The acts of an answer that are THIS engine's own (:class:`AnswerActs`).
_ACTS = AnswerActs(
    ConflictReporting(
        logger, EVT_RECURRENCE_CONFLICTS_RESOLVED, "Recurrence conflicts",
        "transaction_id_count",
    ),
    Transaction, _put_on_its_definitions_account, _hand_a_row_back,
)


def put_hidden_rows_on_their_accounts(rows: Sequence[Transaction]) -> None:
    """Put a bill's hidden rows on its accounts, before an unarchive brings them back.

    Args:
        rows: See :func:`put_hidden_rows_on`.
    """
    put_hidden_rows_on(_ACTS, rows)


def resolve_conflicts(
    transaction_ids: Sequence[int], action: str, ctx: BalanceContext,
    ahead: PassAhead = PassAhead(),
) -> None:
    """Resolve transactions a regeneration would hold back, by the owner's answers.

    Args:
        transaction_ids: The Transaction ids to resolve.
        action: See :func:`apply_the_answers`.
        ctx: See :func:`apply_the_answers`.
        ahead: See :func:`apply_the_answers`.
    """
    apply_the_answers(_ACTS, transaction_ids, action, ctx, ahead)
