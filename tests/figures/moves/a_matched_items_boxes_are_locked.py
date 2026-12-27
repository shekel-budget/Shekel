"""step#7250: a matched payment's page says its amount and day are the bank's, and are locked.

By **ruling#7314**, "B. Locked boxes", the caption under the boxes no longer offers $0.00 as what
unmatches the line, so the page of each bill, paycheck and transfer matched to one says an amount
fewer.  A transfer's two sides each name their own line under their own day, which says the amounts
it said before, since both moved the transfer's.

A bill that shares its line with other items says that line once, above its boxes, and that the
match is undone first.  Its Undo and its Delete are not offered, so the page asks neither
question: the line, the amount and the plan are all it says.

No figure of a balance, a grid cell, a ledger or a report moves.

Not stated here, so a run on a dump holding one fails on that item's page: a purchase that shares
its line with anything, a transfer that does, and a bill on a card whose undo would leave the card
in credit, which says one amount more before the caption.
"""

from decimal import Decimal

from tests.figures.names import figures_text, plan_name

#: Each paid bill or paycheck matched to a bank line: what was paid, whether its page offered
#: $0.00, the lines, and whether they are other items' too.  One ticked in a typed balance, or put
#: on a card from another account, was offered none.
_BILLS = """
SELECT bill.id, payment.amount,
    payment.reconciled_by_id IS NULL AND payment.account_id = bill.account_id,
    array_agg(abs(line.amount) ORDER BY line.posted_on, line.id),
    EXISTS (
        SELECT FROM budget.statement_match_members other
        WHERE other.match_id = its.match_id
        AND other.transaction_entry_id <> its.transaction_entry_id
    )
FROM budget.transactions bill
JOIN budget.transaction_entries payment
    ON payment.transaction_id = bill.id AND payment.covers_settlement
JOIN budget.statement_match_members its ON its.transaction_entry_id = payment.id
JOIN budget.statement_match_members m ON m.match_id = its.match_id
JOIN budget.bank_statement_lines line ON line.id = m.bank_statement_line_id
WHERE NOT bill.is_deleted
GROUP BY bill.id, payment.id, its.id
"""
#: Each transfer with a side matched to a bank line.
_TRANSFERS = """
SELECT DISTINCT coalesce(side.expense_transfer_id, side.income_transfer_id)
FROM budget.transaction_entries side
JOIN budget.statement_match_members its ON its.transaction_entry_id = side.id
JOIN budget.statement_match_members m ON m.match_id = its.match_id
JOIN budget.bank_statement_lines line ON line.id = m.bank_statement_line_id
JOIN budget.transfers paid
    ON paid.id = coalesce(side.expense_transfer_id, side.income_transfer_id)
WHERE NOT paid.is_deleted
"""


def expected(figures, records):
    """Return *figures* with what each matched payment's page says once its boxes are locked."""
    becomes = dict(figures)
    for bill, paid, offered, lines, is_shared in records.execute(_BILLS):
        name = f"page/transactions/{plan_name(bill)}/full-edit"
        said = _amounts(figures[name])
        # The undo's question says the payment, the plan and each line; the box says the payment,
        # the caption under it each line again, and then the 0.00 where it was offered.
        caption_ends = 2 + len(lines) + 1 + len(lines)
        rest = said[caption_ends + offered:]
        # What a delete asks ends the page: the payment alone, where other items keep the line.
        becomes[name] = figures_text(
            [*lines, paid, *rest[:-1]] if is_shared else [*said[:caption_ends], *rest])
    for (transfer,) in records.execute(_TRANSFERS):
        name = f"page/transfers/transfer-{transfer}/full-edit"
        # The 0.00 ended the caption, and the plan's amount ends the page.
        *said, _, planned = _amounts(figures[name])
        becomes[name] = figures_text([*said, planned])
    return becomes


def _amounts(said):
    """Return the amounts of one page's figure, in order."""
    return [Decimal(amount) for amount in said.split(", ")]
