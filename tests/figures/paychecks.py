"""The grid's totals for every paycheck: ``paycheck/<account>/<payday>/<total>``."""

from collections.abc import Iterator
from datetime import date
from decimal import Decimal

from app.services import balance_at
from app.services.account_resolver import list_grid_accounts
from tests.figures.names import fields_of
from tests.figures.owners import Owner, paydays


def read(owner: Owner) -> "Iterator[tuple[tuple[int, date, str], Decimal]]":
    """Yield every total of every saved paycheck, for each account the grid can show.

    The totals are the fields of ``balance_at.GridColumn``, whatever they are, so one a later
    step adds is read without a change here.  An archived account and a loan have none: the
    grid refuses both (``account_resolver.list_grid_accounts``).
    """
    ctx = balance_at.BalanceContext.build(owner.user_id)
    payday_of = paydays(ctx)
    for account in list_grid_accounts(owner.user_id):
        for period_id, column in balance_at.grid_balance_view(account, ctx).columns.items():
            for total, amount in fields_of(column):
                yield (account.id, payday_of[period_id], total), amount
