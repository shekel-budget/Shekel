"""What the bank moved through an account, by the day its balance counts each amount from.

For a test that adds an account's balance up again beside the app's own running total
(``balance_at._cash_steps.running_steps``), so the two are worked out apart.
"""

from datetime import date
from decimal import Decimal

from app.services.cash_ledger import CashLedgerWalk


def moved_by_day(walk: CashLedgerWalk) -> list[tuple[date, Decimal]]:
    """Return each amount *walk* moved, signed into the account, on its day, in day order."""
    return sorted(
        ((walk.counted_from(share.side), share.amount) for share in walk.moved),
        key=lambda moved: moved[0],
    )
