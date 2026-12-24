"""How each loan payment was split: ``loan/<account>/<installment>/<which>/<part>``.

The parts are the cash paid and what of it went to principal, to interest and to escrow.  Two
payments can pay one installment, so *which* counts them, 1 the first.
"""

from collections.abc import Iterator
from datetime import date
from decimal import Decimal
from itertools import groupby
from operator import attrgetter

from app.services.balance_at import BalanceContext
from app.services.loan_walk_reads import confirmed_loan_payment_history
from tests.figures.names import fields_of
from tests.figures.owners import Owner, accounts_of


def read(owner: Owner) -> "Iterator[tuple[tuple[int, date, int, str], Decimal]]":
    """Yield each part of each payment made on each loan.

    The app lists them by the installment each pays, in the order they were due.  An account
    with no loan terms has none.
    """
    ctx = BalanceContext.build(owner.user_id)
    for account in accounts_of(owner.user_id):
        payments = confirmed_loan_payment_history(account, ctx)
        for installment, paying_it in groupby(payments, key=attrgetter("installment")):
            for which, payment in enumerate(paying_it, start=1):
                for part, amount in fields_of(payment, "installment"):
                    yield (account.id, installment, which, part), amount
