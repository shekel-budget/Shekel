"""
Shekel Budget App -- What an item brought back from the archive gives up

**ruling#5206**: "start from today".  :func:`give_up_the_time_archived` writes what
:class:`~app.services.time_archived.TimeArchived` works out, for each door that brings a
definition back: its hidden rows of that time are removed, and its schedule goes on over them
as an item that ended and started again does (:func:`~app.services.line_breaks.line_without`,
step#5217's Decision).  So no later change of its dates, its end or its paydays brings one back.

Services-boundary discipline (``CLAUDE.md`` Architecture): a definition and the caller's read
pass in, a sentence out; no Flask symbol, no commit, and today is handed in.
"""

from collections.abc import Callable
from datetime import date

from app.extensions import db
from app.models.transaction import Transaction
from app.models.transaction_template import TransactionTemplate
from app.models.transfer import Transfer
from app.models.transfer_template import TransferTemplate
from app.services._line_dates import LineDates
from app.services.balance_at import BalanceContext
from app.services.definition_unarchive import rows_of
from app.services.line_breaks import line_without
from app.services.recurrence import authored_line, restate_line
from app.services.recurring_definition import resolved_rule_of
from app.services.time_archived import TimeArchived


def give_up_the_time_archived(
    definition: TransactionTemplate | TransferTemplate, since: date, today: date, *,
    ctx: BalanceContext, remove: Callable[[Transaction | Transfer], None],
) -> str | None:
    """Give up what came due on *definition* while it was archived; the sentence saying so.

    Run once the definition is active again and the dates it is to have are settled, a loan's
    payment's among them, and before anything reads which of its rows come back.

    Args:
        definition: The owner-checked bill or transfer, active again and flushed.
        since: The day it was archived (:meth:`~app.models.mixins.ArchivedOnMixin.bring_back`).
        today: The owner's day.
        ctx: A read pass of the state just flushed.
        remove: Its kind's own removal of one unpaid row, which moves no money.

    Returns:
        The sentence for its owner, or ``None`` where nothing came due: archived for less than
        a day, or an item that does not repeat, which is owed whenever it was due.
    """
    resolved = resolved_rule_of(definition, ctx)
    if resolved is None:
        return None
    archived = TimeArchived(since, LineDates(resolved, ctx.calendar(), today))
    _table_order, model, template_fk = rows_of(definition)
    rows = db.session.query(model).filter(template_fk == definition.id).all()
    given_up = archived.given_up(rows)
    if not given_up:
        return None
    for row in rows:
        if row.id in given_up.rows:
            remove(row)
    if given_up.places:
        rule = definition.recurrence_rule
        restate_line(
            rule,
            line_without(given_up.places, authored_line(rule), resolved, ctx.calendar()),
            ctx.calendar(),
        )
    db.session.flush()
    return (
        f"What came due while it was archived, from {archived.first_day.isoformat()} to "
        f"{archived.last_day.isoformat()}, is not owed."
    )


__all__ = ["give_up_the_time_archived"]
