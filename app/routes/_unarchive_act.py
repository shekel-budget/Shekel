"""
Shekel Budget App -- Bringing an Archived Definition Back, ONE Act for Both Kinds

:func:`unarchive_definition`: what the Unarchive button of a bill or income item, of a
transfer, and of a card (which brings its one payment back) does to the definition and
its rows (step#5216, its task#6143).

It was written out twice until then.  The bill's copy restored its hidden rows and only
filled in the missing ones, so a bill whose date was changed while it was archived came
back on its old dates where a transfer's came back on the new ones.

Three steps are the kind's own and are handed in: how its rows are put on its accounts, how
they are restored, and what brings them into line.  Which rows come back is neither's
(:mod:`app.services.definition_unarchive`), since the doors that refuse to move an
account's books count the same rows.

Route-layer module (leading underscore = route-internal) rather than a service, because it
answers a refusal as a flash and a redirect; ``CLAUDE.md`` (Architecture) keeps services
isolated from Flask.
"""
from collections.abc import Callable
from typing import NamedTuple

from flask import Response
from flask_login import current_user

from app.extensions import db
from app.models.transaction import Transaction
from app.models.transaction_template import TransactionTemplate
from app.models.transfer import Transfer
from app.models.transfer_template import TransferTemplate
from app.routes._commit_helpers import (
    StaleConflictContext,
    commit_or_handle_stale,
    flush_or_handle_stale,
)
from app.services import definition_unarchive
from app.services.balance_at import BalanceContext


class UnarchiveActs(NamedTuple):
    """What bringing one definition back does by its kind's own writers, in this order.

    Attributes:
        put_on_its_accounts: Puts the hidden rows it is handed on the definition's accounts,
            before the books are asked about them, and flushes.
        restore: Clears the deletion of the rows it is handed: ``None``, or a refusal
            :class:`Response` with the session rolled back.
        bring_into_line: What the kind runs once they are back: ``None``, or a refusal
            :class:`Response` with the session rolled back.
    """

    put_on_its_accounts: Callable[[list[Transaction] | list[Transfer]], None]
    restore: Callable[[list[Transaction] | list[Transfer]], Response | None]
    bring_into_line: Callable[[], Response | None]


def unarchive_definition(
    template: TransactionTemplate | TransferTemplate, ctx: StaleConflictContext,
    acts: UnarchiveActs,
) -> tuple[int, str | None] | Response:
    """Set *template* active, restore the rows its archive hid, bring them into line, commit.

    **The rows restored are those the archive hid, less any the books now drop** (rulings
    **R-PC93**, **R-PC95** and **R-PC96**,
    :class:`~app.services.definition_unarchive.UnarchiveScope`): a row its owner deleted by
    hand is soft-deleted exactly as the archive hides one, and a row the books have passed
    would come back inside the opening balance, so it stays deleted and the returned notice
    names it.

    **They come back on the definition's accounts, and then follow it as it stands**: an
    edit made while it was archived reached none of them.  $1,200.00 of rent due Dec 5,
    hidden on checking and moved to a joint account meanwhile, comes back on the joint one
    whichever paycheck it is in (**ruling#5375**); one changed by hand comes back where it
    was.  What brings them into line is the maintain pass
    (:func:`~app.routes._recurrence_regenerate.regenerate_unedited`), from today's paycheck.

    Args:
        template: The owner-checked definition, archived (the caller has asked; an active
            one's soft-deleted rows are its owner's own deletions).
        ctx: The door's stale-race context; a refusal redirects to its ``redirect``.
        acts: The kind's own :class:`UnarchiveActs`.

    Returns:
        ``(restored, stays_deleted)``, committed: how many of the restored rows are still
        there once they follow the definition, one past an end date set meanwhile being
        restored and then removed, and
        :func:`~app.services.definition_unarchive.stays_deleted_notice`'s sentence or
        ``None``.  Or a refusal :class:`Response` the caller returns verbatim, the session
        rolled back.
    """
    template.is_active = True
    # The version-pinned write lands here, under the guard, before a row is read.
    stale = flush_or_handle_stale(ctx)
    if stale is not None:
        return stale

    acts.put_on_its_accounts(definition_unarchive.hidden_rows_that_follow(template))
    # Read before anything is restored.  The pass that brings the rows into line builds
    # its own.
    scope = definition_unarchive.unarchive_scope_on(
        template, BalanceContext.build(current_user.id),
    )
    stays_deleted = definition_unarchive.stays_deleted_notice(scope)

    _table_order, model, _template_fk = definition_unarchive.rows_of(template)
    rows = db.session.query(model).filter(*scope.restores()).all()
    # Taken now: the pass may delete a row, which then has no id to read.
    row_ids = [row.id for row in rows]
    refused = acts.restore(rows) or acts.bring_into_line()
    if refused is not None:
        return refused
    restored = db.session.query(model.id).filter(
        model.id.in_(row_ids), model.is_deleted.is_(False),
    ).count()

    conflict = commit_or_handle_stale(ctx)
    if conflict is not None:
        return conflict
    return restored, stays_deleted


__all__ = ["UnarchiveActs", "unarchive_definition"]
