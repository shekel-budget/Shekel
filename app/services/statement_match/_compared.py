"""How far apart the bank and Shekel are, as the Reconcile page's top line says it.

step#7759, ruling#7757.  One sentence: the last day both records have a balance for, what each
says it was, and how far apart they are.  On a card, what is not posted yet is said beside it,
since it is why the two figures differ with nothing wrong.

Services-boundary discipline (``CLAUDE.md`` Architecture): plain data in, frozen values out, no
Flask import, no query.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from app.services.liability_sign import WordedBalance, worded_balance

if TYPE_CHECKING:  # pragma: no cover -- annotations only
    from datetime import date
    from decimal import Decimal

    from app.models.ref import AccountType
    from app.services.bank_agreement import BankAgreement


@dataclass(frozen=True)
class Comparison:
    """The bank and Shekel on the last day both have a balance for.

    Attributes:
        day: That day.
        bank: What the bank says the account held, as its own page says a balance: a card's is
            what it owes.
        shekel: What Shekel says it held, likewise.
        apart: How far apart the two are once what is not posted yet is set aside, never
            negative.  ``0.00`` is the two agreeing.
        not_posted: What Shekel holds that the bank had not posted by that day, never
            negative: a card's purchases, or a payment a typed balance already had.  So the
            two figures differ by this with nothing wrong.
        later_days: How many days after *day* Shekel has a balance for and no statement does.
        records_through: Shekel's last record, where it falls after *day*, else ``None``.
    """

    day: "date"
    bank: WordedBalance
    shekel: WordedBalance
    apart: "Decimal"
    not_posted: "Decimal"
    later_days: int
    records_through: "date | None"


def comparison(
    agreement: "BankAgreement | None", account_type: "AccountType",
) -> "Comparison | None":
    """Return how far apart the bank and Shekel are on the last day both have a balance.

    Args:
        agreement: The account's two records day by day, or ``None`` for an account with no
            import.
        account_type: The account's type, which says whether its balance is what it owes.

    Returns:
        The :class:`Comparison`, or ``None`` where no day has both a bank balance and one of
        Shekel's.
    """
    day = None if agreement is None else agreement.headline
    if day is None:
        return None
    last = agreement.last_record_on
    return Comparison(
        day=day.day,
        bank=worded_balance(account_type, day.bank_balance),
        shekel=worded_balance(account_type, day.app_balance),
        apart=abs(day.off_by),
        not_posted=abs(day.waiting_through),
        later_days=sum(1 for other in agreement.days if other.day > day.day),
        records_through=last if last is not None and last > day.day else None,
    )
