"""What each past day said of the days after it: ``past/<account>/<day>/<which>``.

The family ``balance`` asks from today.  Here each day from the first payday to yesterday is the
read's own today, so a plan nobody marked and a payment still on its way count as they did then,
from the day after it.  Four later days are asked for:

* ``next-day``: where whatever was late that day lands;
* ``paycheck-end``: the last day of the paycheck holding it, the grid's own figure that day;
* ``today``;
* ``last-saved``: the last day of the last saved paycheck.

Its own close is not asked for: a day over holds what happened, which ``balance`` reads (none of
2,981 differed on a production copy, 2026-12-23).
"""

from collections.abc import Iterator
from datetime import date, timedelta
from decimal import Decimal

from app.services import balance_at
from app.utils.dates import days_in_range, display_today
from tests.figures.owners import Owner, accounts_of, saved_paychecks


def read(owner: Owner) -> "Iterator[tuple[tuple[int, date, str], Decimal]]":
    """Yield each account's balance on each of the four days, as each past day answers it."""
    today = display_today()
    now = balance_at.BalanceContext.build(owner.user_id, as_of=today)
    accounts, saved = accounts_of(owner.user_id), saved_paychecks(now)
    for day in days_in_range(saved[0].start_date, today - timedelta(days=1)):
        that_day = balance_at.BalanceContext.build(owner.user_id, as_of=day)
        paycheck = now.calendar().period_containing(day)
        asked = {
            "next-day": day + timedelta(days=1), "today": today,
            "last-saved": saved[-1].end_date,
        }
        if paycheck is not None:
            asked["paycheck-end"] = paycheck.end_date
        for account in accounts:
            for which, on in asked.items():
                yield (account.id, day, which), balance_at.balance_at(account, that_day, on)
