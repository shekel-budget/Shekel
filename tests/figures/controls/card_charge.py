"""A dollar is spent on a card out of an envelope of another account.

It is spent in its category, under that category's name, in the paycheck, the month and the year
of its day; the card's list offers it; and a card with no terms owes a dollar more.  What a card
WITH terms says follows from them (its statement, its path), so ``card`` is left to ``card_limit``
there.

The purchase is made here rather than found: one the bank has not taken yet is there one day and
gone the next, and the run would rest on it.  It is dated the day of the last balance the owner
typed for the card, since its list offers nothing made after that.  Its envelope is the soonest
whose paycheck has not begun, which a schedule always holds, so no list offers to close it yet.
"""

from datetime import date
from decimal import Decimal
from typing import NamedTuple

from tests.figures.names import plan_name
from tests.figures.readings import (
    last_day_read,
    of_families,
    payday_before,
    put_amount,
    raise_by,
)

_DOLLAR = Decimal(1)

#: Every card, with every open envelope of its owner's other accounts whose paycheck starts after
#: a day: the card, its owner, the day of the last balance he typed for it (one a bank file states
#: is not his), the envelope, its category and what a statement calls that, the soonest payday
#: first.
_ENVELOPES = """
SELECT a.id, a.user_id, b.typed_on, t.id, t.category_id,
    c.group_name || ': ' || c.item_name
FROM budget.accounts a
JOIN (
    SELECT account_id, max(observed_on) AS typed_on FROM budget.account_anchor_history
    WHERE statement_import_id IS NULL GROUP BY account_id
) b ON b.account_id = a.id
JOIN ref.account_types k ON k.id = a.account_type_id AND k.name = 'Credit Card'
JOIN budget.transactions t ON t.user_id = a.user_id AND t.account_id <> a.id
JOIN budget.categories c ON c.id = t.category_id
JOIN budget.transaction_templates d ON d.id = t.template_id
JOIN ref.leftover_answers l ON l.id = d.leftover_answer_id AND l.is_pooled
JOIN ref.statuses s ON s.id = t.status_id AND s.name = 'Projected'
JOIN budget.pay_periods p ON p.id = t.pay_period_id AND p.start_date > %s
WHERE NOT t.is_deleted
ORDER BY p.start_date, t.id, a.id
"""
_SPENT = """
WITH event AS (
    INSERT INTO budget.financial_events (owner_id, recorded_by_id, occurred_on, description)
    VALUES (%(owner)s, %(owner)s, %(day)s, 'Planted') RETURNING id, owner_id
), side AS (
    INSERT INTO budget.financial_event_sides (event_id, owner_id, account_id)
    SELECT id, owner_id, %(card)s FROM event
)
INSERT INTO budget.financial_event_shares
    (event_id, owner_id, transaction_id, amount, is_purchase)
SELECT id, owner_id, %(envelope)s, %(amount)s, TRUE FROM event
"""


class _Charge(NamedTuple):
    """What :data:`_ENVELOPES` says of one."""

    card: int
    owner: int
    day: date
    envelope: int
    category: int
    called: str


def planted(figures, records):
    """Spend a dollar of the soonest such envelope on a card that has a list to offer it on."""
    for charge in map(_Charge._make, records.execute(_ENVELOPES, (last_day_read(figures),))):
        if f"outstanding/{charge.card}/purchase_count" in figures:
            records.execute(_SPENT, {**charge._asdict(), "amount": _DOLLAR})
            return _becomes(figures, charge)
    return None


def _becomes(figures, charge):
    """Return the reading once a dollar is spent as *charge* says."""
    becomes = of_families(figures, "income", "outstanding")
    offered = f"outstanding/{charge.card}"
    put_amount(becomes, f"{offered}/{plan_name(charge.envelope)}/bought/{charge.day}", _DOLLAR)
    becomes[f"{offered}/purchase_count"] = str(int(figures[f"{offered}/purchase_count"]) + 1)
    raise_by(becomes, _DOLLAR, f"{offered}/purchase_total")
    for window in (
        f"paycheck-{payday_before(figures, charge.day)}", f"month-{charge.day:%Y-%m}",
        f"year-{charge.day:%Y}",
    ):
        category = f"income/{window}/expense/category-Expense-{charge.category}"
        # A window nothing of the category was spent in has no line of it yet.
        becomes.setdefault(category, "0.00")
        becomes.setdefault(f"{category}/called", charge.called)
        raise_by(becomes, _DOLLAR, category, f"income/{window}/expense/total")
        raise_by(becomes, -_DOLLAR, f"income/{window}/net_income",
                 f"income/{window}/comprehensive_income")
    if figures.get(f"card/{charge.card}/statement") == "None":
        becomes |= of_families(figures, "card")
        raise_by(becomes, _DOLLAR, f"card/{charge.card}/owed")
    return becomes
