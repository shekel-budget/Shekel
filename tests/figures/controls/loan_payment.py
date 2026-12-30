"""The last payment on a loan was a cent more.

What it owed in interest and escrow is the same, so the cent is principal.  Any payment before it
would change what the next one owed in interest, so only the last is worked here.

A payment matched to a bank line is worth what the line says, and keeps what its owner entered
beside it (step#7252), so the line says the cent more too.  One that shares its line with other
money is passed over: the cent could be the other's.
"""

from decimal import Decimal

from tests.figures.readings import of_families, raise_by

_CENT = Decimal("0.01")

#: The last payment on each loan, by the installment it pays: its transfer, the loan and what its
#: owner said was paid, NULL where only a line does.  One with no due day pays the installment its
#: payday falls in.  Two due on one day are in the order they were made, as the app numbers them
#: (``confirmed_loan_payment_history``).
_LAST_PAYMENTS = """
SELECT DISTINCT ON (t.to_account_id) t.id, t.to_account_id, share.amount
FROM budget.transfers t JOIN budget.financial_events e ON e.transfer_id = t.id
JOIN budget.financial_event_shares share ON share.event_id = e.id
JOIN budget.pay_periods p ON p.id = t.pay_period_id
ORDER BY t.to_account_id, COALESCE(t.due_date, p.start_date) DESC, t.id DESC
"""
_PAID = """
UPDATE budget.financial_event_shares SET amount = amount + %s
WHERE event_id = (SELECT id FROM budget.financial_events WHERE transfer_id = %s)
"""

#: The line each side of a payment is matched to, the loan's own first: how much other money is on
#: it, the line and its amount.
_ITS_LINES = """
SELECT (
    SELECT count(*) FROM budget.financial_event_sides beside
    WHERE beside.match_id = side.match_id AND beside.id <> side.id
), line.id, abs(line.amount)
FROM budget.financial_event_sides side
JOIN budget.statement_matches its ON its.id = side.match_id
JOIN budget.bank_statement_lines line ON line.id = its.bank_line_id
WHERE side.transfer_id = %s
ORDER BY side.to_transfer_id NULLS LAST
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
        lines = records.execute(_ITS_LINES, (transfer,)).fetchall()
        if any(beside for beside, _, _ in lines):
            continue
        if lines:
            paid = lines[0][2]
        if Decimal(figures[f"{last}/cash"]) != paid:
            continue
        becomes = of_families(figures, "loan")
        raise_by(becomes, _CENT, f"{last}/cash", f"{last}/principal")
        records.execute(_PAID, (_CENT, transfer))
        for _, line, _ in lines:
            records.execute(_SHOWN, (_CENT, line))
        return becomes
    return None
