"""Every account's balance on every civil day: ``balance/<account>/<day>``."""

from collections.abc import Iterator
from datetime import date
from decimal import Decimal

from app.services import balance_at
from tests.figures.owners import Owner, accounts_of, civil_days


def read(owner: Owner) -> "Iterator[tuple[tuple[int, date], Decimal]]":
    """Yield each account's balance at the close of each day, archived accounts too.

    ``balance_at.balance_at`` answers every kind of account, a loan's in the sign the others
    have: negative while it is owed.
    """
    ctx = balance_at.BalanceContext.build(owner.user_id)
    accounts = accounts_of(owner.user_id)
    days = civil_days(ctx, accounts)
    for account in accounts:
        for day in days:
            yield (account.id, day), balance_at.balance_at(account, ctx, day)
