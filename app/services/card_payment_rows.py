"""
Shekel Budget App -- the payments beside one payment of a card's schedule

A card's repeating payment has a row a paycheck, or one a due date, and two questions about
one of them read the others:

* what putting it off to a later paycheck does (``transfer_service._payoff_move``);
* which one takes the place of a payment left from an earlier schedule
  (:mod:`app.services.old_card_payment`).

:func:`payments_beside` is the one search both make.  **What is still unpaid is the pass's one
list** (:func:`app.services.balance_at.unpaid`, step#5219), and what is paid or cancelled is
read off its rows.  Which rows are payoff rows is :mod:`app.services.payoff_row`'s, which the
balance package reads and which so sits below this.

Services-boundary discipline (``CLAUDE.md`` Architecture): one read; no write and no Flask
symbol.
"""

from datetime import date

from sqlalchemy import and_, or_
from sqlalchemy.orm import contains_eager

from app.extensions import db
from app.models.pay_period import PayPeriod
from app.models.transfer import Transfer
from app.services.balance_at import BalanceContext, unpaid
from app.services.recurrence import is_its_own_place
from app.utils.balance_predicates import is_projected_clause


def payments_beside(
    transfer: Transfer, ctx: BalanceContext, starts_on: date | None = None,
) -> list[Transfer]:
    """Return the live rows of the schedule *transfer*'s card is paid on, in paycheck order.

    Args:
        transfer: A row of a card's repeating payment, itself one of them or left from
            an earlier schedule (:mod:`app.services.old_card_payment`).
        ctx: A read pass of its owner's, opened since the last write.
        starts_on: The first day of the first paycheck to read; ``None`` for all.

    Returns:
        The rows in the pass's scenario, whatever their status, each with its
        paycheck loaded: the payoff rows, for a payment on paydays.  One left from an
        earlier schedule is not among them
        (:func:`~app.services.recurrence.is_its_own_place`): a put-off neither cancels
        it nor asks it.
    """
    template = transfer.template
    still_unpaid = [
        item.saved_row.id for item in unpaid(ctx).items if item.definition is template
    ]
    rows = (
        db.session.query(Transfer)
        .join(Transfer.pay_period)
        .options(contains_eager(Transfer.pay_period))
        .filter(or_(Transfer.id.in_(still_unpaid), and_(
            Transfer.user_id == ctx.user_id,
            Transfer.transfer_template_id == template.id,
            Transfer.scenario_id == ctx.scenario_id,
            Transfer.is_deleted.is_(False),
            ~is_projected_clause(Transfer),
        )))
        .order_by(PayPeriod.start_date, Transfer.id)
    )
    if starts_on is not None:
        rows = rows.filter(PayPeriod.start_date >= starts_on)
    return [
        row for row in rows if is_its_own_place(template.recurrence_rule, row.place_in_line)
    ]


__all__ = ["payments_beside"]
