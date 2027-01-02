"""step#7917: a card's typed day goes by its bank's file once the file shows the day whole.

**Decisions 7452, 7453, 7455, 7457 and ruling#7986.**  $0.00 typed for a card at noon, and a $30.00
purchase its bank dates that day: the card read $0.00 from then on, and its bank had it at $30.00.
Once one file covers the day and the next, and each line to then is matched or skipped, the day is
set to the bank's own balance, where some of the day's lines explain what was typed or the files
have read five days more.  What moves is what the two are apart, and nothing by another amount:

1. **The card**, from that day until the next balance typed for it, or until its next payment,
   which pays all that is owed: every balance, its books beside the bank's, its statements, the
   balance sheet, its paychecks and its own pages.  The correction that day's balance makes, and
   the one the next makes, by as much; one of nothing is no line.
2. **That payment**, one the app works out: each place it stands, and its paycheck on both sides.
3. **The account that pays it**, from the day the payment leaves, and what is made of it: the
   dashboard, the grid, the calendar, the savings page's charts.
4. **What the card's pages say**: its Balance history has the bank's figure beside what was typed,
   and the "Outstanding difference" box goes once the last balance typed goes by the bank.

Not stated here, so a run on a dump holding one fails: money a typed balance holds that its bank
took later, or took by then that the balance does not hold; two balances typed for one day; a
payment still to pay that was due before the last balance typed; one smaller than what it changes
by, or one of nothing by a card in credit; one that no longer stands where it did among its day's
items; a card whose payments are of its statements, or do not pay it in full; a balance sheet
whose page gains or loses the card's line; a page to the dollar where two amounts that round
alike no longer do; and, a balance typed since, what the pages ask of a payment that it may hold
and no longer have to, and the card's grid where its row of corrections comes to nothing.
"""

import calendar
from bisect import bisect_left
from collections.abc import Iterator
from datetime import date, datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal
from functools import cached_property
from itertools import pairwise
from typing import NamedTuple
from zoneinfo import ZoneInfo

from tests.figures.names import BETWEEN, figure_text
from tests.figures.said import NO_AMOUNT, Said, becomes, in_dollars

#: Each balance typed for a card, oldest first: the card, its day, the balance, what that day's
#: lines moved, whether its bank has closed the day with every line to it answered, and whether
#: the files have read the five days after it with every line of those matched.
_TYPED = """
WITH opened AS (
    SELECT DISTINCT ON (o.account_id) o.account_id, coalesce(o.opened_on, h.observed_on) AS on_day
    FROM budget.account_openings o
    LEFT JOIN budget.account_anchor_history h ON h.id = o.balance_id
    ORDER BY o.account_id, o.id DESC
), lines AS (
    SELECT l.account_id, l.posted_on, l.amount, m.id IS NOT NULL AS matched,
        m.id IS NOT NULL OR s.id IS NOT NULL AS answered
    FROM budget.bank_statement_lines l
    LEFT JOIN budget.statement_matches m ON m.bank_line_id = l.id
    LEFT JOIN budget.statement_line_skips s ON s.bank_statement_line_id = l.id
)
SELECT h.account_id, h.observed_on, h.anchor_balance,
    ARRAY(SELECT l.amount FROM lines l
          WHERE l.account_id = h.account_id AND l.posted_on = h.observed_on),
    EXISTS (SELECT FROM budget.statement_imports f WHERE f.account_id = h.account_id
            AND f.declared_start <= h.observed_on AND f.declared_end > h.observed_on)
        AND NOT EXISTS (SELECT FROM lines l WHERE l.account_id = h.account_id AND NOT l.answered
            AND l.posted_on > opened.on_day AND l.posted_on <= h.observed_on),
    NOT EXISTS (SELECT FROM generate_series(h.observed_on, h.observed_on + 5, '1 day') AS d(on_day)
            WHERE NOT EXISTS (SELECT FROM budget.statement_imports f
                WHERE f.account_id = h.account_id
                AND d.on_day BETWEEN f.declared_start AND f.declared_end))
        AND NOT EXISTS (SELECT FROM lines l WHERE l.account_id = h.account_id AND NOT l.matched
            AND l.posted_on > h.observed_on AND l.posted_on <= h.observed_on + 5)
FROM budget.account_anchor_history h
JOIN opened ON opened.account_id = h.account_id
JOIN budget.accounts a ON a.id = h.account_id
JOIN ref.account_types k ON k.id = a.account_type_id AND k.has_revolving_credit
WHERE h.statement_import_id IS NULL
ORDER BY h.account_id, h.observed_on, h.id
"""
#: Each payment of everything a card owes, soonest first, and whether it was paid.  One holds no
#: amount of its own: it is worked out from what is owed the day before it is due.
_PAYMENTS = """
SELECT x.to_account_id, x.id, x.transfer_template_id, x.from_account_id,
    coalesce(x.due_date, p.start_date), p.start_date, s.is_settled
FROM budget.transfers x
JOIN budget.scenarios c ON c.id = x.scenario_id AND c.is_baseline
JOIN budget.pay_periods p ON p.id = x.pay_period_id
JOIN ref.statuses s ON s.id = x.status_id AND s.name <> 'Cancelled'
JOIN budget.card_payment_settings w
    ON w.transfer_template_id = x.transfer_template_id AND w.card_account_id = x.to_account_id
JOIN ref.card_payment_modes m ON m.id = w.mode_id AND m.name = 'card_balance'
WHERE NOT x.is_deleted AND x.amount IS NULL
ORDER BY coalesce(x.due_date, p.start_date), x.id
"""
#: The rows an account's calendar draws on a day.
_ROWS_OF_A_DAY = """
SELECT 'row-' || t.id FROM budget.transactions t
JOIN budget.scenarios c ON c.id = t.scenario_id AND c.is_baseline
JOIN budget.pay_periods p ON p.id = t.pay_period_id
WHERE NOT t.is_deleted AND t.account_id = %s AND coalesce(t.due_date, p.start_date) = %s
"""

#: The day the app calls today is the one its owner is in.
_OWNERS_CLOCK = ZoneInfo("America/New_York")
_ONE_DAY = timedelta(days=1)
_CENTS = Decimal("0.01")
_ZERO = Decimal("0")
_NOTHING = figure_text(_ZERO)
#: How many of a day's items the calendar draws before it counts the rest.
_DRAWN = 3
#: How many amounts the savings page says before its first chart: net worth, what is owned, what
#: is owed and what can be spent.
_HEAD = 4


class _Typed(NamedTuple):
    """One balance typed for a card: its day, what was typed, and what the day is set to now."""

    day: date
    typed: Decimal
    sets: Decimal
    by_the_bank: bool

    @property
    def apart(self) -> Decimal:
        """How much more the day is set to than was typed."""
        return self.sets - self.typed


class _Payment(NamedTuple):
    """One payment of all the card owes: what it is and repeats as, whose money, and when."""

    transfer: int
    template: int
    payer: int
    due: date
    payday: date
    is_paid: bool

    def on(self, account: int) -> str:
        """The name its figures have on *account*."""
        return f"transfer-{self.transfer}-on-{account}"


def expected(figures: "dict[str, str]", records: object) -> "dict[str, str]":
    """Return *figures* with each card's days going by its bank where its files show them whole."""
    payments = {}
    for card, *found in records.execute(_PAYMENTS):
        payments.setdefault(card, []).append(_Payment(*found))
    for card, typed in _typed_for_each_card(figures, records).items():
        if any(one.by_the_bank for one in typed):
            moved = _Moved(figures, card, typed, payments.get(card, []))
            for pages in (_Cards, _BalanceSheets, _Grids, _Savings, _Paid):
                pages(moved, records).tell()
            if moved.payment:
                for pages in (_Payers, _Calendar):
                    pages(moved, records).tell()
            figures = moved.now
    return figures


def _typed_for_each_card(
    figures: "dict[str, str]", records: object,
) -> "dict[int, list[_Typed]]":
    """Each card's typed balances, oldest first, and what the day of each is set to."""
    typed = {}
    for card, day, balance, lines, closed, shown_past in records.execute(_TYPED):
        bank = figures.get(f"bank/{card}/{day}/bank_balance", "None")
        by_the_bank = closed and bank != "None" and (
            shown_past or balance - Decimal(bank) in _unposted(lines)
        )
        sets = Decimal(bank) if by_the_bank else balance
        typed.setdefault(card, {})[day] = _Typed(day, balance, sets, by_the_bank)
    return {card: list(days.values()) for card, days in typed.items()}


def _unposted(lines: "list[Decimal]") -> "set[Decimal]":
    """What a balance read before some of the day's *lines* posted is away from its close."""
    sums = {_ZERO}
    for amount in lines:
        sums |= {already - amount for already in sums}
    return sums


class _Moved:
    """One card's figures, and its payment's and its payer's, as they move."""

    def __init__(
        self, figures: "dict[str, str]", card: int, typed: "list[_Typed]",
        payments: "list[_Payment]",
    ) -> None:
        """Hold the version before's reading, and move every figure that is no page."""
        self.was, self.now = figures, dict(figures)
        self.card, self.typed, self.payments = card, typed, payments
        self._balances()
        self._beside_the_bank()
        self._books()
        self._paychecks()
        self._unexplained()
        self._what_is_owed()
        for payment in payments:
            self._asked(payment)
        if self.payment:
            self._paid_next(self.payment)

    @cached_property
    def payment(self) -> "_Payment | None":
        """The card's next payment, where it asks another amount.

        It is worked out from the last balance typed, so that is where its day goes by the bank.
        One that asked nothing pays nothing, unless more is owed now.
        """
        apart = self.typed[-1].apart
        return next((
            one for one in self.payments if apart and not one.is_paid and (
                apart < 0 or Decimal(self.was.get(f"plan/{one.on(self.card)}/held", _NOTHING))
            )
        ), None)

    @property
    def today(self) -> date:
        """The day it is where the owner is; the clock stands still for a whole reading."""
        return datetime.now(_OWNERS_CLOCK).date()

    @property
    def less(self) -> Decimal:
        """How much less the payment takes, so how much more the account it leaves holds after."""
        return self.typed[-1].apart if self.payment else _ZERO

    @property
    def payer(self) -> "int | None":
        """The account the payment leaves."""
        return self.payment.payer if self.payment else None

    @property
    def first(self) -> "date | None":
        """The first day a balance moves, if one does."""
        return next((one.day for one in self.typed if one.apart), None)

    @cached_property
    def ends(self) -> "list[date]":
        """The last day of each paycheck saved."""
        return sorted(
            date.fromisoformat(name.rpartition("/")[2]) for name in self.was
            if name.startswith(f"cash/{self.card}/paycheck-end/")
        )

    @cached_property
    def paydays(self) -> "list[date]":
        """The first day of each."""
        return sorted(
            date.fromisoformat(name.split("/")[2]) for name in self.was
            if name.startswith(f"paycheck/{self.card}/") and name.endswith("/net")
        )

    @cached_property
    def corrects(self) -> "dict[date, Decimal]":
        """How much more each typed balance corrects by: its own, less what the card had moved."""
        none = _Typed(date.min, _ZERO, _ZERO, False)
        return {
            one.day: one.apart - before.apart for before, one in pairwise([none, *self.typed])
        }

    # -- how much more an account holds -------------------------------------------------------

    def leaves(self, asked_on: date) -> "date | None":
        """The day the payment leaves, as *asked_on* has it: unpaid, it is not before tomorrow."""
        return max(self.payment.due, asked_on + _ONE_DAY) if self.payment else None

    def more(self, account: int, day: date, asked_on: "date | None" = None) -> Decimal:
        """How much more *account* holds at the end of *day*, as *asked_on*, or today, has it."""
        leaves = self.leaves(asked_on or self.today)
        paid = leaves is not None and day >= leaves
        if account != self.card:
            return self.less if paid and account == self.payer else _ZERO
        last = next((one for one in reversed(self.typed) if one.day <= day), None)
        if last is None or (paid and last is self.typed[-1]):
            return _ZERO
        return last.apart

    def end_of(self, day: date) -> date:
        """The last day of the paycheck holding *day*, or of the last one saved."""
        return self.ends[min(bisect_left(self.ends, day), len(self.ends) - 1)]

    def put(self, name: str, more: Decimal) -> None:
        """Count *more* in the figure *name*, where there is one and it is an amount."""
        if more and self.was.get(name, "None") != "None":
            self.now[name] = figure_text(Decimal(self.now[name]) + more)

    def line(self, name: str, more: Decimal) -> None:
        """Count *more* in a report's line *name*: one that comes to nothing is not there."""
        amount = Decimal(self.now.get(name, _NOTHING)) + more
        if amount:
            self.now[name] = figure_text(amount)
        else:
            self.now.pop(name, None)
            self.now.pop(f"{name}/called", None)

    # -- each family --------------------------------------------------------------------------

    def _balances(self) -> None:
        """Each balance read of the card and of the account that pays it, and what it owes."""
        for name in self.was:
            family, account, *parts = name.split("/")
            if family in ("balance", "cash") and int(account) in (self.card, self.payer):
                self.put(name, self.more(int(account), date.fromisoformat(parts[-1])))
            elif family == "past" and int(account) in (self.card, self.payer):
                asked_on = date.fromisoformat(parts[0])
                day = {
                    "next-day": asked_on + _ONE_DAY, "today": self.today,
                    "last-saved": self.ends[-1], "paycheck-end": self.end_of(asked_on),
                }[parts[1]]
                self.put(name, self.more(int(account), day, asked_on))
            elif name.startswith(f"card/{self.card}/owes/"):
                self.put(name, -self.more(self.card, date.fromisoformat(parts[-1])))

    def _beside_the_bank(self) -> None:
        """The card's books beside its bank's, a day at a time and in all."""
        of = f"bank/{self.card}"
        days = self.days_beside_the_bank()
        for day in days:
            more = self.more(self.card, day)
            for figure in ("app_balance", "gap", "off_by"):
                self.put(f"{of}/{day}/{figure}", more)
            self.put(f"{of}/{day}/asserted", self.corrects.get(day, _ZERO))
        if not days:
            return
        asserted = [
            Decimal(said) for day in days
            if (said := self.now[f"{of}/{day}/asserted"]) != "None"
            and self.was[f"{of}/{day}/bank_balance"] != "None"
        ]
        self.now[f"{of}/in-all/asserted_total"] = figure_text(sum(asserted))
        self.now[f"{of}/in-all/asserted_gross"] = figure_text(sum(map(abs, asserted)))
        priced = [day for day in days if self.was[f"{of}/{day}/off_by"] != "None"]
        if priced:
            self.put(f"{of}/in-all/standing_gap", self.more(self.card, priced[-1]))
        apart = {self.now[f"{of}/{day}/off_by"] for day in days} - {"None"}
        self.now[f"{of}/in-all/constant_offset"] = apart.pop() if len(apart) == 1 else "None"

    def days_beside_the_bank(self) -> "list[date]":
        """Each day the card's books are compared with its bank's."""
        return sorted(
            date.fromisoformat(name.split("/")[2]) for name in self.was
            if name.startswith(f"bank/{self.card}/") and name.endswith("/app_balance")
        )

    def _books(self) -> None:
        """Each correction's two lines, and each day's balance sheet."""
        owed, owned = f"linked-Liability-{self.card}", f"anchor_equity-Equity-{self.card}"
        for day, more in self.corrects.items():
            if more:
                self.line(f"line/{owned}/{day}/no-paycheck", -more)
                self.line(f"line/{owed}/{day}/no-paycheck", more)
        called = next(
            (said for name, said in self.was.items()
             if name.startswith("sheet/") and name.endswith(f"/liabilities/{owed}/called")), None,
        )
        for day in {name.split("/")[1] for name in self.was if name.startswith("sheet/")}:
            more = self.more(self.card, date.fromisoformat(day))
            if more:
                self.line(f"sheet/{day}/liabilities/{owed}", -more)
                if f"sheet/{day}/liabilities/{owed}" in self.now and called:
                    self.now[f"sheet/{day}/liabilities/{owed}/called"] = called
                self.line(f"sheet/{day}/equity/{owned}", more)
                self.put(f"sheet/{day}/liabilities/total", -more)
                self.put(f"sheet/{day}/equity/total", more)

    def _paychecks(self) -> None:
        """Each paycheck of both accounts: what the payment moves, and where each one ends.

        What a paycheck ends with is the one before's, what it nets, what its books were put right
        by and what its timing leaves over, so the timing moves by what the others do not.
        """
        for account in filter(None, (self.card, self.payer)):
            before = _ZERO
            for payday, next_payday in zip(self.paydays, [*self.paydays[1:], date.max]):
                of = f"paycheck/{account}/{payday}"
                ends = self.more(account, self.end_of(payday))
                corrected = sum(
                    more for day, more in self.corrects.items()
                    if account == self.card and payday <= day < next_payday
                )
                net = _ZERO
                if self.payment and payday == self.payment.payday:
                    net = -self.less if account == self.card else self.less
                    self.put(f"{of}/{'income' if account == self.card else 'expense'}", -self.less)
                self.put(f"{of}/net", net)
                self.put(f"{of}/book_vs_bank", corrected)
                self.put(f"{of}/balance", ends)
                self.put(f"{of}/period_timing", ends - before - net - corrected)
                before = ends

    def _unexplained(self) -> None:
        """How much less the last balance typed has owed than the records explain, if it has."""
        of = f"card/{self.card}/unexplained"
        if f"{of}/by" not in self.was:
            return
        self.put(f"{of}/by", self.corrects.get(date.fromisoformat(self.was[f"{of}/on"]), _ZERO))
        if self.now[f"{of}/by"] == _NOTHING:
            self.now = {name: said for name, said in self.now.items()
                        if not name.startswith(f"{of}/")}
            self.now[of] = "None"

    def _what_is_owed(self) -> None:
        """What the card's page leads with: what is owed at its day, and by its statement's."""
        of = f"card/{self.card}"
        for figure, sign, on in (
            ("owed", -1, "owed_on"), ("credit_used/owed", -1, "owed_on"),
            ("credit_used/left", 1, "owed_on"),
            ("latest/left_by_due_date/CARD_BALANCE", -1, "latest/due_on"),
            ("latest/still_to_pay/CARD_BALANCE", -1, "latest/due_on"),
        ):
            day = self.was.get(f"{of}/{on}", "None")
            if day != "None":
                self.put(f"{of}/{figure}", sign * self.more(self.card, date.fromisoformat(day)))
        used = f"{of}/credit_used"
        if self.now.get(f"{used}/owed") != self.was.get(f"{used}/owed"):
            owed, limit = (Decimal(self.now[f"{used}/{one}"]) for one in ("owed", "limit"))
            self.now[f"{used}/percent"] = figure_text(
                (100 * owed / limit).quantize(_CENTS, rounding=ROUND_HALF_UP)
            )

    def asks(self, payment: _Payment) -> "tuple[Decimal, Decimal]":
        """What *payment* was worked out to ask before, and what it is now.

        What is owed the day before it, whether it was paid since or not.
        """
        was = Decimal(self.was[f"plan/{payment.on(self.card)}/budgeted"])
        if payment.is_paid or payment == self.payment:
            return was, was - self.more(self.card, payment.due - _ONE_DAY)
        return was, was

    def _asked(self, payment: _Payment) -> None:
        """What *payment* asks, on each account's plan and in its cell of the grid."""
        if f"plan/{payment.on(self.card)}/budgeted" not in self.was:
            return
        was, now = self.asks(payment)
        for account in (self.card, payment.payer):
            plan, cell = (f"{of}/{payment.on(account)}" for of in (
                "plan", f"cell/{account}/{payment.payday}"))
            self.put(f"{plan}/budgeted", now - was)
            paid = Decimal(self.was[f"{plan}/counts"]) if payment.is_paid else None
            for name, said in (("says", _cell_says), ("shows", _cell_shows)):
                if was != now and f"{cell}/{name}" in self.was:
                    self.now[f"{cell}/{name}"] = self.was[f"{cell}/{name}"].replace(
                        said(was, paid), said(now, paid))

    def _paid_next(self, payment: _Payment) -> None:
        """What *payment*, the next one, moves once it is paid, where that is counted."""
        for account, sign in ((self.card, -1), (payment.payer, 1)):
            self.put(f"plan/{payment.on(account)}/counts", -self.less)
            self.put(f"plan/{payment.on(account)}/held", sign * self.less)
        listed = f"outstanding/{payment.payer}/{payment.on(payment.payer)}/settle/amount"
        if listed in self.was:
            self.put(listed, -self.less)
            self.put(f"outstanding/{payment.payer}/settles/PAYMENT/total", -self.less)
        of = f"card/{self.card}"
        for said in (f"{of}/pays_it", f"{of}/latest/paid_with/next_payment"):
            if self.was.get(f"{said}/dated_on") == str(payment.due):
                self.put(f"{said}/amount", -self.less)
        if self.was.get(f"{of}/latest/due_on", "None") != "None" and (
            self.was[f"{of}/latest/closes"] < str(payment.due) <= self.was[f"{of}/latest/due_on"]
        ):
            self.put(f"{of}/latest/paid_with/payments", -self.less)


def _cell_says(asked: Decimal, paid: "Decimal | None") -> str:
    """What a payment's cell says: what was paid, and what was asked where that is another."""
    if paid is None:
        return f"${asked:,.2f}"
    return f"${paid:,.2f}" if asked == paid else f"${paid:,.2f} (est: ${asked:,.2f})"


def _cell_shows(asked: Decimal, paid: "Decimal | None") -> str:
    """What it draws of the same, to the dollar: what was asked, struck out, then what was paid."""
    if paid is None:
        return f"${asked:,.0f}"
    return f"${paid:,.0f}" if asked == paid else f"${asked:,.0f} ${paid:,.0f}"


class _Pages:
    """The pages that say one of the moved figures: what each kind of them asks."""

    def __init__(self, moved: _Moved, records: object) -> None:
        """Take the figures *moved*."""
        self.moved, self.records = moved, records
        self.was, self.now = moved.was, moved.now

    def say(self, page: str, told: "dict[str, str]") -> None:
        """Say *page* again, each amount of it that *told* holds as it is now."""
        said = Said(self.was[page])
        said.each(told)
        self.now[page] = said.text()

    def pairs(self, *names: str) -> "Iterator[tuple[str, str]]":
        """What each of *names* was and is, where both are there."""
        for name in names:
            if name in self.was and name in self.now:
                yield self.was[name], self.now[name]

    def payer_ends(self) -> "Iterator[tuple[str, str]]":
        """What the paying account ends each paycheck with, today's first."""
        here = self.moved.end_of(self.moved.today)
        yield from self.pairs(*(
            f"cash/{self.moved.payer}/paycheck-end/{end}" for end in self.moved.ends if end >= here
        ))

    def asks(self) -> "list[tuple[str, str]]":
        """What the next payment asked before, and what it asks now."""
        payment = self.moved.payment
        return [tuple(map(figure_text, self.moved.asks(payment)))] if payment else []

    def asked_and_paid(self) -> "Iterator[tuple[_Payment, str, str, str]]":
        """Each one paid already that asks another amount: it, both amounts and what was paid."""
        for payment in self.moved.payments:
            plan = f"plan/{payment.on(self.moved.card)}"
            for was, now in self.pairs(f"{plan}/budgeted") if payment.is_paid else ():
                if was != now:
                    yield payment, was, now, self.was[f"{plan}/counts"]

    def owes(self) -> "Iterator[tuple[str, str]]":
        """What the card's page leads with, before and now: what is owed, and what it can take."""
        of = f"card/{self.moved.card}"
        yield from self.pairs(*(f"{of}/{figure}" for figure in (
            "owed", "credit_used/left", "credit_used/percent",
            "latest/left_by_due_date/CARD_BALANCE", "latest/still_to_pay/CARD_BALANCE",
        )))

    def opens_on(self, page: str) -> None:
        """Say *page*, with nothing chosen, as the one of its days or months it opens on."""
        opened = f"{page}/{self.was.get(f'{page}/opens-on')}"
        if opened in self.now:
            self.now[page] = self.now[opened]


class _Payers(_Pages):
    """The paying account's own pages, the payment's windows, and the dashboard."""

    def tell(self) -> None:
        """Say each again."""
        payer, payment = self.moved.payer, self.moved.payment
        transfer = f"transfer-{payment.transfer}"
        listed = [*self.asks(), *self.pairs(f"outstanding/{payer}/settles/PAYMENT/total")]
        ends = list(self.payer_ends())
        # What it gains by each later paycheck's end, which its page says to the dollar.
        gains = [
            tuple(figure_text(Decimal(end) - Decimal(here)) for end, here in zip(later, ends[0]))
            for later in ends[1:]
        ]
        for page in self.was:
            if page.startswith((
                f"page/accounts/{payer}/details", f"page/accounts/{payer}/investment",
                f"page/savings/cockpit/{payer}/", "page/savings/goals/", "page/dashboard/balance",
            )):
                self.say(page, {**becomes(gains, cents=False), **becomes([*ends, *listed])})
            elif page.startswith((
                f"page/accounts/{payer}/reconcile", f"page/transfers/cell/{transfer}",
                f"page/transfers/quick-edit/{transfer}", f"page/transfers/{transfer}/",
                f"page/pay-periods/{payment.payday}/carry-forward-preview",
            )) or page in ("page/templates", f"page/transfers/{payment.template}/edit"):
                self.say(page, becomes(listed))
            elif page in ("page/dashboard", "page/dashboard/pulse"):
                self.say(page, becomes(
                    [*ends, *self.asks(), *self._to_leave(page)], dollars=False,
                ))

    def _to_leave(self, page: str) -> "Iterator[tuple[str, str]]":
        """What the dashboard says has to leave in the payment's paycheck, before and now.

        Its second amount is what has still to leave in this paycheck, and its third what the
        next one's bills come to.
        """
        here = self.moved.ends.index(self.moved.end_of(self.moved.today))
        its = self.moved.ends.index(self.moved.end_of(self.moved.payment.payday))
        if its - here in (0, 1):
            leaves = self.was[page].split(BETWEEN)[1 + its - here]
            yield leaves, figure_text(Decimal(leaves) - self.moved.less)


class _Paid(_Pages):
    """The windows of each payment paid already that asks another amount."""

    def tell(self) -> None:
        """Say each again: what was paid, and beside it what was asked, unless they are one."""
        for payment, was, now, paid in self.asked_and_paid():
            its, asked = f"transfer-{payment.transfer}", [] if now == paid else [now]
            for window in (f"cell/{its}", f"quick-edit/{its}", f"{its}/full-edit"):
                page = f"page/transfers/{window}"
                if page not in self.was:
                    continue
                said = Said(self.was[page])
                said.run([paid, was], [paid, *asked])
                if window.startswith("cell/"):
                    said.run([in_dollars(was), in_dollars(paid)],
                             [*map(in_dollars, asked), in_dollars(paid)])
                said.each(becomes([(was, now)]))
                self.now[page] = said.text()


class _Grids(_Pages):
    """The grid, which opens on the paying account, and each of the two accounts' own."""

    def tell(self) -> None:
        """Say each again."""
        card, payer = self.moved.card, self.moved.payer
        for page, account in (
            ("page/grid", payer), (f"page/grid/on-{payer}", payer), (f"page/grid/on-{card}", card),
        ):
            if account and page in self.was:
                self._grid(page, account)

    def _grid(self, page: str, account: int) -> None:
        """One grid: its items and its rows, a column a paycheck, then a phone's, one at a time."""
        said, asks, last = Said(self.was[page]), self.asks(), self.moved.typed[-1]
        if account == self.moved.card and last.by_the_bank:
            # First is the last balance typed, twice: what its day is set to.
            for at in (0, 1):
                said.put(at, in_dollars(last.sets))
        for was, now in asks:
            said.run([was, was, in_dollars(was)], [now, now, in_dollars(now)])
        for _, was, now, paid in self.asked_and_paid():
            said.run(*(self._paid_cell(asked, paid) for asked in (was, now)))
        phones, columns = 0, asks
        for row in ("income", "expense", "net", "book_vs_bank", "period_timing", "balance"):
            names = [f"paycheck/{account}/{payday}/{row}" for payday in self.moved.paydays]
            phones = max(phones, self._row(said, names, row == "book_vs_bank"))
            if row not in ("book_vs_bank", "balance"):
                columns += self.pairs(*names)
        ends = self.pairs(*names)
        said.each({**becomes(columns), **becomes(ends, dollars=False)}, phones)
        self.now[page] = said.text()

    @staticmethod
    def _paid_cell(asked: str, paid: str) -> "list[str]":
        """What the cell of a payment that was paid says, twice in words and then drawn."""
        if asked == paid:
            return [paid, paid, in_dollars(paid)]
        return [paid, asked, paid, asked, in_dollars(asked), in_dollars(paid)]

    def _row(self, said: Said, names: "list[str]", goes: bool) -> int:
        """One row: all the paychecks, or as many as are shown from the one today is in.

        Args:
            said: The grid.
            names: The row's figures.
            goes: Whether it is drawn only while one of them is not nothing.

        Returns:
            Where it ends, or 0 where nothing of it moves.
        """
        was, now = (
            [in_dollars(reading[name]) for name in names] for reading in (self.was, self.now)
        )
        if was == now:
            return 0
        if goes and not any(Decimal(self.now[name]) for name in names):
            return said.run(was, []) or 0
        start = self.moved.ends.index(self.moved.end_of(self.moved.today))
        shown = [(0, len(was)), *((start, end) for end in range(len(was), start + 1, -1))]
        return next(filter(None, (said.run(was[a:b], now[a:b]) for a, b in shown)), 0)


class _Calendar(_Pages):
    """The paying account's calendar: each month's page, and the year's the payment is in."""

    def tell(self) -> None:
        """Say each again."""
        page = "page/analytics/calendar"
        for name in self.was:
            if name.startswith(f"{page}/month-"):
                self._month(name, date.fromisoformat(f"{name[-7:]}-01"))
        due = self.moved.payment.due
        year = f"{page}/year-{due.year}"
        if year in self.was:
            said = Said(self.was[year])
            came, went = self._in_and_out(self.now, due)
            said.put(3 * due.month - 2, in_dollars(went))
            said.put(3 * due.month - 1, in_dollars(came - went))
            for at, sign in ((-2, -1), (-1, 1)):
                at += len(said.was)
                said.put(at, figure_text(Decimal(said.was[at]) + sign * self.moved.less))
            self.now[year] = said.text()
        self.opens_on(page)

    def _head_of(self, day: date) -> int:
        """How many amounts *day*'s month says before its line of balances.

        Where it ends, its money in and out, and its lowest balance; for the month today is in,
        today's balance, in and out so far and still to come, where it ends and its lowest.
        """
        return 7 if (day.year, day.month) == (self.moved.today.year, self.moved.today.month) else 4

    def _in_and_out(self, reading: "dict[str, str]", day: date) -> "tuple[Decimal, Decimal]":
        """The money in and out of *day*'s month, as its own page says it in *reading*."""
        said = reading[f"page/analytics/calendar/month-{day:%Y-%m}"].split(BETWEEN)
        moves = [Decimal(one) for one in said[1:3 if self._head_of(day) == 4 else 5]]
        return sum(moves[::2]), sum(moves[1::2])

    def _month(self, name: str, first: date) -> None:
        """One month: what it says first, its line, each day's cell, and the payment in them."""
        said, head = Said(self.was[name]), self._head_of(first)
        days = [
            first + timedelta(days=at)
            for at in range(calendar.monthrange(first.year, first.month)[1])
        ]
        line = f"cash/{self.moved.payer}/each-day"
        was, now = ([reading[f"{line}/{day}"] for day in days] for reading in (self.was, self.now))
        said.put(0 if head == 4 else head - 2, now[-1])
        said.put(head - 1, figure_text(min(map(Decimal, now))))
        said.run(was, now, head)
        cells = [head + len(days)]
        for before, after in zip(was, now, strict=True):
            cells.append(said.was.index(in_dollars(before), cells[-1] + 1))
            said.put(cells[-1], in_dollars(after))
        due = self.moved.payment.due
        if due in days:
            out = 2 if head == 4 or due <= self.moved.today else 4
            said.put(out, figure_text(Decimal(said.was[out]) - self.moved.less))
            self._on_its_day(said, range(cells[due.day - 1] + 1, cells[due.day]), cells[-1] + 1)
        self.now[name] = said.text()

    def _on_its_day(self, said: Said, drawn: range, details: int) -> None:
        """The payment where its day draws it, or in what the day counts past its third item.

        Args:
            said: The month's page.
            drawn: Where the day's items are, and what it counts of the rest.
            details: Where the month says every item again, to the cent.

        Raises:
            ValueError: The day does not count what its items come to.
        """
        [(was, now)] = self.asks()
        firsts = [said.was[at] for at in drawn[:_DRAWN]]
        on_cards = sum(
            Decimal(self.was.get(f"plan/{plan}/spent-on-cards", _NOTHING))
            for (plan,) in self.records.execute(
                _ROWS_OF_A_DAY, (self.moved.payer, self.moved.payment.due),
            )
        )
        for start in range(details, len(said.was)):
            if [in_dollars(one) for one in said.was[start:start + len(firsts)]] != firsts:
                continue
            if was in said.was[start:start + len(firsts)]:
                place = said.was.index(was, start)
                said.put(drawn[place - start], in_dollars(now))
                said.put(place, now)
                return
            for end in range(start + _DRAWN + 1, len(said.was) + 1):
                hidden = said.was[start + _DRAWN:end]
                rest = on_cards - sum(map(Decimal, hidden))
                if was in hidden and in_dollars(rest) == said.was[drawn[-1]]:
                    said.put(drawn[-1], in_dollars(rest + self.moved.less))
                    said.put(said.was.index(was, start + _DRAWN), now)
                    return
        raise ValueError(f"{self.moved.payment.due} does not count what its items come to")


class _Savings(_Pages):
    """The savings page and its cockpit: what they say first, two charts, and the accounts.

    Each chart is some series of one length: what everything comes to, each band of what is
    owned, cash first, and what is owed.  The first is a point a paycheck, up to the last saved.
    The second is today's paycheck, then each year's end.
    """

    def tell(self) -> None:
        """Say each again."""
        for page in ("page/savings", "page/savings/cockpit"):
            if page in self.was:
                self.now[page] = self._savings(Said(self.was[page]))

    def _savings(self, said: Said) -> str:
        """One of the two, which says its first amounts and its accounts' balances alike."""
        here, year = self.moved.end_of(self.moved.today), (self.moved.today + _ONE_DAY).year
        length, series = _chart(said.was, _HEAD)
        self._charted(said, _HEAD, series, self.moved.ends[-length:])
        start = _HEAD + length * series
        length, series = _chart(said.was, start)
        self._charted(said, start, series, [here, *(
            self.moved.end_of(date(one, 12, 31)) for one in range(year, year + length - 1)
        )])
        net, owned, owed = self._on(here)
        # Last is what can be spent, in cash.
        for at, more in enumerate((net, owned, owed, owned)):
            said.put(at, figure_text(Decimal(said.was[at]) + more))
        *head, spendable, cash = (
            (said.was[at], said.now[at][0]) for at in (*range(_HEAD), start + length)
        )
        said.each({
            **becomes(head, dollars=False),
            **becomes([spendable, cash, *self.payer_ends(), *self.owes()]),
        }, start + length * series)
        return said.text()

    def _on(self, day: date) -> "tuple[Decimal, Decimal, Decimal]":
        """How much more everything comes to on *day*, what is owned, and what is owed."""
        owed = -self.moved.more(self.moved.card, day)
        owned = self.moved.more(self.moved.payer, day) if self.moved.payment else _ZERO
        return owned - owed, owned, owed

    def _charted(self, said: Said, start: int, series: int, ends: "list[date]") -> None:
        """Put one chart right: a point for each of *ends*."""
        for point, end in enumerate(ends):
            for band, more in zip((0, 1, series - 1), self._on(end), strict=True):
                at = start + band * len(ends) + point
                said.put(at, figure_text(Decimal(said.was[at]) + more))


class _BalanceSheets(_Pages):
    """Each day's balance sheet, which says its lines and its totals."""

    def tell(self) -> None:
        """Say each again."""
        page = "page/analytics/balance-sheet"
        for name in self.was:
            if name.startswith(f"{page}/") and not name.endswith("/opens-on"):
                of = f"sheet/{name.rpartition('/')[2]}"
                self.say(name, becomes(self.pairs(
                    f"{of}/liabilities/total", f"{of}/equity/total",
                    f"{of}/liabilities/linked-Liability-{self.moved.card}",
                    f"{of}/equity/anchor_equity-Equity-{self.moved.card}",
                ), dollars=False))
        self.opens_on(page)


class _Cards(_Pages):
    """The card's own pages."""

    def tell(self) -> None:
        """Say each again."""
        of = f"page/accounts/{self.moved.card}"
        last = self.moved.typed[-1]
        box, history = f"{of}/outstanding-difference", f"{of}/balance-history"
        for page in self.was:
            if page == history:
                self.now[page] = self._history(self.was[page].split(BETWEEN))
            elif last.by_the_bank and page == box:
                self.now[page] = NO_AMOUNT
            elif page == f"{of}/anchor-difference/typed-{_NOTHING}":
                self._nothing_typed(page)
            elif last.by_the_bank and page == f"{of}/anchor-display":
                self.now[page] = BETWEEN.join([in_dollars(last.sets)] * 2)
            elif page in (f"{of}/statements/reconcile", f"{of}/statements/reconcile/everything"):
                self._reconcile(page)
            elif page.startswith((f"{of}/card/", f"page/savings/cockpit/{self.moved.card}/")):
                self.say(page, becomes(self.owes()))
            elif page.startswith(f"{of}/investment"):
                here = self.moved.end_of(self.moved.today)
                self.say(page, becomes(self.pairs(f"cash/{self.moved.card}/paycheck-end/{here}")))
        for page in (f"{of}/card", f"{of}/card/band"):
            if page in self.was:
                self.now[page] = self._card_page(page, [box, history])
        if self.moved.first and f"{of}/statements/agreement" in self.was:
            self._agreement(f"{of}/statements/agreement")

    def _nothing_typed(self, page: str) -> None:
        """What the balance form says of nothing owed today: the records, it, and the difference.

        It says none of them while it has a payment to ask about: where the records still owe
        something, so that the payment may be in what was typed.  What no bank has shown yet is no
        part of the records, and is said last.
        """
        today = self.moved.today
        on_top = self.was.get(f"bank/{self.moved.card}/in-all/waiting_total", _NOTHING)
        held = Decimal(self.now[f"cash/{self.moved.card}/each-day/{today}"]) - Decimal(on_top)
        if self.was[page] == NO_AMOUNT and self.moved.more(self.moved.card, today) and held >= 0:
            self.now[page] = BETWEEN.join([
                figure_text(-held), _NOTHING, figure_text(held),
                *([figure_text(-Decimal(on_top))] if Decimal(on_top) else []),
            ])

    def _history(self, said: "list[str]") -> str:
        """Each balance typed, the newest first: what was typed, the ledger's and the correction.

        Where its day goes by the bank, the bank's figure stands after what was typed.
        """
        rows, at = [], 0
        for one in reversed(self.moved.typed):
            corrected = self._corrected(one.day)
            rows += [said[at], *([figure_text(abs(one.sets))] if one.by_the_bank else [])]
            rows += [figure_text(abs(one.sets - corrected)), figure_text(-corrected)]
            at += 3
        return BETWEEN.join([*rows, *said[at:]])

    def _corrected(self, day: date) -> Decimal:
        """What the balance typed for *day* puts the card's books right by."""
        return Decimal(self.now.get(
            f"line/linked-Liability-{self.moved.card}/{day}/no-paycheck", _NOTHING,
        ))

    def _card_page(self, page: str, ends_with: "list[str]") -> str:
        """The card's page: its line of what is owed, as it is and with no sign, then its boxes."""
        said = Said(self.was[page])
        names = [
            name for name in self.was if name.startswith(f"card/{self.moved.card}/owes/")
            and self.was[name] != self.now[name]
        ]
        was, now = ([reading[name] for name in names] for reading in (self.was, self.now))
        after = said.run(was, now)
        if after is not None:
            said.run(*([one.lstrip("-") for one in run] for run in (was, now)), after)
        said.each(becomes(self.owes(), dollars=False))
        told = said.text().split(BETWEEN)
        was, now = (
            [amount for name in ends_with if name in reading
             for amount in Said(reading[name]).was]
            for reading in (self.was, self.now)
        )
        if was and told[-len(was):] == was:
            told[-len(was):] = now
        return BETWEEN.join(told)

    def _agreement(self, page: str) -> None:
        """The card's books beside its bank's: what they come to in all, then a row a day.

        Raises:
            ValueError: The page does not say the days it is read to say.
        """
        days = [day for day in self.moved.days_beside_the_bank() if day >= self.moved.first]
        was, now = (
            [amount for day in days for amount in self._row_beside_the_bank(reading, day)]
            for reading in (self.was, self.now)
        )
        said = self.was[page].split(BETWEEN)
        if said[-len(was):] != was:
            raise ValueError(f"{page} does not say its days as it is read to")
        head = Said(BETWEEN.join(said[:-len(was)]))
        in_all = f"bank/{self.moved.card}/in-all"
        names = [f"{in_all}/{of}" for of in ("asserted_total", "asserted_gross", "standing_gap")]
        head.run(*([reading[name] for name in names] for reading in (self.was, self.now)))
        self.now[page] = BETWEEN.join([head.text(), *now])

    def _row_beside_the_bank(self, reading: "dict[str, str]", day: date) -> "Iterator[str]":
        """What one day of the comparison says: some figures always, some where they are not 0.

        What the bank has yet to post by then is said only of a day it has a balance for.
        """
        of = f"bank/{self.moved.card}/{day}"
        priced = reading[f"{of}/bank_balance"] != "None"
        for figure, always in (
            ("bank_lines", True), ("recorded", True), ("waiting", False), ("early", False),
            ("caught_up", False), ("residue", False), ("asserted", False), ("bank_balance", True),
            ("app_balance", True), ("gap", True), *[("waiting_through", False)] * priced,
        ):
            amount = reading[f"{of}/{figure}"]
            if amount != "None" and (always or Decimal(amount)):
                yield amount

    def _reconcile(self, page: str) -> None:
        """The card's Reconcile page, which opens with how far apart the two are.

        Raises:
            ValueError: It does not open so.
        """
        last = next(
            day for day in reversed(self.moved.days_beside_the_bank())
            if self.was[f"bank/{self.moved.card}/{day}/off_by"] != "None"
        )
        was, now = (list(self._opens(reading, last)) for reading in (self.was, self.now))
        said = self.was[page].split(BETWEEN)
        if said[:len(was)] != was:
            raise ValueError(f"{page} does not open with how far apart the card and its bank are")
        self.now[page] = BETWEEN.join([*now, *said[len(was):]])

    def _opens(self, reading: "dict[str, str]", day: date) -> "Iterator[str]":
        """How far apart the two are on *day*, what each has, and what its bank has yet to post."""
        apart, bank, shekel, waits = (
            figure_text(abs(Decimal(reading[f"bank/{self.moved.card}/{day}/{figure}"])))
            for figure in ("off_by", "bank_balance", "app_balance", "waiting_through")
        )
        yield from (bank,) if apart == _NOTHING else (apart, bank, shekel)
        if waits != _NOTHING:
            yield waits


def _chart(said: "list[str]", start: int) -> "tuple[int, int]":
    """How many points the chart at *start* has, and how many series.

    At each point what everything comes to is what is owned, over its bands, less what is owed.

    Raises:
        ValueError: No run of amounts there is such a chart.
    """
    amounts = [Decimal(amount) for amount in said]
    for length in range((len(said) - start) // 3, 1, -1):
        for series in range(3, (len(said) - start) // length + 1):
            if any(amounts[start:start + length]) and all(
                amounts[start + point] == sum(
                    amounts[start + band * length + point] for band in range(1, series - 1)
                ) - amounts[start + (series - 1) * length + point]
                for point in range(length)
            ):
                return length, series
    raise ValueError("the savings page has no chart of what is owned less what is owed")
