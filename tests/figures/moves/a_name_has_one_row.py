"""step#6532: what moves once one name has one row, by what each part of the step is for.

**A one-time item's edit page says what its newest purchase was planned at** (the Decisions "When
you make a one-time purchase repeat, the Amount box starts with what you planned for the newest
one" and "A one-time purchase no longer points at a price list, because its amount is its own").
The version before says the item's price twice, in the Amount box and as the one line of its
amount history.  Such an item has no price now, so the page lists no history, and the box is empty
where no purchase of it was planned at more than nothing, as where a bank's line made them all.

No balance, grid cell, ledger or report moves.

Not stated here, so a run on a dump holding one fails on that item's page: a one-time item with a
purchase a schedule wrote, which keeps its prices.
"""

from tests.figures.names import figure_text
from tests.figures.said import NO_AMOUNT

#: Each one-time item, and what its newest purchase that was planned at anything was planned at:
#: its own amount, or else the item's price.  One deleted is read where no other is left.
_ONE_TIME = """
SELECT item.id, newest.planned
FROM budget.transaction_templates item
LEFT JOIN LATERAL (
    SELECT plan.is_deleted, plan.id, coalesce(plan.estimated_amount, (
        SELECT price.amount FROM budget.template_amount_versions price
        WHERE price.transaction_template_id = item.id
            AND price.series_number = plan.series_number
        ORDER BY price.effective_date DESC NULLS LAST LIMIT 1
    )) AS planned
    FROM budget.transactions plan WHERE plan.template_id = item.id
) newest ON newest.planned > 0
WHERE NOT EXISTS (
    SELECT FROM budget.recurrence_rules rule WHERE rule.transaction_template_id = item.id)
AND NOT EXISTS (
    SELECT FROM budget.transactions plan
    WHERE plan.template_id = item.id AND plan.first_due_on IS NOT NULL)
ORDER BY item.id, newest.is_deleted DESC, newest.id
"""
#: How the page of an item whose page is not its own to open begins: a card's own item.
_NO_PAGE = "answered "


def expected(figures, records):
    """Return *figures* with each one-time item's page as its newest purchase has it."""
    becomes = dict(figures)
    for item, planned in records.execute(_ONE_TIME):
        page = f"page/templates/{item}/edit"
        if not figures[page].startswith(_NO_PAGE):
            becomes[page] = NO_AMOUNT if planned is None else figure_text(planned)
    return becomes
