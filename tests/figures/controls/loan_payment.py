"""The last payment on a loan was a cent more.

What it owed in interest and escrow is the same, so the cent is principal.  Any payment before it
would change what the next one owed in interest, so only the last is worked here.
"""

from decimal import Decimal

from tests.figures.readings import of_families, raise_by

_CENT = Decimal("0.01")

#: The last payment on each loan, by the installment it pays: its transfer, the loan and what was
#: paid.  One nobody gave a day pays the installment its payday falls in.
_LAST_PAYMENTS = """
SELECT DISTINCT ON (t.to_account_id) t.id, t.to_account_id, t.settled_figure
FROM budget.transfers t JOIN budget.transaction_entries e ON e.income_transfer_id = t.id
JOIN budget.pay_periods p ON p.id = t.pay_period_id
WHERE t.settled_figure IS NOT NULL AND e.settled_on IS NOT NULL AND NOT t.is_deleted
ORDER BY t.to_account_id, COALESCE(t.due_date, p.start_date) DESC, e.settled_on DESC, t.id DESC
"""
_PAID = "UPDATE budget.transfers SET settled_figure = settled_figure + %s WHERE id = %s"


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
        if Decimal(figures[f"{last}/cash"]) != paid:
            continue
        becomes = of_families(figures, "loan")
        raise_by(becomes, _CENT, f"{last}/cash", f"{last}/principal")
        records.execute(_PAID, (_CENT, transfer))
        return becomes
    return None
