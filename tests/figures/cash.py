"""Each account's recorded money alone, no interest or growth in it: ``cash/<account>/...``.

An account that earns has two balances.  ``balance`` and ``paycheck`` read the one with growth; the
dashboard and the calendar show this one, of whichever account they are pointed at.  Three
functions of the balance seam give it, each read here at the grain a screen asks it for:

* ``each-day/<day>``: the close of every day (``cash_daily_balance_series``);
* ``paycheck-end/<day>``: the last day of every saved paycheck (``cash_balance_map``);
* ``month-end/<day>``: the last day of every month (``cash_balance_at``).

They agree on a day they share.  All three are read, so a version that parts one from the others
shows it.
"""

from collections.abc import Iterator
from datetime import date, timedelta
from decimal import Decimal

from app.services import balance_at
from app.services.account_resolver import list_grid_accounts
from tests.figures.owners import Owner, accounts_of, civil_days, saved_paychecks

_ONE_DAY = timedelta(days=1)


def read(owner: Owner) -> "Iterator[tuple[tuple[int, str, date], Decimal]]":
    """Yield the three, for each account the grid can show, over the days ``balance`` is read on.

    An archived account and a loan have none: no screen can be pointed at either
    (``account_resolver.list_grid_accounts``).
    """
    ctx = balance_at.BalanceContext.build(owner.user_id)
    days = civil_days(ctx, accounts_of(owner.user_id))
    last_day_of = {period.period_id: period.end_date for period in saved_paychecks(ctx)}
    for account in list_grid_accounts(owner.user_id):
        held = balance_at.cash_daily_balance_series(account, ctx, days[0], days[-1])
        for day, amount in held.items():
            yield (account.id, "each-day", day), amount
        for period_id, amount in balance_at.cash_balance_map(account, ctx).items():
            yield (account.id, "paycheck-end", last_day_of[period_id]), amount
        for day in days:
            if (day + _ONE_DAY).day == 1:
                yield (account.id, "month-end", day), balance_at.cash_balance_at(account, ctx, day)
