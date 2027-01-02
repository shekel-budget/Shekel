"""What the paycheck money counts in needs of the database: which plans are pay, and where to look.

:meth:`~._share.Share.counted_in` is the rule: pay counts in the paycheck it is for, and all other
money in the one holding the day it was paid or bought.  Two questions around it are the
database's.

* **Which plans are pay** (:func:`definitions_of_pay`), asked once for all the shares made
  together, so that none is made without the answer.
* **Which plans could have money counted in some paychecks** (:func:`may_count_in`), for a page
  that loads those paychecks' paid items.
"""

from __future__ import annotations

from collections.abc import Collection, Iterable

from sqlalchemy import Select, or_, select
from sqlalchemy.sql.expression import ColumnElement

from app.extensions import db
from app.models.account import AccountAnchorHistory
from app.models.financial_event import EventShare, EventSide, FinancialEvent
from app.models.salary_profile import SalaryProfile
from app.models.transaction import Transaction
from app.models.transfer import Transfer
from app.services.pay_calendar import FiledDays, PayCalendar, days_filed_under
from app.services.transfer_legs import PlanItem, TransferLeg


def definitions_of_pay(plans: Iterable[PlanItem]) -> frozenset[int]:
    """Return which of *plans*' definitions are the owner's pay, in one statement.

    **Pay is money coming in for an item a salary profile names, in use or not** (a Decision on
    step#6537), so retiring a salary moves none of its past pay to another paycheck.
    ``template_amount_service.is_salary_linked_template`` asks another question, whether a
    salary in use PRICES an item.

    Saves nothing by asking: a door reads a share part way through writing one.

    Args:
        plans: What some recorded money was for.

    Returns:
        The ``budget.transaction_templates`` ids; none, with no query, where no plan among them
        is money coming in for a recurring item.
    """
    could_be = {
        plan.template_id for plan in plans
        if not isinstance(plan, TransferLeg) and plan.is_income
        and plan.template_id is not None
    }
    if not could_be:
        return frozenset()
    with db.session.no_autoflush:
        return frozenset(db.session.scalars(
            select(SalaryProfile.template_id).where(SalaryProfile.template_id.in_(could_be))
        ))


def may_count_in(
    plan: type[Transaction] | type[Transfer], period_ids: Collection[int],
    calendar: PayCalendar,
) -> ColumnElement[bool]:
    """Return the clause selecting the plans whose money could count in *period_ids*.

    :meth:`~._share.Share.counted_in` asked of the database, for a page that loads some
    paychecks' paid items.  **It may select too many and never too few** (a Decision on
    step#6533), so a page asks the rule of each plan loaded.

    The day money was paid or bought is worked out from the days recorded for it, and no column
    holds it.  **It is always one of those**, so a plan is selected where ANY of them is a day
    of the paychecks (:func:`_has_a_day_in`).  One is selected where it was planned for them too:
    pay counts there, and so a plan closed at ``$0.00`` is drawn, which holds no money.

    Args:
        plan: The table asked, a plan row's or a transfer's.
        period_ids: The saved paychecks.
        calendar: The plans' owner's pay calendar.

    Returns:
        A clause over *plan*.
    """
    planned_there = plan.pay_period_id.in_(period_ids)
    days = days_filed_under(calendar, period_ids)
    if days is None:
        return planned_there
    return or_(planned_there, plan.id.in_(
        _rows_with_a_day_in(days, calendar.user_id) if plan is Transaction
        else _transfers_with_a_day_in(days, calendar.user_id)
    ))


def _rows_with_a_day_in(days: FiledDays, owner_id: int) -> Select:
    """Return the query of the plan rows holding money recorded with a day in *days*."""
    return (
        select(EventShare.transaction_id)
        .join(EventShare.event).join(FinancialEvent.sides)
        .where(
            FinancialEvent.owner_id == owner_id,
            EventShare.transaction_id.isnot(None),
            _has_a_day_in(days),
        )
    )


def _transfers_with_a_day_in(days: FiledDays, owner_id: int) -> Select:
    """Return the query of the transfers holding money recorded with a day in *days*.

    A payment a card company takes by itself was taken on its due date (ruling#2889), so that is
    one of its days.  **One ticked in a typed balance is always among them**: its tick can date
    it by the day an account's books opened (:mod:`._worked_out`), which is no day of its own.
    """
    return (
        select(FinancialEvent.transfer_id)
        .join(FinancialEvent.sides).join(FinancialEvent.transfer)
        .where(FinancialEvent.owner_id == owner_id, or_(
            _has_a_day_in(days),
            Transfer.due_date.between(*days),
            EventSide.in_balance_id.isnot(None),
        ))
    )


def _has_a_day_in(days: FiledDays) -> ColumnElement[bool]:
    """Return the clause of an event and one of its sides, either recorded with a day in *days*.

    The day somebody said it happened, either day its bank line says, the day he typed for its
    account, and the day of the balance he ticked it in: all that :mod:`._days` and
    :mod:`._given` read a day from.
    """
    return or_(
        FinancialEvent.occurred_on.between(*days),
        *(said.between(*days) for said in EventSide.days_of_its_line()),
        EventSide.stated_bank_day.between(*days),
        EventSide.in_balance_id.in_(
            select(AccountAnchorHistory.id)
            .where(AccountAnchorHistory.observed_on.between(*days))
        ),
    )
