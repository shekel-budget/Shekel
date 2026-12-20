"""
Shekel Budget App -- What the Conflict Chooser's "Use the Template" Hands Back

Which of the rows its owner picked "use" for go back to their definition, which stay
deleted, and which keep their hold (:func:`restored_by_use`), asked by both engines'
``resolve_conflicts``; and whether a bill's row sits on another account than its bill
(:func:`sits_off_its_definitions_account`), which every reader of the account half of a
bill's edit asks (ruling **plan#3230**).

Split from :mod:`app.services.definition_unarchive` when that reached the 1,000-line
ceiling (task plan#4809, ruling plan#3544), at the seam between the two acts: which hidden
rows a definition's unarchive restores is that module's, and "use" narrows its scope to
the rows picked (ruling **R-BAL253**).

Services-boundary discipline (``CLAUDE.md`` Architecture): ORM rows in, an answer out; no
Flask symbol, no write, no clock.
"""

from collections.abc import Sequence
from dataclasses import replace
from typing import NamedTuple

from sqlalchemy import select

from app.extensions import db
from app.models.transaction import Transaction
from app.models.transfer import Transfer
from app.services.balance_at import BalanceContext
from app.services.card_today import date_left_by_a_move
from app.services.definition_unarchive import (
    rows_of,
    stays_deleted_notice,
    unarchive_scope_on,
)
from app.services.recurring_definition import read_definition


class UseRestore(NamedTuple):
    """What the conflict chooser's "use the template" does with the rows it is handed.

    **The partition is stated HERE, once**, so neither engine's resolver
    spells "which picked rows go back to the definition" for itself.

    Attributes:
        handed_back: The picked rows "use" hands back to their definition,
            in the order given: every live one that names a definition, and
            every deleted one the definition's unarchive would restore.
        left_deleted: The ids of the picked deleted rows it leaves deleted
            and untouched because the unarchive would not restore them --
            through the chooser, which offers only Projected rows, because
            their books hold them.
        orphaned: The ids of the picked rows that name NO definition, live
            or deleted, left untouched (ledger row **N-440**): there is no
            definition to hand them back to.
        notice: :func:`~app.services.definition_unarchive.stays_deleted_notice`'s
            sentence naming the rows left deleted, or ``None`` when there are none.
        keep_their_hold: The ids of the handed-back rows that take back their figure
            and keep their hold: rows a move left on a card
            (:func:`~app.services.card_today.date_left_by_a_move`, ruling **plan#2991**)
            whose occurrence the rule still names.  The page asks about an amount and
            says the definition prices a row "on its own due date", so "use" leaves it
            where the owner put it.  Without the hold the next pass re-dates it, a rename
            moving money, and a pass from today retires it once its own paycheck has
            ended.  A row its rule no longer names loses the hold, so the terms door's
            second pass retires it (``routes/card/_payments_follow``).  Decided under
            R-BAL207.  **A bill's row on another account than its definition's keeps
            its hold too** (ruling **plan#3230**, task plan#3237): the owner kept it
            there when the bill moved, or brought it back where it sat, and "use"
            answers its price, not its account; without the hold the next pass
            moves it unasked.  A transfer's two accounts are not asked about
            (:func:`sits_off_its_definitions_account`).
    """

    handed_back: tuple
    left_deleted: tuple
    orphaned: tuple
    notice: str | None
    keep_their_hold: frozenset = frozenset()


def restored_by_use(
    rows: Sequence[Transaction | Transfer], ctx: BalanceContext,
) -> UseRestore:
    """Return which of *rows* the conflict chooser's "use the template" may un-delete.

    **Ruling R-BAL253** (developer 2026-10-09, "Leave it deleted, both
    kinds": *"'Use the template' brings back only what un-archiving would: an
    item whose due day sits inside its books stays deleted, and the page
    names it the way un-archiving does"*).  The one rule both engines'
    ``resolve_conflicts`` ask, so a transfer and a bill cannot come to
    disagree: each picked deleted row is judged by its definition's
    :class:`~app.services.definition_unarchive.UnarchiveScope` as it stands on
    the edit's read pass, narrowed to the picked rows
    (:attr:`~app.services.definition_unarchive.UnarchiveScope.among`) so the
    sentence names only rows the owner asked back.  A live row naming a definition is not asked
    about: "use" hands it back to its definition as before.

    **A row that names NO definition is never handed back** (ledger row
    **N-440**; the guard the transaction resolver spelled for itself until it
    moved here, and the transfer resolver lacked): a transfer can outlive its
    definition (``transfer_template_id`` is ON DELETE SET NULL) or never have
    had one (an ad-hoc transfer), and a card payback names none.  Declaring
    such a row derived would write the one state no rule can price -- a
    transaction's amount rule refuses it in a money path, a transfer's
    ``ck_transfers_adhoc_owns_amount`` refuses it outright -- so it keeps
    what it owns, live or deleted, and is reported as
    :attr:`UseRestore.orphaned`; no unarchive restores one either.
    UNREACHABLE from the route -- the conflict set is built by selecting on
    the definition, and its hard delete 404s the Apply -- so this is defence
    in depth for a published service entry.

    Args:
        rows: The owner-checked rows the owner picked "use" for --
            :class:`~app.models.transaction.Transaction` or
            :class:`~app.models.transfer.Transfer`, each read through its
            ``template``.
        ctx: The edit's read pass, the one its regeneration resolved
            against: the books, the rule and the calendar the save leaves.
            Built after the edit is staged
            (``routes._recurrence_conflict_chooser.regenerate_or_conflict_chooser``
            builds it on entry, which both edit routes reach only after
            writing the edit's fields), so nothing it memoises predates the
            edit.

    Returns:
        The :class:`UseRestore`.

    Raises:
        RecurrenceResolutionError: See
            :func:`~app.services.definition_unarchive.unarchive_scope_on`.
        RecurrenceGenerationError: See
            :func:`~app.services.definition_unarchive.unarchive_scope_on`.
    """
    owned = [row for row in rows if row.template is not None]
    picked: dict = {}
    for row in owned:
        if row.is_deleted:
            picked.setdefault(
                (type(row.template), row.template.id), (row.template, set()),
            )[1].add(row.id)
    restores: set = set()
    notices = []
    for definition, row_ids in picked.values():
        scope = replace(
            unarchive_scope_on(definition, ctx), among=frozenset(row_ids),
        )
        _table_order, model, _template_fk = rows_of(definition)
        restores.update(
            db.session.scalars(select(model.id).where(*scope.restores())),
        )
        notice = stays_deleted_notice(scope)
        if notice is not None:
            notices.append(notice)
    handed_back = tuple(
        row for row in owned if not row.is_deleted or row.id in restores
    )
    return UseRestore(
        handed_back=handed_back,
        left_deleted=tuple(
            row.id for row in owned if row.is_deleted and row.id not in restores
        ),
        orphaned=tuple(row.id for row in rows if row.template is None),
        notice=" ".join(notices) or None,
        keep_their_hold=frozenset(
            row.id for row in handed_back
            if sits_off_its_definitions_account(row)
            or (
                date_left_by_a_move(row, ctx.calendar())
                and row.occurs_on in {
                    placement.occurrence
                    for placement in read_definition(row.template, ctx).placements
                }
            )
        ),
    )


def sits_off_its_definitions_account(row: Transaction | Transfer) -> bool:
    """Whether *row* is a bill's row on another account than its definition's.

    **The one statement of it** (ruling **plan#3230**, task plan#3237), read by
    every reader of the account half of a bill's edit: the rows the chooser
    asks about (``routes._recurrence_account_question``), the rows the
    engine's "move" moves and the deleted rows its "use" brings back on the
    bill's account (``recurrence_engine._conflicts``), and the rows "use"
    leaves held where the owner kept them (:attr:`UseRestore.keep_their_hold`).
    It compares the two account COLUMNS, which an edit's write sets before any
    relationship is refreshed.

    **A transfer's row answers ``False``**: its definition names two accounts,
    and task plan#3237 asks no account question of a transfer, so its "use"
    is unchanged.

    Args:
        row: A row of the owner's.

    Returns:
        ``True`` for a :class:`~app.models.transaction.Transaction` naming a
        definition whose account is not its own.
    """
    return (
        isinstance(row, Transaction) and row.template is not None
        and row.account_id != row.template.account_id
    )


__all__ = [
    "UseRestore",
    "restored_by_use",
    "sits_off_its_definitions_account",
]
