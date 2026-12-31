"""
Shekel Budget App -- Bringing an Archived Definition Back, ONE Act for Both Kinds

:func:`unarchive_definition`: what the Unarchive button of a bill or income item, of a
transfer, and of a card (which brings its one payment back) does to the definition and
its rows (step#5216, its task#6143), and what reactivating a salary does to its item (step#5217's
Decision), which the Recurring page may have archived.

It was written out twice until then.  The bill's copy restored its hidden rows and only
filled in the missing ones, so a bill whose date was changed while it was archived came
back on its old dates where a transfer's came back on the new ones.

Five steps are the kind's own and are handed in (:class:`UnarchiveActs`).  Which months are not
owed (:mod:`app.services.definition_return`) and which rows come back
(:mod:`app.services.definition_unarchive`) are neither's: the edit page of an item still archived
and the doors that refuse to move an account's books count the same ones.

Route-layer module (leading underscore = route-internal) rather than a service, because it
answers a refusal as a flash and a redirect; ``CLAUDE.md`` (Architecture) keeps services
isolated from Flask.
"""
from collections.abc import Callable
from typing import NamedTuple

from flask import Response, flash
from flask_login import current_user
from sqlalchemy import and_, or_
from sqlalchemy.orm.exc import StaleDataError

from app.extensions import db
from app.models.transaction import Transaction
from app.models.transaction_template import TransactionTemplate
from app.models.transfer import Transfer
from app.models.transfer_template import TransferTemplate
from app.routes._commit_helpers import StaleConflictContext, handle_stale_conflict
from app.services import definition_unarchive, recurrence_engine
from app.services.balance_at import BalanceContext
from app.services.definition_return import follow_their_money, give_up_the_time_archived
from app.services.deleted_occurrences import remember
from app.utils.balance_predicates import is_projected_clause
from app.utils.dates import display_today

#: The refusal of an unarchive that would bring nothing back (step#5217's Decision), said with
#: the item's name and :func:`~app.services.definition_unarchive.stays_deleted_notice`'s
#: sentence.  A one-time bill made active with nothing on it would be on no page.
NOTHING_TO_BRING_BACK = "'{name}' stays archived, since nothing on it would come back. {why}"


class UnarchiveActs(NamedTuple):
    """What bringing one definition back does by its kind's own writers, in this order.

    Attributes:
        settle_its_start: Works out again a start its owner does not choose, a loan's own
            payment's: ``None``, or a refusal :class:`Response` with the session rolled back.
            First, since it says when each month is due.
        remove: Removes one hidden unpaid row, which moves no money.
        put_on_its_accounts: Puts the hidden rows it is handed on the definition's accounts,
            before the books are asked about them, and flushes.
        restore: Clears the deletion of the rows it is handed: ``None``, or a refusal
            :class:`Response` with the session rolled back.
        bring_into_line: The maintain pass, once they are back: ``None``, or a refusal
            :class:`Response` with the session rolled back.
    """

    settle_its_start: Callable[[], Response | None]
    remove: Callable[[Transaction | Transfer], None]
    put_on_its_accounts: Callable[[list[Transaction] | list[Transfer]], None]
    restore: Callable[[list[Transaction] | list[Transfer]], Response | None]
    bring_into_line: Callable[[], Response | None]

    @classmethod
    def of_a_bill(cls, bring_into_line: Callable[[], None]) -> "UnarchiveActs":
        """Return a bill's or an income item's, whichever page brings it back.

        Args:
            bring_into_line: The page's own pass: a salary's prices each paycheck from the
                salary, and the Recurring page's states no price.
        """
        return cls(
            settle_its_start=lambda: None,
            remove=db.session.delete,
            put_on_its_accounts=recurrence_engine.put_hidden_rows_on_their_accounts,
            restore=_show_again,
            bring_into_line=bring_into_line,
        )


def _show_again(rows: list[Transaction]) -> None:
    """Clear the deletion of the rows a bill's unarchive brings back.

    Args:
        rows: The hidden rows, each still Projected.
    """
    for row in rows:
        row.is_deleted = False


def unarchive_definition(
    template: TransactionTemplate | TransferTemplate, ctx: StaleConflictContext,
    acts: UnarchiveActs,
) -> tuple[int, str | None] | Response:
    """Set *template* active, restore the rows its archive hid, bring them into line, commit.

    **It starts again from today** (**ruling#5206**): what came due while it was archived is
    given up first (:func:`~app.services.definition_return.give_up_the_time_archived`), so
    $50.00 on the 10th, archived Mar 15 with March's unpaid and back Jul 20, owes March's and
    goes on with Aug 10's.

    **The rows restored are those the archive hid, less any the books now drop** (rulings
    **R-PC93**, **R-PC95** and **R-PC96**,
    :class:`~app.services.definition_unarchive.UnarchiveScope`): a row the books have passed
    would come back inside the opening balance, so its month stays deleted, remembered as one
    its owner deleted is (step#5217's Decision), and the returned notice names it.  **An item
    that does not repeat, with nothing to come back but those, stays archived**
    (:data:`NOTHING_TO_BRING_BACK`).

    **They come back on the definition's accounts, and then follow it as it stands**: an
    edit made while it was archived reached none of them.  $1,200.00 of rent due Dec 5,
    hidden on checking and moved to a joint account meanwhile, comes back on the joint one
    whichever paycheck it is in (**ruling#5375**); one changed by hand comes back where it
    was.  What brings them into line is the maintain pass
    (:func:`~app.routes._recurrence_regenerate.regenerate_unedited`), from today's paycheck.

    Args:
        template: The owner-checked definition, archived (the caller has asked).
        ctx: The door's stale-race context; a refusal redirects to its ``redirect``.
        acts: The kind's own :class:`UnarchiveActs`.

    Returns:
        ``(restored, notice)``, committed: how many of the restored rows are still
        there once they follow the definition, one past an end date set meanwhile being
        restored and then removed, and what its owner is told of the others, those not owed
        and those inside an opening balance, or ``None``.  Or a refusal :class:`Response` the
        caller returns verbatim, the session rolled back.
    """
    try:
        back = _bring_back(template, ctx, acts)
        if isinstance(back, tuple):
            db.session.commit()
        return back
    except StaleDataError:
        return handle_stale_conflict(ctx)


def _bring_back(
    template: TransactionTemplate | TransferTemplate, ctx: StaleConflictContext,
    acts: UnarchiveActs,
) -> tuple[int, str | None] | Response:
    """Do what :func:`unarchive_definition` says, and leave the commit to it.

    A save another request won is raised from here (``StaleDataError``), whichever write met it.
    """
    since, today = template.bring_back(), display_today()
    # The version-pinned write lands here, before a row is read.
    db.session.flush()
    refused = acts.settle_its_start()
    if refused is not None:
        return refused

    not_owed = give_up_the_time_archived(
        template, since, today, ctx=BalanceContext.build(current_user.id), remove=acts.remove,
    )
    acts.put_on_its_accounts(definition_unarchive.hidden_rows_that_follow(template))
    follow_their_money(template, BalanceContext.build(current_user.id))
    # Read before anything is restored.  The pass that brings the rows into line builds
    # its own.
    scope = definition_unarchive.unarchive_scope_on(
        template, BalanceContext.build(current_user.id), today,
    )
    stays_deleted = definition_unarchive.stays_deleted_notice(scope)
    if stays_deleted is not None and _nothing_comes_back(scope):
        db.session.rollback()
        flash(NOTHING_TO_BRING_BACK.format(name=template.name, why=stays_deleted), "warning")
        return ctx.redirect.to_response()

    restored = _restore_and_bring_into_line(scope, acts)
    if not isinstance(restored, int):
        return restored
    return restored, " ".join(filter(None, (not_owed, stays_deleted))) or None


def _restore_and_bring_into_line(
    scope: definition_unarchive.UnarchiveScope, acts: UnarchiveActs,
) -> int | Response:
    """Restore the rows *scope* brings back, run the kind's pass, and count those still there.

    **It hides no row of the item from then on**: one that stays deleted is recorded on the
    item (:func:`~app.services.deleted_occurrences.remember`) and goes.

    Args:
        scope: The item's, its rows still hidden.
        acts: The kind's own :class:`UnarchiveActs`.

    Returns:
        How many of them the pass left, or its refusal :class:`Response`.
    """
    _table_order, model, _template_fk = definition_unarchive.rows_of(scope.definition)
    for row in db.session.query(model).filter(*scope.stays_deleted()).all():
        remember(row)
        acts.remove(row)
    rows = db.session.query(model).filter(*scope.restores()).all()
    # Taken now: the pass may delete a row, which then has no id to read.
    row_ids = [row.id for row in rows]
    refused = acts.restore(rows) or acts.bring_into_line()
    if refused is not None:
        return refused
    return db.session.query(model.id).filter(
        model.id.in_(row_ids), model.is_deleted.is_(False),
    ).count()


def _nothing_comes_back(scope: definition_unarchive.UnarchiveScope) -> bool:
    """Whether *scope*'s item would be active with nothing on it and no next date.

    Args:
        scope: The item's, its rows still hidden.

    Returns:
        ``False`` for one that repeats, which goes on to its next date, and for one with an
        unpaid row that is showing.
    """
    _table_order, model, template_fk = definition_unarchive.rows_of(scope.definition)
    return not scope.definition.recurs and db.session.query(model.id).filter(or_(
        and_(*scope.restores()),
        and_(
            template_fk == scope.definition.id, is_projected_clause(model),
            model.is_deleted.is_(False),
        ),
    )).first() is None


__all__ = ["NOTHING_TO_BRING_BACK", "UnarchiveActs", "unarchive_definition"]
