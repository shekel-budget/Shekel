"""What every account of an owner's holds, day by day, for a case holding that nothing moved.

A change that is about where an item is filed, or how a page is drawn, moves no
figure of money; the case reads every balance before it and after it, and the
two are equal.
"""

from datetime import date
from decimal import Decimal

from app.extensions import db
from app.models.account import Account
from app.services.balance_at import BalanceContext, cash_balance_at
from tests._test_helpers import derived_span


def every_balance(seed_user, periods) -> dict[tuple[str, date], Decimal]:
    """Return what each account holds at the end of the day each paycheck opens and ends.

    Read again from the database, on a pass of its own, so nothing the case
    already loaded can answer for it.

    Args:
        seed_user: The ``seed_user`` fixture dict (the owner), whose accounts
            all hold cash or are cards.
        periods: The paychecks whose first and last days are read.

    Returns:
        ``{(account name, day): balance}``.
    """
    db.session.expire_all()
    owner_id = seed_user["user"].id
    ctx = BalanceContext.build(owner_id)
    accounts = db.session.query(Account).filter_by(user_id=owner_id).all()
    return {
        (account.name, day): cash_balance_at(account, ctx, day)
        for account in accounts
        for period in map(derived_span, periods)
        for day in (period.start_date, period.end_date)
    }
