"""step#6537: what was paid or bought counts in the paycheck of the day it was paid or bought.

**Rulings #7990 to #7992, #8016 to #8018 and #8023.**  Money recorded for a plan counted in the
paycheck the plan was in.  Now it counts in the one holding the day it was paid or bought, wherever
its plan is; pay alone counts in the paycheck it is for.  $60.00 of a $400.00 envelope bought the
day before payday is paid in the paycheck before, and the envelope has $340.00 in its own.

* **A day**: the one its owner gave or the one the bank says it was spent, the earlier; a
  transfer's two sides go by the account it left (comments 7503 to 7505 of the step).
* **A paycheck's totals, its ledger lines and its income statement** go with each amount; no
  balance does, and no month's or year's figure.
* **A plan paid in two paychecks** shows in each what was paid there, and in its own what is left
  (comments 7506, 7531, 7608 and 7613).  Each page that lists it is drawn again.
* **The list of an envelope bought from in two paychecks** has a heading for each, with what was
  spent in it, on its own page and on a companion's (ruling#8058).
* **The spending report** counts a bill as on time by the day it was paid (comment 7510), and has
  no figure of one paycheck any more (comment 7640).
* **The savings page** says what left checking in a month, by its last six paychecks.

Not stated here, so a run on a dump holding one fails on that item or that page: what was paid of a
bill its owner pays by hand while the rest waits, which says "sent" till its bank shows it; a
one-time expense paid in another paycheck than the one whose money for the unplanned it uses, and a
purchase made from that money itself; a card's interest, fees or cash back in two paychecks, whose
list has no total to begin with; two payments of one loan that its books have on one day; a
paycheck that comes other than every two weeks, and the month's average of an owner whose regular
bills come to more than it; an owner who has chosen no account for the grid to open on; and an item
whose name holds an amount, or the two hyphens that end one.
"""

import re
from bisect import bisect_right
from collections import defaultdict
from collections.abc import Iterable
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal
from typing import NamedTuple

from tests.figures.closed_days import is_closed
from tests.figures.names import BETWEEN, figure_text, plan_name
from tests.figures.readings import (
    last_day_read,
    payday_before,
    put_amount,
    raise_by,
    take_amount,
)
from tests.figures.said import NO_AMOUNT, drawn_again, in_dollars
from tests.figures.screens import AMOUNT, WAITING, draw_again

#: Each amount recorded, on each account it moved through, with every day said of it: the one
#: somebody gave, the bank line's two, the one typed for the account and the ticked balance's.
#: A bill put on a card with no day typed holds its own date as his word, filled in by the app
#: after that day, and nobody said it (Decision of task#8024).
_MONEY = """
WITH lines AS (
    SELECT l.id, l.amount, l.posted_on, least(l.posted_on, (
        SELECT min(s.transaction_on) FROM budget.statement_line_sightings s WHERE s.line_id = l.id
    )) AS spent_on
    FROM budget.bank_statement_lines l
)
SELECT sh.id AS share, e.transfer_id AS transfer, sh.transaction_id AS row, s.account_id AS account,
    c.has_revolving_credit AS on_card,
    CASE WHEN s.to_transfer_id IS NOT NULL OR k.name = 'Income' THEN 1 ELSE -1 END AS way,
    sh.amount, m.id AS match, m.rest_share_id = sh.id AS takes_the_rest, l.amount AS line,
    sh.is_purchase, l.spent_on, l.posted_on,
    CASE WHEN c.has_revolving_credit AND NOT sh.is_purchase AND e.occurred_on = s.stated_bank_day
        AND e.occurred_on = coalesce(t.due_date, p.start_date)
        AND e.occurred_on < (e.created_at AT TIME ZONE 'America/New_York')::date
        THEN NULL ELSE e.occurred_on END AS said,
    coalesce(l.posted_on, s.stated_bank_day, h.observed_on) AS given
FROM budget.financial_events e
JOIN budget.financial_event_shares sh ON sh.event_id = e.id
JOIN budget.financial_event_sides s ON s.event_id = e.id
JOIN budget.accounts a ON a.id = s.account_id
JOIN ref.account_types c ON c.id = a.account_type_id
LEFT JOIN budget.transactions t ON t.id = sh.transaction_id
LEFT JOIN budget.pay_periods p ON p.id = t.pay_period_id
LEFT JOIN ref.transaction_types k ON k.id = t.transaction_type_id
LEFT JOIN budget.statement_matches m ON m.id = s.match_id
LEFT JOIN lines l ON l.id = m.bank_line_id
LEFT JOIN budget.account_anchor_history h ON h.id = s.in_balance_id
ORDER BY e.id, s.to_transfer_id IS NOT NULL
"""
#: Each plan: its kind, id, category, paycheck and due date, whether it is pay, whether it is
#: closed, its note, and whether a companion may see it.
_PLANS = """
SELECT 'row', t.id, t.category_id, p.start_date,
    coalesce(t.due_date, greatest(p.start_date, t.on_card_from)), EXISTS (
    SELECT FROM salary.salary_profiles f WHERE f.template_id = t.template_id),
    s.is_settled, t.notes, d.companion_visible
FROM budget.transactions t
JOIN budget.pay_periods p ON p.id = t.pay_period_id
JOIN ref.statuses s ON s.id = t.status_id
JOIN budget.transaction_templates d ON d.id = t.template_id
UNION ALL
SELECT 'transfer', x.id, NULL, p.start_date,
    coalesce(x.due_date, greatest(p.start_date, x.on_card_from)), false,
    s.is_settled, x.notes, false
FROM budget.transfers x
JOIN budget.pay_periods p ON p.id = x.pay_period_id
JOIN ref.statuses s ON s.id = x.status_id
"""
#: Each bill and each transfer that was paid, of the account the grid opens on and of its cards:
#: what the spending report counts as paid on time or late.  One transfer made by itself is due on
#: no day, and is in neither.
_BILLS = """
WITH shown AS (
    SELECT a.id, c.has_revolving_credit AS is_card FROM budget.accounts a
    JOIN ref.account_types c ON c.id = a.account_type_id
    WHERE c.has_revolving_credit OR a.id IN (SELECT default_grid_account_id FROM auth.user_settings)
)
SELECT 'row', t.id FROM budget.transactions t
JOIN ref.transaction_types k ON k.id = t.transaction_type_id
JOIN ref.statuses s ON s.id = t.status_id
WHERE k.name = 'Expense' AND s.is_settled AND NOT t.is_deleted
    AND (t.account_id IN (SELECT id FROM shown) OR EXISTS (
        SELECT FROM budget.financial_event_shares sh
        JOIN budget.financial_event_sides e ON e.event_id = sh.event_id
        WHERE sh.transaction_id = t.id AND e.account_id IN (SELECT id FROM shown)))
UNION ALL
SELECT 'transfer', x.id FROM budget.transfers x
JOIN ref.statuses s ON s.id = x.status_id
WHERE s.is_settled AND NOT x.is_deleted
    AND (x.due_date IS NOT NULL OR x.transfer_template_id IS NOT NULL)
    AND x.from_account_id IN (SELECT id FROM shown)
    AND x.to_account_id NOT IN (SELECT id FROM shown WHERE is_card)
"""
_CHECKING = """
SELECT a.id FROM budget.accounts a JOIN ref.account_types c ON c.id = a.account_type_id
WHERE c.name = 'Checking'
"""
#: How many paychecks the savings page averages, and how many there are in a year, one every two
#: weeks.
_PAYCHECKS_AVERAGED, _PAYCHECKS_A_YEAR, _MONTHS_A_YEAR = 6, 26, 12
_CENTS = Decimal("0.01")
#: The section of an income statement each class of chart account is in, and the sign it is
#: shown with: the ledger holds what came in below zero.
_SECTIONS = {"Income": ("income", -1), "Expense": ("expense", 1)}

#: The label of a closed item's cell.
_CLOSED = re.compile(
    rf"(?P<name>.*?: )(?P<spent>{AMOUNT})(?: \(est: (?P<planned>{AMOUNT})\))?"
    r"(?P<tail> -- .*?)(?: -- due \d+/\d+)?", re.DOTALL,
)
#: The amounts a cell shows, before its badge or its button.
_MARK = re.compile(r"^-?\$[\d,]+(?: /)?(?: -?\$[\d,]+)?")
#: The badge of what was paid, and what a bill he pays by hand says until its bank shows it.
_PAID_MARK, _SENT = " ✓", "your bank has not shown it yet"


class _Plan(NamedTuple):
    """What money was recorded for.

    Attributes:
        key: Its kind and its id.
        category: Its category's id, or None for a transfer.
        payday: That of the paycheck it is planned in, where its money counted until now.
        due: The day it is due, its payday where nobody gave it one.
        is_pay: Whether it is the owner's pay.
        is_closed: Whether it is paid, and not still waiting.
        notes: Its note, or None.
        is_shared: Whether a companion may see it.
    """

    key: "tuple[str, int]"
    category: "int | None"
    payday: date
    due: date
    is_pay: bool
    is_closed: bool
    notes: "str | None"
    is_shared: bool


class _Money(NamedTuple):
    """One amount recorded for a plan, on one account it moved through.

    Attributes:
        plan: What it was for.
        account: The account.
        on_card: Whether that is a credit card.
        way: 1 where it came into the account, and -1 where it left.
        amount: How much, in its plan's direction: below zero for a refund.
        is_purchase: Whether it was bought, and not paid.
        shown_on: The day the account has it, or None before it does.
        paid_on: The day it was paid or bought.
        payday: That of the paycheck it counts in now.
    """

    plan: _Plan
    account: int
    on_card: bool
    way: int
    amount: Decimal
    is_purchase: bool
    shown_on: "date | None"
    paid_on: date
    payday: date


class _Part(NamedTuple):
    """What an item has in one paycheck.

    Attributes:
        item: The item.
        payday: The paycheck's.
        planned: How much of its plan is there.
        money: What was recorded for it and counts there.
        waits: Whether what is left of it waits there.
    """

    item: "_Item"
    payday: date
    planned: Decimal
    money: "list[_Money]"
    waits: bool

    @property
    def spent(self) -> Decimal:
        """What was paid or bought there."""
        return _total(self.money)

    def says(self, name: str, tail: str, by_hand: str) -> str:
        """The words of its label: *name*, its amounts, then *tail*, what it says of its state.

        Its due date follows where it is not the payday, but on a bill he pays by hand, which
        says that itself: in *tail* once it was sent, and in *by_hand* while it waits.
        """
        due = self.item.plan.due
        ends = "" if due == self.payday or _SENT in tail else f" -- due {due:%-m/%-d}"
        if self.waits and by_hand:
            ends = by_hand
        if self.waits and self.money:
            return f"{name}{_cents(self.spent)} / {_cents(self.planned)} -- {self._left}{ends}"
        amount = self.planned if self.waits else self.spent
        planned = "" if amount == self.planned else f" (est: {_cents(self.planned)})"
        return f"{name}{_cents(amount)}{planned}{tail}{ends}"

    @property
    def _left(self) -> str:
        """What is left of an item still waiting, of how many things, and how much on a card."""
        left = self.planned - self.spent
        bought = [each for each in self.money if each.is_purchase]
        paid = len(self.money) - len(bought)
        on_card = _total(each for each in bought if each.on_card)
        counts = [
            f"{count} {word if count == 1 else words}" for count, word, words in
            ((len(bought), "entry", "entries"), (paid, "payment", "payments")) if count
        ]
        return f"{_cents(abs(left))} {'over' if left < 0 else 'remaining'} -- " + (
            " and ".join(counts) + (f" -- includes {_cents(on_card)} on CC" if on_card > 0 else "")
        )

    def shows(self, mark: str) -> str:
        """The words in its cell: its amounts to the dollar, then *mark*, its badge or button."""
        if self.waits and self.money:
            return f"{_dollars(self.spent)} / {_dollars(self.planned)}{mark}"
        planned = _dollars(self.planned)
        amount = planned if self.waits else _dollars(self.spent)
        struck = "" if planned in (amount, _dollars(Decimal(0))) else f"{planned} "
        return f"{struck}{amount}{mark}"


class _Item(NamedTuple):
    """One plan as a screen draws it: a row, or one side of a transfer.

    Attributes:
        name: What a figure's name calls it.
        plan: The plan.
        money: What was recorded for it, on any account for a row.
    """

    name: str
    plan: _Plan
    money: "list[_Money]"

    @property
    def is_moved(self) -> bool:
        """Whether any of it counts outside the paycheck it is planned in."""
        return any(each.payday != self.plan.payday for each in self.money)

    def parts(self, planned: Decimal) -> "list[_Part]":
        """Return what it has in each paycheck, *planned* being the whole of its plan.

        What is left of it is in its own: the one it waits in, or once paid the one it was planned
        in where any of its money counts there, else the one the last of its money counts in.
        Each other plans what was spent in it, no more than was left of the plan by then, and its
        own plans the rest (comment 7506).
        """
        counted = defaultdict(list)
        for each in self.money:
            counted[each.payday].append(each)
        own = self.plan.payday
        if self.plan.is_closed and own not in counted:
            own = max(counted)
        counted.setdefault(own, [])
        spent = {payday: _total(counted[payday]) for payday in sorted(counted)}
        left = planned - sum(each for each in spent.values() if each < 0)
        plans = {}
        for payday, each in spent.items():
            plans[payday] = min(each, left)
            left -= max(plans[payday], 0)
        plans[own] = planned - sum(each for payday, each in plans.items() if payday != own)
        return [
            _Part(self, payday, plans[payday], counted[payday],
                  waits=payday == own and not self.plan.is_closed)
            for payday in spent
        ]


def expected(figures: "dict[str, str]", records: object) -> "dict[str, str]":
    """Return *figures* with every amount recorded in the paycheck it was paid or bought in."""
    becomes = {
        name: value for name, value in figures.items()
        if not name.startswith("spending/paycheck-")
    }
    money = _recorded(records)
    for each in money:
        if each.payday != each.plan.payday:
            _count_elsewhere(becomes, each)
    for item in _items(money):
        if item.is_moved:
            _divide(figures, becomes, item)
    draw_again(figures, becomes, records)
    _head_the_lists(becomes, _items(money))
    _write_the_statements(figures, becomes)
    _count_what_was_on_time(figures, becomes, records, money)
    _average_what_left(figures, becomes, records, money)
    return becomes


# ── What is recorded, and where it counts ───────────────────────────


def _recorded(records: object) -> "list[_Money]":
    """Return every amount recorded, a transfer's once on each of its accounts."""
    plans = {
        (kind, number): _Plan((kind, number), *rest)
        for kind, number, *rest in records.execute(_PLANS)
    }
    paydays = [payday for (payday,) in records.execute(
        "SELECT start_date FROM budget.pay_periods ORDER BY start_date"
    )]
    sides = _sides(records)
    amounts = _amounts(sides)
    pairs = defaultdict(list)
    for side in sides:
        pairs[side["share"]].append(side)
    money = []
    for share, pair in pairs.items():
        first = pair[0]
        plan = plans[("row", first["row"]) if first["row"] else ("transfer", first["transfer"])]
        day = _bought(first) if first["is_purchase"] else _paid(pair)
        payday = plan.payday if plan.is_pay else paydays[max(bisect_right(paydays, day) - 1, 0)]
        money += [_Money(
            plan, side["account"], side["on_card"], side["way"], amounts[share],
            side["is_purchase"], side["given"], day, payday,
        ) for side in pair]
    return money


def _sides(records: object) -> "list[dict]":
    """Return every side of every amount recorded, by the names of :data:`_MONEY`."""
    found = records.execute(_MONEY)
    names = [column.name for column in found.description]
    return [dict(zip(names, values, strict=True)) for values in found]


def _amounts(sides: "list[dict]") -> "dict[int, Decimal]":
    """Return how much each share is: what somebody put down, or the rest of its bank line."""
    matched = defaultdict(list)
    for side in sides:
        matched[side["match"]].append(side)
    amounts = {side["share"]: side["amount"] for side in sides}
    for side in sides:
        if side["takes_the_rest"]:
            amounts[side["share"]] = side["way"] * (side["line"] - sum(
                other["way"] * other["amount"] for other in matched[side["match"]]
                if other["share"] != side["share"]
            ))
    return amounts


def _bought(side: dict) -> date:
    """Return the day a purchase was made: the one he said, unless its bank had it sooner."""
    if side["said"] is None:
        return side["spent_on"] or side["given"]
    if side["posted_on"] is None or side["said"] <= side["posted_on"]:
        return side["said"]
    return side["spent_on"]


def _paid(pair: "list[dict]") -> date:
    """Return the day a bill or a transfer was paid, both sides of a transfer on one day.

    The earlier of the day he said and the day the bank line of the account it left says it was
    spent; else the first day either account gives.  Never after it had left that account.
    """
    said = [day for day in (pair[0]["said"], pair[0]["spent_on"]) if day]
    given = [side["given"] for side in pair if side["given"]]
    return min([*(said or given[:1]), *given[:1]])


def _items(money: "list[_Money]") -> "list[_Item]":
    """Return each plan money is recorded for, a transfer once on each of its accounts."""
    of_each = defaultdict(list)
    for each in money:
        kind, number = each.plan.key
        on = number if kind == "row" else (number, each.account)
        of_each[plan_name(on)].append(each)
    return [_Item(name, held[0].plan, held) for name, held in of_each.items()]


# ── What each amount moves ──────────────────────────────────────────


def _count_elsewhere(figures: "dict[str, str]", money: _Money) -> None:
    """Take *money* out of its plan's paycheck and put it in its own, everywhere it is totalled."""
    was, now = money.plan.payday, money.payday
    part = "income" if money.way > 0 else "expense"
    for payday, by in ((was, -money.amount), (now, money.amount)):
        total = f"paycheck/{money.account}/{payday}/"
        if f"{total}net" in figures:
            raise_by(figures, by, f"{total}{part}")
            raise_by(figures, by * money.way, f"{total}net")
            raise_by(figures, -by * money.way, f"{total}period_timing")
    for chart, day, amount in _lines_of(figures, money):
        take_amount(figures, f"line/{chart}/{day}/{was}", amount)
        put_amount(figures, f"line/{chart}/{day}/{now}", amount)
        _, ledger_class, *_ = chart.split("-")
        if ledger_class in _SECTIONS:
            _book(figures, was, chart, -amount)
            _book(figures, now, chart, amount)


def _lines_of(figures: "dict[str, str]", money: _Money) -> "list[tuple[str, str, Decimal]]":
    """Return the ledger's lines of *money*: the chart account, the day and the amount of each.

    One on its account and one on its category, or on Transfers in transit, both on the day the
    account counts it from; a loan's payment is then split there between what is owed, its
    interest and its escrow.  None before its account has it.
    """
    at = defaultdict(list)
    for name, value in figures.items():
        family, *parts = name.split("/")
        if family == "line" and parts[2] == str(money.plan.payday):
            at[parts[1]] += [(parts[0], Decimal(amount)) for amount in value.split(BETWEEN)]
    signed = money.way * money.amount
    for day in sorted(at, key=lambda day: (day != str(money.shown_on), day)):
        own = [line for line in at[day] if _is_of(line[0], money.account)]
        cash = [line for line in own if line[1] == signed and line[0].startswith("linked-")]
        counter = [line for line in at[day] if line[1] == -signed and _is_counter(line[0], money)]
        if cash and counter:
            split = own if any(chart.startswith("loan_") for chart, _ in own) else cash[:1]
            return [(chart, day, amount) for chart, amount in (*split, counter[0])]
    return []


def _is_counter(chart: str, money: _Money) -> bool:
    """Return whether what moves *money*'s account is booked against *chart*."""
    kind, *_, last = chart.split("-")
    if money.plan.category is None:
        return kind == "transit"
    return kind == "category" and last == str(money.plan.category)


def _is_of(chart: str, account: int) -> bool:
    """Return whether *chart* is *account*'s own, or a part of a loan's."""
    kind, *_, last = chart.split("-")
    return last == str(account) and (kind == "linked" or kind.startswith("loan_"))


def _book(figures: "dict[str, str]", payday: date, chart: str, amount: Decimal) -> None:
    """Book one line's *amount* in the income statement of the paycheck of *payday*."""
    window = f"income/paycheck-{payday}"
    if f"{window}/called" not in figures:
        return
    section, sign = _SECTIONS[chart.split("-")[1]]
    line = f"{window}/{section}/{chart}"
    if line not in figures:
        figures[line] = figure_text(Decimal(0))
        figures[f"{line}/called"] = next(
            value for name, value in figures.items()
            if name.startswith("income/") and name.endswith(f"/{chart}/called")
        )
    raise_by(figures, sign * amount, line, f"{window}/{section}/total")
    raise_by(figures, -amount, f"{window}/net_income", f"{window}/comprehensive_income")
    if not Decimal(figures[line]):
        del figures[line], figures[f"{line}/called"]


# ── The cells ───────────────────────────────────────────────────────


def _divide(figures: "dict[str, str]", becomes: "dict[str, str]", item: _Item) -> None:
    """Draw *item* in each paycheck it has something in, on every grid that shows it."""
    ending = f"/{item.plan.payday}/{item.name}/says"
    for cell in [name for name in figures if name.startswith("cell/") and name.endswith(ending)]:
        _, account, *_ = cell.split("/")
        said = figures[cell]
        drawn = _CLOSED.fullmatch(said) or WAITING.fullmatch(said)
        planned = Decimal((drawn["planned"] or drawn["spent"]).replace(",", "").replace("$", ""))
        filed = figures[f"cell/{account}/{item.plan.payday}/{item.name}/filed"]
        mark = _MARK.sub("", figures[f"cell/{account}/{item.plan.payday}/{item.name}/shows"])
        for part in ("says", "shows", "filed"):
            del becomes[f"cell/{account}/{item.plan.payday}/{item.name}/{part}"]
        for part in item.parts(planned):
            here = f"cell/{account}/{part.payday}/{item.name}"
            becomes[f"{here}/says"] = part.says(
                drawn["name"], _tail(part, drawn), drawn.groupdict().get("by_hand") or "",
            )
            becomes[f"{here}/shows"] = part.shows(
                mark if part.waits or item.plan.is_closed else _PAID_MARK,
            )
            becomes[f"{here}/filed"] = filed


def _tail(part: _Part, drawn: "re.Match") -> str:
    """Return what a part says of its state: a closed item's own words, or the app's for one of
    an item still waiting."""
    plan = part.item.plan
    if plan.is_closed:
        return drawn["tail"]
    notes = f" -- {plan.notes}" if plan.notes else ""
    return f" -- {'Projected' if part.waits else 'Paid'}{notes}"


def _total(money: "Iterable[_Money]") -> Decimal:
    """Return what several amounts come to."""
    return sum((each.amount for each in money), Decimal(0))


def _cents(amount: Decimal) -> str:
    """Return *amount* as a page says it to the cent."""
    return f"{'-' if amount < 0 else ''}${abs(amount):,.2f}"


def _dollars(amount: Decimal) -> str:
    """Return *amount* as a page says it to the dollar."""
    return f"{'-' if amount < 0 else ''}${abs(amount):,.0f}"


# ── The lists of what was bought ────────────────────────────────────


def _head_the_lists(becomes: "dict[str, str]", items: "list[_Item]") -> None:
    """Head what was bought from each of *items* in each paycheck with what was spent there, where
    it was bought from in more than one (ruling#8058).

    Its own page had one heading, of all that was spent, and has the newest purchase first.  A
    companion's page lists the oldest first, under it in each paycheck it has something in, and
    had no amount over them.
    """
    now_in = str(payday_before(becomes, last_day_read(becomes)))
    companions = {
        page: now_in if page.startswith("page/companion/as-") else page.split("/")[3]
        for page in becomes if page.startswith(("page/companion/as-", "page/companion/period/"))
    }
    for item in items:
        bought = sorted(
            (each for each in item.money if each.is_purchase), key=lambda each: each.paid_on,
        )
        if len({each.payday for each in bought}) < 2:
            continue
        listed = _under_headings(item, bought)
        newest_first = _under_headings(item, bought[::-1])
        own = (f"page/transactions/{item.name}/{page}" for page in ("entries", "full-edit"))
        for page in [page for page in own if page in becomes]:
            becomes[page] = drawn_again(becomes[page], [(
                _figures([_total(item.money), *(each.amount for each in bought[::-1])]),
                newest_first,
            )])
        here = {str(each.payday) for each in item.money}
        if not item.plan.is_closed:
            here.add(str(item.plan.payday))
        for page, payday in companions.items():
            if item.plan.is_shared and payday in here:
                becomes[page] = drawn_again(
                    becomes[page], [(_figures(each.amount for each in bought), listed)],
                )


def _under_headings(item: _Item, bought: "list[_Money]") -> "list[str]":
    """Return the amounts of *bought*, each paycheck's after what was spent of *item* there, in
    the order *bought* is in."""
    return _figures(
        amount for payday in dict.fromkeys(each.payday for each in bought) for amount in (
            _total(each for each in item.money if each.payday == payday),
            *(each.amount for each in bought if each.payday == payday),
        )
    )


def _figures(amounts: "Iterable[Decimal]") -> "list[str]":
    """Return *amounts* as the reading of a page writes them."""
    return [figure_text(amount) for amount in amounts]


# ── The pages of what was spent ─────────────────────────────────────


def _write_the_statements(figures: "dict[str, str]", becomes: "dict[str, str]") -> None:
    """Write each paycheck's income statement again, and the one the page opens on."""
    root = "page/analytics/income-statement"
    for page in [name for name in figures if name.startswith(f"{root}/paycheck-")]:
        window = page.rpartition("/")[2]
        if _statement(figures, window) != figures[page]:
            raise ValueError(f"{page} does not say what its statement does")
        becomes[page] = _statement(becomes, window)
        if figures[f"{root}/opens-on"] == window:
            becomes[root] = becomes[page]


def _statement(figures: "dict[str, str]", window: str) -> str:
    """Return what the income statement of *window* says: its verdict, then each section's lines
    by what they are called and its total, a change in value only where there was any."""
    at = f"income/{window}"
    lines = {
        section: sorted(
            (figures[f"{name}/called"], figures[name]) for name in figures
            if name.startswith(f"{at}/{section}/") and f"{name}/called" in figures
        ) for section in ("income", "expense", "unrealized")
    }
    if not any(lines.values()):
        return NO_AMOUNT
    said = [figures[f"{at}/{total}"] for total in ("net_income", "income/total", "expense/total")]
    for section, held in lines.items():
        if held or section != "unrealized":
            said += [*(amount for _, amount in held), figures[f"{at}/{section}/total"]]
    return BETWEEN.join(said + [figures[f"{at}/comprehensive_income"]] * bool(lines["unrealized"]))


def _count_what_was_on_time(
    figures: "dict[str, str]", becomes: "dict[str, str]", records: object, money: "list[_Money]",
) -> None:
    """Say how many bills were paid on time by the day each was paid, no longer its bank's day.

    Raises:
        ValueError: The earlier version counts other bills than these, so what it becomes cannot
            be said.
    """
    paid = defaultdict(list)
    for each in money:
        if each.way < 0 and not each.is_purchase:
            paid[each.plan.key].append(each)
    bills = [
        (payments[0].plan.due, max(each.shown_on or each.paid_on for each in payments),
         max(each.paid_on for each in payments))
        for payments in (paid[bill] for bill in records.execute(_BILLS) if bill in paid)
    ]
    for hero in [name.removesuffix("/spent_total") for name in becomes
                 if name.startswith("spending/") and name.endswith("/hero/spent_total")]:
        window = hero.split("/")[1]
        here = [bill for bill in bills if str(bill[0]).startswith(window.partition("-")[2])]
        was, now = (
            _timing([_days_early(due, days[version]) for due, *days in here]) for version in (0, 1)
        )
        if was != {name: figures[f"{hero}/payment_timing/{name}"] for name in was}:
            raise ValueError(f"{hero} counts other bills")
        becomes |= {f"{hero}/payment_timing/{name}": value for name, value in now.items()}
        _say_how_timely(figures, becomes, window)


def _days_early(due: date, paid_on: date) -> int:
    """Return how long before it was *due* a bill was paid: none where it was paid after that, by
    the next day a bank is open."""
    opens = due
    while is_closed(opens):
        opens += timedelta(days=1)
    return 0 if due < paid_on <= opens else (due - paid_on).days


def _timing(days: "list[int]") -> "dict[str, str]":
    """Return what the spending report says of bills paid *days* early each: nothing of none."""
    if not days:
        return {}
    average = (Decimal(sum(days)) / len(days)).quantize(_CENTS, rounding=ROUND_HALF_UP)
    on_time = sum(each >= 0 for each in days)
    return {
        "avg_days_before_due": figure_text(average), "paid_late": str(len(days) - on_time),
        "paid_on_time": str(on_time), "total_bills_paid": str(len(days)),
    }


def _say_how_timely(
    figures: "dict[str, str]", becomes: "dict[str, str]", window: str,
) -> None:
    """Say on the spending page of *window* how many days early its bills were, to a tenth."""
    root, hero = "page/analytics/spending", f"spending/{window}/hero"
    average = f"{hero}/payment_timing/avg_days_before_due"
    if average not in figures:
        return
    pages = [f"{root}/{window}"] + [root] * (figures[f"{root}/opens-on"] == window)
    before = [figures[f"{hero}/{name}"] for name in (
        "spent_total", "vs_prior/delta", "vs_prior/baseline", "vs_average/delta",
        "vs_average/baseline",
    )]
    before = [amount for amount in before if amount != "None"]
    for page in [page for page in pages if page in figures]:
        becomes[page] = drawn_again(figures[page], [tuple(
            [*before, figure_text(Decimal(f"{abs(Decimal(said[average])):.1f}"))]
            for said in (figures, becomes)
        )])


def _average_what_left(
    figures: "dict[str, str]", becomes: "dict[str, str]", records: object, money: "list[_Money]",
) -> None:
    """Say on the savings page what left checking in a month, by its last six paychecks."""
    checking = {account for (account,) in records.execute(_CHECKING)}
    now_in = payday_before(figures, last_day_read(figures))
    paydays = sorted({
        date.fromisoformat(name.split("/")[2]) for name in figures if name.startswith("paycheck/")
    })
    counted = [payday for payday in paydays if payday <= now_in][-_PAYCHECKS_AVERAGED:]
    was, now = (
        in_dollars(sum(
            (each.amount for each in money if each.account in checking and each.way < 0
             and (each.plan.payday, each.payday)[version] in counted), Decimal(0),
        ) / len(counted) * _PAYCHECKS_A_YEAR / _MONTHS_A_YEAR) for version in (0, 1)
    )
    said = figures["page/savings"].split(BETWEEN)
    if was != now and was in said:
        said[len(said) - 1 - said[::-1].index(was)] = now
        becomes["page/savings"] = BETWEEN.join(said)
