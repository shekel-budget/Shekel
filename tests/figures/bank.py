"""The books beside the bank's record: ``bank/<account>/<day>/<figure>`` and its totals.

Each day has what each side says it moved and held, and how far they stand apart.
``bank/<account>/in-all/<figure>`` is what the comparison adds up to.  A figure one side does not
know reads ``None``.  An account no bank file was imported for has nothing to compare.
"""

from collections.abc import Iterator
from datetime import date
from decimal import Decimal

from app.services.balance_at import BalanceContext
from app.services.bank_agreement import bank_agreement
from tests.figures.names import fact, fields_of
from tests.figures.owners import Owner, accounts_of

#: What a day answers from its fields: money only one side has, how far apart the two balances
#: are, and that less what waits to post.
_OF_A_DAY = ("residue", "gap", "off_by")
#: What the whole comparison answers from its days.
_IN_ALL = (
    "app_ahead", "bank_ahead", "waiting_total", "asserted_total", "asserted_gross",
    "unpriced_days", "standing_gap", "constant_offset",
)


def read(owner: Owner) -> "Iterator[tuple[tuple[int, date | str, str], Decimal | str]]":
    """Yield every figure of every day compared, and of the whole, for each account."""
    ctx = BalanceContext.build(owner.user_id)
    for account in accounts_of(owner.user_id):
        agreement = bank_agreement(account, ctx)
        if agreement is None:
            continue
        for day in agreement.days:
            for figure, value in fields_of(day, "day"):
                yield (account.id, day.day, figure), value
            for figure in _OF_A_DAY:
                yield (account.id, day.day, figure), fact(getattr(day, figure))
        for figure in _IN_ALL:
            yield (account.id, "in-all", figure), fact(getattr(agreement, figure))
