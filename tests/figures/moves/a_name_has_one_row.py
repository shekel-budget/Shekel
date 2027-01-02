"""step#6532: what moves once one name has one row, by what each part of the step is for.

**A one-time item's edit page says what its newest purchase was planned at** (the Decisions "When
you make a one-time purchase repeat, the Amount box starts with what you planned for the newest
one" and "A one-time purchase no longer points at a price list, because its amount is its own").
The version before says the item's price twice, in the Amount box and as the one line of its
amount history.  Such an item has no price now, so the page lists no history, and the box is empty
where no purchase of it was planned at more than nothing, as where a bank's line made them all.

**The items that share a name are one** (ruling#8004).  Of each name, capitals and extra
spaces aside, the one that repeats stays, else the newest, but for one name whose older item
does.  The pages of the others are gone, and the page of a one-time item that stays says what the
newest purchase of any of them was planned at.  A purchase of one that goes is called what the
one that stays is, in its cell and in the row it is drawn in.

**What one row holds in one paycheck is one cell** (ruling#7985, ruling#8002).  It says what the
purchases in it that are not cancelled come to, and how many they are or how many of them are
paid, and it is the oldest one's; one alone beside cancelled ones says what it said.  The cells of
the others are gone: the cell's list has them.  The grid's pages say what its cells now do, and
each purchase answers with the cell it is in.

**Two bank charges are second payments of the bills beside them** (ruling#8075).  Each was the
rest of its bill, filed in a plan of its own that nothing was planned for.  That plan is gone,
with its cell, its figures and its pages, and its bill, on a card as it was, says what it was
planned at and that it was paid that.

No balance, paycheck total or ledger line moves, and no amount left but what those two plans were
over by.

Not stated here, so a run on a dump holding one fails on it: a one-time item with a purchase a
schedule wrote, which keeps its prices; and two in one cell of which one is spending money still
open, is a bill its owner pays by hand, or says a note of its figure.
"""

import re
from collections import defaultdict
from decimal import Decimal
from typing import NamedTuple

from tests.figures.names import figure_text, plan_name
from tests.figures.said import NO_AMOUNT
from tests.figures.screens import RowsNow, draw_the_grids, rows_of

#: Each item beside the one its name keeps.
_STAYS = r"""
SELECT item.id, first_value(item.id) OVER (
    PARTITION BY item.user_id, item.account_id, item.transaction_type_id, item.category_id,
        lower(btrim(regexp_replace(item.name, '\s+', ' ', 'g')))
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
#: Each purchase or bill: the row it is in once its item is the one that stays, and whether it is
#: money received.
_IN_A_ROW = f"""
WITH kept (id, stays) AS ({_STAYS})
SELECT plan.id, kept.stays, plan.category_id, kind.name = 'Income'
FROM budget.transactions plan JOIN kept ON kept.id = plan.template_id
JOIN ref.transaction_types kind ON kind.id = plan.transaction_type_id
"""
#: What a cell says of one purchase: its name, its amount, what it was planned at where that was
#: another, how it stands and its day.
_ONE = re.compile(
    r"(?P<name>.*): (?P<sign>-?)\$(?P<amount>[\d,]+\.\d\d)(?: \(est: [^)]*\))?"
    r" -- (?P<state>Projected|Paid|Received|Credit|Cancelled)(?: -- due [\d/]+)?"
)
#: The plan each bank charge was filed in that is now a second payment of a bill, and the bill.
_PAID_FURTHER = {3109: 2579, 3113: 2730}
#: What a cell says a bill was paid, before what was planned for it.
_PAID_BEFORE = re.compile(r"\$[\d,]+\.\d\d \(est: (\$[\d,]+\.\d\d)\)")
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
    return _one_cell_a_row(figures, becomes | _renamed(figures, records), records)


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


def _paid_further(figures):
    """Return *figures* once each of :data:`_PAID_FURTHER` is its bill's, which then has been paid
    what was planned for it."""
    gone = tuple(f"/{plan_name(plan)}/" for plan in _PAID_FURTHER)
    becomes = {
        name: says for name, says in figures.items() if not any(plan in name for plan in gone)
    }
    for bill in map(plan_name, _PAID_FURTHER.values()):
        for name in [name for name in becomes if f"/{bill}/" in name]:
            family, *_, part = name.split("/")
            if (family, part) == ("cell", "says"):
                becomes[name] = _PAID_BEFORE.sub(r"\1", figures[name])
            elif (family, part) == ("cell", "shows"):
                planned, _, how = figures[name].split()
                becomes[name] = f"{planned} {how}"
            elif (family, part) == ("plan", "counts"):
                becomes[name] = figures[name.replace("/counts", "/budgeted")]
    return becomes


class _Said(NamedTuple):
    """What the cell of one plan says of it."""

    plan: int
    name: str
    amount: Decimal
    state: str

    @property
    def is_finished(self) -> bool:
        """Whether it is paid, received or on a card."""
        return self.state != "Projected"


def _one_cell_a_row(figures, renamed, records):
    """Return *renamed* with one cell for what a row holds in a paycheck of an account, and the
    grid's pages drawn from them, where *figures* is the version before's."""
    rows = {plan: row for plan, *row in records.execute(_IN_A_ROW)}
    renamed = _paid_further(renamed)
    becomes, drawn_in = dict(renamed), {}
    for (account, payday, *_, is_income), plans in _by_cell(renamed, rows).items():
        cells = {plan: f"cell/{account}/{payday}/{plan_name(plan)}" for plan in plans}
        _join(becomes, cells, "received" if is_income else "paid")
        lead = next(plan for plan in plans if f"{cells[plan]}/says" in becomes)
        drawn_in |= {(plan_name(plan), payday): plan_name(lead) for plan in plans}
    was = {name: says for name, says in figures.items()
           if name in becomes or not name.startswith("page/")}
    draw_the_grids(was, becomes, records, RowsNow(_laid_out(records, rows), drawn_in))
    return becomes


def _by_cell(figures, rows):
    """Return the plans of each cell that holds several, by its account, its payday and its row
    of *rows*."""
    together = defaultdict(list)
    for name in figures:
        if name.startswith("cell/") and name.endswith("/says") and "/row-" in name:
            _, account, payday, cell, _ = name.split("/")
            plan = int(cell.removeprefix("row-"))
            together[account, payday, *rows[plan]].append(plan)
    return {cell: plans for cell, plans in together.items() if len(plans) > 1}


def _laid_out(records, rows):
    """Return the row each plan is in as the version before has it, but for those of one item
    now, which are all in the first of theirs."""
    before = rows_of(records)
    each = defaultdict(list)
    for plan, row in rows.items():
        if plan_name(plan) in before:
            each[tuple(row)].append(plan_name(plan))
    return before | {
        plan: (*before[plan][:3], *min(before[one][3:] for one in plans))
        for plans in each.values() for plan in plans
    }


def _join(becomes, cells, done):
    """Put the cells of several plans in one, in *becomes*, where each says no more than it is.

    Args:
        becomes: The figures.
        cells: What the cell of each plan is called, by the plan.
        done: What one that is over is: ``paid``, or ``received``.
    """
    each = []
    for plan in sorted(cells):
        found = _ONE.fullmatch(becomes[f"{cells[plan]}/says"])
        if found is None:
            return
        each.append(_Said(
            plan, found["name"], Decimal(found["sign"] + found["amount"].replace(",", "")),
            found["state"],
        ))
    live = [one for one in each if one.state != "Cancelled"]
    stays = cells[(live or each)[0].plan]
    for name in cells.values():
        if name != stays:
            for part in ("says", "shows", "filed"):
                del becomes[f"{name}/{part}"]
    if len(live) > 1:
        becomes[f"{stays}/says"], becomes[f"{stays}/shows"] = _told(live, done)


def _told(live, done):
    """Return what the cell of several plans says, and the words in it."""
    total, count = sum(one.amount for one in live), len(live)
    finished = sum(one.is_finished for one in live)
    number, words = f"{count}", f"{count} {'purchases' if done == 'paid' else 'deposits'}"
    mark = ""
    if finished == count:
        words += f", all {done}"
        mark = "CC " if all(one.state == "Credit" for one in live) else "\u2713 "
    elif finished:
        number, words = f"{finished}/{count}", f"{finished} of {count} {done}"
    sign = "-" if total < 0 else ""
    return (
        f"{live[0].name}: {sign}${abs(total):,.2f} -- {words}",
        f"{sign}${abs(total):,.0f} {mark}{number}",
    )
