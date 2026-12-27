"""step#5217: an item's page lists each month deleted from it, at the amount it comes back at.

By ruling#7230 ("A. A short list of its own") and the step's Decision "The amount beside "Bring it
back" is what the month comes back at, worked out as any month not planned yet".  The version
before kept a month deleted by hand as a hidden row of an item in use, and no page said so.  The
item's page says one amount more for each, by date, after its amount box and before its amount
history: the item's price on the day the month was due.

No figure of a balance, a grid cell, a ledger or a report moves: a hidden row counts for nothing,
and neither does the record that takes its place.

Not stated here, so a run on a dump holding one fails on that item's page: a deleted month whose
amount the app works out (a payment into a card or a loan, a paycheck), and one that cannot come
back, since its schedule no longer has it or an opening balance holds it.
"""

from decimal import Decimal

from tests.figures.names import figures_text

#: Each month deleted by hand: whose page, the item, and the day it was due.  One hidden by an
#: archive is of an item no longer in use, and one another row stands for is that row.
_DELETED = """
SELECT 'templates', item.id, gone.due_date FROM budget.transactions gone
JOIN budget.transaction_templates item ON item.id = gone.template_id
WHERE gone.is_deleted AND item.is_active AND NOT EXISTS (
    SELECT FROM budget.transactions other WHERE other.template_id = item.id
    AND other.place_in_line = gone.place_in_line AND NOT other.is_deleted)
UNION ALL
SELECT 'transfers', item.id, gone.due_date FROM budget.transfers gone
JOIN budget.transfer_templates item ON item.id = gone.transfer_template_id
WHERE gone.is_deleted AND item.is_active AND NOT EXISTS (
    SELECT FROM budget.transfers other WHERE other.transfer_template_id = item.id
    AND other.place_in_line = gone.place_in_line AND NOT other.is_deleted)
ORDER BY 1, 2, 3
"""
#: Each price of each item, the one it started with first, which has no day.
_PRICES = """
SELECT CASE WHEN transfer_template_id IS NULL THEN 'templates' ELSE 'transfers' END,
    coalesce(transfer_template_id, transaction_template_id), effective_date, amount
FROM budget.template_amount_versions ORDER BY 1, 2, effective_date NULLS FIRST
"""


def expected(figures, records):
    """Return *figures* with each deleted month's amount on its item's page."""
    prices = {}
    for kind, item, starts, amount in records.execute(_PRICES):
        prices.setdefault((kind, item), []).append((starts, amount))
    listed = {}
    for kind, item, due in records.execute(_DELETED):
        listed.setdefault((kind, item), []).append([
            amount for starts, amount in prices[kind, item] if starts is None or starts <= due
        ][-1])
    becomes = dict(figures)
    for (kind, item), months in listed.items():
        name = f"page/{kind}/{item}/edit"
        said = [Decimal(amount) for amount in figures[name].split(", ")]
        history = len(said) - len(prices[kind, item])
        becomes[name] = figures_text([*said[:history], *months, *said[history:]])
    return becomes
