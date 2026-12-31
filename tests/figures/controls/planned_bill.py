"""A planned bill costs a dollar more.

Its plan holds back a dollar more, its paycheck spends one more, every balance from the day it is
due is a dollar lower, and its cell says the new amount on every account's grid.

One due on a day its bank is closed is passed over: its money leaves on another day, before it or
after it as its payee does.
"""

from datetime import date
from decimal import Decimal

from tests.figures.closed_days import is_closed
from tests.figures.names import plan_name
from tests.figures.readings import last_day_read, of_families, raise_by, replace_one

_DOLLAR = Decimal(1)

#: Every bill still planned that is due in its own paycheck after a day: its id, its account, the
#: day it is due, its payday and whether it was given a day, the soonest first.  One nobody gave a
#: day is due on its payday, and leaves then whether or not its bank is open.
#: A purchase holds an envelope's money, not a bill's, so a bill is one with neither.
_BILLS = """
SELECT t.id, t.account_id, COALESCE(t.due_date, p.start_date), p.start_date,
    t.due_date IS NOT NULL
FROM budget.transactions t
JOIN budget.transaction_templates d ON d.id = t.template_id
JOIN ref.leftover_answers l ON l.id = d.leftover_answer_id AND NOT l.is_pooled
JOIN budget.accounts a ON a.id = t.account_id
JOIN ref.account_types k ON k.id = a.account_type_id AND k.name = 'Checking'
JOIN ref.statuses s ON s.id = t.status_id AND s.name = 'Projected'
JOIN ref.transaction_types y ON y.id = t.transaction_type_id AND y.name = 'Expense'
JOIN budget.pay_periods p ON p.id = t.pay_period_id
    AND COALESCE(t.due_date, p.start_date) >= p.start_date
WHERE NOT t.is_deleted AND COALESCE(t.due_date, p.start_date) > %s
AND NOT EXISTS (SELECT 1 FROM budget.financial_event_shares h WHERE h.transaction_id = t.id)
AND NOT EXISTS (
    SELECT 1 FROM budget.pay_periods n WHERE n.user_id = p.user_id
    AND n.start_date > p.start_date AND n.start_date <= COALESCE(t.due_date, p.start_date))
ORDER BY COALESCE(t.due_date, p.start_date), t.id
"""
_COSTS = """
UPDATE budget.transactions SET estimated_amount = %s, amount_source_id = NULL WHERE id = %s
"""


def planted(figures, records):
    """Plan the next such bill a dollar higher."""
    for bill, account, due, payday, has_a_day in records.execute(
        _BILLS, (last_day_read(figures),),
    ):
        if has_a_day and is_closed(due):
            continue
        plan = f"plan/{plan_name(bill)}"
        cost = Decimal(figures[f"{plan}/budgeted"])
        becomes = of_families(figures, "balance", "paycheck", "cell", "plan")
        raise_by(becomes, _DOLLAR, f"{plan}/budgeted", f"{plan}/counts",
                 f"paycheck/{account}/{payday}/expense")
        raise_by(becomes, -_DOLLAR, f"{plan}/held", f"paycheck/{account}/{payday}/net",
                 *_from(becomes, f"balance/{account}/", due, ""),
                 *_from(becomes, f"paycheck/{account}/", payday, "/balance"))
        for name in [name for name in becomes if name.startswith("cell/")
                     and name.split("/")[3] == plan_name(bill)]:
            if name.endswith("/says"):
                replace_one(becomes, name, f"${cost:,.2f}", f"${cost + _DOLLAR:,.2f}", " ")
            elif name.endswith("/shows"):
                replace_one(becomes, name, f"${cost:,.0f}", f"${cost + _DOLLAR:,.0f}", " ")
        records.execute(_COSTS, (cost + _DOLLAR, bill))
        return becomes
    return None


def _from(figures, before, first, after):
    """Return each name that is *before*, a day from *first* on, and *after*."""
    return [
        name for name in figures
        if name.startswith(before) and name.endswith(after)
        and date.fromisoformat(name.removeprefix(before).removesuffix(after)) >= first
    ]
