"""The grid's totals for every paycheck: ``paycheck/<account>/<payday>/<total>``."""

from collections.abc import Iterator
from dataclasses import fields
from datetime import date
from decimal import Decimal

from app.services import balance_at
from app.services.account_resolver import list_grid_accounts
from tests.figures.owners import Owner, saved_paychecks


def read(owner: Owner) -> "Iterator[tuple[tuple[int, date, str], Decimal]]":
    """Yield every total of every saved paycheck, for each account the grid can show.

    The totals are the fields of ``balance_at.GridColumn``, whatever they are, so one a later
    step adds is read without a change here.  An archived account and a loan have none: the
    grid refuses both (``account_resolver.list_grid_accounts``).
    """
    ctx = balance_at.BalanceContext.build(owner.user_id)
    paydays = {period.period_id: period.start_date for period in saved_paychecks(ctx)}
    for account in list_grid_accounts(owner.user_id):
        for period_id, column in balance_at.grid_balance_view(account, ctx).columns.items():
            for total in fields(column):
                yield (
                    (account.id, paydays[period_id], total.name),
                    getattr(column, total.name),
                )
