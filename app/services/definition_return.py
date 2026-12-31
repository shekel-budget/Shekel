"""
Shekel Budget App -- What an item brought back from the archive gives up, and where the rest go

**ruling#5206**: "start from today".  :func:`give_up_the_time_archived` writes what
:class:`~app.services.time_archived.TimeArchived` works out, for each door that brings a
definition back: its hidden rows of that time are removed, and its schedule goes on over them
as an item that ended and started again does (:func:`~app.services.line_breaks.line_without`,
step#5217's Decision).  So no later change of its dates, its end or its paydays brings one back.

:func:`follow_their_money` puts the others in the paycheck their money leaves from now, which
an edit made meanwhile can have changed (step#1253).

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
from app.services._line_dates import LineDates, comes_back_with_its_money, has_passed
from app.services.balance_at import BalanceContext
from app.services.definition_unarchive import rows_of
from app.services.line_breaks import line_without
from app.services.off_schedule import unpaid_rows
from app.services.pay_period_lines import follow_the_paycheck
from app.services.recurrence import (
    Occurrence,
    authored_line,
    placed_if_saved,
    restate_line,
)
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


def follow_their_money(
    definition: TransactionTemplate | TransferTemplate, ctx: BalanceContext,
) -> None:
    """Put each unpaid row of *definition* in the paycheck its money leaves from as it stands.

    $500.00 due Monday, Jan 19, a payday and a bank holiday, was hidden in that paycheck, from
    which it left on the 20th.  Said meanwhile to leave the business day before, it comes back
    in the one that ends on the 18th.

    **One the archive left showing is among them**, a bill paid in part or an envelope holding a
    purchase: what is still to come of it waited for this as a hidden row did.  **One whose
    date has passed stays**, as any save leaves it (**ruling#5204**).

    Run once what it gives up is gone (:func:`give_up_the_time_archived`) and before anything
    comes back.  The pass that runs after sees no change of the kind to follow.

    Args:
        definition: The owner-checked bill or transfer, active again and flushed.
        ctx: A read pass of the state just flushed.
    """
    resolved = resolved_rule_of(definition, ctx)
    if resolved is None:
        return
    calendar = ctx.calendar()
    for row in unpaid_rows(definition, ctx):
        if row.place_in_line is None:
            continue
        one = Occurrence(row.place_in_line, row.occurs_on)
        if has_passed(resolved, calendar, one, ctx.as_of):
            continue
        paycheck = placed_if_saved(resolved, calendar, one).period
        if paycheck is not None and comes_back_with_its_money(row, resolved, calendar, one):
            follow_the_paycheck(row, paycheck.period_id)
    db.session.flush()


__all__ = ["follow_their_money", "give_up_the_time_archived"]
