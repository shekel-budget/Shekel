"""
Shekel Budget App -- whether an owner can afford a purchase, and why

He types what something costs, the day he would buy it and what he would pay with, and reads
Yes, "Yes, but it gets low", or No (step#7085).  This module is that answer and the figures its
reason is told in.

**It reads two read passes and works out no balance.**  One is the plan as it is and the other
is the same plan holding the purchase (:mod:`app.services.tried_purchase`), opened here on the
same owner and the same day so the two cannot be of different plans.  Every figure is a balance
:mod:`app.services.balance_at` gives one of them, so what he reads is what his plan would show
once he added the purchase.

**What is judged is checking, on every single day** (ruling#7681 and step#7085's decisions of
2026-12-30).  A card's balance is money owed and has no $0.00 to stay above, so a purchase on a
card is judged by the account that pays the card, which it reaches through the card's payment.
Paycheck ends alone would hide a balance that dips and recovers inside one.

**A plan already under $0.00 is a no, whatever the purchase does to it** (ruling#7680).  A
purchase on a card that Unplanned money covers can put the plan's shortage off, since that
money is then no longer waiting to be spent from checking.  It is still a no: "Yes" is said
only when no balance is under $0.00 without it either.

Boundary discipline (``CLAUDE.md`` Architecture): plain data out, no Flask import, no write
and no clock: what day it is comes from the read pass.
"""

from __future__ import annotations

import enum
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from app import ref_cache
from app.enums import AcctTypeEnum, OneTimeAnswerEnum
from app.extensions import db
from app.models.account import Account
from app.services.account_projection import is_revolving
from app.services.account_service import active_accounts_query
from app.services.balance_at import (
    BalanceContext,
    balance_at,
    card_payments_through,
    cash_daily_balance_series,
    forward_balances,
)
from app.services.card_payoff import card_payment_on, payer_account_id
from app.services.pay_calendar import DerivedPeriod
from app.services.tried_purchase import TriedPurchase, is_bought_from
from app.services.unplanned_answer import answer_to_add
from app.utils.dates import days_in_range
from app.utils.money import ZERO
from app.utils.period_projections import SIX_MONTHS

#: What one account holds at the end of each day looked at, in the days' order.
_EachDay = Mapping[date, Decimal]


class Verdict(enum.Enum):
    """Whether the owner can afford the purchase.

    Members:
        YES: Checking stays at or above his Low Balance Threshold on every day looked at.
        LOW: It goes under that and never under $0.00: "Yes, but it gets low".
        NO: It is under $0.00 on some day, with the purchase or without it.
    """

    YES = "yes"
    LOW = "low"
    NO = "no"


@dataclass(frozen=True)
class DayBalance:
    """What checking holds at the end of one day.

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
class WayItGoes:
    """The two days of one plan an answer is told by.

    Attributes:
        lowest: The day checking holds the least, the first of them where several tie.
        first_short: The first day it is under $0.00, or ``None`` where it never is.
    """

    lowest: DayBalance
    first_short: DayBalance | None

    @property
    def is_short(self) -> bool:
        """Whether checking goes under $0.00 at all."""
        return self.first_short is not None


@dataclass(frozen=True)
class PaycheckEnd:
    """What checking holds as one paycheck ends, for the chart.

    Attributes:
        day: The paycheck's last day.
        with_it: What it holds then with the purchase in the plan.
        without_it: What it holds then as the plan is.
    """

    day: date
    with_it: Decimal
    without_it: Decimal


@dataclass(frozen=True)
class Compared:
    """The account the answer is about, with the purchase in the plan and without it.

    Attributes:
        account: The purchase's own checking account, or the one that pays its card.
        with_it: How it goes with the purchase.
        without_it: How it goes as the plan is.
        is_worse_later: Whether any day after the purchase's own holds less with it than
            without.  Not so where Unplanned money covers it: that much was already counted
            as spent.
        ends: Each paycheck's end from the running one to the last looked at.
    """

    account: Account
    with_it: WayItGoes
    without_it: WayItGoes
    is_worse_later: bool
    ends: tuple[PaycheckEnd, ...]

    @property
    def is_short_sooner(self) -> bool:
        """Whether a plan already short goes under $0.00 on an earlier day with it."""
        return (
            self.with_it.is_short and self.without_it.is_short
            and self.with_it.first_short.day < self.without_it.first_short.day
        )

    @property
    def last_day(self) -> date:
        """The last day looked at, which is the last paycheck's own."""
        return self.ends[-1].day


@dataclass(frozen=True)
class OutOfUnplanned:
    """What the money set aside for one-time expenses does for the purchase.

    Attributes:
        name: What its owner calls that money.
        covered: How much of the purchase it covers, zero where the others left none.
        left: What is left of it in that paycheck afterwards.
        is_all: Whether that is the whole purchase.
    """

    name: str
    covered: Decimal
    left: Decimal
    is_all: bool


@dataclass(frozen=True)
class PurchaseAnswer:
    """Whether the owner can afford one purchase, and the figures that say why.

    Attributes:
        verdict: The answer.
        checking: The account it is judged by, with the purchase and without.
        unplanned: What Unplanned money covers of it; ``None`` where it is on top of that
            money, or its paycheck holds none to come out of.
        card_paid_on: For a purchase on a card, the day of the card payment that pays it,
            when it leaves checking; ``None`` where no payment by the last day looked at goes
            up because of it (:func:`_card_paid_on`), and for a purchase from checking, which
            leaves on its own day.
        in_savings: On a no, the least his savings accounts hold together on any day looked
            at; ``None`` on any other answer, and where he has no savings account.
    """

    verdict: Verdict
    checking: Compared
    unplanned: OutOfUnplanned | None
    card_paid_on: date | None
    in_savings: Decimal | None


def accounts_to_try(user_id: int) -> list[Account]:
    """Return the owner's accounts a purchase can be tried from, his checking ones first.

    So the first is one he most likely means, where nothing says which.  The page's list is
    drawn A to Z, as every list is.

    Args:
        user_id: The owner.
    """
    return sorted(
        (
            account for account in active_accounts_query(user_id, amortizing=False)
            if is_bought_from(account)
        ),
        key=lambda account: (is_revolving(account), account.sort_order, account.id),
    )


def purchase_answer(
    tried: TriedPurchase, ctx: BalanceContext, low_balance: Decimal,
) -> PurchaseAnswer:
    """Return whether the owner can afford *tried*, and why.

    Args:
        tried: The purchase (:func:`~app.services.tried_purchase.tried_purchase`), on an
            account of the pass's owner.
        ctx: His read pass without it, which has his plan and says what day it is.
        low_balance: His Low Balance Threshold, the amount under which a balance is low.

    Returns:
        The :class:`PurchaseAnswer`.

    Raises:
        ForeignAccountError: The account is another owner's.
        ValueError: The purchase is dated before the pass's day.
        BaselineMissingError: The owner has no baseline scenario, so no balance.
        RuntimeError: The purchase is on a card no payment pays, which no door makes.
    """
    trying = BalanceContext.build(ctx.user_id, as_of=ctx.as_of, tried=tried)
    paychecks = _paychecks_looked_at(tried, ctx)
    judged = _judged_account(tried.account)
    checking = _compared(judged, tried, ctx, trying, paychecks)
    verdict = _verdict(checking, low_balance)
    return PurchaseAnswer(
        verdict=verdict,
        checking=checking,
        unplanned=_out_of_unplanned(tried, ctx, trying),
        card_paid_on=_card_paid_on(tried.account, ctx, trying, checking.last_day),
        in_savings=(
            _least_in_savings(judged, ctx, checking.last_day)
            if verdict is Verdict.NO else None
        ),
    )


def _paychecks_looked_at(tried: TriedPurchase, ctx: BalanceContext) -> list[DerivedPeriod]:
    """Return the saved paychecks the answer looks at, from the running one on.

    Six months of them counted from the one the purchase is made in, as the dashboard's
    chart counts its own from the running one (ruling#7678), or as many as are saved.  Those
    before the purchase's are looked at too: a plan short on the way there is short.

    Args:
        tried: The purchase, on a day a saved paycheck covers.
        ctx: The owner's read pass without it.
    """
    saved = ctx.reported_periods()
    ahead = max(ctx.calendar().cadence.paychecks_within(SIX_MONTHS), 1)
    through = saved.containing_index(tried.day) + ahead
    return [period for period in list(saved)[:through] if period.end_date >= ctx.as_of]


def _judged_account(paid_with: Account) -> Account:
    """Return the account whose balance answers for a purchase paid with *paid_with*.

    Args:
        paid_with: The checking account or the card it would be bought from.

    Returns:
        *paid_with* itself, or the account its card's payment comes out of.
    """
    if not is_revolving(paid_with):
        return paid_with
    return db.session.get(Account, payer_account_id(paid_with))


def _compared(
    judged: Account, tried: TriedPurchase, ctx: BalanceContext, trying: BalanceContext,
    paychecks: list[DerivedPeriod],
) -> Compared:
    """Return *judged* on every day looked at, with the purchase in the plan and without it.

    Args:
        judged: The account the answer is about.
        tried: The purchase.
        ctx: The read pass without it.
        trying: The read pass with it.
        paychecks: The paychecks looked at (:func:`_paychecks_looked_at`).
    """
    last = paychecks[-1].end_date
    without_it = cash_daily_balance_series(judged, ctx, ctx.as_of, last)
    with_it = cash_daily_balance_series(judged, trying, ctx.as_of, last)
    return Compared(
        account=judged,
        with_it=_way_it_goes(with_it),
        without_it=_way_it_goes(without_it),
        is_worse_later=any(
            held < without_it[day] for day, held in with_it.items() if day > tried.day
        ),
        ends=tuple(
            PaycheckEnd(
                period.end_date, with_it[period.end_date], without_it[period.end_date],
            )
            for period in paychecks
        ),
    )


def _way_it_goes(each_day: _EachDay) -> WayItGoes:
    """Return the lowest day of *each_day* and the first under $0.00.

    Args:
        each_day: What the account holds at the end of each day looked at, earliest first.
    """
    days = [DayBalance(day, balance) for day, balance in each_day.items()]
    return WayItGoes(
        lowest=min(days, key=lambda each: each.balance),
        first_short=next((each for each in days if each.balance < ZERO), None),
    )


def _verdict(checking: Compared, low_balance: Decimal) -> Verdict:
    """Return the answer *checking* gives (the module docstring has the rule).

    Args:
        checking: The account judged, with the purchase and without.
        low_balance: The amount under which a balance is low.
    """
    if checking.with_it.is_short or checking.without_it.is_short:
        return Verdict.NO
    if checking.with_it.lowest.balance < low_balance:
        return Verdict.LOW
    return Verdict.YES


def _out_of_unplanned(
    tried: TriedPurchase, ctx: BalanceContext, trying: BalanceContext,
) -> OutOfUnplanned | None:
    """Return what the money set aside covers of the purchase, everything else counted first.

    What each pass says is left there: what the purchase takes is how much less that is with
    it in the plan.

    Args:
        tried: The purchase, on the side it is tried on.
        ctx: The read pass without it, which has what the others left.
        trying: The read pass with it, which has what it leaves.

    Returns:
        The :class:`OutOfUnplanned`, or ``None`` where the purchase is on top of that money
        or none is open there: its paycheck has none set aside, or closed what it had, which
        holds nothing now.
    """
    if tried.comes_out_of is None:
        return None
    paycheck = ctx.calendar().period_containing(tried.day)
    before, after = (
        answer_to_add(
            tried.account, paycheck, read,
            is_income=False, picked=OneTimeAnswerEnum.COMES_OUT,
        )
        for read in (ctx, trying)
    )
    if before is None or not before.money.is_open:
        return None
    covered = before.money.room - after.money.room
    return OutOfUnplanned(
        before.name, covered, after.money.room, is_all=covered == tried.amount,
    )


def _card_paid_on(
    paid_with: Account, ctx: BalanceContext, trying: BalanceContext, last: date,
) -> date | None:
    """Return the day of the card payment that pays the purchase, or ``None``.

    The first of the card's payments that comes to more with the purchase in the plan.  Read
    off the payments and not off checking's balance: where Unplanned money covers a purchase
    made the day before the card is paid, checking is told of both on one day and moves by
    nothing.

    Args:
        paid_with: The checking account or the card it would be bought from.
        ctx: The read pass without the purchase.
        trying: The read pass with it.
        last: The last day looked at.

    Returns:
        The day, or ``None`` for a purchase from checking, and for one no payment by *last*
        goes up for: the one that pays it comes later, or a credit on the card or the cash
        back it brings in pays for it and none ever will.
    """
    if not is_revolving(paid_with):
        return None
    payment = card_payment_on(paid_with.id).template
    as_it_is = {
        paid.dated_on: paid.amount
        for paid in card_payments_through(payment, ctx, last).held
    }
    return next(
        (
            paid.dated_on for paid in card_payments_through(payment, trying, last).held
            if paid.amount > as_it_is.get(paid.dated_on, ZERO)
        ),
        None,
    )


def _least_in_savings(judged: Account, ctx: BalanceContext, last: date) -> Decimal | None:
    """Return the least the owner's savings accounts hold together on any day looked at.

    What a transfer into checking could come from (step#7085's decision of 2026-12-30): his
    active accounts that hold cash and are neither checking nor the account judged.  The
    least and not today's, since the plan may be spending them.

    Args:
        judged: The account the answer is about.
        ctx: The read pass without the purchase, which reaches no savings account.
        last: The last day looked at.

    Returns:
        The amount, or ``None`` where he has no such account.
    """
    checking = ref_cache.acct_type_id(AcctTypeEnum.CHECKING)
    savings = [
        account for account in active_accounts_query(ctx.user_id, amortizing=False)
        if account.account_type.is_liquid
        and account.account_type_id != checking and account.id != judged.id
    ]
    if not savings:
        return None
    held = forward_balances(
        {account: balance_at(account, ctx, ctx.as_of) for account in savings},
        ctx, days_in_range(ctx.as_of, last),
    )
    return min(sum(on_one_day, ZERO) for on_one_day in zip(*held.values(), strict=True))


__all__ = [
    "Compared",
    "DayBalance",
    "OutOfUnplanned",
    "PaycheckEnd",
    "PurchaseAnswer",
    "Verdict",
    "WayItGoes",
    "accounts_to_try",
    "purchase_answer",
]
