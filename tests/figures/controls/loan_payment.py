"""The last payment on a loan was a cent more.

What it owed in interest and escrow is the same, so the cent is principal.  Any payment before it
would change what the next one owed in interest, so only the last is worked here.

A payment matched to a bank line is worth what the line says, and keeps what its owner entered
beside it (step#7252), so the line says the cent more too.  One that shares its line with another
record is passed over: the cent could be the other's.
"""

from decimal import Decimal

from tests.figures.readings import of_families, raise_by

_CENT = Decimal("0.01")

#: The last payment on each loan, by the installment it pays: its transfer, the loan and what was
#: paid.  One with no due day pays the installment its payday falls in.  Two of one installment go
#: by the day the loan had each: its own where somebody said it or a bank line shows it, else the
#: day it left the paying account, else the day it was marked Paid (step#7250).
_LAST_PAYMENTS = """
SELECT DISTINCT ON (t.to_account_id) t.id, t.to_account_id, t.settled_figure
FROM budget.transfers t JOIN budget.transaction_entries e ON e.income_transfer_id = t.id
JOIN budget.transaction_entries o ON o.expense_transfer_id = t.id
JOIN budget.pay_periods p ON p.id = t.pay_period_id
WHERE t.settled_figure IS NOT NULL AND NOT t.is_deleted
ORDER BY t.to_account_id, COALESCE(t.due_date, p.start_date) DESC,
    COALESCE(e.settled_on, o.settled_on, o.purchased_on) DESC, t.id DESC
"""
_PAID = "UPDATE budget.transfers SET settled_figure = settled_figure + %s WHERE id = %s"

#: What each side of a payment is matched to, the loan's own first: how much else is in the match,
#: and the bank line it is where that is one, with its amount.
_ITS_MATCHES = """
SELECT count(*), max(line.id), max(abs(line.amount))
FROM budget.transaction_entries side
JOIN budget.statement_match_members its ON its.transaction_entry_id = side.id
JOIN budget.statement_match_members beside
  ON beside.match_id = its.match_id AND beside.id <> its.id
LEFT JOIN budget.bank_statement_lines line ON line.id = beside.bank_statement_line_id
WHERE %s IN (side.income_transfer_id, side.expense_transfer_id)
GROUP BY its.match_id, side.income_transfer_id
ORDER BY side.income_transfer_id NULLS LAST
"""
_SHOWN = """
UPDATE budget.bank_statement_lines SET amount = amount + sign(amount) * %s WHERE id = %s
"""


def planted(figures, records):
    """Raise the last payment of the first loan that has one."""
    for transfer, loan, paid in records.execute(_LAST_PAYMENTS):
        payments = {}
        for name in figures:
            family, account, *rest = name.split("/")
            if (family, account) == ("loan", str(loan)):
                payments[rest[0], int(rest[1])] = name.rpartition("/")[0]
        if not payments:
            continue
        last = payments[max(payments)]
        matches = records.execute(_ITS_MATCHES, (transfer,)).fetchall()
        if any(beside > 1 for beside, _, _ in matches):
            continue
        if matches:
            paid = matches[0][2]
        if Decimal(figures[f"{last}/cash"]) != paid:
            continue
        becomes = of_families(figures, "loan")
        raise_by(becomes, _CENT, f"{last}/cash", f"{last}/principal")
        records.execute(_PAID, (_CENT, transfer))
        for _, line, _ in matches:
            records.execute(_SHOWN, (_CENT, line))
        return becomes
    return None
