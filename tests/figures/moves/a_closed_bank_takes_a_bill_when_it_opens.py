"""step#1253: a bill due on a day the bank is closed leaves the account the next day it is open.

**ruling#7743**, **ruling#7744** and the step's Decisions of 2026-12-30.  Every item starts at
"the business day after" and its owner has yet to say otherwise, so each bill, income and transfer
due on a weekend or a bank's holiday waits for the bank.  Three kinds do not: one on a card or
paying one, money set aside for purchases, and one its schedule dates by a payday.  No paycheck
holds another item.  What moves:

1. **Each balance on a closed day** (``balance``, ``cash``, ``past``): what is due and waits is in
   the account still, and a loan owes what it did.  The day the bank opens reads as it did.
2. **How many bills were paid on time** (``spending``, and the report's page): one paid while its
   bank was closed, or the day it opened, is on time, and neither early nor late.
3. **The calendar**: an item waiting stands on the day its money moves, and each day's balance and
   the month's lowest follow.  Across a month's end it is the next month's, in the year's page too.
4. **The dashboard's day strip**: the same, among the bills of the paycheck today is in.
5. **The savings page's long chart**, where the paycheck holding a December 31 ends on a closed
   day: cash holds what is due that day and the loan still owes it.

Past the last saved paycheck an item is taken to come on the days of the year it did in the last
year saved, at that year's amount.  Not stated here, so a run on a dump holding one fails: an item
there that ends, starts or changes price first, or comes neither in the same months of each year
nor once in so many years; a loan's last payment, smaller than the rest, waiting on the bank; and
one waiting at the end of a paycheck a past day is asked about.
"""

import calendar
from collections.abc import Iterator
from datetime import date, datetime, timedelta
from decimal import ROUND_HALF_EVEN, ROUND_HALF_UP, Decimal
from itertools import chain
from operator import attrgetter, itemgetter
from typing import NamedTuple
from zoneinfo import ZoneInfo

from tests.figures.names import BETWEEN, figure_text

#: Each row and transfer a bank takes, and the day it is due: the plan's
#: name, the account it is on, the one a transfer enters, whether it is money in, its paycheck's
#: two days, how many months apart it comes, and where it is paid the account and the day.
_ITEMS = """
WITH dated_by_a_payday AS (
    SELECT r.transaction_template_id, r.transfer_template_id, s.from_place, s.until_place
    FROM budget.recurrence_rules r
    JOIN budget.recurrence_stretches s ON s.rule_id = r.id
    JOIN ref.recurrence_units u ON u.id = s.unit_id
    JOIN ref.period_placements f ON f.id = s.placement_id
    WHERE u.name = 'period' OR f.name <> 'containing_date'
), payments AS (
    SELECT h.transaction_id, e.transfer_id, side.account_id,
        coalesce(line.posted_on, side.stated_bank_day, ticked.observed_on) AS on_day
    FROM budget.financial_events e
    JOIN budget.financial_event_sides side ON side.event_id = e.id
    JOIN budget.financial_event_shares h ON h.event_id = e.id
    LEFT JOIN budget.statement_matches m ON m.id = side.match_id
    LEFT JOIN budget.bank_statement_lines line ON line.id = m.bank_line_id
    LEFT JOIN budget.account_anchor_history ticked ON ticked.id = side.in_balance_id
), paychecks AS (
    SELECT id, start_date AS payday, coalesce(
        lead(start_date) OVER (ORDER BY start_date) - 1, date '9999-12-31') AS last_day
    FROM budget.pay_periods
), months_apart AS (
    SELECT DISTINCT ON (r.id) r.transaction_template_id, r.transfer_template_id,
        u.months_per_unit * s.interval_n AS every
    FROM budget.recurrence_rules r
    JOIN budget.recurrence_stretches s ON s.rule_id = r.id
    JOIN ref.recurrence_units u ON u.id = s.unit_id ORDER BY r.id, s.from_place DESC
), cards AS (
    SELECT a.id FROM budget.accounts a
    JOIN ref.account_types k ON k.id = a.account_type_id WHERE k.has_revolving_credit
)
SELECT 'row-' || t.id, t.account_id, NULL, t.due_date, k.name = 'Income',
    p.payday, p.last_day, months_apart.every, paid.account_id, paid.on_day
FROM budget.transactions t
JOIN budget.scenarios c ON c.id = t.scenario_id AND c.is_baseline
JOIN paychecks p ON p.id = t.pay_period_id
JOIN budget.transaction_templates d ON d.id = t.template_id
JOIN ref.transaction_types k ON k.id = t.transaction_type_id
JOIN ref.statuses s ON s.id = t.status_id
JOIN ref.leftover_answers answer ON answer.id = coalesce(
    (SELECT o.leftover_answer_id FROM budget.paycheck_leftover_choices o
     WHERE o.transaction_template_id = d.id AND o.pay_period_id = p.id),
    (SELECT o.leftover_answer_id FROM budget.leftover_answer_changes o
     WHERE o.transaction_template_id = d.id AND o.effective_date <= p.payday
     ORDER BY o.effective_date DESC LIMIT 1),
    d.leftover_answer_id)
LEFT JOIN months_apart ON months_apart.transaction_template_id = d.id
LEFT JOIN payments paid ON paid.transaction_id = t.id
WHERE NOT t.is_deleted AND s.name <> 'Cancelled' AND t.due_date IS NOT NULL
    AND NOT answer.is_pooled AND t.account_id NOT IN (SELECT id FROM cards)
    AND NOT EXISTS (
        SELECT FROM dated_by_a_payday y WHERE y.transaction_template_id = t.template_id
        AND coalesce(t.place_in_line, 2147483647) >= y.from_place
        AND coalesce(t.place_in_line < y.until_place, y.until_place IS NULL))
UNION ALL
SELECT 'transfer-' || x.id, x.from_account_id, x.to_account_id, x.due_date, false,
    p.payday, p.last_day, months_apart.every, paid.account_id, paid.on_day
FROM budget.transfers x
JOIN budget.scenarios c ON c.id = x.scenario_id AND c.is_baseline
JOIN paychecks p ON p.id = x.pay_period_id
JOIN ref.statuses s ON s.id = x.status_id
LEFT JOIN months_apart ON months_apart.transfer_template_id = x.transfer_template_id
LEFT JOIN payments paid ON paid.transfer_id = x.id AND paid.account_id = x.from_account_id
WHERE NOT x.is_deleted AND s.name <> 'Cancelled' AND x.due_date IS NOT NULL
    AND x.to_account_id NOT IN (SELECT id FROM cards)
    AND NOT EXISTS (
        SELECT FROM dated_by_a_payday y WHERE y.transfer_template_id = x.transfer_template_id
        AND coalesce(x.place_in_line, 2147483647) >= y.from_place
        AND coalesce(x.place_in_line < y.until_place, y.until_place IS NULL))
"""
#: Each unpaid bill of the paycheck *today* is in, as the dashboard's strip has them: on checking,
#: on a card, or a transfer out of checking.  One nobody dated is due on its payday, or the day it
#: came onto its card where that is later.
_STREET = """
WITH paycheck AS (
    SELECT p.id, p.start_date FROM budget.pay_periods p
    WHERE p.start_date <= %(today)s ORDER BY p.start_date DESC LIMIT 1
)
SELECT 'row-' || t.id, t.name, coalesce(t.due_date, greatest(p.start_date, t.on_card_from))
FROM budget.transactions t
JOIN paycheck p ON p.id = t.pay_period_id
JOIN budget.accounts a ON a.id = t.account_id
JOIN ref.account_types y ON y.id = a.account_type_id
JOIN ref.transaction_types k ON k.id = t.transaction_type_id
JOIN ref.statuses s ON s.id = t.status_id
WHERE NOT t.is_deleted AND k.name = 'Expense' AND s.name = 'Projected'
    AND (a.id = %(checking)s OR y.has_revolving_credit AND a.is_active)
UNION ALL
SELECT 'transfer-' || x.id || '-on-' || x.from_account_id, 'Transfer to ' || a.name,
    coalesce(x.due_date, greatest(p.start_date, x.on_card_from))
FROM budget.transfers x
JOIN paycheck p ON p.id = x.pay_period_id
JOIN budget.accounts a ON a.id = x.to_account_id
JOIN ref.statuses s ON s.id = x.status_id
WHERE NOT x.is_deleted AND s.name = 'Projected' AND x.from_account_id = %(checking)s
    AND (x.due_date IS NOT NULL OR x.transfer_template_id IS NOT NULL)
"""
_PAYDAYS = "SELECT start_date FROM budget.pay_periods ORDER BY start_date"
#: Each loan's yearly rate, the newest it has.
_LOANS = """
SELECT DISTINCT ON (r.account_id) r.account_id, r.interest_rate
FROM budget.rate_history r ORDER BY r.account_id, r.effective_date DESC
"""

#: The day the app calls today is the one its owner is in.
_OWNERS_CLOCK = ZoneInfo("America/New_York")
_ONE_DAY = timedelta(days=1)
_CENTS, _DOLLARS = Decimal("0.01"), Decimal("1")
#: How many of a day's items the calendar draws before it counts the rest.
_DRAWN = 3
_PAGE = "page/analytics/calendar"
#: Where a window of the Spending report says when its bills were paid.
_TIMING = "hero/payment_timing"
#: How many amounts a year's page says of its months, before the year's own three.
_MONTHS = 36


class _Item(NamedTuple):
    """One item a bank takes, and the two days it stands on: before the step, and with it."""

    plan: str
    account: int
    into: int | None
    due: date
    is_income: bool
    payday: date
    last_day: date
    months_apart: int | None
    paid_from: int | None
    paid_on: date | None

    @property
    def taken(self) -> date:
        """The first day from its due day the bank is open."""
        return next(day for day in _days_from(self.due) if not _is_closed(day))

    @property
    def stood(self) -> date:
        """The day it counted on before: the day it is due, inside its paycheck."""
        return min(max(self.due, self.payday), self.last_day)

    @property
    def stands(self) -> date:
        """The day it counts on now: the day its money moves, inside its paycheck."""
        return min(max(self.taken, self.payday), self.last_day)

    def waits_on(self, day: date) -> bool:
        """Whether *day* counted it before and does not now."""
        return self.stood <= day < self.stands

    def after(self, last: date) -> "Iterator[_Item]":
        """Yield it again as it comes past *last*, the last day saved, in the two years after it.

        On the same day of a later year, for one that comes some number of times a year or once
        in some years.
        """
        for years in (1, 2):
            due = _years_on(self.due, years)
            if due > last and self.months_apart and (
                12 % self.months_apart == 0 or 12 * years % self.months_apart == 0
            ):
                yield self._replace(due=due, payday=due, last_day=date.max)

    @property
    def plan_on(self) -> str:
        """The name its figures have on the account it is on."""
        return self.side(self.account)

    def side(self, account: int) -> str:
        """The name its figures have on *account*."""
        return self.plan if self.into is None else f"{self.plan}-on-{account}"


def expected(figures: "dict[str, str]", records: object) -> "dict[str, str]":
    """Return *figures* with every item a closed bank delays on the day the bank opens."""
    items = [_Item(*found) for found in records.execute(_ITEMS)]
    paydays = [payday for (payday,) in records.execute(_PAYDAYS)]
    book = _Book(figures, items, paydays, dict(records.execute(_LOANS).fetchall()))
    told = {**figures, **book.balances()}
    told |= _paid_on_time(figures, items)
    told |= _calendar(told, figures, book)
    told |= _day_strip(figures, [
        (plan, called, due, next((item.taken for item in items if item.plan_on == plan), due))
        for plan, called, due in records.execute(
            _STREET, {"today": book.today, "checking": _checking(figures)},
        )
    ])
    return told | book.long_chart()


def _days_from(first: date) -> "Iterator[date]":
    """Yield *first* and each day after it."""
    while True:
        yield first
        first += _ONE_DAY


def _is_closed(day: date) -> bool:
    """Whether banks are closed on *day*: a weekend, or a Federal Reserve holiday.

    A holiday on a Sunday is kept on the Monday; one on a Saturday closes no other day.
    """
    monday, thursday = calendar.MONDAY, calendar.THURSDAY
    of_the_year = {(1, 1), (6, 19), (7, 4), (11, 11), (12, 25)}
    nth_of_the_month = {
        (1, monday, 3), (2, monday, 3), (9, monday, 1), (10, monday, 2), (11, thursday, 4),
    }
    yesterday = day - _ONE_DAY
    return (
        day.weekday() >= calendar.SATURDAY
        or (day.month, day.day) in of_the_year
        or (yesterday.weekday() == calendar.SUNDAY
            and (yesterday.month, yesterday.day) in of_the_year)
        or (day.month, day.weekday(), (day.day + 6) // 7) in nth_of_the_month
        or (day.month == 5 and day.weekday() == monday and day.day > 24)
    )


def _years_on(day: date, years: int) -> date:
    """Return *day* that many *years* later, February's last day for one it lacks."""
    last = calendar.monthrange(day.year + years, day.month)[1]
    return date(day.year + years, day.month, min(day.day, last))


class _Book:
    """The owner's plan as the version before read it, and what waits on each day."""

    def __init__(
        self, figures: "dict[str, str]", items: "list[_Item]", paydays: "list[date]",
        loans: "dict[int, Decimal]",
    ) -> None:
        """Hold the reading, and each unpaid item, those past the last saved paycheck too."""
        self.figures, self.items, self.loans = figures, items, loans
        self.paydays = paydays
        self.last = max(
            date.fromisoformat(name.rpartition("/")[2]) for name in figures
            if name.startswith("cash/") and "/paycheck-end/" in name
        )
        unpaid = [item for item in items if item.paid_on is None and self.amount(item)]
        year_saved = [item for item in unpaid if item.due > _years_on(self.last, -1)]
        later = chain.from_iterable(item.after(self.last) for item in year_saved)
        ahead = sorted([*unpaid, *later], key=attrgetter("due"))
        for loan in loans.keys() & {item.into for item in ahead}:
            paying = [item for item in ahead if item.into == loan]
            for item in paying[self._payments_left(loan):]:
                ahead.remove(item)
        self.waiting = [item for item in ahead if item.stands != item.stood]
        self.last_year = year_saved

    @property
    def today(self) -> date:
        """The day it is where the owner is; the clock stands still for a whole reading."""
        return datetime.now(_OWNERS_CLOCK).date()

    def amount(self, item: _Item, account: int | None = None) -> Decimal:
        """What *item* still moves *account*, or the one it is on: out is negative."""
        side = item.side(item.account if account is None else account)
        return Decimal(self.figures.get(f"plan/{side}/held", "0"))

    def balances(self) -> "dict[str, str]":
        """Each balance read for a day an item of its account waits on."""
        told = {}
        for name, was in self.figures.items():
            family, _, rest = name.partition("/")
            if family not in ("balance", "cash", "past"):
                continue
            account, *_, = rest.split("/")
            asked_on, day = self._days_of(name)
            here = [
                item for item in self.waiting
                if int(account) in (item.account, item.into)
                and day > asked_on and item.waits_on(day)
            ]
            if here and int(account) in self.loans:
                told[name] = self.figures[self._before(name, min(item.stood for item in here))]
            elif here:
                waits = sum(self.amount(item, int(account)) for item in here)
                told[name] = figure_text(Decimal(was) - waits)
        return told

    def _days_of(self, name: str) -> "tuple[date, date]":
        """The day a balance's figure is read as of, and the day it is the balance of."""
        family, _, *parts = name.split("/")
        if family != "past":
            return self.today, date.fromisoformat(parts[-1])
        asked_on, which = date.fromisoformat(parts[0]), parts[1]
        return asked_on, {
            "next-day": asked_on + _ONE_DAY, "today": self.today, "last-saved": self.last,
            "paycheck-end": self._paycheck_end(asked_on),
        }[which]

    def _paycheck_end(self, day: date) -> date:
        """The last day of the paycheck holding *day*."""
        later = [payday for payday in self.paydays if payday > day]
        return min(later) - _ONE_DAY if later else self.last

    @staticmethod
    def _before(name: str, due: date) -> str:
        """The name of the same loan's figure of the last open day before *due*."""
        day = due - _ONE_DAY
        while _is_closed(day):
            day -= _ONE_DAY
        parts = name.split("/")
        if parts[0] == "past":
            if parts[3] != "next-day":
                raise ValueError(f"{name} ends on a day a loan's payment waits")
            parts[2] = str(day - _ONE_DAY)
        else:
            parts[-1] = str(day)
        return "/".join(parts)

    def long_chart(self) -> "dict[str, str]":
        """The savings page and its cockpit, where a year's sample is valued on a closed day."""
        return {
            name: self._charted(self.figures[name].split(BETWEEN))
            for name in ("page/savings", "page/savings/cockpit") if name in self.figures
        }

    def _charted(self, said: "list[str]") -> str:
        """The page *said* with its last chart put right.

        The chart is five or more series of one length, a point a year: what everything comes to,
        then each band of what is owned, then what is owed.
        """
        start, length, bands = _last_chart(said)
        for point in range(1, length):
            on = self._valued_on(date(self.today.year + point - 1, 12, 31))
            here = [
                item for item in self.last_year
                if (on.month, on.day) == (item.due.month, item.due.day)
                and item.months_apart and 12 % item.months_apart == 0
            ]
            if not here or not _is_closed(on):
                continue
            waits = -sum(self.amount(item) for item in here)
            owed_at = start + bands * length + point
            owes = sum(
                self._principal(item.into, Decimal(said[owed_at]))
                for item in here if item.into in self.loans
            )
            for at, more in (
                (start + point, waits - owes), (start + length + point, waits), (owed_at, owes),
            ):
                said[at] = figure_text(Decimal(said[at]) + more)
        return BETWEEN.join(said)

    def _valued_on(self, year_end: date) -> date:
        """The last day of the paycheck holding *year_end*, two weeks apart past the last saved."""
        apart = self.paydays[-1] - self.paydays[-2]
        end = self.last
        while end < year_end:
            end += apart
        return end if year_end > self.last else self._paycheck_end(year_end)

    def _principal(self, loan: int, owed_after: Decimal) -> Decimal:
        """What of *loan*'s monthly payment pays it down, where *owed_after* is left of it.

        Owed before it is ``(after + payment) / (1 + rate / 12)``.
        """
        if not owed_after:
            return owed_after
        before = (owed_after + self._monthly_payment(loan)) / (1 + self.loans[loan] / 12)
        return before.quantize(_CENTS, rounding=ROUND_HALF_UP) - owed_after

    def _monthly_payment(self, loan: int) -> Decimal:
        """The last payment made on *loan*, less its escrow."""
        newest = max(name for name in self.figures if name.startswith(f"loan/{loan}/"))
        return sum(
            Decimal(self.figures[f"{newest.rpartition('/')[0]}/{part}"])
            for part in ("principal", "interest")
        )

    def _payments_left(self, loan: int) -> int:
        """How many more payments *loan* takes, by what is owed on it today.

        Raises:
            ValueError: Its payment does not cover a month's interest, so it is never paid off.
        """
        owed = -Decimal(self.figures[f"past/{loan}/{self.today - _ONE_DAY}/today"])
        payment, left = self._monthly_payment(loan), 0
        while owed > 0:
            interest = (owed * self.loans[loan] / 12).quantize(_CENTS, rounding=ROUND_HALF_UP)
            if interest >= payment:
                raise ValueError(f"the payment on loan {loan} never pays it off")
            owed += interest - payment
            left += 1
        return left


#: The fewest points the chart has: today, and ten year ends where nothing is owed.
_FEWEST_POINTS = 11


def _last_chart(said: "list[str]") -> "tuple[int, int, int]":
    """Where the page's last chart starts, how many points it has and how many bands are owned.

    Every point of it comes to what is owned less what is owed.

    Raises:
        ValueError: No run of amounts on the page is such a chart.
    """
    amounts = [Decimal(amount) for amount in said]
    for start in range(len(said) - 1, -1, -1):
        for length in range(_FEWEST_POINTS, (len(said) - start) // 3 + 1):
            for bands in range(1, (len(said) - start) // length - 1):
                if all(
                    amounts[start + point] == sum(
                        amounts[start + band * length + point] for band in range(1, bands + 1)
                    ) - amounts[start + (bands + 1) * length + point]
                    for point in range(length)
                ) and any(amounts[start:start + length]):
                    return start, length, bands + 1
    raise ValueError("the savings page has no chart of what is owned less what is owed")


# -- the Spending report -----------------------------------------------------------------------

def _paid_on_time(figures, items):
    """Each window's bills paid on time and late, and the days it says beside them."""
    checking = _checking(figures)
    waited = [
        item for item in items
        if item.account == checking and not item.is_income and item.paid_on is not None
        and item.due < item.paid_on <= item.taken
    ]
    told = {}
    for name in figures:
        if name.endswith(f"/{_TIMING}/avg_days_before_due"):
            window = name.removesuffix(f"/{_TIMING}/avg_days_before_due")
            here = [item for item in waited if _is_in(window.removeprefix("spending/"), item)]
            if here:
                told |= _paid_in_time(figures, window, here)
    return told | _as_it_opens("page/analytics/spending", figures, told)


def _paid_in_time(figures, window, waited):
    """What *window* and its page say once none of *waited*, bills of it, was paid late."""
    said = {
        of: figures[f"{window}/{_TIMING}/{of}"]
        for of in ("paid_late", "paid_on_time", "total_bills_paid", "avg_days_before_due")
    }
    early = _days_early(figures, window) + sum((item.paid_on - item.due).days for item in waited)
    average = (early / Decimal(said["total_bills_paid"])).quantize(_CENTS, rounding=ROUND_HALF_UP)
    told = {
        f"{window}/{_TIMING}/avg_days_before_due": figure_text(average),
        f"{window}/{_TIMING}/paid_late": str(int(said["paid_late"]) - len(waited)),
        f"{window}/{_TIMING}/paid_on_time": str(int(said["paid_on_time"]) + len(waited)),
    }
    page = window.replace("spending/", "page/analytics/spending/")
    if page in figures:
        amounts = figures[page].split(BETWEEN)
        amounts[amounts.index(_beside(said["avg_days_before_due"]))] = _beside(average)
        told[page] = BETWEEN.join(amounts)
    return told


def _is_in(window, item):
    """Whether *item* is *window*'s: due in its month or its year, or in its paycheck."""
    return window in (
        f"month-{item.due:%Y-%m}", f"year-{item.due.year}", f"paycheck-{item.payday}",
    )


def _days_early(figures, window):
    """How many days early *window*'s bills were paid, added up: a year's from its months'.

    A window says the average to the cent, which gives back the whole days of a month's bills and
    not of a year's.
    """
    kind, _, year = window.partition("/year-")
    counted = f"/{_TIMING}/total_bills_paid"
    windows = [
        name.removesuffix(counted) for name in figures
        if name.startswith(f"{kind}/month-{year}-") and name.endswith(counted)
    ] if year else [window]
    return sum(
        (Decimal(figures[f"{one}/{_TIMING}/avg_days_before_due"])
         * Decimal(figures[f"{one}/{_TIMING}/total_bills_paid"])).quantize(_DOLLARS)
        for one in windows
    )


def _beside(average):
    """The days as the page says them: to a tenth, early or late in words."""
    return figure_text(Decimal(f"{abs(Decimal(average)):.1f}"))


def _as_it_opens(page, figures, told):
    """The page with nothing chosen, which is one of its windows, as *told* has that window."""
    window = f"{page}/{figures.get(f'{page}/opens-on')}"
    return {page: told[window]} if window in told else {}


def _checking(figures):
    """The account the reports are of."""
    [account] = {
        account for name, account in figures.items()
        if name.startswith("spending/") and name.endswith("/scope/account_id")
    }
    return int(account)


# -- the calendar ------------------------------------------------------------------------------

def _calendar(told, figures, book):
    """Each month and year of the calendar, an item on the day its money moves."""
    checking = _checking(figures)
    moved = [
        item for item in [*book.items, *(one for one in book.waiting if one.stood > book.last)]
        if checking in (item.account, item.into) and item.stands != item.stood
        and item.paid_from in (None, item.account)
        and f"plan/{item.side(checking)}/counts" in figures
    ]
    pages = {}
    for name in figures:
        if name.startswith(f"{_PAGE}/month-"):
            year, month = map(int, name.removeprefix(f"{_PAGE}/month-").split("-"))
            here = [
                item for item in moved
                if (year, month) in ((item.stood.year, item.stood.month),
                                     (item.stands.year, item.stands.month))
            ]
            if here:
                pages[name] = _Month(
                    figures, told, f"cash/{checking}/each-day/", date(year, month, 1), book.today,
                )
                for item in here:
                    pages[name].move(
                        item, abs(Decimal(figures[f"plan/{item.side(checking)}/counts"])),
                        item.is_income or item.into == checking,
                    )
    said = {name: page.said() for name, page in pages.items()}
    return said | _as_it_opens(_PAGE, figures, said) | _years(figures, moved, checking, book.today)


class _Month:
    """One month's page: what it says first, each day's amounts, and its balances."""

    def __init__(self, figures, told, balance_of, first, today):
        """Take the page of the version before apart, day by day.

        Args:
            figures: The reading of the version before.
            told: The same, each day's balance as it is now.
            balance_of: What a balance of the calendar's account is called, before its day.
            first: The month's first day.
            today: The day it is.

        Raises:
            ValueError: It does not come apart in exactly one way, or a day's balance on it is
                not the account's.
        """
        self.today = today
        self.days = [
            first + timedelta(days=at)
            for at in range(calendar.monthrange(first.year, first.month)[1])
        ]
        before = [figures[f"{balance_of}{day}"] for day in self.days]
        self.balances = [told[f"{balance_of}{day}"] for day in self.days]
        said = figures[f"{_PAGE}/month-{first:%Y-%m}"].split(BETWEEN)
        head = _head_of(first, today)
        self.head, line = said[:head], said[head:head + len(before)]
        if line != before or Decimal(self.head[-1]) != min(map(Decimal, before)):
            raise ValueError(f"{first:%Y-%m} draws another line than its account's balances")
        self.low = said[head + len(before)]
        self.drawn, self.more = _taken_apart(
            said[head + len(before) + 1:], [Decimal(amount) for amount in before], first,
        )

    def move(self, item, amount, is_income):
        """Take *item*, worth *amount*, off the day it is due and put it on its money's day."""
        if item.stood in self.days:
            day = item.stood.day - 1
            if amount not in self.drawn[day]:
                raise ValueError(f"{item.plan} is not drawn on {item.stood}")
            self._count_what_is_hidden(day)
            self.drawn[day].remove(amount)
            self._count(item.stood, amount, is_income, -1)
        if item.stands in self.days:
            day = item.stands.day - 1
            self._count_what_is_hidden(day)
            self.drawn[day].insert(_place(self.drawn[day], amount, is_income), amount)
            self._count(item.stands, amount, is_income, 1)

    def _count_what_is_hidden(self, day):
        """See that what *day* counts past its third item is money out, as every one moved is.

        Raises:
            ValueError: It is not, so what it says once one moves is not known.
        """
        if not _is_money_out(self.drawn[day], self.more[day]):
            raise ValueError(f"{self.days[day]} counts more than money out")
        self.more[day] = None

    def _count(self, day, amount, is_income, sign):
        """Count *amount* in the month's money in or out: so far, or still to come."""
        at = 1 if is_income else 2
        if len(self.head) > 4 and day > self.today:
            at += 2
        self.head[at] = figure_text(Decimal(self.head[at]) + sign * amount)

    def said(self):
        """The whole page."""
        balances = [Decimal(amount) for amount in self.balances]
        self.head[-1] = figure_text(min(balances))
        self.head[-2 if len(self.head) > 4 else 0] = self.balances[-1]
        cells = []
        for amounts, more, balance in zip(self.drawn, self.more, balances, strict=True):
            cells += [_in_dollars(amount) for amount in amounts[:_DRAWN]]
            if len(amounts) > _DRAWN:
                cells.append(_in_dollars(-sum(amounts[_DRAWN:])) if more is None else more)
            cells.append(_in_dollars(balance))
        details = [figure_text(amount) for amounts in self.drawn for amount in amounts]
        return BETWEEN.join([*self.head, *self.balances, self.low, *cells, *details])


def _head_of(month, today):
    """How many amounts *month*'s page says before its line.

    Where it ends, its money in and out, and its lowest balance; for the month *today* is in,
    today's balance, in and out so far and still to come, where it ends and its lowest.
    """
    return 7 if (today.year, today.month) == (month.year, month.month) else 4


def _in_dollars(amount):
    """An amount as a day's cell says it, to the dollar."""
    return figure_text(Decimal(amount).quantize(_DOLLARS, rounding=ROUND_HALF_EVEN))


def _place(amounts, amount, is_income):
    """Where *amount* goes among a day's: money in first, and each the largest first."""
    if is_income:
        return next((at for at, one in enumerate(amounts) if one < amount), len(amounts))
    at = len(amounts)
    while at and amounts[at - 1] < amount:
        at -= 1
    return at


def _taken_apart(said, balances, month):
    """Each day's amounts to the cent, and what each day says it does not draw, or ``None``.

    The month's cells come first, then every amount in them again, to the cent.  A bill of $12.80
    and a balance of $13.49 are both 13 dollars, so where two readings part, the day with nothing
    on it is the one whose balance did not move.

    Raises:
        ValueError: There is no one way to read *said* so.
    """
    ways = list(chain.from_iterable(
        _ways(
            said[:split], [Decimal(amount) for amount in said[split:]],
            [_in_dollars(balance) for balance in balances],
        )
        for split in range(len(balances), len(said) + 1)
    ))
    if len(ways) > 1:
        ways = [
            (drawn, more) for drawn, more in ways
            if all(amounts or was == now for amounts, was, now in zip(
                drawn[1:], balances[:-1], balances[1:], strict=True,
            ))
        ]
    if len(ways) != 1:
        raise ValueError(f"the calendar of {month:%Y-%m} can be read {len(ways)} ways, not one")
    [(drawn, more)] = ways
    return drawn, more


def _is_money_out(amounts, more):
    """Whether what a day says it does not draw is its amounts past the third, all going out."""
    return more is None or more == _in_dollars(-sum(amounts[_DRAWN:]))


def _ways(cells, details, balances):
    """Yield each way *cells* draw all of *details* on the days that end at *balances*.

    A day's cell says its first three amounts to the dollar, what the rest come to where there
    are more, and its balance.
    """
    if not balances:
        if not cells and not details:
            yield [], []
        return
    for count in range(len(details) + 1):
        shown = min(count, _DRAWN)
        after = shown + (count > _DRAWN)
        if after >= len(cells) or cells[:shown] != [
            _in_dollars(amount) for amount in details[:shown]
        ]:
            return
        if cells[after] == balances[0]:
            for drawn, more in _ways(cells[after + 1:], details[count:], balances[1:]):
                yield (
                    [details[:count], *drawn],
                    [cells[after - 1] if count > _DRAWN else None, *more],
                )


def _years(figures, moved, checking, today):
    """Each year's page, where an item due in one month moves its money in the next.

    It says each month's money in, out and what that leaves, to the dollar, then the year's three.
    """
    across = [
        (day, 0 if item.is_income or item.into == checking else 1,
         sign * abs(Decimal(figures[f"plan/{item.side(checking)}/counts"])))
        for item in moved
        if (item.stood.year, item.stood.month) != (item.stands.year, item.stands.month)
        for day, sign in ((item.stood, -1), (item.stands, 1))
    ]
    told = {}
    for year in {day.year for day, _, _ in across}:
        name = f"{_PAGE}/year-{year}"
        if name in figures:
            told[name] = _year(
                figures[name].split(BETWEEN), [one for one in across if one[0].year == year],
                lambda month: _in_and_out(figures, checking, month, today),
            )
    return told


def _year(said, across, in_and_out):
    """The year's page *said* with *across* counted: each a day, 0 for in or 1 for out, and money.

    *in_and_out* gives the money in and out of the month a day begins.
    """
    months = {}
    for day, way, more in across:
        months.setdefault(day.month, in_and_out(day.replace(day=1)))[way] += more
        said[_MONTHS + way] = figure_text(Decimal(said[_MONTHS + way]) + more)
    for month, (came, went) in months.items():
        said[3 * month - 3:3 * month] = map(_in_dollars, (came, went, came - went))
    said[-1] = figure_text(Decimal(said[_MONTHS]) - Decimal(said[_MONTHS + 1]))
    return BETWEEN.join(said)


def _in_and_out(figures, checking, month, today):
    """The money in and out of *month* to the cent, which its year's page says to the dollar.

    Its own page says both.  A month past those has none: it takes in what another that says the
    same dollars does, and the rest of what its balance moves by went out.

    Raises:
        ValueError: No other month says the same dollars, or two of them mean different cents.
    """
    heads = {}
    for name in figures:
        if name.startswith(f"{_PAGE}/month-"):
            first = date.fromisoformat(f"{name[-7:]}-01")
            head = _head_of(first, today)
            # Money in, then out, and again for what is still to come in the month today is in.
            moves = [Decimal(one) for one in figures[name].split(BETWEEN)[1:3 if head == 4 else 5]]
            heads[first] = [sum(moves[::2]), sum(moves[1::2])]
    if month in heads:
        return heads[month]
    dollars = figures[f"{_PAGE}/year-{month.year}"].split(BETWEEN)[3 * month.month - 3]
    [came] = {came for came, _ in heads.values() if _in_dollars(came) == dollars}
    last = month.replace(day=calendar.monthrange(month.year, month.month)[1])
    before, after = (
        Decimal(figures[f"cash/{checking}/each-day/{day}"]) for day in (month - _ONE_DAY, last)
    )
    return [came, came - (after - before)]


# -- the dashboard -----------------------------------------------------------------------------

def _day_strip(figures, street):
    """The dashboard, whose strip draws the bills of the paycheck today is in, by day and name.

    Args:
        figures: The reading of the version before.
        street: Those bills: each one's plan, name, the day it is due and the day its money moves.

    Raises:
        ValueError: The strip is not on the page once, so where it stands is not known.
    """
    bills = [
        (taken, due, called, _drawn_on_the_strip(figures, plan))
        for plan, called, due, taken in street
    ]
    drew, draws = (
        list(chain.from_iterable(amounts for *_, amounts in sorted(bills, key=order)))
        for order in (itemgetter(1, 2), itemgetter(0, 1, 2))
    )
    if drew == draws:
        return {}
    told = {}
    for page in ("page/dashboard", "page/dashboard/pulse"):
        said = figures[page].split(BETWEEN)
        stands = [at for at in range(len(said)) if said[at:at + len(drew)] == drew]
        if len(stands) != 1:
            raise ValueError(f"the day strip stands on {page} {len(stands)} times, not once")
        [at] = stands
        told[page] = BETWEEN.join([*said[:at], *draws, *said[at + len(drew):]])
    return told


def _drawn_on_the_strip(figures, plan):
    """The amounts the strip says of a bill: what was spent of it, if anything, and its plan.

    None where there is nothing to pay, since it is not drawn then.
    """
    spent, planned = (figures.get(f"plan/{plan}/{of}", "0") for of in ("spent", "budgeted"))
    amounts = [spent, planned] if Decimal(spent) else [planned]
    return amounts if any(map(Decimal, amounts)) else []
