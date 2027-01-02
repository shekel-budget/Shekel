"""step#6532: what moves once one name has one row, by what each part of the step is for.

**A one-time item's edit page says what its newest purchase was planned at** (the Decisions "When
you make a one-time purchase repeat, the Amount box starts with what you planned for the newest
one" and "A one-time purchase no longer points at a price list, because its amount is its own").
The version before says the item's price twice, in the Amount box and as the one line of its
amount history.  Such an item has no price now, so the page lists no history, and the box is empty
where no purchase of it was planned at more than nothing, as where a bank's line made them all.

**The items that share a name are one** (ruling#8004).  Of each name, letter case and outer
spaces aside, the one that repeats stays, else the newest, but for one name whose older item
does.  The pages of the others are gone, and the page of a one-time item that stays says what the
newest purchase of any of them was planned at.  A purchase of one that goes is called what the
one that stays is, in its cell and in the row it is drawn in.

No balance, paycheck total, amount left or ledger line moves.

Not stated here, so a run on a dump holding one fails on that item's page: a one-time item with a
purchase a schedule wrote, which keeps its prices.
"""

from tests.figures.names import figure_text, plan_name
from tests.figures.said import NO_AMOUNT

#: Each item beside the one its name keeps.
_STAYS = """
SELECT item.id, first_value(item.id) OVER (
    PARTITION BY item.user_id, item.account_id, item.transaction_type_id, item.category_id,
        lower(btrim(item.name))
    ORDER BY EXISTS (
        SELECT FROM budget.recurrence_rules rule WHERE rule.transaction_template_id = item.id
    ) DESC, item.id = 57 DESC, item.id DESC)
FROM budget.transaction_templates item
"""
#: Each one-time item, and what its newest purchase that was planned at anything was planned at:
#: its own amount, or else the item's price.  One deleted is read where no other is left.
_ONE_TIME = f"""
WITH kept (id, stays) AS ({_STAYS})
SELECT item.id, newest.planned
FROM budget.transaction_templates item
LEFT JOIN LATERAL (
    SELECT plan.is_deleted, plan.id, coalesce(plan.estimated_amount, (
        SELECT price.amount FROM budget.template_amount_versions price
        WHERE price.transaction_template_id = plan.template_id
            AND price.series_number = plan.series_number
        ORDER BY price.effective_date DESC NULLS LAST LIMIT 1
    )) AS planned
    FROM budget.transactions plan JOIN kept ON kept.id = plan.template_id
    WHERE kept.stays = item.id
) newest ON newest.planned > 0
WHERE NOT EXISTS (
    SELECT FROM budget.recurrence_rules rule WHERE rule.transaction_template_id = item.id)
AND NOT EXISTS (
    SELECT FROM budget.transactions plan
    WHERE plan.template_id = item.id AND plan.first_due_on IS NOT NULL)
ORDER BY item.id, newest.is_deleted DESC, newest.id
"""
#: Each purchase of an item that goes: what it is called, and the name it is called by now.
_CALLED = f"""
WITH kept (id, stays) AS ({_STAYS})
SELECT plan.id, plan.name, item.name
FROM budget.transactions plan JOIN kept ON kept.id = plan.template_id
JOIN budget.transaction_templates item ON item.id = kept.stays
WHERE kept.stays <> kept.id AND plan.name <> item.name
"""
#: The pages that are an item's own.
_ITS_PAGES = ("coming-dates", "edit")
#: How the page of an item whose page is not its own to open begins: a card's own item.
_NO_PAGE = "answered "


def expected(figures, records):
    """Return *figures* with each one-time item's page as its newest purchase has it, no page of
    an item that goes, and its purchases under the name that stays."""
    becomes = dict(figures)
    for item, planned in records.execute(_ONE_TIME):
        page = f"page/templates/{item}/edit"
        if not figures[page].startswith(_NO_PAGE):
            becomes[page] = NO_AMOUNT if planned is None else figure_text(planned)
    for item, stays in records.execute(_STAYS):
        if item != stays:
            for page in _ITS_PAGES:
                del becomes[f"page/templates/{item}/{page}"]
    return becomes | _renamed(figures, records)


def _renamed(figures, records):
    """Return each cell of a purchase that is called something else now, as it says it."""
    called = {
        plan_name(plan): (was, now) for plan, was, now in records.execute(_CALLED)
    }
    cells = {}
    for name, says in figures.items():
        if not name.startswith("cell/"):
            continue
        plan, part = name.split("/")[-2:]
        if plan not in called:
            continue
        was, now = called[plan]
        if part == "says":
            cells[name] = now + says.removeprefix(was)
        elif part == "filed":
            cells[name] = says.removesuffix(was.strip()) + now.strip()
    return cells
