"""
Shekel Budget App -- which paychecks are finished, and everything spent in them known

What a budget really comes to is counted over paychecks that are over (step#7650).  **One over
by the calendar can still be missing what was spent in it**: a purchase reaches Shekel with the
bank's file, which posts it up to 5 days after it was made.  Counted the day it ended, a paycheck
of $600.00 in groceries that holds only $530.00 so far pulls the average down for no reason.  So
a paycheck is finished once it has ended **and** the files show everything spent in it
(:func:`~app.services.bank_file_coverage.spending_shown`).

**Every average asks this one function**: what one-time expenses come to
(:mod:`app.services.one_time_average`, ruling#7922) and what each budget has come to.  Two
meanings of "finished" would show two figures for one thing.

Boundary discipline (``CLAUDE.md`` Architecture): plain data out, no Flask import, no write.
"""

from __future__ import annotations

from app.models.account import Account
from app.services.balance_at import BalanceContext
from app.services.bank_file_coverage import spending_shown
from app.services.cash_ledger import books_start
from app.services.movement_account import owner_accounts, purchase_accounts_under
from app.services.pay_calendar import DerivedPeriod
from app.utils.dates import add_months

#: How far back an average looks: what comes round once a year is in it once.
_MONTHS_BACK = 12


def finished_paychecks(
    account: Account, ctx: BalanceContext,
) -> tuple[DerivedPeriod, ...]:
    """Return the finished paychecks of the last year that *account*'s books hold whole.

    The files asked are those of every account a purchase in a budget of *account*'s can be on
    (:func:`~app.services.movement_account.purchase_accounts_under`): groceries planned on
    checking are often bought on the card.  One with no file is not waited for, and with none at
    all a paycheck is finished when it has ended.

    One that began on the day *account*'s books start, or before it, holds spending nobody
    recorded, and would read as a quiet one.

    Args:
        account: The account the budgets are planned on.
        ctx: The read pass, whose day is the owner's today.

    Returns:
        The paychecks, first to last.
    """
    since = add_months(ctx.as_of, -_MONTHS_BACK)
    start = books_start(account.id)
    shown = spending_shown(
        one.id for one in purchase_accounts_under(account, owner_accounts(account.user_id))
    )
    return tuple(
        paycheck for paycheck in ctx.calendar().saved()
        if paycheck.end_date < ctx.as_of
        and paycheck.start_date >= since
        and (start is None or paycheck.start_date > start.opened_on)
        and shown.all_of(paycheck.start_date, paycheck.end_date)
    )


__all__ = ["finished_paychecks"]
