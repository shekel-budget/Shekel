"""
Shekel Budget App -- how an account goes over the coming months, and what would mend it

An owner reads that checking gets low and asks why: did his bills bunch up on one paycheck, so
that he only needs to move some, or is it a bigger problem, where he must spend less or bring
money from savings (ruling#8071)?  :func:`months_ahead` answers for one account on one read
pass.  "Can I afford it?" asks it of the plan with a purchase in it and without one
(:mod:`app.services.purchase_answer`), so it is one calculation whatever the question.

**A paycheck is LOW when it ends under his Low Balance Threshold**, and by nothing between its
first day and its last: the ends are what he plans by, and what the Budget page marks.  A
balance that dips inside a paycheck and is back by its end is a :class:`Dip`, and the lowest
point (:attr:`MonthsAhead.lowest`) is the lowest DAY, whichever paycheck it is in.

**Bunched, or a bigger problem** (:class:`LowStretch`).  One low paycheck with the next one
back at the threshold or over it is bunched bills.  Paying *X* of its bills out of the next
paycheck lifts its end by *X* and changes no later end, so that alone mends it, as long as
enough of what is unpaid in it can wait.  A payment to a debt cannot: moved, it is late.  Two
or more low in a row, or one with no good paycheck after it, or too little that can wait, is a
bigger problem.

**What is said to mend it, each with one aim:**

* Moving bills brings that paycheck's end up to the threshold.
* Spending less in every paycheck (:class:`SpendLess`) brings every low end up to it.  *Y* less
  in each of *n* paychecks lifts the *n*-th end by *n* times *Y*, so the amount is the largest
  of each shortage over its count, rounded up to the cent.
* Money from savings brings checking back to $0.00 and no further (ruling#8091), so it is said
  only where a day is under $0.00: it is :attr:`MonthsAhead.lowest`'s shortage, needed by
  :attr:`MonthsAhead.first_short`'s day, and :attr:`MonthsAhead.once_back_to_zero` is how the
  plan goes with it.

**Six months of paychecks are looked at** (ruling#7678, ruling#8089), and one more only to see
whether the last of them is followed by a good one.

Boundary discipline (``CLAUDE.md`` Architecture): plain data out, no Flask import, no write and
no clock: what day it is comes from the read pass.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import date
from decimal import Decimal
from functools import cached_property
from itertools import groupby

from app.extensions import db
from app.models.account import Account
from app.services import cash_ledger
from app.services.account_category import is_liability_account
from app.services.balance_at import BalanceContext, cash_daily_balance_series, unpaid
from app.services.pay_calendar import DerivedPeriod
from app.services.template_amount_service import is_salary_linked_template
from app.services.transfer_legs import cell_key
from app.services.unpaid_item import UnpaidSide
from app.utils.money import ZERO, round_money_ceiling
from app.utils.period_projections import SIX_MONTHS

#: What the account holds at the end of each day looked at, in the days' order.
_EachDay = Mapping[date, Decimal]


@dataclass(frozen=True)
class DayBalance:
    """What the account holds at the end of one day.

    Attributes:
        day: The day.
        balance: What it holds, below zero where it is short.
    """

    day: date
    balance: Decimal

    @property
    def short_by(self) -> Decimal:
        """How far under $0.00 it is; zero where it is not."""
        return max(-self.balance, ZERO)


@dataclass(frozen=True)
class PaycheckAhead:
    """One paycheck looked at, and what the account holds as it ends.

    Attributes:
        period: The paycheck.
        end: What the account holds on its last day.
        low_by: How far that is under the Low Balance Threshold; zero where it is not.
    """

    period: DerivedPeriod
    end: Decimal
    low_by: Decimal

    @property
    def is_low(self) -> bool:
        """Whether it ends under the Low Balance Threshold."""
        return self.low_by > ZERO


@dataclass(frozen=True)
class Dip:
    """Days in a row under the threshold inside a paycheck that is back over it by its end.

    Attributes:
        first: The first of them.
        last: The last of them.
        lowest: The one that holds the least, the first where several tie.
    """

    first: date
    last: date
    lowest: DayBalance


@dataclass(frozen=True)
class Deposit:
    """Money coming in that is not pay: a tax refund, or a transfer from savings.

    Attributes:
        name: What its owner calls it.
        amount: What is still to come of it.
        day: The day it is due, or ``None`` for a transfer given no day.
    """

    name: str
    amount: Decimal
    day: date | None


@dataclass(frozen=True)
class CountsOn:
    """The money that is not pay in the good paycheck after a low one, which would be low too.

    Attributes:
        deposits: Each of it still to come there, the largest first.
        end_without: What the account would hold as that paycheck ends without any of it.
    """

    deposits: tuple[Deposit, ...]
    end_without: Decimal


@dataclass(frozen=True)
class LowStretch:
    """A low paycheck, and every low one right after it.

    Attributes:
        paychecks: They, in order.
        next_good: The paycheck after them, which ends at the threshold or over it; ``None``
            where the saved paychecks end first.
        is_bunched: Whether moving bills to the next paycheck is all it needs (the module
            docstring has the rule).  What to move is its one paycheck's
            :attr:`PaycheckAhead.low_by`, and :attr:`next_good` is where to.
        counts_on: What :attr:`next_good` would end low without; ``None`` where its pay alone
            keeps it from that.
    """

    paychecks: tuple[PaycheckAhead, ...]
    next_good: PaycheckAhead | None
    is_bunched: bool
    counts_on: CountsOn | None


@dataclass(frozen=True)
class SpendLess:
    """How much less to spend in every paycheck for none to end low.

    Attributes:
        amount: The amount, each paycheck.
        starting: The paycheck it starts in: the running one where that one ends low and has
            that much left that can wait, else the next.
        leaves_low: The running paycheck, where it ends low and too little is left in it to
            change that; ``None`` otherwise.
    """

    amount: Decimal
    starting: DerivedPeriod
    leaves_low: PaycheckAhead | None


@dataclass(frozen=True)
class MonthsAhead:
    """How an account goes over the paychecks looked at, and what would mend it.

    Attributes:
        each_day: What it holds at the end of each day, from the pass's own.
        paychecks: The paychecks, from the running one.
        dips: The days it is under the threshold inside a paycheck that does not end low.
        low: The paychecks that end low, those in a row together.
        spend_less: What spending less would take; ``None`` where nothing ends low, where
            moving bills out of one paycheck is all there is to do, and where the running
            paycheck alone is low with too little left in it to change that.
        once_back_to_zero: How it goes once :attr:`lowest`'s shortage has been brought in on
            :attr:`first_short`'s day; ``None`` where it is never short.
    """

    each_day: _EachDay
    paychecks: tuple[PaycheckAhead, ...]
    dips: tuple[Dip, ...]
    low: tuple[LowStretch, ...]
    spend_less: SpendLess | None
    once_back_to_zero: MonthsAhead | None = None

    @cached_property
    def lowest(self) -> DayBalance:
        """The day it holds the least, the first of them where several tie."""
        day = min(self.each_day, key=self.each_day.__getitem__)
        return DayBalance(day, self.each_day[day])

    @cached_property
    def first_short(self) -> DayBalance | None:
        """The first day it is under $0.00, or ``None`` where it never is."""
        return next(
            (
                DayBalance(day, balance) for day, balance in self.each_day.items()
                if balance < ZERO
            ),
            None,
        )

    @property
    def is_short(self) -> bool:
        """Whether the account goes under $0.00 at all."""
        return self.first_short is not None

    @property
    def is_bigger_problem(self) -> bool:
        """Whether moving bills to the next paycheck is not enough for some low one."""
        return any(not stretch.is_bunched for stretch in self.low)

    @property
    def last_day(self) -> date:
        """The last day looked at, which is the last paycheck's own."""
        return self.paychecks[-1].period.end_date


def months_ahead(
    account: Account, ctx: BalanceContext, low_balance: Decimal,
    counted_from: date | None = None,
) -> MonthsAhead:
    """Return how *account* goes over the coming months, and what would mend it.

    Args:
        account: The account, one that holds cash.
        ctx: The owner's read pass, with a purchase he is trying in it or none.  A saved
            paycheck covers its day.
        low_balance: His Low Balance Threshold, the amount under which a balance is low.
        counted_from: The day whose paycheck the six months are counted from, one a saved
            paycheck covers; the pass's own by default.  Those before it are looked at too: a
            plan short on the way there is short.

    Returns:
        The :class:`MonthsAhead`.

    Raises:
        ForeignAccountError: The account is another owner's.
        BaselineMissingError: The owner has no baseline scenario, so no balance.
    """
    looked_at, after = _paychecks_looked_at(ctx, counted_from or ctx.as_of)
    followed = [*looked_at, *after]
    held = cash_daily_balance_series(
        account, ctx, ctx.as_of, followed[-1].end_date,
    )
    plan = _Plan(_Unpaid(account, ctx), low_balance, tuple(looked_at), tuple(after))
    as_planned = plan.goes(held)
    if as_planned.first_short is None:
        return as_planned
    return replace(as_planned, once_back_to_zero=plan.goes({
        day: balance + (
            as_planned.lowest.short_by if day >= as_planned.first_short.day else ZERO
        )
        for day, balance in held.items()
    }))


def _paychecks_looked_at(
    ctx: BalanceContext, counted_from: date,
) -> tuple[list[DerivedPeriod], list[DerivedPeriod]]:
    """Return the saved paychecks looked at, from the running one, and the one after them.

    As many as arrive in six months, counted from the one *counted_from* is in, or as many as
    are saved.

    Args:
        ctx: The owner's read pass.
        counted_from: A day one of his saved paychecks covers.

    Returns:
        The paychecks, at least one, and the next saved one, or none where that is the last.
    """
    saved = list(ctx.reported_periods())
    ahead = max(ctx.calendar().cadence.paychecks_within(SIX_MONTHS), 1)
    through = ctx.reported_periods().containing_index(counted_from) + ahead
    return (
        [period for period in saved[:through] if period.end_date >= ctx.as_of],
        saved[through:through + 1],
    )


class _Unpaid:
    """What is still to be paid and received on the account, a paycheck at a time.

    It is asked of the few paychecks that end low and the ones after them, so a plan with none
    prices nothing.
    """

    def __init__(self, account: Account, ctx: BalanceContext) -> None:
        """Hold the account and the read pass.

        Args:
            account: The account.
            ctx: The owner's read pass.
        """
        self._account = account
        self._ctx = ctx

    def can_wait_in(self, period: DerivedPeriod) -> Decimal:
        """Return how much money still to leave in *period* its owner could put off.

        What is left of each bill, envelope and transfer there, and the purchase being tried
        where it is bought there from this account: putting it off is one way he moves money
        (ruling#8071).  A payment to a debt is none of it.

        Args:
            period: The paycheck.
        """
        waiting = [
            side for side in self._sides_in(period)
            if not side.is_income and not _pays_a_debt(side)
        ]
        tried = self._ctx.tried
        bought = (
            tried.amount if tried is not None and tried.account.id == self._account.id
            and period.covers(tried.day) else ZERO
        )
        return sum((left for _side, left in self._priced(waiting)), bought)

    def not_pay_in(self, period: DerivedPeriod) -> tuple[Deposit, ...]:
        """Return the money still to come in *period* that is not pay, the largest first.

        Args:
            period: The paycheck.
        """
        coming = [
            side for side in self._sides_in(period) if side.is_income and not _is_pay(side)
        ]
        return tuple(sorted(
            (
                Deposit(side.name, left, side.item.days.money_day)
                for side, left in self._priced(coming) if left > ZERO
            ),
            key=lambda deposit: -deposit.amount,
        ))

    def _sides_in(self, period: DerivedPeriod) -> list[UnpaidSide]:
        """Return the account's side of each item unpaid in *period*."""
        return [
            side for side in unpaid(self._ctx).on(self._account.id)
            if side.item.paychecks.now_in.period_id == period.period_id
        ]

    def _priced(self, sides: list[UnpaidSide]) -> list[tuple[UnpaidSide, Decimal]]:
        """Return each of *sides* with what is left to pay or receive of it."""
        money = cash_ledger.money_by_key(
            [side.plan for side in sides], self._ctx.amounts(),
        )
        return [(side, money[cell_key(side.plan)].left) for side in sides]


def _pays_a_debt(side: UnpaidSide) -> bool:
    """Return whether the money leaving on *side* pays a loan or a card, so cannot wait."""
    return side.item.is_transfer and is_liability_account(
        db.session.get(Account, side.item.accounts.to_account_id),
    )


def _is_pay(side: UnpaidSide) -> bool:
    """Return whether the money arriving on *side* is a paycheck, which a salary profile pays."""
    return not side.item.is_transfer and is_salary_linked_template(side.item.definition)


@dataclass(frozen=True)
class _Plan:
    """What :func:`months_ahead` reads every balance against.

    Attributes:
        unpaid: What is still to be paid and received.
        low_balance: The amount under which a balance is low.
        looked_at: The paychecks looked at, from the running one.
        after: The saved one after them, or none.
    """

    unpaid: _Unpaid
    low_balance: Decimal
    looked_at: tuple[DerivedPeriod, ...]
    after: tuple[DerivedPeriod, ...]

    def goes(self, held: _EachDay) -> MonthsAhead:
        """Return how the account goes where it holds *held*.

        Args:
            held: What it holds at the end of each day, from the pass's own to the last of the
                paycheck after those looked at.
        """
        paychecks = tuple(self._ends(self.looked_at, held))
        low = self._low(paychecks, tuple(self._ends(self.after, held)))
        last = self.looked_at[-1].end_date
        return MonthsAhead(
            each_day={day: balance for day, balance in held.items() if day <= last},
            paychecks=paychecks,
            dips=tuple(
                dip for paycheck in paychecks if not paycheck.is_low
                for dip in self._dips([
                    DayBalance(day, balance) for day, balance in held.items()
                    if paycheck.period.covers(day)
                ])
            ),
            low=low,
            spend_less=self._spend_less(paychecks, low),
        )

    def _ends(self, periods: Sequence[DerivedPeriod], held: _EachDay) -> list[PaycheckAhead]:
        """Return each of *periods* with what the account holds as it ends."""
        return [
            PaycheckAhead(
                period, held[period.end_date],
                max(self.low_balance - held[period.end_date], ZERO),
            )
            for period in periods
        ]

    def _dips(self, days: list[DayBalance]) -> list[Dip]:
        """Return the runs of *days*, one paycheck's, under the threshold."""
        runs = [
            list(run) for is_under, run in groupby(
                days, key=lambda each: each.balance < self.low_balance,
            )
            if is_under
        ]
        return [
            Dip(run[0].day, run[-1].day, min(run, key=lambda each: each.balance))
            for run in runs
        ]

    def _low(
        self, paychecks: tuple[PaycheckAhead, ...], after: tuple[PaycheckAhead, ...],
    ) -> tuple[LowStretch, ...]:
        """Return the paychecks that end low, those in a row together.

        Args:
            paychecks: Those looked at.
            after: The one after them, or none.  It is counted where it is low as well and
                right after a low one, since that one is then low twice in a row.
        """
        followed = [*paychecks, *after]
        stretches = []
        for is_low, run in groupby(enumerate(followed), key=lambda each: each[1].is_low):
            together = list(run)
            if not is_low or together[0][0] >= len(paychecks):
                continue
            next_good = next(iter(followed[together[-1][0] + 1:]), None)
            stretches.append(self._stretch(
                tuple(paycheck for _at, paycheck in together), next_good,
            ))
        return tuple(stretches)

    def _stretch(
        self, low: tuple[PaycheckAhead, ...], next_good: PaycheckAhead | None,
    ) -> LowStretch:
        """Return *low*, in a row, as bunched bills or a bigger problem.

        Args:
            low: The low paychecks.
            next_good: The paycheck after them, or ``None``.
        """
        return LowStretch(
            paychecks=low,
            next_good=next_good,
            is_bunched=(
                len(low) == 1 and next_good is not None
                and self.unpaid.can_wait_in(low[0].period) >= low[0].low_by
            ),
            counts_on=None if next_good is None else self._counts_on(next_good),
        )

    def _counts_on(self, next_good: PaycheckAhead) -> CountsOn | None:
        """Return the money that is not pay *next_good* would end low without, or ``None``.

        Args:
            next_good: The paycheck after a low one, which does not end low.
        """
        deposits = self.unpaid.not_pay_in(next_good.period)
        end_without = next_good.end - sum((one.amount for one in deposits), ZERO)
        return CountsOn(deposits, end_without) if end_without < self.low_balance else None

    def _spend_less(
        self, paychecks: tuple[PaycheckAhead, ...], low: tuple[LowStretch, ...],
    ) -> SpendLess | None:
        """Return what spending less in every paycheck would take, or ``None``.

        Args:
            paychecks: Those looked at, the running one first.
            low: Those that end low.
        """
        if not low or (len(low) == 1 and low[0].is_bunched):
            return None
        running = paychecks[0]
        if running.is_low:
            from_now = _less_each(paychecks)
            if from_now <= self.unpaid.can_wait_in(running.period):
                return SpendLess(from_now, running.period, leaves_low=None)
        later = _less_each(paychecks[1:])
        if later == ZERO:
            return None
        return SpendLess(
            later, paychecks[1].period, leaves_low=running if running.is_low else None,
        )


def _less_each(paychecks: Sequence[PaycheckAhead]) -> Decimal:
    """Return how much less to spend in each of *paychecks* for none to end low.

    Args:
        paychecks: The paychecks, from the first one spent less in.

    Returns:
        The largest of each one's shortage over how many paychecks had been spent less in by
        its end, rounded up to the cent; zero where none is low.
    """
    return max(
        (
            round_money_ceiling(paycheck.low_by / count)
            for count, paycheck in enumerate(paychecks, start=1)
        ),
        default=ZERO,
    )


__all__ = [
    "CountsOn",
    "DayBalance",
    "Deposit",
    "Dip",
    "LowStretch",
    "MonthsAhead",
    "PaycheckAhead",
    "SpendLess",
    "months_ahead",
]
