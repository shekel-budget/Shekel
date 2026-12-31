"""Which bills the dashboard's day strip has, by the records of a copy and not by the app."""

from datetime import date

import psycopg

#: Each unpaid bill of the paycheck *today* is in, with the day it is due: a row of checking's or
#: of a card's, and a transfer out of checking.  One nobody dated is due on its payday, or the day
#: it came onto its card where that is later; a one-off transfer with no day is on no strip.
_BILLS = """
WITH paycheck AS (
    SELECT p.id, p.start_date FROM budget.pay_periods p
    JOIN budget.accounts checking ON checking.user_id = p.user_id AND checking.id = %(checking)s
    WHERE p.start_date <= %(today)s ORDER BY p.start_date DESC LIMIT 1
)
SELECT 'row-' || t.id, t.name, coalesce(t.due_date, greatest(p.start_date, t.on_card_from))
FROM budget.transactions t
JOIN paycheck p ON p.id = t.pay_period_id
JOIN budget.accounts a ON a.id = t.account_id
JOIN ref.account_types y ON y.id = a.account_type_id
JOIN ref.transaction_types k ON k.id = t.transaction_type_id
JOIN ref.statuses s ON s.id = t.status_id
WHERE NOT t.is_deleted AND k.name = 'Expense' AND s.name = 'Projected'
    AND (a.id = %(checking)s OR y.has_revolving_credit AND a.is_active)
UNION ALL
SELECT 'transfer-' || x.id || '-on-' || x.from_account_id, 'Transfer to ' || a.name,
    coalesce(x.due_date, greatest(p.start_date, x.on_card_from))
FROM budget.transfers x
JOIN paycheck p ON p.id = x.pay_period_id
JOIN budget.accounts a ON a.id = x.to_account_id
JOIN ref.statuses s ON s.id = x.status_id
WHERE NOT x.is_deleted AND s.name = 'Projected' AND x.from_account_id = %(checking)s
    AND (x.due_date IS NOT NULL OR x.transfer_template_id IS NOT NULL)
"""


def bills_of_the_strip(
    records: psycopg.Connection, checking: int, today: date,
) -> list[tuple[str, str, date]]:
    """Return the unpaid bills of the paycheck *today* is in: plan, what it is called, due day.

    Args:
        records: A connection to the copy a reading was taken from.
        checking: The account the dashboard is of.
        today: The day it is where the owner is.
    """
    return records.execute(_BILLS, {"checking": checking, "today": today}).fetchall()
