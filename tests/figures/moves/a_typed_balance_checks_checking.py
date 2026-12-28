"""step#1226: a balance typed for checking moves no money, and the pages say how it compares.

**Ruling#5020.**  On an account whose records are its balance, checking and savings whose interest
is not estimated, a typed balance is a check.  Until now it reset the account's balance to itself,
so every day from it to the next one stood off what the records come to by the same amount: what
was typed, less the opening and the records it holds.  Each such day moves back by that amount,
and with it every figure read off the day:

* the account's balance and recorded cash, a paycheck's end among them, asked from today or from
  any day before;
* the ledger, which books the opening alone, and each balance sheet;
* the comparison with the bank, whose "corrected" column is of nothing now;
* every page that says such a day: the grid, the calendar, the balance sheet, the account's own
  page and the history on the net worth chart.

**What the pages say of a check.**  By **ruling#7035** the figure the grid opens with, and the box
the editor opens on, are what the bank should show today: the records, less what was spent that the
bank has not posted.  By **ruling#7032** the grid, the dashboard and the account's page say how far
off the last check came out, the account's page compares it line by line, the list of balances
typed drops its records and correction columns, and the comparison with the bank its corrected
column.
What the last balance typed is compared with is step#1226's Decision: the opening and the records
by its day, less what was spent or paid by then that the bank had not posted.  What was entered
later that day counts, in order, until the two agree.

No plan, purchase, bill, card, loan or income figure moves, and none on an account of another kind.

Everything here is worked out from the records of the version before: the opening, the balances
typed and the money recorded by the bank's day.

Not stated here, so a run on a dump holding one fails: a balance typed for a day before the
account's books opened; an account no balance was ever typed for; money said to be out of a
balance, or not yet out of it, on a day the bank does not date it; a checked account that is a
debt or is archived; and **a last balance typed that the opening and what the bank had posted by
its day do not come to**, whether for a record that is missing or a purchase still to post.
That difference moves what the account holds today, for its owner to see before it does.
"""

from bisect import bisect_right
from datetime import date, timedelta
from decimal import Decimal
from itertools import accumulate
from typing import NamedTuple
from zoneinfo import ZoneInfo

from tests.figures.names import figure_text, figures_text
from tests.figures.readings import last_day_read

#: Each account a typed balance only checks: one whose kind estimates nothing and is no card.
_CHECKED = """
SELECT a.id, o.opened_on, o.opening_equity FROM budget.accounts a
JOIN ref.account_types k ON k.id = a.account_type_id AND NOT (
    k.has_amortization OR k.has_interest OR k.has_appreciation OR k.has_parameters
    OR k.has_revolving_credit)
CROSS JOIN LATERAL (
    SELECT coalesce(n.opened_on, h.observed_on) AS opened_on,
           coalesce(n.opening_equity, h.anchor_balance) AS opening_equity
    FROM budget.account_openings n
    LEFT JOIN budget.account_anchor_history h ON h.id = n.balance_id
    WHERE n.account_id = a.id ORDER BY n.id DESC LIMIT 1
) o
"""
#: The balances its owner typed, in order: a bank file's own, which names its import, is none.
_TYPED = """
SELECT id, observed_on, anchor_balance, created_at FROM budget.account_anchor_history
WHERE account_id = %(account)s AND statement_import_id IS NULL
ORDER BY observed_on, created_at, id
"""
#: The money recorded on it: the day its bank took it, if it has; the typed balance it is known
#: not to be in, if any; what it moves the account by; the day a purchase was made; the balance it
#: was ticked as in; and when it was entered.
_MOVED = """
SELECT e.settled_on, e.after_balance_id, coalesce(e.amount, x.settled_figure) * CASE
    WHEN e.income_transfer_id IS NOT NULL OR k.name = 'Income' THEN 1 ELSE -1 END,
    CASE WHEN NOT e.covers_settlement THEN e.purchased_on END, e.reconciled_by_id, e.created_at
FROM budget.transaction_entries e
LEFT JOIN budget.transactions t ON t.id = e.transaction_id
LEFT JOIN ref.transaction_types k ON k.id = t.transaction_type_id
LEFT JOIN budget.transfers x ON x.id = coalesce(e.expense_transfer_id, e.income_transfer_id)
JOIN budget.scenarios s ON s.id = coalesce(t.scenario_id, x.scenario_id) AND s.is_baseline
WHERE e.account_id = %(account)s AND NOT coalesce(t.is_deleted, x.is_deleted)
ORDER BY e.created_at, e.id
"""
#: Whether a file imported since the last balance was typed covers its day: that answers it.
_ANSWERED = """
SELECT EXISTS (
    SELECT FROM budget.statement_imports i
    WHERE i.account_id = %(account)s AND i.created_at > %(typed_at)s
    AND %(day)s BETWEEN i.declared_start AND i.declared_end AND NOT EXISTS (
        SELECT FROM budget.coverage_withdrawals w
        WHERE w.import_id = i.id AND w.uncovered_on = %(day)s
    )
)
"""
#: The account the grid, the dashboard and the calendar open on, and how many paychecks the grid
#: draws.
_OPENS_ON = """
SELECT default_grid_account_id, grid_default_periods FROM auth.user_settings
WHERE default_grid_account_id IS NOT NULL
"""
_ZERO, _ONE_DAY = Decimal(0), timedelta(days=1)
_NOTHING, _NO_AMOUNT = "0.00", "no amount"
#: The app's days are its owner's.
_OWNERS_CLOCK = ZoneInfo("America/New_York")


class _Money(NamedTuple):
    """One record of money on an account, the columns of :data:`_MOVED` in order."""

    bank_day: "date | None"
    not_in: "int | None"
    amount: Decimal
    bought_on: "date | None"
    ticked_in: "int | None"
    entered_at: object

    @property
    def left_him_on(self):
        """The day it was spent or paid: a payment is entered no earlier than it is made."""
        if self.bought_on is not None:
            return self.bought_on
        return min(self.bank_day, self.entered_at.astimezone(_OWNERS_CLOCK).date())


class _LastCheck(NamedTuple):
    """The last balance typed, beside what the records say it could hold.

    Attributes:
        typed: The balance.
        records: What it is compared with.
        not_posted: What was taken off to say so, an amount spent.
        answered: Whether a file imported since covers its day.
    """

    typed: Decimal
    records: Decimal
    not_posted: Decimal
    answered: bool

    @property
    def difference(self):
        """What was typed less what the records come to."""
        return self.typed - self.records

    @property
    def apart(self):
        """How far off the check came out, where it did and no file has answered it since."""
        return [abs(self.difference)] if self.difference and not self.answered else []


class _Checked(NamedTuple):
    """One account a typed balance only checks.

    Attributes:
        id: The account.
        opened_on: The day its books opened.
        opening: What they opened with.
        typed_for: The days a balance was typed for, first to last, each once.
        moves: What every day from each of them to the next moves by.
        money: Every record of money on it, in the order entered.
        last: How the last balance typed compares.
    """

    id: int
    opened_on: date
    opening: Decimal
    typed_for: "list[date]"
    moves: "list[Decimal]"
    money: "list[_Money]"
    last: _LastCheck

    def moved(self, day):
        """Return what the account's balance at the close of *day* moves by."""
        since = bisect_right(self.typed_for, day)
        return self.moves[since - 1] if since else _ZERO


def expected(figures, records):
    """Return *figures* with every checked account's days on its records."""
    becomes, saved = dict(figures), _saved(figures)
    accounts = _checked(records)
    for account in accounts:
        _its_balances(becomes, figures, account, saved)
        _its_ledger(becomes, figures, account)
        _its_bank(becomes, figures, account)
    # A page is redrawn from figures that have all moved.
    opens_on = dict(records.execute(_OPENS_ON).fetchall())
    for account in accounts:
        _its_pages(becomes, figures, account, opens_on.get(account.id))
    _sheet_pages(becomes, figures, accounts)
    _net_worth_pages(becomes, figures, accounts, saved)
    return becomes


def _checked(records):
    """Return each account a typed balance only checks, with what its days move by."""
    accounts = []
    for account, opened_on, opening in records.execute(_CHECKED).fetchall():
        typed = records.execute(_TYPED, {"account": account}).fetchall()
        money = [_Money(*row) for row in records.execute(_MOVED, {"account": account})]
        order = {balance: at for at, (balance, *_) in enumerate(typed)}
        # The last balance typed for a day is the one its close read.
        moves, held = {}, []
        for at, (_, day, balance, _) in enumerate(typed):
            held = [
                each for each in money if each.bank_day is not None and each.bank_day <= day
                and (each.not_in is None or order[each.not_in] < at)
            ]
            moves[day] = opening + _total(held) - balance
        _, day, _, typed_at = typed[-1]
        (answered,), = records.execute(
            _ANSWERED, {"account": account, "day": day, "typed_at": typed_at},
        )
        accounts.append(_Checked(
            account, opened_on, opening, list(moves), list(moves.values()), money,
            _last_check(typed[-1], opening, held, _not_posted(money, day), answered),
        ))
    return accounts


def _total(money):
    """Return what *money* moves its account by."""
    return sum((each.amount for each in money), _ZERO)


def _not_posted(money, day):
    """Return what had been spent or paid by *day* that the bank had not posted by then."""
    return [
        each for each in money
        if each.amount < 0 and (each.bank_day is None or each.bank_day > day)
        and each.left_him_on <= day
    ]


def _last_check(typed, opening, held, waiting, answered):
    """Return how *typed*, the last balance, compares with *opening*, *held* and *waiting*.

    What was entered for its day after it was typed counts, in order, until the two agree; the
    rest came later, so the balance could not hold it.
    """
    balance, day, holds, typed_at = typed
    since = []
    if typed_at.astimezone(_OWNERS_CLOCK).date() == day:
        since = sorted((
            each for each in [*held, *waiting]
            if each.entered_at > typed_at and each.left_him_on == day
            and each.ticked_in != balance
        ), key=lambda each: each.entered_at)
    before = opening + _total(held) + _total(waiting) - _total(since)
    so_far = list(accumulate((each.amount for each in since), initial=before))
    later = since[so_far.index(holds):] if holds in so_far else []
    return _LastCheck(
        holds, so_far[-1] - _total(later),
        -_total(each for each in waiting if each not in later), answered,
    )


def _add(becomes, name, by):
    """Move the amount *name* by *by*, where there is one: a figure not known stays so."""
    if becomes.get(name, "None") != "None":
        becomes[name] = figure_text(Decimal(becomes[name]) + by)


# ── The balance on each day ─────────────────────────────────────────


def _saved(figures):
    """Return the last day of each saved paycheck by its payday, first to last."""
    named = [name.split("/") for name in figures]
    paydays = {parts[2] for parts in named if parts[0] == "paycheck"}
    ends = {parts[3] for parts in named if parts[0] == "cash" and parts[2] == "paycheck-end"}
    return dict(zip(sorted(paydays), sorted(ends), strict=True))


def _its_balances(becomes, figures, account, saved):
    """Move every balance and every recorded close of *account* by its own day's amount."""
    today, last = last_day_read(figures).isoformat(), max(saved.values())
    for name in figures:
        family, *parts = name.split("/")
        if family not in ("balance", "cash", "past", "paycheck") or parts[0] != str(account.id):
            continue
        if family == "paycheck":
            payday, total = parts[1:]
            if total == "balance":
                _add(becomes, name, account.moved(date.fromisoformat(saved[payday])))
            elif total == "book_vs_bank":
                becomes[name] = _NOTHING
            continue
        if family == "past":
            day, which = parts[1:]
            on = {
                "next-day": (date.fromisoformat(day) + _ONE_DAY).isoformat(),
                "paycheck-end": min(end for end in saved.values() if end >= day),
                "today": today, "last-saved": last,
            }[which]
        else:
            on = parts[-1]
        _add(becomes, name, account.moved(date.fromisoformat(on)))


# ── The ledger, and the balance sheet read off it ───────────────────


def _its_ledger(becomes, figures, account):
    """Leave *account*'s opening alone on the ledger, and move each balance sheet with it."""
    books, equity = f"linked-Asset-{account.id}", f"anchor_equity-Equity-{account.id}"
    for name in figures:
        family, *parts = name.split("/")
        if family == "line" and parts[0] in (books, equity) and parts[2] == "no-paycheck":
            del becomes[name]
    if account.opening:
        for booked_on, amount in ((books, account.opening), (equity, -account.opening)):
            becomes[f"line/{booked_on}/{account.opened_on}/no-paycheck"] = figure_text(amount)
    for day in {name.split("/")[1] for name in figures if name.startswith("sheet/")}:
        by = account.moved(date.fromisoformat(day))
        if by:
            for figure in (
                f"assets/{books}", "assets/total", f"equity/{equity}", "equity/total",
                "tie_out/assets", "tie_out/liabilities_plus_equity",
            ):
                _add(becomes, f"sheet/{day}/{figure}", by)


# ── The comparison with the bank ────────────────────────────────────


def _its_bank(becomes, figures, account):
    """Set the records beside the bank's on each day of *account*, with nothing corrected."""
    its = f"bank/{account.id}/"
    days = sorted({
        name.split("/")[2] for name in figures
        if name.startswith(its) and not name.startswith(f"{its}in-all/")
    })
    if not days:
        return
    for day in days:
        for figure in ("app_balance", "gap", "off_by"):
            _add(becomes, f"{its}{day}/{figure}", account.moved(date.fromisoformat(day)))
        if becomes[f"{its}{day}/asserted"] != "None":
            becomes[f"{its}{day}/asserted"] = _NOTHING
    becomes[f"{its}in-all/asserted_total"] = _NOTHING
    becomes[f"{its}in-all/asserted_gross"] = _NOTHING
    through = max(day for day in days if figures[f"{its}{day}/bank_lines"] != "None")
    becomes[f"{its}in-all/standing_gap"] = becomes[f"{its}{through}/off_by"]
    becomes[f"{its}in-all/constant_offset"] = _constant(becomes, its, [
        day for day in days
        if day <= through and figures[f"{its}{day}/app_balance"] != "None"
    ])


def _constant(becomes, its, days):
    """Return how far apart the two stand on every one of *days*, or ``None`` where that moves.

    ``None`` too where no money moved after the first of them, which shows nothing.
    """
    moved = any(
        becomes[f"{its}{day}/{figure}"] not in ("None", _NOTHING)
        for day in days[1:] for figure in ("bank_lines", "recorded")
    )
    apart = {becomes[f"{its}{day}/off_by"] for day in days}
    return apart.pop() if moved and len(apart) == 1 else "None"


# ── The pages ───────────────────────────────────────────────────────


def _amounts(said):
    """Return the amounts of one page's figure, in order."""
    return [] if said == _NO_AMOUNT else [Decimal(amount) for amount in said.split(", ")]


def _said(amounts):
    """Return *amounts* as a page's figure."""
    return figures_text(amounts) or _NO_AMOUNT


def _whole(amounts):
    """Return *amounts* as a page writes them where it leaves out the cents."""
    return [Decimal(f"{amount:.0f}") for amount in amounts]


def _replaced(said, blocks):
    """Return *said* with each ``(old, new)`` of *blocks*, in page order, put in.

    Raises:
        ValueError: The page does not say a block where one should come, so what it would say
            cannot be told.
    """
    becomes, at = [], 0
    for old, new in blocks:
        start = next((
            start for start in range(at, len(said) - len(old) + 1)
            if said[start:start + len(old)] == old
        ), None)
        if start is None:
            raise ValueError(f"the page does not say {old} after its first {at} amounts")
        becomes += [*said[at:start], *new]
        at = start + len(old)
    return [*becomes, *said[at:]]


def _its_pages(becomes, figures, account, paychecks):
    """Say on every page of *account*, and those that open on it, what its days become.

    *paychecks* is how many the grid draws as it opens, or None where it opens on another account.
    """
    cell = _checked_cell(becomes, account, last_day_read(figures))
    _its_own_pages(becomes, figures, account, cell)
    _its_agreement_page(becomes, figures, account)

    every = _paydays(figures, account)
    coming = every[bisect_right(every, last_day_read(figures).isoformat()) - 1:]
    _its_grid(becomes, figures, account, f"page/grid/on-{account.id}", (cell, every, coming))
    _its_rows(becomes, figures, account, f"page/grid/balance-row/on-{account.id}", every)
    if paychecks is None:
        return
    _its_grid(becomes, figures, account, "page/grid", (cell, coming[:paychecks], coming))
    _its_rows(becomes, figures, account, "page/grid/balance-row", coming)
    for payday in every:
        name = f"page/grid/this-period-summary/paycheck-{payday}"
        becomes[name] = _said(_replaced(_amounts(figures[name]), [
            [_summary(each, account, payday, [payday]) for each in (figures, becomes)]]))
    _its_calendar(becomes, figures, account)
    for name in ("page/dashboard", "page/dashboard/pulse"):
        hero, *rest = _amounts(becomes[name])
        becomes[name] = _said([hero, *account.last.apart, *rest])


def _checked_cell(becomes, account, today):
    """Return what the grid's head says: what the bank should show, twice, then the last check.

    How far off that came out, where it did, and what is not posted, where anything is.
    """
    waiting = -_total(_not_posted(account.money, today))
    shows = Decimal(becomes[f"cash/{account.id}/each-day/{today}"]) - waiting
    return [shows, shows, *account.last.apart, *([waiting] if waiting else [])]


def _its_own_pages(becomes, figures, account, cell):
    """Say on *account*'s own pages what the head of its grid does, *cell*, and its last check.

    Its balance is followed by the check, its chart holds its days, and its cards come after:
    the items to tick, the last balance typed, and every one typed with what the books opened at.
    """
    shows, _, *check = cell
    last, page = account.last, f"page/accounts/{account.id}"
    becomes[f"{page}/anchor-display"] = _said(cell)
    becomes[f"{page}/anchor-form"] = _said([shows])
    becomes[f"{page}/anchor-difference/typed-0.00"] = _said(
        [shows, _ZERO, -shows, *check[len(last.apart):]])
    becomes[f"{page}/outstanding-difference"] = _said([] if last.answered else [
        last.typed, account.opening, last.records, *([last.not_posted] if last.not_posted else []),
        last.difference,
    ])
    typed = _amounts(figures[f"{page}/balance-history"])
    becomes[f"{page}/balance-history"] = _said([*typed[:-1:3], typed[-1]])

    band = _amounts(figures[f"{page}/details/band"])
    chart = [_column(each, account, "balance") for each in (figures, becomes)]
    becomes[f"{page}/details/band"] = _said([*band[:3], *check, *_replaced(band[3:], [chart])])
    becomes[f"{page}/details"] = _said(_replaced(_amounts(figures[f"{page}/details"]), [
        [_amounts(each[f"{page}/{part}"]) for each in (figures, becomes)]
        for part in ("details/band", "reconcile", "outstanding-difference", "balance-history")
    ]))


# ── The grid ────────────────────────────────────────────────────────


def _paydays(figures, account):
    """Return *account*'s saved paydays, first to last."""
    its = f"paycheck/{account.id}/"
    return sorted({name.split("/")[2] for name in figures if name.startswith(its)})


def _column(figures, account, total, paydays=None):
    """Return *account*'s *total* of each of *paydays*, or of every saved paycheck."""
    return [
        Decimal(figures[f"paycheck/{account.id}/{payday}/{total}"])
        for payday in paydays or _paydays(figures, account)
    ]


def _explained(figures, account, paydays):
    """Return the rows between the net and the balance that any of *paydays* fills."""
    rows = [
        _column(figures, account, total, paydays) for total in ("period_timing", "book_vs_bank")
    ]
    return [_whole(row) for row in rows if any(row)]


def _rows(figures, account, paydays):
    """Return the grid's last rows over *paydays*: what explains the balance, then the balance."""
    explained = _explained(figures, account, paydays)
    return [
        *(amount for row in explained for amount in row),
        *_whole(_column(figures, account, "balance", paydays)),
    ]


def _summary(figures, account, payday, beside):
    """Return what the phone says of one paycheck: its net, what explains it and its balance.

    *beside* is the paychecks drawn with it: a row any of them fills is drawn on each.
    """
    return [
        *_whole(_column(figures, account, "net", [payday])),
        *(row[beside.index(payday)] for row in _explained(figures, account, beside)),
        *_column(figures, account, "balance", [payday]),
    ]


def _its_rows(becomes, figures, account, name, paydays):
    """Draw the grid's last rows, asked for alone, over as many of *paydays* as they were."""
    said = _amounts(figures[name])
    drawn = next(
        paydays[:count] for count in range(len(paydays), 0, -1)
        if _rows(figures, account, paydays[:count]) == said
    )
    becomes[name] = _said(_rows(becomes, account, drawn))


def _its_grid(becomes, figures, account, name, drawn):
    """Draw *account*'s grid: *drawn* is its head, its paydays, and those from today's paycheck.

    After the table comes the phone's: the first paycheck drawn, then a plan of those to come.
    """
    cell, paydays, coming = drawn
    both, said = (figures, becomes), _amounts(figures[name])[2:]
    table = [
        [_rows(each, account, paydays) for each in both],
        [_summary(each, account, paydays[0], paydays[:1]) for each in both],
    ]
    planned = coming[:_planned_on(said, figures, account, (table, coming))]
    becomes[name] = _said([*cell, *_replaced(said, [
        *table, *([_summary(each, account, payday, planned) for each in both]
                  for payday in planned),
    ])])


def _planned_on(said, figures, account, drawn):
    """Return how many paychecks the phone's plan on the page *said* is of.

    *drawn* is the blocks before the plan, and the paydays it could reach.
    """
    table, coming = drawn
    for count in range(len(coming), 0, -1):
        heads = [_summary(figures, account, payday, coming[:count]) for payday in coming[:count]]
        try:
            _replaced(said, [*table, *([head, head] for head in heads)])
        except ValueError:
            continue
        return count
    raise ValueError("the page's plan is of no paycheck")


# ── The calendar, the balance sheets and the net worth chart ────────


def _its_calendar(becomes, figures, account):
    """Draw *account*'s closes on each month of the calendar: its chart, then its days."""
    months, this_month = "page/analytics/calendar/month-", f"{last_day_read(figures):%Y-%m}"
    for name in figures:
        if name != "page/analytics/calendar" and not name.startswith(months):
            continue
        month = name.removeprefix(months) if name.startswith(months) else this_month
        old, new = (_month(each, account, month) for each in (figures, becomes))
        if old == new:
            continue
        said = _amounts(figures[name])
        # A month gone by is headed by its last close.  Its lowest stands just before the chart.
        ends = [old[-1:], new[-1:]] if month < this_month else [[], []]
        becomes[name] = _said(_replaced(said, [
            ends, [[min(old), *old], [min(new), *new]],
            *([_whole([was]), _whole([now])] for was, now in zip(old, new, strict=True)),
        ]))


def _month(figures, account, month):
    """Return *account*'s close on each day of *month*, ``2026-12``."""
    its = f"cash/{account.id}/each-day/{month}-"
    return [Decimal(figures[name]) for name in sorted(figures) if name.startswith(its)]


def _sheet_pages(becomes, figures, accounts):
    """Move *accounts* on each page of a balance sheet: their lines, their openings', the totals.

    The page says the three totals, then each side's lines, with that side's total after them.
    """
    page = "page/analytics/balance-sheet/"
    for name in figures:
        if not name.startswith(page) or name.endswith("/opens-on"):
            continue
        day = date.fromisoformat(name.removeprefix(page))
        moved = [account.id for account in accounts if account.moved(day)]
        parts = [
            "assets/total", "liabilities/total", "equity/total",
            *(f"assets/linked-Asset-{account}" for account in moved),
            "assets/total", "liabilities/total",
            *(f"equity/anchor_equity-Equity-{account}" for account in moved),
            "equity/total",
        ]
        if moved:
            becomes[name] = _said(_replaced(_amounts(figures[name]), [
                [[Decimal(each[f"sheet/{day}/{part}"])] for each in (figures, becomes)]
                for part in parts
            ]))


def _net_worth_pages(becomes, figures, accounts, saved):
    """Move the paychecks gone by on the net worth chart, on the line and the band of the assets.

    The page says today's four totals, then the chart: the line, then a band of each kind, each
    of the paychecks before today's and every one from it on.
    """
    today = last_day_read(figures).isoformat()
    paydays = sorted(saved)
    current = bisect_right(paydays, today) - 1
    for name in ("page/savings", "page/savings/cockpit"):
        said = _amounts(figures[name])
        before = said[4:].index(said[0])
        points = len(paydays) - current + before
        for at, payday in enumerate(paydays[current - before:current]):
            by = sum(account.moved(date.fromisoformat(saved[payday])) for account in accounts)
            said[4 + at] += by
            said[4 + points + at] += by
        becomes[name] = _said(said)


# ── The page that compares the records with the bank ────────────────


def _its_agreement_page(becomes, figures, account):
    """Draw *account*'s days beside its bank's with nothing corrected.

    The page says how far each side ran ahead, what the balances typed corrected in all and
    whatever they did, how far apart the two stand and what the bank stated, then its days.
    """
    name = f"page/accounts/{account.id}/statements/agreement"
    said = _amounts(figures[name])
    if not said:
        return
    its = f"bank/{account.id}/in-all/"
    corrected = [
        Decimal(figures[f"{its}{figure}"]) for figure in ("asserted_total", "asserted_gross")
    ]
    apart = [_known(each, its, "standing_gap") for each in (figures, becomes)]
    constant = [
        [amount for amount in _known(each, its, "constant_offset") if amount]
        for each in (figures, becomes)
    ]
    days = [_compared_days(each, account) for each in (figures, becomes)]
    becomes[name] = _said(_replaced(said, [
        [[*corrected, *apart[0]], apart[1]], [[*constant[0], *days[0]], [*constant[1], *days[1]]],
    ]))


def _known(figures, its, name):
    """Return the amount *name* of *its* figures, or nothing where it is not known."""
    return [Decimal(figures[f"{its}{name}"])] if figures[f"{its}{name}"] != "None" else []


def _compared_days(figures, account):
    """Return what the page says of each day *account* is compared on, first to last.

    A day before the books opened says the bank's side alone, and an amount of nothing is left
    out but for the bank's lines, what was recorded and how far apart the balances are.
    """
    its = f"bank/{account.id}/"
    said = []
    for day in sorted({
        name.split("/")[2] for name in figures if name.startswith(its) and "/in-all/" not in name
    }):
        known = {
            name: _known(figures, f"{its}{day}/", name) for name in (
                "bank_lines", "recorded", "waiting", "early", "caught_up", "residue", "asserted",
                "bank_balance", "app_balance", "gap", "waiting_through",
            )
        }
        for name in ("waiting", "early", "caught_up", "residue", "asserted", "waiting_through"):
            known[name] = [amount for amount in known[name] if amount]
        said += [amount for amounts in known.values() for amount in amounts]
    return said
