"""A purchase charged to a card costs a cent more.

It is spent in its category in its paycheck, its month and its year; the envelope it was planned
in would close a cent higher; the card's own list, where it offers the purchase, asks a cent more
for it; and a card with no terms owes a cent more.  What a card WITH terms says follows from them
(its statement, its path), so ``card`` is left to ``card_limit`` there.
"""

from datetime import date
from decimal import Decimal
from typing import NamedTuple

from tests.figures.names import plan_name
from tests.figures.readings import of_families, put_amount, raise_by, take_amount

_CENT = Decimal("0.01")

#: Every purchase the bank has not taken, charged to a card and planned in an open envelope of
#: another account: its id, its card, its envelope and that one's account, its category, the day
#: it was made and its payday, the newest first.
_CHARGES = """
SELECT e.id, e.account_id, e.amount, e.purchased_on, t.id, t.account_id, t.category_id,
    p.start_date
FROM budget.transaction_entries e
JOIN budget.accounts a ON a.id = e.account_id
JOIN ref.account_types k ON k.id = a.account_type_id AND k.name = 'Credit Card'
JOIN budget.transactions t ON t.id = e.transaction_id AND t.account_id <> e.account_id
JOIN ref.statuses s ON s.id = t.status_id AND s.name = 'Projected'
JOIN budget.pay_periods p ON p.id = t.pay_period_id
WHERE NOT e.covers_settlement AND e.settled_on IS NULL AND e.amount > 0 AND NOT t.is_deleted
ORDER BY e.purchased_on DESC, e.id DESC
"""
_COSTS = "UPDATE budget.transaction_entries SET amount = amount + %s WHERE id = %s"


class _Charge(NamedTuple):
    """What :data:`_CHARGES` says of one."""

    id: int
    card: int
    amount: Decimal
    day: date
    envelope: int
    account: int
    category: int
    payday: date

    @property
    def closes_at(self) -> str:
        """The figure of what its envelope would close at."""
        return f"outstanding/{self.account}/{plan_name(self.envelope)}/settle/amount"


def planted(figures, records):
    """Raise the newest such purchase whose envelope is offered by a cent."""
    for charge in map(_Charge._make, records.execute(_CHARGES)):
        if charge.closes_at in figures:
            records.execute(_COSTS, (_CENT, charge.id))
            return _becomes(figures, charge)
    return None


def _becomes(figures, charge):
    """Return the reading once *charge* costs a cent more."""
    becomes = of_families(figures, "income", "outstanding")
    raise_by(becomes, _CENT, charge.closes_at, f"outstanding/{charge.account}/payment_total")
    offered = f"outstanding/{charge.card}/{plan_name(charge.envelope)}/bought/{charge.day}"
    if offered in becomes:
        take_amount(becomes, offered, charge.amount)
        put_amount(becomes, offered, charge.amount + _CENT)
        raise_by(becomes, _CENT, f"outstanding/{charge.card}/purchase_total")
    for window in (
        f"paycheck-{charge.payday}", f"month-{charge.day:%Y-%m}", f"year-{charge.day:%Y}",
    ):
        spent = f"income/{window}/expense"
        raise_by(becomes, _CENT, f"{spent}/category-Expense-{charge.category}", f"{spent}/total")
        raise_by(becomes, -_CENT, f"income/{window}/net_income",
                 f"income/{window}/comprehensive_income")
    if figures.get(f"card/{charge.card}/statement") == "None":
        becomes |= of_families(figures, "card")
        raise_by(becomes, _CENT, f"card/{charge.card}/owed")
    return becomes
