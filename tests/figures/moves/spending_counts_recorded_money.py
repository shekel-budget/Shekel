"""step#6232: the Spending page counts the money recorded, and Remaining takes off a payment.

No balance, grid cell, paycheck total, ledger line or carried amount moves.  Four things Josh ruled
to change on 2026-12-24 do:

1. **Where the money went** (**ruling#6876**): every total, average, category and change counts
   what is recorded under a plan, paid or not, in the window its plan is filed in, by its due date
   or else its payday.  An open envelope's purchases count as they are made.  Estimate Surprises is
   of closed plans alone, as it was, so it does not move.
2. **A category is listed only where money was recorded** (**ruling#6879**), and is new where the
   window before recorded none.  A plan closed at $0.00 lists nothing; a purchase and its whole
   refund list a category at $0.00.
3. **Bills on time counts only what holds a payment** (**ruling#6877**), by that payment's day.  An
   envelope closed from its purchases is not timed.
4. **Remaining, under a plan's purchases, is what was planned less all that is recorded**
   (**ruling#6878**).  It moves for a plan that holds a payment, which it did not take off: an
   envelope closed on one, in its own list and on a companion's page of its paycheck, and a bill,
   whose list no screen draws but its address answers.

The report's word that it reads settled money alone, ``scope/settled_only``, is gone.

Every figure of the first three is worked out here from the records, whole, and not from what the
earlier version said of it.  What is spending is as it was: an expense of the account the page is
of, or of an active card, and a transfer out of either that pays no card (ruling#2926).

Not stated here, so a run on a dump holding one fails on that page: an envelope closed on one
payment in the first paycheck the grid is read from, whose phone list draws it, or in the paycheck
a companion's page opens on.
"""

from collections import defaultdict
from decimal import ROUND_HALF_UP, Decimal
from typing import NamedTuple

from tests.figures.names import figure_text, figures_text, owners_words, plan_name

#: Every expense that money is recorded for: its payday, its due date, its category and the names
#: of that, what was recorded, and the day of its payment.  A card's payment is no expense.
_RECORDED = """
WITH held AS (
    SELECT a.id, a.id = %(account)s AS shown FROM budget.accounts a
    JOIN ref.account_types k ON k.id = a.account_type_id
    WHERE a.id = %(account)s OR k.has_revolving_credit AND a.is_active AND a.user_id = (
        SELECT user_id FROM budget.accounts WHERE id = %(account)s
    )
), item AS (
    SELECT t.pay_period_id, t.scenario_id, t.due_date, t.category_id, sum(e.amount) AS spent,
        max(e.settled_on) FILTER (WHERE e.covers_settlement) AS paid_on
    FROM budget.transactions t
    JOIN held ON held.id = t.account_id
    JOIN ref.transaction_types k ON k.id = t.transaction_type_id AND k.name = 'Expense'
    JOIN budget.transaction_entries e ON e.transaction_id = t.id
    WHERE NOT t.is_deleted GROUP BY t.id
    UNION ALL
    SELECT x.pay_period_id, x.scenario_id, x.due_date, x.category_id, x.settled_figure,
        e.settled_on
    FROM budget.transfers x
    JOIN held ON held.id = x.from_account_id
    JOIN budget.accounts receiver ON receiver.id = x.to_account_id
    JOIN ref.account_types k ON k.id = receiver.account_type_id AND NOT k.has_revolving_credit
    JOIN budget.transaction_entries e ON e.expense_transfer_id = x.id
    WHERE NOT x.is_deleted AND receiver.id <> %(account)s
)
SELECT p.start_date, item.due_date, coalesce(c.id, 0), coalesce(c.group_name, 'Uncategorized'),
    coalesce(c.item_name, 'Uncategorized'), item.spent, item.paid_on
FROM item
JOIN budget.scenarios s ON s.id = item.scenario_id AND s.is_baseline
JOIN budget.pay_periods p ON p.id = item.pay_period_id
LEFT JOIN budget.categories c ON c.id = item.category_id
"""
#: Each plan that holds a payment, and so no purchase: what was paid, its payday, and whether it is
#: an envelope.
_PAID = """
SELECT t.id, e.amount, p.start_date, a.is_pooled FROM budget.transactions t
JOIN budget.transaction_entries e ON e.transaction_id = t.id AND e.covers_settlement
JOIN budget.pay_periods p ON p.id = t.pay_period_id
JOIN budget.transaction_templates d ON d.id = t.template_id
JOIN ref.leftover_answers a ON a.id = d.leftover_answer_id
WHERE NOT t.is_deleted
"""
_ZERO, _CENT = Decimal(0), Decimal("0.01")
_PAGE = "page/analytics/spending"
#: How many windows before the chosen one the average is of.
_AVERAGED = 6
#: How much of its track the widest bar of a change fills, in percent.
_HALF_A_TRACK = 50


class _Item(NamedTuple):
    """One expense money is recorded for, the columns of :data:`_RECORDED` in order."""

    payday: object
    due: object
    category: int
    group: str
    name: str
    spent: Decimal
    paid_on: object


class _Row(NamedTuple):
    """One category, or one group of them, over a window: its words, now and the window before.

    Each amount is None where no money was recorded in that window.
    """

    group: str
    name: str
    now: "Decimal | None"
    before: "Decimal | None"

    @property
    def amount(self):
        """What was spent now."""
        return self.now or _ZERO

    @property
    def delta(self):
        """How much more was spent now than in the window before."""
        return self.amount - (self.before or _ZERO)


class _Report(NamedTuple):
    """One window's report, but its scope and its surprises.

    Attributes:
        totals: What was spent in each window of the chart, this one first; None where the owner
            has no such window, or no paycheck in it and no money.
        rows: Each category with money in this window or the one before, by its id.
        early: How many days early each payment was, below zero for a late one.
    """

    totals: "list[Decimal | None]"
    rows: "dict[int, _Row]"
    early: "list[int]"

    @property
    def spent(self):
        """What was spent in this window."""
        return sum((row.amount for row in self.rows.values()), _ZERO)

    @property
    def moved(self):
        """What moved in it: each category's figure, whichever way it went."""
        return sum((abs(row.amount) for row in self.rows.values()), _ZERO)

    @property
    def against(self):
        """What the window before spent, and the average of those before; None where none is."""
        earlier = [total for total in self.totals[1:_AVERAGED + 1] if total is not None]
        average = (sum(earlier, _ZERO) / len(earlier)).quantize(_CENT, ROUND_HALF_UP) \
            if earlier else None
        return {"vs_prior": self.totals[1], "vs_average": average}

    @property
    def days_early(self):
        """The average of :attr:`early`."""
        return (Decimal(sum(self.early)) / len(self.early)).quantize(_CENT, ROUND_HALF_UP)

    @property
    def groups(self):
        """Each group with money in this window, by its name: its own row, and its categories'."""
        held = defaultdict(list)
        for row in self.rows.values():
            held[row.group].append(row)
        return {
            name: (_Row(name, name, _sum(row.now for row in rows),
                        _sum(row.before for row in rows)),
                   [row for row in rows if row.now is not None])
            for name, rows in held.items() if any(row.now is not None for row in rows)
        }


def _sum(amounts):
    """Return the sum of the *amounts* there are, or None where there is none."""
    held = [amount for amount in amounts if amount is not None]
    return sum(held, _ZERO) if held else None


def expected(figures, records):
    """Return *figures* with every spending report, its page, and Remaining, as ruled."""
    becomes = figures | _remaining(figures, records)
    accounts = {value for name, value in figures.items() if name.endswith("/scope/account_id")
                and name.startswith("spending/")}
    if not accounts:
        return becomes
    (account,) = accounts
    items = [_Item(*row) for row in records.execute(_RECORDED, {"account": int(account)})]
    windows = {name.split("/")[1] for name in figures if name.startswith("spending/")}
    reports = {window: _report(figures, window, items) for window in windows}
    becomes = {name: value for name, value in becomes.items() if not _is_worked_out(name)}
    for window, report in reports.items():
        for name, value in _figures(report):
            becomes[f"spending/{window}/{name}"] = value
        if f"{_PAGE}/{window}" in figures:
            becomes[f"{_PAGE}/{window}"] = _page(figures, window, report)
    if _PAGE in figures:
        opened = figures[f"{_PAGE}/opens-on"]
        becomes[_PAGE] = becomes[f"{_PAGE}/{opened}"]
    return becomes


def _is_worked_out(name):
    """Whether *name* is of a part of a spending report that is worked out here, or gone."""
    family, *parts = name.split("/")
    if family != "spending":
        return False
    return (parts[1] in ("hero", "breakdown", "changes") or parts[1:] == ["scope", "settled_only"]
            or parts[1] == "series" and parts[-1] != "window")


def _remaining(figures, records):
    """Return what each list of purchases of a plan that holds a payment says is left of it.

    It holds no purchase, so what is left is the first amount the list says.  A companion's page
    draws an envelope's list in place, after what was paid, to the cent and in whole dollars.
    """
    becomes = {}
    for row, paid, payday, is_envelope in records.execute(_PAID):
        planned = figures.get(f"plan/{plan_name(row)}/budgeted")
        if planned is None:
            continue
        left = figure_text(Decimal(planned) - paid)
        name = f"page/transactions/{plan_name(row)}/entries"
        if name in figures:
            becomes[name] = _replaced(figures[name], [planned], [left])
        if is_envelope:
            card = [figure_text(paid), figure_text(Decimal(f"{paid:.0f}"))]
            pages = f"page/companion/period/{payday}/"
            becomes |= {
                name: _replaced(becomes.get(name, said), [*card, planned], [*card, left])
                for name, said in figures.items() if name.startswith(pages)
            }
    return becomes


def _replaced(said, before, after):
    """Return the page *said* with the amounts *before*, where they first come in it, *after*.

    A page that does not say them, one no companion may see the envelope on, is left as it was.
    """
    amounts = said.split(", ")
    for at in range(len(amounts)):
        if amounts[at:at + len(before)] == before:
            return ", ".join([*amounts[:at], *after, *amounts[at + len(before):]])
    return said


# ── The report ──────────────────────────────────────────────────────


def _report(figures, window, items):
    """Return *window*'s :class:`_Report`, the windows its chart draws as *figures* name them."""
    chart = f"spending/{window}/series/"
    backs = [figures[f"{chart}{back}-back/window"]
             for back in range(sum(1 for name in figures if name.startswith(chart)) // 2)]
    held = {name: [item for item in items if _is_in(item, name)] for name in backs}
    now, before = (_by_category(held[name]) for name in backs[:2])
    words = {item.category: (item.group, item.name) for item in items}
    return _Report(
        totals=[
            None if figures[f"{chart}{back}-back"] == "None" and not held[name]
            else sum((item.spent for item in held[name]), _ZERO)
            for back, name in enumerate(backs)
        ],
        rows={category: _Row(*words[category], now.get(category), before.get(category))
              for category in now.keys() | before.keys()},
        early=[(item.due - item.paid_on).days for item in held[window]
               if item.due is not None and item.paid_on is not None],
    )


def _is_in(item, window):
    """Whether *item* is filed in *window*, by its name; none is where there is no window."""
    kind, _, when = window.partition("-")
    if kind == "paycheck":
        return item.payday.isoformat() == when
    return kind != "None" and (item.due or item.payday).isoformat().startswith(f"{when}-")


def _by_category(items):
    """Return what was spent on *items* by category, one at $0.00 included."""
    spent = defaultdict(Decimal)
    for item in items:
        spent[item.category] += item.spent
    return spent


def _figures(report):
    """Yield each figure of *report*, by its name under its window."""
    yield "hero/spent_total", figure_text(report.spent)
    yield "hero/moved_total", figure_text(report.moved)
    for against, baseline in report.against.items():
        delta = None if baseline is None else report.spent - baseline
        for part, value in (
            ("baseline", baseline), ("delta", delta), ("pct", _percent(delta, baseline)),
        ):
            yield f"hero/{against}/{part}", "None" if value is None else figure_text(value)
    if report.early:
        on_time = sum(1 for days in report.early if days >= 0)
        for part, value in (
            ("total_bills_paid", str(len(report.early))), ("paid_on_time", str(on_time)),
            ("paid_late", str(len(report.early) - on_time)),
            ("avg_days_before_due", figure_text(report.days_early)),
        ):
            yield f"hero/payment_timing/{part}", value
    for back, total in enumerate(report.totals):
        yield f"series/{back}-back", "None" if total is None else figure_text(total)
    yield from _breakdown(report)
    for category, row in report.rows.items():
        for part, value in (
            ("group_name", row.group), ("item_name", row.name),
            ("current", figure_text(row.amount)), ("prior", figure_text(row.before or _ZERO)),
            ("delta", figure_text(row.delta)), ("is_new", str(row.before is None)),
        ):
            yield f"changes/category-{category}/{part}", value


def _breakdown(report):
    """Yield each figure of each group of categories, and of each category, with money now."""
    listed = [(f"group-{owners_words(name)}", row) for name, (row, _) in report.groups.items()]
    for category, row in report.rows.items():
        if row.now is not None:
            listed.append((f"category-{category}", row))
            yield f"breakdown/category-{category}/item_name", row.name
    for name, row in listed:
        share = row.now / report.moved if report.moved else _ZERO
        for part, value in (
            ("amount", figure_text(row.now)), ("share", figure_text(share)),
            ("delta", figure_text(row.delta)), ("is_new", str(row.before is None)),
        ):
            yield f"breakdown/{name}/{part}", value


def _percent(delta, baseline):
    """Return *delta* as a percent of *baseline*, or None where that is not above zero."""
    if baseline is None or baseline <= 0:
        return None
    return (delta / baseline * 100).quantize(_CENT, ROUND_HALF_UP)


# ── The page ────────────────────────────────────────────────────────


def _page(figures, window, report):
    """Return the amounts *window*'s page says, in the order it is drawn.

    The surprises are last, as they were: what they come to, and three amounts of each.
    """
    said = [report.spent]
    if report.moved != report.spent:
        said.append(report.moved)
    average = report.against["vs_average"]
    for baseline in report.against.values():
        if baseline is not None:
            said += [report.spent - baseline, baseline]
    if report.early:
        said.append(Decimal(f"{abs(report.days_early):.1f}"))
    said += [_drawn(total) for total in reversed(report.totals) if total is not None]
    if average is not None:
        said.append(_drawn(average))
    said += [*_by_size(report), *_by_change(report)]
    surprised = sum(1 for name in figures if name.endswith("/delta")
                    and name.startswith(f"spending/{window}/surprises/"))
    last = 1 + 3 * surprised if surprised else 0
    before = figures[f"{_PAGE}/{window}"].split(", ")
    return ", ".join([figures_text(said), *before[len(before) - last:]])


def _by_size(report):
    """Return what each group says, the largest first, and each category of one that has two."""
    groups = sorted(report.groups.values(), key=lambda group: (-group[0].now, group[0].name))
    widest = max((row.now for group, rows in groups for row in (group, *rows)), default=_ZERO)
    said = []
    for group, rows in groups:
        said += [_bar(group.now, widest), group.delta, group.now]
        if len(rows) > 1:
            for row in sorted(rows, key=lambda row: (-row.now, row.name.lower())):
                said += [_bar(row.now, widest), row.delta, row.now]
    return said


def _by_change(report):
    """Return what each category says, the one that changed the most first."""
    rows = sorted(report.rows.values(),
                  key=lambda row: (-abs(row.delta), -row.amount, row.name.lower()))
    widest = max((abs(row.delta) for row in rows), default=_ZERO)
    said = []
    for row in rows:
        if row.delta:
            said.append(_drawn(float(_bar(abs(row.delta), widest)) * _HALF_A_TRACK / 100))
        said += [row.delta, row.amount]
    return said


def _bar(amount, widest):
    """Return how long the bar of *amount* is, in percent of the *widest*."""
    if widest <= 0 or amount <= 0:
        return _ZERO
    return _drawn(round(float(amount) / float(widest) * 100, 2))


def _drawn(number):
    """Return *number* as the page writes it where it is a length or a point of the chart."""
    return Decimal(repr(float(number)))
