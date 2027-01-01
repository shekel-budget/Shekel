"""step#7650: Analytics' Budgets lists what each repeating expense really comes to, and suggests
an amount.

By ruling#7920 (the list, a tab of its own), ruling#7921 (the money set aside for one-time
expenses in it, with an amount suggested), ruling#7922 and the step's Decisions.  What moves:

1. **A page there was none of**, Budgets.  Each line to look at says what it comes to, what is
   planned, its chart (the amount planned, then each time, and each time again on a hover), how
   far off the only time was, what explains it, and its two buttons where an amount is suggested.
   Then what is cancelled again and again, at what it is still planned at, and every other line.
2. **The average on the forms that set money aside for one-time expenses**, and what it is made
   of: a paycheck counts once every bank file reaches 5 days past its end, not as it ends.

What a round came to is what the version before says was spent on each of its rows, and where
money is topped up each time, less what it was carried, plus what it carried on.  What comes less
than six times a year, and not in the last one, says its last time.

Not stated here, so a run on a dump holding one fails on that page: a repeating transfer cancelled
twice in a row; a schedule that is not by paychecks, months or years, ends after so many times or
was changed from a day on; an answer to what is done with money left that changes on a day; an
owner paid otherwise than every so many days, or with no finished paycheck; and a name that holds
an amount.
"""

import calendar
import re
from collections import defaultdict
from datetime import date, datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal
from itertools import count
from statistics import variance
from typing import NamedTuple
from zoneinfo import ZoneInfo

from tests.figures.names import figures_text, plan_name

#: Each paycheck's first day and the next one's, and whether it began in the last year.
_PAYCHECKS = """
SELECT id, start_date, lead(start_date) OVER (ORDER BY start_date),
    start_date >= %(today)s::date - interval '12 months'
FROM budget.pay_periods ORDER BY start_date
"""
#: Each repeating expense its owner has not archived and has an amount of his own on: how many
#: times a year it comes, and every how many months or paychecks.
_ITEMS = """
SELECT t.id, t.name, t.takes_one_time_expenses, answer.name,
    coalesce(12.0 / u.months_per_unit, paychecks.a_year) / s.interval_n,
    u.months_per_unit * s.interval_n, s.interval_n, s.starts_on,
    coalesce(s.nominal_day, extract(day FROM s.starts_on))::int, r.end_date,
    budget.account_books_opened_on(t.account_id)
FROM budget.transaction_templates t
JOIN ref.transaction_types k ON k.id = t.transaction_type_id AND k.name = 'Expense'
JOIN ref.leftover_answers answer ON answer.id = t.leftover_answer_id
JOIN budget.recurrence_rules r ON r.transaction_template_id = t.id
JOIN budget.recurrence_stretches s ON s.rule_id = r.id AND s.until_place IS NULL
JOIN ref.recurrence_units u ON u.id = s.unit_id
CROSS JOIN (
    SELECT round(365.2425 / cadence_days) AS a_year FROM budget.pay_eras
    ORDER BY effective_from DESC LIMIT 1) paychecks
WHERE t.archived_on IS NULL AND t.tax_return_kind_id IS NULL
"""
#: What an item is planned at on a day: since when, the amount, and which of its schedules'.
_PLANNED = """
SELECT effective_date, amount, series_number FROM budget.template_amount_versions
WHERE transaction_template_id = %s AND (effective_date IS NULL OR effective_date <= %s)
ORDER BY series_number DESC, effective_date DESC NULLS LAST LIMIT 1
"""
#: Each row of an expense, in the order an envelope is carried on: whether the schedule put it
#: there, and for one of a one-time expense whose paycheck's it is and whether it is counted.
_ROWS = """
SELECT r.id, r.template_id, t.name, r.pay_period_id, r.due_date, r.series_number, s.name,
    r.occurs_on IS NOT NULL,
    rule.id IS NOT NULL, coalesce(r.comes_out_of_period_id, r.pay_period_id),
    (answer.id IS NOT NULL AND rule.id IS NULL OR t.takes_one_time_expenses)
        AND (a.id = money.account_id OR y.has_revolving_credit),
    coalesce(answer.name <> 'left_out', true)
FROM budget.transactions r
JOIN budget.pay_periods p ON p.id = r.pay_period_id
JOIN budget.transaction_templates t ON t.id = r.template_id
JOIN ref.transaction_types k ON k.id = t.transaction_type_id AND k.name = 'Expense'
JOIN ref.statuses s ON s.id = r.status_id
JOIN budget.accounts a ON a.id = r.account_id
JOIN ref.account_types y ON y.id = a.account_type_id
LEFT JOIN ref.one_time_answers answer ON answer.id = r.one_time_answer_id
LEFT JOIN budget.recurrence_rules rule ON rule.transaction_template_id = t.id
LEFT JOIN budget.transaction_templates money
    ON money.takes_one_time_expenses AND money.archived_on IS NULL
WHERE NOT r.is_deleted ORDER BY p.start_date, r.due_date, r.id
"""
#: Each day a bank file covers, by its account.
_COVERED = """
SELECT DISTINCT i.account_id, shown::date FROM budget.statement_imports i
CROSS JOIN generate_series(i.declared_start, i.declared_end, interval '1 day') shown
WHERE NOT EXISTS (
    SELECT FROM budget.coverage_withdrawals w
    WHERE w.import_id = i.id AND w.uncovered_on = shown::date)
"""
#: The day the app calls today is the one its owner is in.
_OWNERS_CLOCK = ZoneInfo("America/New_York")
_ONE_DAY, _TO_POST = timedelta(days=1), timedelta(days=5)
_NOTHING = Decimal(0)
_CARRIED = re.compile(r"plan/row-(\d+)/carried-from-row-(\d+)")
#: An envelope that keeps what is left is topped up each time where it comes this often.
_OFTEN = 6


class _Paycheck(NamedTuple):
    """A paycheck: its first day, the next one's, and whether it began in the last year."""

    id: int
    starts: date
    next_starts: "date | None"
    is_recent: bool


class _Item(NamedTuple):
    """A repeating expense: what is done with money left, and when it comes round."""

    id: int
    name: str
    is_one_time_money: bool
    money_left: str
    a_year: Decimal
    months: "int | None"
    every: int
    began: date
    day_of_month: int
    ends: "date | None"
    books_opened: "date | None"

    @property
    def kind(self) -> str:
        """What its rounds are compared as: a bill, what is topped up each time, or bought."""
        if self.money_left == "Unpaid until paid":
            return "bill"
        is_topped_up = self.money_left == "Carries over" and self.a_year >= _OFTEN
        return "topped up" if is_topped_up else "bought"


class _Row(NamedTuple):
    """A row of an expense (:data:`_ROWS`)."""

    id: int
    item: int
    name: str
    paycheck: int
    due: date
    series: int
    status: str
    is_scheduled: bool
    repeats: bool
    whose: int
    is_one_time: bool
    is_counted: bool

    @property
    def is_live(self) -> bool:
        """Whether it was not cancelled."""
        return self.status != "Cancelled"

    @property
    def is_open(self) -> bool:
        """Whether it is still to be paid or closed."""
        return self.status == "Projected"


class _Money(NamedTuple):
    """What the version before says of the rows: spent on each, given to it, carried into it."""

    spent: "dict[int, Decimal]"
    given: "dict[int, Decimal]"
    carried: "dict[int, dict[int, Decimal]]"


class _Round(NamedTuple):
    """One time an item came round: its rows' first day, paychecks and series, and its money."""

    due: date
    series: int
    first_in: int
    last_in: int
    spent: Decimal
    saved: Decimal
    given: Decimal
    is_open: bool
    is_skipped: bool
    is_empty: bool


class _Line(NamedTuple):
    """One budget: its kind, the amount planned, how often a year, and what each time came to."""

    name: str
    kind: str
    planned: Decimal
    a_year: Decimal
    came: "list[Decimal]"
    price: "Decimal | None" = None
    same_name: "tuple[Decimal, ...]" = ()
    skipped_last: int = 0

    @property
    def average(self) -> "Decimal | None":
        """What a time came to on average, to the cent."""
        return _cents(sum(self.came, _NOTHING) / len(self.came)) if self.came else None

    @property
    def comes_to(self) -> "Decimal | None":
        """A bill's price where it has one, else the average."""
        return self.average if self.price is None else self.price

    @property
    def gap(self) -> Decimal:
        """How far past the amount planned it comes to."""
        return _NOTHING if self.comes_to is None else self.comes_to - self.planned

    @property
    def is_off(self) -> bool:
        """5% or more, or any other price; money topped up each time only over."""
        if self.price is not None:
            return self.gap != 0
        if self.kind == "topped up" and self.gap <= 0:
            return False
        return self.gap != 0 and abs(self.gap) >= self.planned * Decimal("0.05")


class _Known(NamedTuple):
    """What every item is worked out from: the day, and the whole record."""

    today: date
    paychecks: "list[_Paycheck]"
    rows: "list[_Row]"
    money: _Money
    files: "dict[int, set[date]]"

    def held(self, item) -> "list[_Paycheck]":
        """The paychecks that the books of *item*'s account hold whole."""
        return [
            one for one in self.paychecks
            if item.books_opened is None or one.starts > item.books_opened
        ]

    def ended(self, item) -> "list[_Paycheck]":
        """Those that have ended, which the version before counted."""
        return [
            one for one in self.held(item) if one.next_starts and one.next_starts <= self.today
        ]

    def shown(self, item) -> "list[_Paycheck]":
        """Those whose bank files are in."""
        return [one for one in self.ended(item) if _is_shown(one, self.files)]


def expected(figures, records):
    """Return *figures* with the new page, and the averages counted by the bank's files."""
    today = datetime.now(_OWNERS_CLOCK).date()
    rows = [_Row(*one) for one in records.execute(_ROWS)]
    known = _Known(
        today, [_Paycheck(*one) for one in records.execute(_PAYCHECKS, {"today": today})],
        rows, _money_of(rows, figures), _files(records),
    )
    lines, moved = [], dict(figures)
    for item in [_Item(*one) for one in records.execute(_ITEMS)]:
        due = _next_due(item, [one.starts for one in known.paychecks], today)
        if due is None:
            continue
        [planned] = records.execute(_PLANNED, (item.id, due))
        if item.is_one_time_money:
            lines.append(_one_time_line(item, planned[1], known))
            before, after = (
                _what_it_is_made_of(known, _the_last_years(paychecks))
                for paychecks in (known.ended(item), known.shown(item))
            )
            for form in ("page/templates/unplanned/new", f"page/templates/{item.id}/edit"):
                moved[form] = figures[form].replace(before, after)
        else:
            lines.extend(_line(item, planned, known))
    return {**moved, "page/analytics/budgets": figures_text(_the_page(lines)) or "no amount"}


def _the_last_years(paychecks):
    """Those of *paychecks* that began in the last year."""
    return [one for one in paychecks if one.is_recent]


def _cents(amount):
    """*amount* to the cent, half a cent up."""
    return amount.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


# ── The days ────────────────────────────────────────────────────────


def _next_due(item, paydays, today):
    """The first day after *today* that *item* comes round, or ``None`` once it has ended."""
    if item.months is None:
        days = iter([day for day in paydays if day >= item.began][::item.every])
    else:
        days = (_months_on(item, item.months * times) for times in count())
    due = next((day for day in days if day > today), None)
    return None if due is None or (item.ends and due > item.ends) else due


def _months_on(item, months):
    """The day *item* is due so many *months* after it began, or the last of a short month."""
    years, month = divmod(item.began.year * 12 + item.began.month - 1 + months, 12)
    last = calendar.monthrange(years, month + 1)[1]
    return date(years, month + 1, min(item.day_of_month, last))


def _files(records):
    """The days each account's bank files cover."""
    covered = defaultdict(set)
    for account, day in records.execute(_COVERED):
        covered[account].add(day)
    return covered


def _is_shown(paycheck, files):
    """Whether each account's files hold *paycheck* and 5 days more, from the first they cover."""
    last = paycheck.next_starts - _ONE_DAY + _TO_POST
    for covered in files.values():
        day = max(paycheck.starts, min(covered))
        while day <= last:
            if day not in covered:
                return False
            day += _ONE_DAY
    return True


# ── What came round ─────────────────────────────────────────────────


def _money_of(rows, figures):
    """What the version before says of each of *rows*.

    One with purchases says what was spent on it.  Of anything else, one still open or cancelled
    has had nothing spent, and one closed counts what was recorded.
    """
    carried = defaultdict(dict)
    for name, amount in figures.items():
        if (into := _CARRIED.fullmatch(name)) is not None:
            carried[int(into[1])][int(into[2])] = Decimal(amount)
    spent, given = {}, {}
    for row in rows:
        plan = f"plan/{plan_name(row.id)}"
        counts = figures[f"{plan}/counts"] if row.is_live and not row.is_open else "0"
        spent[row.id] = Decimal(figures.get(f"{plan}/spent", counts))
        given[row.id] = Decimal(figures[f"{plan}/budgeted"]) - sum(carried[row.id].values())
    return _Money(spent, given, carried)


def _rounds(rows, money):
    """Each time the item of *rows* came round: a row it was due, and those carried its money."""
    rounds, at = [], {}
    for row in rows:
        carriers = [one for one in money.carried[row.id] if one in at]
        if row.is_scheduled or not money.carried[row.id]:
            at[row.id] = len(rounds)
            rounds.append([row])
        elif carriers:
            at[row.id] = at[carriers[0]]
            rounds[at[row.id]].append(row)
    live = {row.id for row in rows if row.is_live}
    each = [_round(several, money, live) for several in rounds]
    # A schedule that moved leaves a cancelled one beside the one that came.
    came_in = {one.first_in for one in each if not one.is_skipped}
    return [one for one in each if not one.is_skipped or one.first_in not in came_in]


def _round(rows, money, live):
    """The round *rows* are: what was spent, and what was carried on less what was carried in."""
    own = [row for row in rows if row.id in live]
    ids = {row.id for row in rows}
    spent = sum((money.spent[row.id] for row in own), _NOTHING)
    carried_in = sum(
        amount for row in own for one, amount in money.carried[row.id].items() if one not in ids
    )
    carried_on = sum(
        carried.get(row.id, _NOTHING) for row in own
        for into, carried in money.carried.items() if into in live and into not in ids
    )
    is_open = any(row.is_open for row in own)
    return _Round(
        rows[0].due, rows[0].series, rows[0].paycheck, rows[-1].paycheck,
        spent, carried_on - carried_in, sum((money.given[row.id] for row in own), _NOTHING),
        is_open, is_skipped=not own or not (spent or is_open or carried_on),
        is_empty=not spent and is_open,
    )


def _line(item, planned, known):
    """The line of *item*, as a list of one; none where it has never come round."""
    since, amount, series = planned
    begun = {one.id: one for one in known.paychecks if one.starts <= known.today}
    rounds = _rounds([
        row for row in known.rows if row.item == item.id and row.paycheck in begun
        and (begun[row.paycheck].is_recent or item.a_year < _OFTEN)
    ], known.money)
    if not rounds:
        return []
    said = [one for one in rounds if not one.is_skipped and not one.is_open]
    counted, price = known.shown(item), None
    if item.kind == "bill":
        counted = known.held(item)
        said = [one for one in said if one.series == series and (not since or one.due >= since)]
        if len(said) > 1 and said[-1].spent == said[-2].spent:
            price = said[-1].spent
    elif item.kind == "topped up":
        said = [one for one in said if one.given == amount]
    those, recent = ({one.id for one in some} for some in (
        counted, _the_last_years(known.paychecks),
    ))
    over = [one for one in said if one.last_in in those]
    return [_Line(
        item.name, item.kind, amount, item.a_year,
        [
            one.spent + (one.saved if item.kind == "topped up" else _NOTHING)
            for one in [one for one in over if one.last_in in recent] or over[-1:]
        ], price,
        same_name=tuple(
            known.money.spent[row.id] for row in known.rows
            if row.name == item.name and not row.repeats and row.paycheck in recent
            and known.money.spent[row.id]
        ),
        skipped_last=_skipped_last(rounds),
    )]


def _skipped_last(rounds):
    """How many of *rounds* ended it skipped, one still waited for aside."""
    skipped = 0
    for one in reversed(rounds):
        if not one.is_skipped and not one.is_empty:
            break
        skipped += one.is_skipped
    return skipped


def _one_time_line(item, amount, known):
    """The line of the money set aside for one-time expenses, a paycheck a time."""
    return _Line(item.name, "one-time", amount, item.a_year, [
        sum((spent for spent, is_counted in _bought_once(known, [one]) if is_counted), _NOTHING)
        for one in _the_last_years(known.shown(item))
    ])


def _bought_once(known, paychecks):
    """What was spent on each one-time expense of *paychecks*, and whether it is counted."""
    those = {one.id for one in paychecks}
    return [
        (known.money.spent[row.id], row.is_counted) for row in known.rows
        if row.is_one_time and row.whose in those and row.is_live and known.money.spent[row.id]
    ]


def _what_it_is_made_of(known, paychecks):
    """What a form says of the average over *paychecks*: it, then each expense, largest first."""
    bought = _bought_once(known, paychecks)
    total = sum((spent for spent, is_counted in bought if is_counted), _NOTHING)
    return figures_text([
        _cents(total / len(paychecks)), *sorted((spent for spent, _ in bought), reverse=True),
    ])


# ── What the page says ──────────────────────────────────────────────


def _the_page(lines):
    """Yield each amount of the page in order: to look at, cancelled again and again, the rest."""
    in_order = sorted(lines, key=lambda line: (-abs(line.gap) * line.a_year, line.name))
    coming = [line for line in in_order if line.skipped_last < 2]
    for line in coming:
        if line.is_off:
            yield from _to_look_at(line)
    for line in sorted(lines, key=lambda line: line.name):
        if line.skipped_last >= 2:
            yield from [line.planned, *_of_the_same_name(line)]
    for line in coming:
        if not line.is_off:
            yield from [*_of_the_same_name(line), *_the_only_time(line)]
            if line.comes_to is not None and (line.kind != "topped up" or line.gap >= 0):
                yield line.comes_to
            yield line.planned


def _to_look_at(line):
    """Yield each amount of a budget that is off."""
    yield from [line.comes_to, line.planned]
    if len(line.came) > 1:
        yield from [line.planned, *line.came, *line.came]
    yield from _the_only_time(line)
    if len(line.came) > 2:
        furthest = max(line.came, key=lambda amount: abs(amount - line.average))
        others = list(line.came)
        others.remove(furthest)
        without = line._replace(came=others)
        if not without.is_off or (without.gap > 0) != (line.gap > 0):
            yield furthest
    if line.price is not None:
        yield line.price
    yield from _of_the_same_name(line)
    suggested = _suggested(line)
    if suggested is not None:
        # What the form holds and the words read aloud and shown on Use, then those on Leave.
        yield from [suggested] * 3 + [line.planned] * 2


def _the_only_time(line):
    """How far off the only time was."""
    return [abs(line.gap)] if len(line.came) == 1 and line.gap else []


def _of_the_same_name(line):
    """What one-time items of its name came to, where there are any."""
    return [sum(line.same_name)] if line.same_name else []


def _suggested(line):
    """A bill's price; else the average in whole dollars, past what chance explains.

    That is 8 times or more, and a gap of over 3 standard errors, or 1.5 for one-time expenses.
    """
    if line.kind == "bill":
        return line.price
    errors = Decimal("1.5") if line.kind == "one-time" else Decimal(3)
    if len(line.came) < 8 or line.gap ** 2 * len(line.came) <= errors ** 2 * variance(line.came):
        return None
    dollars = line.average.quantize(Decimal(1), rounding=ROUND_HALF_UP)
    return dollars if dollars >= 0 and dollars != line.planned else None
