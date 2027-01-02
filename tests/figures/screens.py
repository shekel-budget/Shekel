"""The screens that list items, drawn again from the cells and the totals they are made of.

What a module of ``tests/figures/moves/`` asks once it has said what each cell and each paycheck's
total becomes: the grid's page of each account, a row's own cell, and a companion's pages say the
same amounts, each in its own order.
"""

import re
from collections import defaultdict
from collections.abc import Iterator
from decimal import ROUND_HALF_UP, Decimal
from typing import NamedTuple

from tests.figures.names import BETWEEN, figure_text
from tests.figures.readings import last_day_read, payday_before
from tests.figures.said import NO_AMOUNT, amounts_in, drawn_again, in_dollars

AMOUNT = r"-?\$[\d,]+\.\d\d"
#: The label of an item still waiting that something was recorded for, and what it says of itself
#: where its owner pays it by hand.
WAITING = re.compile(
    rf"(?P<name>.*?: )(?P<spent>{AMOUNT}) / (?P<planned>{AMOUNT}) -- .*?"
    r"(?P<by_hand> -- (?:you pay this|to pay|\d+ days? late).*)?", re.DOTALL,
)
#: The label of the money set aside for one-time expenses, which says what is left of it.
_SET_ASIDE = re.compile(rf".*?: (?:{AMOUNT}|none) (?:left of|over|of) {AMOUNT}.*", re.DOTALL)
#: The row of the grid each plan is in: whether a phone leaves its figure out where it is nothing,
#: a payment into a card or a tax return; whether it is income; the payday of the paycheck it is
#: planned in; and what tells one from another that is filed and named alike, the first loaded of
#: each repeating item, and of each that is not.
_ROWS = """
SELECT 'row-' || t.id, d.tax_return_kind_id IS NOT NULL AND t.estimated_amount IS NULL,
    k.name = 'Income', p.start_date::text, false, min(t.id) OVER (
    PARTITION BY k.name, t.category_id, t.account_id, r.id IS NOT NULL,
        CASE WHEN r.id IS NOT NULL THEN t.template_id::text ELSE t.name END)
FROM budget.transactions t
JOIN ref.transaction_types k ON k.id = t.transaction_type_id
JOIN budget.pay_periods p ON p.id = t.pay_period_id
LEFT JOIN budget.transaction_templates d ON d.id = t.template_id
LEFT JOIN budget.recurrence_rules r ON r.transaction_template_id = t.template_id
WHERE NOT t.is_deleted
UNION ALL
SELECT 'transfer-' || x.id || '-on-' || a.id, c.has_revolving_credit, a.id = x.to_account_id,
    p.start_date::text, true, 0
FROM budget.transfers x JOIN budget.pay_periods p ON p.id = x.pay_period_id
JOIN budget.accounts a ON a.id IN (x.from_account_id, x.to_account_id)
JOIN budget.accounts into_it ON into_it.id = x.to_account_id
JOIN ref.account_types c ON c.id = into_it.account_type_id
WHERE NOT x.is_deleted
"""
#: The account the grid opens on, and how many paychecks it draws.
_OPENS_ON = """
SELECT default_grid_account_id, grid_default_periods FROM auth.user_settings
WHERE default_grid_account_id IS NOT NULL
"""
#: What a companion may see: every item of a definition shared with them that is not cancelled.
_SHARED = """
SELECT 'row-' || t.id FROM budget.transactions t
JOIN budget.transaction_templates d ON d.id = t.template_id
JOIN ref.statuses s ON s.id = t.status_id
WHERE d.companion_visible AND NOT t.is_deleted AND s.name <> 'Cancelled'
"""
_TOTALS = ("income", "expense", "net", "period_timing")
_CENTS, _NOTHING, _WHOLE = Decimal("0.01"), "0.00", Decimal(100)


class RowsNow(NamedTuple):
    """How the later version's grid is laid out, where that is not how the earlier one's is.

    Attributes:
        rows: The row each plan is in, as :func:`rows_of` has it.
        drawn_in: The plan whose cell draws another, by that other and its payday.
    """

    rows: "dict[str, tuple]"
    drawn_in: "dict[tuple[str, str], str]"


def _texts(words: str) -> "list[str]":
    """Return each amount *words* say, as the reading of a page writes it."""
    return [figure_text(amount) for amount in amounts_in(words)]


class _Cell(NamedTuple):
    """One item in one paycheck.

    Attributes:
        place: Where it stands among the others, whichever way a page lists them: income first.
        says: Its label.
        shows: The words in it.
        is_blank: Whether a phone leaves its figure out, there being nothing to pay.
    """

    place: tuple
    says: str
    shows: str
    is_blank: bool

    @property
    def is_income(self) -> bool:
        """Whether it is money coming in."""
        return not self.place[0]

    @property
    def is_set_aside(self) -> bool:
        """Whether it is the money set aside for one-time expenses."""
        return _SET_ASIDE.fullmatch(self.says) is not None

    @property
    def waiting(self) -> "tuple[Decimal, Decimal] | None":
        """What was spent of an item still waiting, and what it plans; None for any other."""
        said = WAITING.fullmatch(self.says)
        return said and tuple(amounts_in(f"{said['spent']} {said['planned']}"))

    @property
    def is_unpaid(self) -> bool:
        """Whether what is left of the item waits here."""
        return self.waiting is not None or " -- Projected" in self.says

    @property
    def percent(self) -> "list[str]":
        """How much of an item still waiting is spent, which the bar in its cell is drawn by: no
        amount where that is below nothing, since the page then says a bare 0."""
        spent, planned = self.waiting or (0, 0)
        if planned <= 0 or spent < 0:
            return []
        return [figure_text(
            min(spent / planned * _WHOLE, _WHOLE).quantize(_CENTS, rounding=ROUND_HALF_UP)
        )]

    @property
    def in_the_table(self) -> "list[str]":
        """The amounts its cell says: its label's, those of its hover, those drawn, its bar's."""
        return _texts(self.says) * 2 + _texts(self.shows) + self.percent

    @property
    def in_the_list(self) -> "list[str]":
        """The amounts its row of the phone's list says: its label's, but no plan of an item paid
        another amount, and those drawn."""
        said, drawn = _texts(self.says), _texts(self.shows)
        if self.waiting or self.is_set_aside:
            return said + drawn
        return said[:1] + drawn[-1:] * (not self.is_blank)

    @property
    def in_the_plan(self) -> "list[str]":
        """The one amount its line of the phone's Plan tab says, and what the money set aside is
        left of."""
        return _texts(self.shows)[0 if self.is_set_aside else -1:]


class _Shown:
    """What one reading has of every item and every paycheck of each account."""

    def __init__(self, figures: "dict[str, str]", rows: "dict[str, tuple]") -> None:
        """Hold *figures*' totals and cells, *rows* saying which row each plan is in."""
        self.totals = defaultdict(lambda: {total: {} for total in _TOTALS})
        self.cells = defaultdict(dict)
        for name, value in figures.items():
            family, *parts = name.split("/")
            if family == "paycheck" and parts[2] in _TOTALS:
                self.totals[parts[0]][parts[2]][parts[1]] = in_dollars(value)
            elif family == "cell" and parts[3] == "says":
                account, payday, plan, _ = parts
                cell = f"cell/{account}/{payday}/{plan}"
                hides_nothing, is_income, _, *row = rows[plan]
                place = (
                    not is_income, *_filed(figures[f"{cell}/filed"], value, plan), *row, payday,
                    "Cancelled" in value, _loaded(plan),
                )
                self.cells[account][payday, plan] = _Cell(
                    place, value, figures[f"{cell}/shows"],
                    hides_nothing and _texts(value)[:1] == [_NOTHING],
                )

    def said(self, account: str, total: str, paydays: "list[str]") -> "list[str]":
        """What *total* of each of *paydays* says."""
        return [self.totals[account][total][payday] for payday in paydays]

    def timing(self, account: str, paydays: "list[str]") -> "list[str]":
        """What the line of money that moved in another paycheck says: nothing where none did."""
        said = self.said(account, "period_timing", paydays)
        return said if any(amount != _NOTHING for amount in said) else []

    def by_plan(self) -> "dict[str, dict[str, _Cell]]":
        """Return every cell, by plan and then by payday."""
        found = defaultdict(dict)
        for cells in self.cells.values():
            for (payday, plan), cell in cells.items():
                found[plan][payday] = cell
        return found

    def of_rows(self, plans: "set[str]") -> "dict[str, dict[str, _Cell]]":
        """Return the cells of *plans*, rows, by payday and then by plan, in a page's order."""
        found = defaultdict(dict)
        for cells in self.cells.values():
            for (payday, plan), cell in cells.items():
                if plan in plans:
                    found[payday][plan] = cell
        return {
            payday: dict(sorted(cells.items(), key=lambda each: each[1].place))
            for payday, cells in found.items()
        }


def draw_again(figures: "dict[str, str]", becomes: "dict[str, str]", records: object) -> None:
    """Draw each page that lists items again, as *becomes* now has its cells and its totals.

    Args:
        figures: The earlier version's reading.
        becomes: The later one's so far, every cell and total in it, whose pages are changed.
        records: The copy *figures* was read from.

    Raises:
        ValueError: A page does not say what the earlier reading's cells and totals come to, so
            what it becomes cannot be said.
    """
    both = draw_the_grids(figures, becomes, records)
    shared = {plan for (plan,) in records.execute(_SHARED)}
    _draw_the_companions(
        figures, becomes, str(payday_before(figures, last_day_read(figures))),
        [each.of_rows(shared) for each in both],
    )


def rows_of(records: object) -> "dict[str, tuple]":
    """Return the row each plan of *records* is in, as the earlier version lays its grid out:
    whether a phone leaves a figure of nothing out, whether it is income, the payday it is
    planned in, and what tells two rows apart that are filed and named alike."""
    return {plan: tuple(row) for plan, *row in records.execute(_ROWS)}


def draw_the_grids(
    figures: "dict[str, str]", becomes: "dict[str, str]", records: object,
    laid_out: RowsNow | None = None,
) -> "tuple[_Shown, _Shown]":
    """Draw the grid's pages again, and the one cell each plan answers with.

    Args:
        figures: As :func:`draw_again`.
        becomes: As :func:`draw_again`.
        records: As :func:`draw_again`.
        laid_out: How the later version lays its rows out; ``None`` as the earlier one does.

    Returns:
        What each of the two readings has.

    Raises:
        ValueError: As :func:`draw_again`.
    """
    rows = rows_of(records)
    laid_out = laid_out or RowsNow(rows, {})
    was, now = _Shown(figures, rows), _Shown(becomes, laid_out.rows)
    today = str(payday_before(figures, last_day_read(figures)))
    (opens_on, count), = records.execute(_OPENS_ON)
    for page in [name for name in figures if name.startswith("page/grid/on-")]:
        account = page.rpartition("-")[2]
        every = sorted(was.totals[account]["net"])
        ahead = every[every.index(today):][:count]
        both = (was, now, account)
        becomes[page] = drawn_again(figures[page], _grid_page(both, every, ahead))
        if account == str(opens_on):
            becomes["page/grid"] = drawn_again(
                figures["page/grid"], _grid_page(both, ahead, ahead),
            )
    _draw_each_rows_cell(figures, becomes, (was, now), laid_out)
    return was, now


# ── The grid ────────────────────────────────────────────────────────


def _grid_page(
    both: "tuple[_Shown, _Shown, str]", paydays: "list[str]", ahead: "list[str]",
) -> "Iterator[tuple[list[str], list[str]]]":
    """Yield what the grid of *paydays* says and what it becomes, from its top to its bottom.

    The table, its income and its expenses; the phone's list of the first paycheck; and its Plan
    tab, of the paychecks *ahead*.

    Args:
        both: The two readings, and the account.
        paydays: The paychecks the table has.
        ahead: Those the Plan tab has.
    """
    was, now, account = both

    def total(name: str, of: "list[str]") -> "tuple[list[str], list[str]]":
        return was.said(account, name, of), now.said(account, name, of)

    def timing(of: "list[str]") -> "tuple[list[str], list[str]]":
        return was.timing(account, of), now.timing(account, of)

    first = paydays[:1]
    yield from _items(both, paydays, "in_the_table", is_income=True)
    yield total("income", paydays)
    yield from _items(both, paydays, "in_the_table", is_income=False)
    yield total("expense", paydays)
    yield total("net", paydays)
    yield timing(paydays)
    for is_income, name in ((True, "income"), (False, "expense")):
        yield total(name, first)
        yield from _items(both, first, "in_the_list", is_income=is_income)
    yield total("net", first)
    yield timing(first)
    shows_timing = [bool(said) for said in timing(ahead)]
    for payday in ahead:
        for name in ("income", "expense", "net"):
            yield total(name, [payday])
        yield tuple(
            said if shown else []
            for said, shown in zip(total("period_timing", [payday]), shows_timing, strict=True)
        )
        for is_income in (True, False):
            yield from _items(both, [payday], "in_the_plan", is_income=is_income)


def _items(
    both: "tuple[_Shown, _Shown, str]", paydays: "list[str]", way: str, *, is_income: bool,
) -> "Iterator[tuple[list[str], list[str]]]":
    """Yield what each item of *paydays* says and what it becomes, in the order a page has them."""
    *readings, account = both
    was, now = (
        {cell.place: getattr(cell, way) for (payday, _), cell in each.cells[account].items()
         if payday in paydays and cell.is_income == is_income}
        for each in readings
    )
    for place in sorted(was | now):
        yield was.get(place, []), now.get(place, [])


def _filed(filed: str, says: str, plan: str) -> "tuple[str, str, str]":
    """Return what a cell's row is sorted by: its category's group, its name, and its own."""
    group, _, rest = filed.partition(": ")
    item, _, label = rest.partition(" / ")
    return group, item, label if plan.startswith("row-") else says.partition(": ")[0]


def _loaded(plan: str) -> "tuple[bool, int]":
    """Return where *plan* stands in the order a grid loads them: rows, then transfers."""
    kind, number, *_ = plan.split("-")
    return kind == "transfer", int(number)


def _draw_each_rows_cell(
    figures: "dict[str, str]", becomes: "dict[str, str]", both: "tuple[_Shown, _Shown]",
    laid_out: RowsNow,
) -> None:
    """Draw the one cell a plan answers with: what it has in the paycheck it is planned in, or,
    once it is paid and has nothing there, in the last one it has something in."""
    was, now = (each.by_plan() for each in both)
    for (plan, payday), lead in laid_out.drawn_in.items():
        now[plan][payday] = now[lead][payday]
    for plan, cells in was.items():
        page = f"page/transactions/{plan}/cell"
        if page in figures:
            before, after = (
                each[max(each, key=lambda payday, own=laid_out.rows[plan][2]: (
                    payday == own, payday,
                ))].in_the_table for each in (cells, now[plan])
            )
            becomes[page] = drawn_again(figures[page], [(before, after)])


# ── A companion's pages ─────────────────────────────────────────────


def _draw_the_companions(
    figures: "dict[str, str]", becomes: "dict[str, str]", today: str,
    both: "list[dict[str, dict[str, _Cell]]]",
) -> None:
    """Draw every paycheck's page a companion reads, and their list of what is coming."""
    was, now = both
    pages = {}
    for page in figures:
        if page.startswith("page/companion/period/"):
            pages[page] = page.split("/")[3]
        elif page.startswith("page/companion/as-"):
            pages[page] = today
        elif page.startswith("page/companion/coming-up/"):
            becomes[page] = _coming_up(figures[page], today, was, now)
    under = {}
    for page, payday in pages.items():
        under |= _under_each(figures[page], was.get(payday, {}))
    for page, payday in pages.items():
        if _cards(was.get(payday, {}), under) != figures[page]:
            raise ValueError(f"{page} does not say what its items' cells do")
        becomes[page] = _cards(now.get(payday, {}), under)


def _heading(cell: _Cell) -> "list[str]":
    """The amounts of an item's line on a companion's page: what is left of one still waiting."""
    if cell.waiting is None:
        return cell.in_the_list
    left, planned = _left(cell)
    return [left, planned, in_dollars(left), in_dollars(planned), *cell.percent]


def _left(cell: _Cell) -> "list[str]":
    """How much is left of an item still waiting, or how much over it is, and what it plans."""
    spent, planned = cell.waiting
    return [figure_text(abs(planned - spent)), figure_text(planned)]


def _under_each(said: str, cells: "dict[str, _Cell]") -> "dict[str, tuple]":
    """Return the amounts under each of *cells* on the page that says *said*: of its list, then of
    the line below that of one still waiting, its budget, what was spent and, first, what is left
    of it where anything is."""
    amounts, at, under, last = said.split(BETWEEN), 0, {}, None
    for plan, cell in cells.items():
        heading = _heading(cell)
        begins = next(
            (place for place in range(at, len(amounts))
             if amounts[place:place + len(heading)] == heading), len(amounts),
        )
        if last:
            under[last] = amounts[at:begins]
        last, at = plan, begins + len(heading)
    if last:
        under[last] = amounts[at:]
    ends = {
        plan: len(amounts) - (2 + (cells[plan].waiting[0] < cells[plan].waiting[1])
                              if cells[plan].waiting else 0)
        for plan, amounts in under.items()
    }
    return {plan: (amounts[:ends[plan]], amounts[ends[plan]:]) for plan, amounts in under.items()}


def _cards(cells: "dict[str, _Cell]", under: "dict[str, tuple]") -> str:
    """Return what the page of *cells* says, each with what is *under* it: the whole plan's list
    wherever some of it was spent, and what is left of it where that waits."""
    said = []
    for plan, cell in cells.items():
        listed, left = under[plan]
        said += _heading(cell) + listed + left * cell.is_unpaid
    return BETWEEN.join(said) or NO_AMOUNT


def _coming_up(
    said: str, today: str, was: "dict[str, dict[str, _Cell]]", now: "dict[str, dict[str, _Cell]]",
) -> str:
    """Return what the list of what is coming becomes, each item's line in the place it has.

    Raises:
        ValueError: A paycheck's lines are not those of its items.
    """
    amounts = [] if said == NO_AMOUNT else said.split(BETWEEN)
    at, becomes = 0, []
    for payday in sorted(each for each in was if each > today):
        lines = {
            plan: _line(cell) for plan, cell in was[payday].items()
            if cell.is_unpaid
        }
        here = amounts[at:at + sum(map(len, lines.values()))]
        if not here:
            break
        if sorted(here) != sorted(amount for line in lines.values() for amount in line):
            raise ValueError(f"what is coming on {payday} does not say what its items' cells do")
        at += len(here)
        for plan, line in lines.items():
            if _line(now[payday][plan]) != line:
                here = drawn_again(BETWEEN.join(here), [(line, _line(now[payday][plan]))])
                here = here.split(BETWEEN)
        becomes += here
    return BETWEEN.join(becomes) or NO_AMOUNT


def _line(cell: _Cell) -> "list[str]":
    """The amounts of an item's line in the list of what is coming."""
    return cell.in_the_plan if cell.waiting is None else [
        in_dollars(amount) for amount in _left(cell)
    ]
