"""step#6583: a cancelled item is drawn in its cell, and its card can undo the cancel.

No balance, subtotal, ledger line or report moves: a cancelled item counts for nothing, as before.
What moves, for each item cancelled and not deleted:

1. **Its cell** (ruling#6683), on the grid of each account that shows it: the word "Cancelled" in
   place of an amount, its label saying what it was planned at, filed in the category and the row
   it had.  A row that holds only cancelled items is drawn too (ruling#6684).
2. **The grid's own page**: its cell's label says the planned amount, and again on a hover.  On the
   phone's list of one paycheck, the first the page draws, its label says it once.  In a cell or a
   list, it stands after the items that still count.
3. **Its own cell**, asked for alone: those two, and no longer the amount it drew.
4. **Its card** (ruling#6686): the planned amount once, as text, with what an earlier envelope
   carried into it, where it was in a box and in what the box posts back.  The question before a
   delete names no amount, since the balance expects none (a Decision on the card).

Not stated here, so a run on a dump holding one fails on that item's page: an item whose name, or
whose note but for an amount with a dollar sign, holds a number with a point; a cancelled envelope
whose purchases are matched to the bank; an owner who has chosen no account for the grid to open
on; and a cancelled item of an account whose grid draws nothing else of that account's.
"""

import re
from datetime import datetime
from decimal import Decimal
from itertools import groupby
from operator import attrgetter
from typing import NamedTuple
from zoneinfo import ZoneInfo

from tests.figures.names import figures_text, plan_name

#: Each row of the plan no screen has deleted, in the order the grid loads them.
_ROWS = """
SELECT t.id, t.account_id, p.start_date, k.name = 'Income', s.name = 'Cancelled',
    t.category_id, coalesce(c.group_name, 'Uncategorized'), coalesce(c.item_name, ''),
    CASE WHEN r.id IS NOT NULL THEN t.template_id END,
    CASE WHEN r.id IS NOT NULL THEN d.name ELSE t.name END, t.name, t.notes
FROM budget.transactions t
JOIN budget.pay_periods p ON p.id = t.pay_period_id
JOIN ref.transaction_types k ON k.id = t.transaction_type_id
JOIN ref.statuses s ON s.id = t.status_id
JOIN budget.transaction_templates d ON d.id = t.template_id
LEFT JOIN budget.recurrence_rules r ON r.transaction_template_id = d.id
LEFT JOIN budget.categories c ON c.id = t.category_id
WHERE NOT t.is_deleted ORDER BY t.id
"""
#: Each transfer no screen has deleted, in the order the grid loads them.
_TRANSFERS = """
SELECT x.id, x.from_account_id, x.to_account_id, sender.name, receiver.name, p.start_date,
    s.name = 'Cancelled', x.category_id, coalesce(c.group_name, 'Uncategorized'),
    coalesce(c.item_name, ''), x.notes
FROM budget.transfers x
JOIN budget.pay_periods p ON p.id = x.pay_period_id
JOIN ref.statuses s ON s.id = x.status_id
JOIN budget.accounts sender ON sender.id = x.from_account_id
JOIN budget.accounts receiver ON receiver.id = x.to_account_id
LEFT JOIN budget.categories c ON c.id = x.category_id
WHERE NOT x.is_deleted ORDER BY x.id
"""
#: Every payday of each account's owner.
_PAYDAYS = """
SELECT a.id, array_agg(p.start_date ORDER BY p.start_date)
FROM budget.accounts a JOIN budget.pay_periods p ON p.user_id = a.user_id GROUP BY a.id
"""
#: The account the grid opens on, and how many paychecks it draws.
_OPENS_ON = """
SELECT default_grid_account_id, grid_default_periods FROM auth.user_settings
WHERE default_grid_account_id IS NOT NULL
"""
#: The day the app calls today is the one its owner is in.
_OWNERS_CLOCK = ZoneInfo("America/New_York")
#: An amount as the app writes one.
_AMOUNT = re.compile(r"(-?)\$([\d,]+(?:\.\d+)?)")
#: How a transfer's side is named, by whether its money comes in.  Its row's label leaves this out.
_TRANSFER = {True: "Transfer from ", False: "Transfer to "}


class _Item(NamedTuple):
    """One item of the plan on one account's grid.

    Attributes:
        plan: What a figure's name calls it.
        payday: Its paycheck's.
        is_income: Whether it is drawn among the income.
        cancelled: Whether it is cancelled.
        row: What tells its row of the grid from another.
        group: Its category's group.
        item: Its category's own name.
        label: What its row is sorted by.
        name: What it is called itself: a bill renamed since keeps the name it was made with.
        notes: Its note, or None.
    """

    plan: str
    payday: object
    is_income: bool
    cancelled: bool
    row: tuple
    group: str
    item: str
    label: str
    name: str
    notes: "str | None"


def expected(figures, records):
    """Return *figures* with each cancelled item in its cell, on the grid and on its card."""
    rows = {row: (account, _row(row, *rest))
            for row, account, *rest in records.execute(_ROWS)}
    transfers = records.execute(_TRANSFERS).fetchall()
    becomes = figures | _own_pages(figures, rows, transfers)
    paydays = dict(records.execute(_PAYDAYS))
    drawn, totals = {}, {}
    for account in _accounts_drawn(figures):
        drawn[account] = _drawn_on(account, figures, rows, transfers)
        for item in drawn[account]:
            if item.cancelled:
                becomes |= _cell(figures, account, item)
        totals[account] = _totals(figures, account, paydays[account])
        _redraw(becomes, f"page/grid/on-{account}", account, drawn[account], totals[account])
    today = datetime.now(_OWNERS_CLOCK).date()
    for account, count in records.execute(_OPENS_ON):
        opens = max(at for at, payday in enumerate(paydays[account]) if payday <= today)
        shown = paydays[account][opens:opens + count]
        _redraw(becomes, "page/grid", account, drawn[account],
                {payday: totals[account][payday] for payday in shown})
    return becomes


def _own_pages(figures, rows, transfers):
    """Return what each cancelled item's own cell, asked for alone, and its card say."""
    pages = {}
    for _, item in rows.values():
        if item.cancelled:
            page = f"page/transactions/{item.plan}"
            pages[f"{page}/cell"] = figures_text(_amounts(_says(figures, item)) * 2)
            pages[f"{page}/full-edit"] = _card(figures, item)
    for transfer in transfers:
        item = _side(*transfer, is_income=False)
        if item.cancelled:
            pages[f"page/transfers/transfer-{transfer[0]}/full-edit"] = _card(figures, item)
    return pages


# ── Which items an account's grid holds ─────────────────────────────


def _row(  # pylint: disable=too-many-arguments,too-many-positional-arguments
    row, payday, is_income, cancelled, category, group, item, repeats, label, name, notes,
):
    """Return one row of the plan as an item.

    Pylint: ``too-many-arguments`` (11/5), ``too-many-positional-arguments`` (11/5) -- the
    columns of :data:`_ROWS`, in order.
    """
    return _Item(plan_name(row), payday, is_income, cancelled,
                 (is_income, category, repeats, None if repeats else name),
                 group, item, label, name, notes)


def _side(  # pylint: disable=too-many-arguments,too-many-positional-arguments
    transfer, sender, receiver, from_name, to_name, payday, cancelled, category, group, item,
    notes, *, is_income,
):
    """Return one side of a transfer as an item.

    Pylint: ``too-many-arguments`` (12/5), ``too-many-positional-arguments`` (11/5) -- the
    columns of :data:`_TRANSFERS`, in order, and which side.
    """
    name = _TRANSFER[is_income] + (from_name if is_income else to_name)
    return _Item(plan_name((transfer, receiver if is_income else sender)), payday, is_income,
                 cancelled, (is_income, category, None, name), group, item, name, name, notes)


def _accounts_drawn(figures):
    """Return each account whose grid was read."""
    page = "page/grid/on-"
    return [int(name.removeprefix(page)) for name in figures if name.startswith(page)]


def _drawn_on(account, figures, rows, transfers):
    """Return the items on *account*'s grid, in the order it loads them: rows, then transfers.

    Its own, and those of every account the grid shows beside it, which the rows it drew name.  A
    transfer between two of them is drawn once, from *account*'s side where it has one.
    """
    shown = {account} | {
        rows[int(name.split("/")[3].removeprefix("row-"))][0] for name in figures
        if name.startswith(f"cell/{account}/") and "/row-" in name
    }
    items = [item for of, item in rows.values() if of in shown]
    for transfer in transfers:
        ends = [end for end in transfer[1:3] if end in shown]
        if ends:
            side = account if account in ends else ends[0]
            items.append(_side(*transfer, is_income=side == transfer[2]))
    return items


# ── What each place says of one item ────────────────────────────────


def _says(figures, item):
    """Return the label of a cancelled *item*'s cell: its name, its planned amount and its note."""
    own, carried = _planned(figures, item)
    said = [f"{item.name}: ${own + sum(carried):,.2f}", "Cancelled", item.notes]
    return " -- ".join(part for part in said if part)


def _planned(figures, item):
    """Return what *item* was planned at by itself, and each amount carried into it."""
    plan = f"plan/{item.plan}/"
    carried = [
        Decimal(value) for name, value in figures.items()
        if name.startswith(f"{plan}carried-from-") and Decimal(value)
    ]
    return Decimal(figures[f"{plan}budgeted"]) - sum(carried), carried


def _card(figures, item):
    """Return the amounts of a cancelled *item*'s card: its plan's, then its note's."""
    own, carried = _planned(figures, item)
    return figures_text([own, *carried, *_amounts(item.notes or "")])


def _cell(figures, account, item):
    """Return the three figures of a cancelled *item*'s cell on *account*'s grid.

    A row's label is read with its spaces as a page draws them, so one after a name is not there.
    """
    cell = f"cell/{account}/{item.payday}/{item.plan}"
    row = item.label.removeprefix(_TRANSFER[True]).removeprefix(_TRANSFER[False])
    return {
        f"{cell}/says": _says(figures, item), f"{cell}/shows": "Cancelled",
        f"{cell}/filed": f"{item.group}: {item.item} / {' '.join(row.split())}",
    }


def _in_the_table(says, shows):
    """Return the amounts of a cell of the table: its label's, those of its hover, those drawn."""
    return _amounts(says) * 2 + _amounts(shows)


def _in_the_list(says, shows):
    """Return the amounts an item of the phone's list opens with: its label's, then those drawn.

    The label leaves out the plan of an item paid another amount, and the note.  A transfer still
    planned at $0.00 is a card's payment with nothing to pay, which draws no amount.
    """
    said, drawn = _amounts(says), _amounts(shows)
    if " / " in shows:
        return said + drawn
    if not said[0] and says.startswith(tuple(_TRANSFER.values())) and "Projected" in says:
        return said[:1]
    return said[:1] + drawn[-1:]


# ── The grid's page ─────────────────────────────────────────────────


def _totals(figures, account, paydays):
    """Return the income, the expenses and the net of each of *paydays* on *account*'s grid."""
    said = _of(figures[f"page/grid/subtotal-rows/on-{account}"])
    count = len(paydays)
    return dict(zip(
        paydays, zip(*(said[at * count:(at + 1) * count] for at in range(3)), strict=True),
        strict=True,
    ))


def _redraw(becomes, page, account, items, totals):
    """Put the cancelled among *items* on *page*, *account*'s, over the paydays of *totals*.

    The page is walked in the order it is drawn: the table's income and its totals, its expenses
    and theirs, then the phone's list of the first paycheck, each section after its total.  What
    the page says beside, a purchase or how far a bar is filled, stays where it is.
    """
    paydays = list(totals)
    income, expense, net = (list(each) for each in zip(*totals.values(), strict=True))
    sections = _sections([item for item in items if item.payday in totals])

    def said(section, amounts_of, days):
        """Yield what *section* says of each item on *days*, and whether it is cancelled."""
        for item in section:
            if item.payday in days:
                cell = f"cell/{account}/{item.payday}/{item.plan}"
                yield amounts_of(becomes[f"{cell}/says"], becomes[f"{cell}/shows"]), item.cancelled

    becomes[page] = figures_text(_walked(_of(becomes[page]), [
        *said(sections[True], _in_the_table, paydays), (income, False),
        *said(sections[False], _in_the_table, paydays), (expense + net, False),
        (income[:1], False), *said(sections[True], _in_the_list, paydays[:1]),
        (expense[:1], False), *said(sections[False], _in_the_list, paydays[:1]),
        (net[:1], False),
    ]))


def _sections(items):
    """Return *items* in the order a page draws them, the income's and then the expenses'.

    By row, one of the same words as another after the one loaded first; in a row, by paycheck;
    in a cell, those that count, then the cancelled.
    """
    loaded = {}
    for item in items:
        loaded.setdefault(item.row, len(loaded))
    ordered = sorted(items, key=lambda item: (
        not item.is_income, item.group, item.item, item.label, loaded[item.row],
        item.payday, item.cancelled,
    ))
    by_section = {
        is_income: list(held) for is_income, held in groupby(ordered, attrgetter("is_income"))
    }
    return {is_income: by_section.get(is_income, []) for is_income in (True, False)}


def _walked(said, marks):
    """Return the amounts *said*, with each cancelled mark's before the next one that was drawn.

    Raises:
        ValueError: The page does not say the marks in the order given, so where a cancelled
            item goes cannot be told.
    """
    becomes, at, waiting = [], 0, []
    for amounts, cancelled in marks:
        if cancelled:
            waiting += amounts
            continue
        found = next((
            start for start in range(at, len(said) - len(amounts) + 1)
            if said[start:start + len(amounts)] == amounts
        ), None)
        if found is None:
            raise ValueError(f"the page does not say {amounts} after its first {at} amounts")
        becomes += [*said[at:found], *waiting, *amounts]
        at, waiting = found + len(amounts), []
    return [*becomes, *said[at:]]


def _amounts(words):
    """Return the amounts written in *words*, in order."""
    return [
        Decimal(sign + digits.replace(",", "")) for sign, digits in _AMOUNT.findall(words)
    ]


def _of(said):
    """Return the amounts of one page's figure."""
    return [Decimal(amount) for amount in said.split(", ")]
