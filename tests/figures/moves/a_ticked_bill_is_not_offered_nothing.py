"""step#6236: the page of a bill ticked in a typed balance no longer offers $0.00.

By the step's Decision of 2026-12-26, "A paid bill you have ticked in a balance can't be changed to
$0.00; the popup says to undo the payment if no money moved."  Where a bank line is matched to such
a bill's payment, the caption under the amount box said that another account, or $0.00, unmatches
it.  It says another account alone, so the page says one amount fewer: the 0.00 after the line.

A bill put on a card from another account was not offered $0.00 before, and stays as it was.

No figure of a balance, a grid cell, a ledger or a report moves.

Not stated here, so a run on a dump holding one fails on that bill's page: a ticked bill whose undo
would leave its card in credit, which says one amount more before the caption.
"""

from decimal import Decimal

from tests.figures.names import figures_text, plan_name

#: Each bill whose payment is ticked in a typed balance, was made from the bill's own account and
#: is in a match, with how many of the bank's lines that match holds.
_TICKED_AND_MATCHED = """
SELECT bill.id, count(m.bank_statement_line_id)
FROM budget.transactions bill
JOIN budget.transaction_entries payment
    ON payment.transaction_id = bill.id AND payment.covers_settlement
    AND payment.reconciled_by_id IS NOT NULL AND payment.account_id = bill.account_id
JOIN budget.statement_match_members its ON its.transaction_entry_id = payment.id
JOIN budget.statement_match_members m ON m.match_id = its.match_id
WHERE NOT bill.is_deleted
GROUP BY bill.id HAVING count(m.bank_statement_line_id) > 0
"""


def expected(figures, records):
    """Return *figures* without the 0.00 each such bill's page offered."""
    becomes = dict(figures)
    for bill, lines in records.execute(_TICKED_AND_MATCHED):
        name = f"page/transactions/{plan_name(bill)}/full-edit"
        said = [Decimal(amount) for amount in figures[name].split(", ")]
        # The undo's question says the payment, the plan and each line; the box says the payment,
        # and the caption under it each line again, then the 0.00.
        del said[2 + lines + 1 + lines]
        becomes[name] = figures_text(said)
    return becomes
