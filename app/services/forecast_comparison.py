"""
Shekel Budget App -- How close a finished paycheck came to what Shekel showed

step#7101: what a forecast written down months before (:mod:`app.models.kept_forecast`) showed
for a paycheck's last day, what the paycheck came to, and what made the difference, item by
item.  :func:`how_close` is the one door.

**Both balances are sums of parts, so the parts of their difference are all of it.**  What was
shown is what every item had moved by the day the forecast was kept, plus what was still to
come by the paycheck's last day; what it came to is the balance the Budget screen shows today,
as the steps it is made of (:func:`app.services.balance_at.itemized_steps`).  Taken from each
other item by item, nothing is left over to explain.

**Checking and its cards are taken together**, so an item planned from checking and bought on
the card is one item, and a payment from one to the other cancels.  Each bank dates its own side
of that payment, and it is one payment: it counts on both on the day it has on checking, or one
that left checking February 12 and reached the card the 13th would be half in and half out of
the paycheck between them.  What is left of a card is how much more is owed on it than was shown,
which checking has not paid::

    came to - shown  =  every item's difference  +  how much more is owed on each card

**Close is judged with timing set aside**, by the owner's two settings (ruling#7897,
ruling#7898).  Money that only came early or late by no more days than he allows does not count,
and neither does what is more owed on a card, which he has spent though checking has not::

    apart from timing  =  the difference  -  what came early or late within the days he allows
                                          -  how much more is owed on each card
    close              =  that, up or down, is no more than the amount he set

A thing late by more than that counts whole.  Worked: checking came out $60.00 higher than shown,
because a $100.00 bill was paid 3 days after the paycheck ended and $40.00 more was spent than
planned.  $60.00 - $100.00 is $40.00 lower with timing set aside.

**Nothing here is stored**: what a paycheck came to, and whether that was close, is worked out on
each view from the records and the settings as they stand (``CLAUDE.md`` rule 14).

Boundary discipline (``CLAUDE.md`` Architecture): the read pass in, plain values out, no Flask
import, no write, no clock read.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass, replace
from datetime import date
from decimal import Decimal
from enum import Enum, auto
from typing import NamedTuple

from sqlalchemy import ColumnElement, func, select
from sqlalchemy.orm import selectinload

from app.enums import CardItemKindEnum, ItemlessMoneyEnum
from app.extensions import db
from app.models.account import Account
from app.models.kept_forecast import KeptForecast, KeptForecastItem, KeptForecastMove
from app.models.user import UserSettings
from app.services.account_projection import is_revolving
from app.services.account_resolver import resolve_cash_flow_set
from app.services.balance_at import BalanceContext, itemized_steps
from app.services.bank_file_coverage import covered_runs
from app.services.card_item import held_items_on
from app.services.cash_flow_set import CashFlowSet
from app.services.forecast_things import (
    THE_ONLY_ONE,
    Occurrence,
    Thing,
    bill_of,
    leftovers_today,
    money_of,
    names_today,
    occurrence_kept,
    occurrence_of,
    thing_of,
    things_kept,
)
from app.services.pay_calendar import PayCalendar
from app.utils.dates import add_months
from app.utils.leftover import LeftoverSetting
from app.utils.money import ZERO

#: How long before a paycheck ends the forecast it is compared with was kept, at the least.
MONTHS_BEFORE = 3

#: Money a card works out ahead with no item, by the card's own item it is recorded under once
#: it happens: the two are one thing, or interest charged as planned would read as interest that
#: never came and a charge nobody planned.
_RECORDED_AS = {
    CardItemKindEnum.INTEREST: ItemlessMoneyEnum.CARD_INTEREST,
    CardItemKindEnum.CASH_BACK: ItemlessMoneyEnum.CASH_BACK,
}


class Why(Enum):
    """What made an item's part of a difference.

    Members:

      ``LATE``              -- planned by the paycheck's last day, and came or is planned after it.
                               Money no item holds is never this, nor the next.
      ``EARLY``             -- planned after the paycheck's last day, and came by it.
      ``ADDED_SINCE``       -- it was not in the plan.
      ``NO_LONGER_PLANNED`` -- it was, and is gone.
      ``PUT_IN_LATER``      -- recorded or changed since, for a day the forecast had counted.
      ``AMOUNT_OFF``        -- it came to more or less than planned, whatever came and went.
    """

    LATE = auto()
    EARLY = auto()
    ADDED_SINCE = auto()
    NO_LONGER_PLANNED = auto()
    PUT_IN_LATER = auto()
    AMOUNT_OFF = auto()


#: The reasons for money planned by a paycheck's last day that had not come by it.
_LEFT_THE_PLAN = (Why.LATE, Why.NO_LONGER_PLANNED)

#: The reasons for money that came by it and was not planned by it.
_CAME_UNPLANNED = (Why.EARLY, Why.ADDED_SINCE, Why.PUT_IN_LATER)


@dataclass(frozen=True)
class ItemDifference:
    """One item that came out different, or money no item holds that did.

    Attributes:
        thing: Which it is; :attr:`~app.services.forecast_things.Thing.money_kind` says so for
            money no item holds.
        name: What it is called now, or was when the forecast was kept if it is gone; ``None``
            for money no item holds.
        planned: What the forecast had still to come of it by the paycheck's last day, signed
            into the account: money out is below zero.
        came: What has moved of it since the forecast was kept, by that day, signed the same.
        why: What made the difference, each amount signed the same way and none of them zero.
            They add up to :attr:`difference`.
        days_off: What of it came early or late, by how many days off it was.
    """

    thing: Thing
    name: str | None
    planned: Decimal
    came: Decimal
    why: "dict[Why, Decimal]"
    days_off: "dict[int, Decimal]"

    @property
    def difference(self) -> Decimal:
        """How much higher it left checking than the forecast had it: below zero is lower."""
        return self.came - self.planned

    @property
    def amount_off(self) -> "tuple[Decimal, Decimal]":
        """What was planned and what it came to, less what every other reason accounts for.

        They differ by :attr:`Why.AMOUNT_OFF` and by nothing else, signed as :attr:`planned` and
        :attr:`came` are.  Of $300.00 planned, $100.00 came late and the other $200.00 as
        $230.00: planned $200.00, came to $230.00.
        """
        never_came = sum((self.why.get(one, ZERO) for one in _LEFT_THE_PLAN), ZERO)
        never_planned = sum((self.why.get(one, ZERO) for one in _CAME_UNPLANNED), ZERO)
        return self.planned + never_came, self.came - never_planned

    def early_or_late(self, within_days: int) -> Decimal:
        """Return what of it came early or late by *within_days* days or fewer."""
        return sum((amount for days, amount in self.days_off.items() if days <= within_days), ZERO)


@dataclass(frozen=True)
class CardDifference:
    """How much more is owed on a card than the forecast showed.

    Attributes:
        card: The card.
        shown: Its balance as the forecast showed it for the paycheck's last day: what is owed is
            below zero.  For a card added since, its balance the day the forecast was kept.
        came_to: Its balance that day by today's records, signed the same.

    A payment from checking is in both from the day it is out of checking (the module docstring),
    so for the days it is on its way less is owed here than on the card's own page.
    """

    card: Account
    shown: Decimal
    came_to: Decimal

    @property
    def more_owed(self) -> Decimal:
        """How much more is owed on it than was shown, which checking has not paid."""
        return self.shown - self.came_to


@dataclass(frozen=True)
class Judged:
    """Whether a finished paycheck came close to what was shown, with timing set aside.

    Attributes:
        timing: What of the difference is only timing: money that came early or late by no more
            days than the owner allows, and what is more owed on a card than was shown.
        apart_from_timing: The rest of it: below zero is lower than shown.
        is_close: Whether the rest is no more, up or down, than the amount the owner set.
    """

    timing: Decimal
    apart_from_timing: Decimal
    is_close: bool


class Shown(NamedTuple):
    """What one forecast showed for a paycheck's last day.

    Attributes:
        kept_on: The day it was kept.
        balance: The balance it showed.
    """

    kept_on: date
    balance: Decimal


@dataclass(frozen=True)
class HowClose:
    """What Shekel showed for a finished paycheck, what it came to, and what made the difference.

    Attributes:
        account: The account the Budget screen opens on, whose balances these are.
        forecasts: What every forecast that speaks for the paycheck's last day showed for it,
            the oldest first.
        compared: Which of them it is compared with here.
        came_to: The balance the Budget screen shows for it now.
        items: Each item that came out different, the largest first.
        cards: Each card, in the owner's order.
        files_reach: The day the bank's files reach, where that is before the paycheck's last day
            on checking or on a card, so money of it may still be put in: the earliest where it is
            on two.  ``None`` once they reach it.  An account no file was ever imported for is not
            waited for.
    """

    account: Account
    forecasts: "tuple[Shown, ...]"
    compared: Shown
    came_to: Decimal
    items: "tuple[ItemDifference, ...]"
    cards: "tuple[CardDifference, ...]"
    files_reach: date | None

    @property
    def difference(self) -> Decimal:
        """How much higher it came than was shown: below zero is lower."""
        return self.came_to - self.compared.balance

    def judged_by(self, user_settings: UserSettings) -> Judged:
        """Return whether that is close, by the owner's two settings (the module docstring)."""
        timing = sum(
            (item.early_or_late(user_settings.early_late_days) for item in self.items), ZERO,
        ) + sum((card.more_owed for card in self.cards), ZERO)
        apart_from_timing = self.difference - timing
        return Judged(
            timing=timing,
            apart_from_timing=apart_from_timing,
            is_close=abs(apart_from_timing) <= user_settings.close_within_amount,
        )


class _Amount(NamedTuple):
    """One amount of a balance, planned or moved.

    Attributes:
        thing: What it is of.
        occurrence: Which of its occurrences.
        day: The day the balance takes it in.
        net: What it moves the balance by.
        late_after: The last day it can move and not be late (:func:`_late_after`).
    """

    thing: Thing
    occurrence: Occurrence
    day: date
    net: Decimal
    late_after: date


@dataclass(frozen=True)
class _Side:
    """One of the accounts compared, as the forecast had it and as it is now.

    Attributes:
        account: The account.
        had_moved: What each thing had moved by the day the forecast was kept.
        planned: Each amount still to come then.
        now: Each amount of its balance today, what it opened with first.
        names: What each item was called then.
    """

    account: Account
    had_moved: "dict[Thing, Decimal]"
    planned: "list[_Amount]"
    now: "list[_Amount]"
    names: "dict[Thing, str]"

    def shown(self, ends_on: date) -> Decimal:
        """Return the balance the forecast showed for *ends_on*."""
        return sum(self.had_moved.values(), ZERO) + _sum(self.planned, through=ends_on)

    def came_to(self, ends_on: date) -> Decimal:
        """Return its balance on *ends_on* today: for checking, what the Budget screen shows."""
        return _sum(self.now, through=ends_on)


def how_close(
    ctx: BalanceContext, user_settings: UserSettings | None, ends_on: date,
    forecasts_back: int | None = None,
) -> HowClose | None:
    """Return how close the paycheck ending on *ends_on* came to what Shekel had shown for it.

    Compared with one of the forecasts that speak for that day.  They are counted back from the
    paycheck, the newest first at 0: one is kept a paycheck, so the same count is the same time
    ahead for every paycheck, whatever day each payday fell on.  Where the owner picks none, it
    is the last one kept :data:`MONTHS_BEFORE` months before that day or longer.  Where none is as
    old as either, it is the oldest.

    Args:
        ctx: The owner's read pass, holding no purchase its owner is only trying.
        user_settings: The owner's settings, which name the account the Budget screen opens on.
        ends_on: The last day of a finished paycheck, as the pay schedule has it now.
        forecasts_back: How many forecasts back from the newest, 0 or more, or ``None``.

    Returns:
        The :class:`HowClose`, or ``None`` where no forecast speaks for that day.

    Raises:
        ValueError: The paycheck has not ended by the pass's day.
    """
    if ends_on >= ctx.as_of:
        raise ValueError(
            f"The paycheck ending {ends_on} has not ended by {ctx.as_of}, so what it came to is "
            f"not known yet."
        )
    cash_flow = resolve_cash_flow_set(ctx.user_id, user_settings)
    if cash_flow is None:
        return None
    forecasts = _forecasts_for(cash_flow.balance.id, ends_on)
    if not forecasts:
        return None
    compared = _one_to_compare(forecasts, ends_on, forecasts_back)
    sides = _sides(ctx, cash_flow, compared.kept_on, ends_on)
    checking, *cards = sides
    return HowClose(
        account=checking.account,
        forecasts=forecasts,
        compared=compared,
        came_to=checking.came_to(ends_on),
        items=_items(ctx.user_id, sides, compared.kept_on, ends_on),
        cards=tuple(
            CardDifference(card.account, card.shown(ends_on), card.came_to(ends_on))
            for card in cards
        ),
        files_reach=min(
            (
                day for side in sides
                if (day := _files_reach(side.account.id)) is not None and day < ends_on
            ),
            default=None,
        ),
    )


def speaks_for(
    forecast: KeptForecast | type[KeptForecast], day: date,
) -> "bool | ColumnElement[bool]":
    """Return whether *forecast* says what the balance would be on *day*.

    It does for each day after the one it was kept, whose balance it holds as it was, through the
    last it reaches.  Asked of :class:`KeptForecast` itself, it is that as a query's filter.
    """
    return (forecast.kept_on < day) & (forecast.reaches_to >= day)


def _balance_shown(ends_on: date) -> "ColumnElement[Decimal]":
    """Return the balance a :class:`KeptForecast` showed for *ends_on*, as its query reads it.

    What every item had moved by the day the forecast was kept, plus what was still to come by
    *ends_on* (:mod:`app.models.kept_forecast`).
    """
    moved = select(func.sum(KeptForecastItem.moved)).where(
        KeptForecastItem.forecast_id == KeptForecast.id,
    ).correlate(KeptForecast)
    to_come = select(func.coalesce(func.sum(KeptForecastMove.amount), ZERO)).join(
        KeptForecastItem, KeptForecastItem.id == KeptForecastMove.item_id,
    ).where(
        KeptForecastItem.forecast_id == KeptForecast.id, KeptForecastMove.lands_on <= ends_on,
    ).correlate(KeptForecast)
    return moved.scalar_subquery() + to_come.scalar_subquery()


def _forecasts_for(account_id: int, ends_on: date) -> "tuple[Shown, ...]":
    """Return what each forecast of an account kept before *ends_on* showed for it, oldest first.

    Args:
        account_id: The account the Budget screen opens on.
        ends_on: The paycheck's last day.
    """
    kept = db.session.query(KeptForecast.kept_on, _balance_shown(ends_on)).filter(
        KeptForecast.account_id == account_id, speaks_for(KeptForecast, ends_on),
    ).order_by(KeptForecast.kept_on)
    return tuple(Shown(kept_on, balance) for kept_on, balance in kept)


def _one_to_compare(
    forecasts: "tuple[Shown, ...]", ends_on: date, forecasts_back: int | None,
) -> Shown:
    """Return which of *forecasts*, one or more and the oldest first, a paycheck is held up to.

    Args:
        forecasts: What each showed for the paycheck's last day.
        ends_on: That day.
        forecasts_back: How many back from the newest, or ``None`` for the last one kept
            :data:`MONTHS_BEFORE` months before or longer.
    """
    if forecasts_back is None:
        long_before = add_months(ends_on, -MONTHS_BEFORE)
        old_enough = [one for one in forecasts if one.kept_on <= long_before]
    else:
        old_enough = forecasts[:max(len(forecasts) - forecasts_back, 0)]
    return old_enough[-1] if old_enough else forecasts[0]


def _sides(
    ctx: BalanceContext, cash_flow: CashFlowSet, kept_on: date, ends_on: date,
) -> "list[_Side]":
    """Return each account compared: checking, then its cards.

    The cards are those of today, and any archived since that the forecast has.  One whose books
    open after *ends_on* held nothing of that paycheck and is left out.

    Args:
        ctx: The owner's read pass.
        cash_flow: Checking and its cards today.
        kept_on: The day the forecast was kept.
        ends_on: The paycheck's last day.
    """
    cards = {card.id: card for card in cash_flow.members}
    forecasts = {}
    for account, forecast in db.session.query(Account, KeptForecast).join(
        KeptForecast, KeptForecast.account_id == Account.id,
    ).filter(
        Account.user_id == ctx.user_id, KeptForecast.kept_on == kept_on,
    ).options(selectinload(KeptForecast.items).selectinload(KeptForecastItem.moves)):
        forecasts[account.id] = forecast
        if is_revolving(account):
            cards[account.id] = account
    del cards[cash_flow.balance.id]
    things = things_kept(ctx.user_id, (
        item for forecast in forecasts.values() for item in forecast.items
    ))
    kept = {
        account_id: [(things[item.id], item) for item in forecast.items]
        for account_id, forecast in forecasts.items()
    }
    leftovers = leftovers_today(ctx.user_id, set(things.values()))
    amounts_now = {
        account: amounts for account in (cash_flow.balance, *cards.values())
        if (amounts := _amounts_now(ctx, account))[0].day <= ends_on
    }
    sides = [
        _side(ctx, account, kept[account.id], leftovers, now) if account.id in kept
        else _side_added_since(account, kept_on, now)
        for account, now in zip(amounts_now, _each_payment_once(amounts_now.values()))
    ]
    return [
        replace(side, planned=planned)
        for side, planned in zip(sides, _each_payment_once(side.planned for side in sides))
    ]


def _each_payment_once(accounts: "Iterable[list[_Amount]]") -> "list[list[_Amount]]":
    """Return each account's amounts, a payment between two of them on the same day on both.

    That is the day it has on the first of them, checking before its cards: what checking came to
    is the Budget screen's own figure, so its days are the ones that stand.

    Args:
        accounts: Each account's amounts, checking's first.
    """
    days = {}

    def once(amount: _Amount) -> _Amount:
        """Return *amount*, on the day its payment has on the first account it is of."""
        if not amount.thing.is_transfer:
            return amount
        day = days.setdefault((amount.thing, amount.occurrence), amount.day)
        return amount._replace(day=day, late_after=day)

    return [[once(amount) for amount in amounts] for amounts in accounts]


def _side(
    ctx: BalanceContext, account: Account, kept: "list[tuple[Thing, KeptForecastItem]]",
    leftovers: "dict[Thing, LeftoverSetting]", now: "list[_Amount]",
) -> _Side:
    """Return an account as its forecast had it and as it is now.

    Args:
        ctx: The owner's read pass.
        account: The account.
        kept: Its forecast: which thing each part of it is now, and the part.
        leftovers: What happens to money left over of each bill and income in the forecasts.
        now: Each amount of its balance today.
    """
    recorded_as = _recorded_as(account)
    had_moved, planned = defaultdict(lambda: ZERO), []
    for thing, item in kept:
        had_moved[recorded_as.get(thing, thing)] += item.moved
        planned += [
            _filed(recorded_as, _Amount(
                thing, occurrence_kept(move), move.lands_on, move.amount,
                late_after=_late_after(leftovers.get(thing), move.lands_on, ctx.calendar()),
            ))
            for move in item.moves
        ]
    return _Side(
        account=account,
        had_moved=had_moved,
        planned=planned,
        now=now,
        names={thing: item.name for thing, item in kept},
    )


def _side_added_since(card: Account, kept_on: date, now: "list[_Amount]") -> _Side:
    """Return a card added since the forecast was kept, which so has none of that day.

    It is taken as it stood on *kept_on* by today's records, or as it opened if that was later,
    with nothing planned on it: what was owed before Shekel knew of the card is no miss of the
    forecast.

    Args:
        card: The card.
        kept_on: The day the forecasts compared were kept.
        now: Each amount of its balance today, what it opened with first.
    """
    opened, *since = now
    had_moved = defaultdict(lambda: ZERO)
    for amount in (opened, *(one for one in since if one.day <= kept_on)):
        had_moved[amount.thing] += amount.net
    return _Side(
        account=card,
        had_moved=had_moved,
        planned=[],
        now=now,
        names={},
    )


def _amounts_now(ctx: BalanceContext, account: Account) -> "list[_Amount]":
    """Return each amount of *account*'s balance today, what it opened with first."""
    recorded_as = _recorded_as(account)
    return [
        _filed(recorded_as, _Amount(
            thing_of(step.of), occurrence_of(step.of), step.day, step.net, late_after=step.day,
        ))
        for step in itemized_steps(account, ctx).steps
    ]


def _recorded_as(account: Account) -> "dict[Thing, Thing]":
    """Return a card's own items for interest and cash back, by the money each records."""
    return {
        bill_of(item.id): money_of(_RECORDED_AS[kind])
        for kind, item in held_items_on(account.id).items() if kind in _RECORDED_AS
    }


def _late_after(leftover: LeftoverSetting | None, day: date, calendar: PayCalendar) -> date:
    """Return the last day money planned for *day* can move and not be late.

    A bill's is that day.  An envelope's is the last of its paycheck: the plan takes the whole of
    it on payday, and it is there to be spent until the next one.  So of $100.00 for groceries,
    planned January 2, what the bank takes on January 16, the day after that paycheck ended, is 1
    day late and not 14.

    Args:
        leftover: What happens to money left over of its item, which says whether that is an
            envelope; ``None`` for one deleted since, a transfer, and money no item holds.
        day: The day it was planned for.
        calendar: The owner's pay calendar.
    """
    if leftover is None:
        return day
    paycheck = calendar.period_containing(day)
    if paycheck is None or not leftover.is_envelope_on(paycheck.start_date):
        return day
    return paycheck.end_date


def _filed(recorded_as: "dict[Thing, Thing]", amount: _Amount) -> _Amount:
    """Return *amount*, under the money it is where its item is only where that is recorded.

    Args:
        recorded_as: The card's own items, by the money each records (:func:`_recorded_as`).
        amount: The amount.  Such money comes round at no place of its own.
    """
    if amount.thing not in recorded_as:
        return amount
    return amount._replace(thing=recorded_as[amount.thing], occurrence=THE_ONLY_ONE)


def _items(
    user_id: int, sides: "list[_Side]", kept_on: date, ends_on: date,
) -> "tuple[ItemDifference, ...]":
    """Return each thing that came out different over all of *sides* together, largest first."""
    planned = _by_thing((side.planned for side in sides), ends_on)
    now = _by_thing((side.now for side in sides), ends_on)
    names = {}
    for side in sides:
        names |= side.names
    things = {thing for side in sides for thing in side.had_moved} | set(now)
    names |= names_today(user_id, things)
    found = []
    for thing in things:
        had_moved = sum((side.had_moved.get(thing, ZERO) for side in sides), ZERO)
        why, days_off = _why(had_moved, _rounds(planned[thing], now[thing], kept_on, ends_on))
        if why:
            found.append(ItemDifference(
                thing=thing,
                name=names.get(thing),
                planned=_sum(planned[thing], through=ends_on),
                came=_sum(now[thing], through=ends_on) - had_moved,
                why=why,
                days_off=days_off,
            ))
    return tuple(sorted(found, key=lambda one: (-abs(one.difference), one.thing)))


def _by_thing(
    accounts: "Iterable[list[_Amount]]", ends_on: date,
) -> "defaultdict[Thing, list[_Amount]]":
    """Return the amounts of all *accounts* together, by the thing each is of.

    **Money no item holds is never early or late**, so what comes of it after *ends_on* is left
    out.  A card's interest is one thing with no month on it: held against what comes later, a
    charge that was only smaller, with more charged in the months after, would read as late.
    """
    grouped = defaultdict(list)
    for amounts in accounts:
        for amount in amounts:
            if amount.day <= ends_on or amount.thing.money_kind is None:
                grouped[amount.thing].append(amount)
    return grouped


@dataclass(frozen=True)
class _Round:
    """One occurrence of a thing, as the forecast had it and as it is now.

    Attributes:
        planned: What the forecast had still to come of it, by day.
        now: Every amount of it today, by day.
        kept_on: The day the forecast was kept.
        ends_on: The paycheck's last day.
    """

    planned: "list[_Amount]"
    now: "list[_Amount]"
    kept_on: date
    ends_on: date

    @property
    def due(self) -> Decimal:
        """What it had still to come by the paycheck's last day."""
        return _sum(self.planned, through=self.ends_on)

    @property
    def due_after(self) -> Decimal:
        """What it had still to come after that day."""
        return _sum(self.planned, after=self.ends_on)

    @property
    def counted(self) -> Decimal:
        """What has moved of it on the days the forecast had counted already."""
        return _sum(self.now, through=self.kept_on)

    @property
    def came(self) -> Decimal:
        """What has moved of it since, by the paycheck's last day."""
        return _sum(self.now, after=self.kept_on, through=self.ends_on)

    @property
    def comes_after(self) -> Decimal:
        """What has moved of it after that day, or is planned to."""
        return _sum(self.now, after=self.ends_on)

    def early(self, amount: Decimal) -> "dict[int, Decimal]":
        """Return how many days early each part of *amount* came.

        Args:
            amount: What of it came by the paycheck's last day and was planned after it, signed
                as the difference it made.
        """
        first_planned = min((one.day for one in self.planned if one.day > self.ends_on),
                            default=None)
        return _by_days(amount, first_planned, [
            one for one in self.now if one.day <= self.ends_on
        ])

    def late(self, amount: Decimal) -> "dict[int, Decimal]":
        """Return how many days late each part of *amount* came, or is planned to.

        Args:
            amount: What of it was planned by the paycheck's last day and was not in by then,
                signed as the difference it made.
        """
        last_planned = max((one.late_after for one in self.planned if one.day <= self.ends_on),
                           default=None)
        return _by_days(amount, last_planned, [
            one for one in self.now if one.day > self.ends_on
        ])


def _by_days(
    crossed: Decimal, planned_day: date | None, amounts: "list[_Amount]",
) -> "dict[int, Decimal]":
    """Return how much of what crossed a paycheck's last day was how many days off.

    The amounts nearest their day account for it first, each as far as it goes: of $100.00 late,
    paid $60.00 after 5 days and $40.00 after 23, each part has its own days.

    Args:
        crossed: What crossed, signed as the difference it made.
        planned_day: The day it was planned for, on the side of the last day it left; ``None``
            where none was, and then nothing says how far off it is.
        amounts: Each amount of it on the side it came to.
    """
    if planned_day is None:
        return {}
    found = {}
    for days, amount in sorted((abs((one.day - planned_day).days), one.net) for one in amounts):
        part = min(abs(amount), abs(crossed)).copy_sign(crossed)
        crossed -= part
        found[days] = found.get(days, ZERO) + part
    return found


def _rounds(
    planned: "list[_Amount]", now: "list[_Amount]", kept_on: date, ends_on: date,
) -> "list[_Round]":
    """Return each occurrence of one thing, those planned the earliest first.

    Args:
        planned: What the forecast had still to come of it.
        now: Every amount of it today.
        kept_on: The day the forecast was kept.
        ends_on: The paycheck's last day.
    """
    planned_for, now_for = defaultdict(list), defaultdict(list)
    for grouped, amounts in ((planned_for, planned), (now_for, now)):
        for amount in sorted(amounts, key=lambda one: one.day):
            grouped[amount.occurrence].append(amount)
    return [
        _Round(planned_for.get(occurrence, []), now_for.get(occurrence, []), kept_on, ends_on)
        for occurrence in dict.fromkeys((*planned_for, *now_for))
    ]


def _why(
    had_moved: Decimal, rounds: "list[_Round]",
) -> "tuple[dict[Why, Decimal], dict[int, Decimal]]":
    """Return what made a thing's difference, each reason held to what it was really off.

    For each occurrence the forecast planned, money that crossed the paycheck's last day is late
    or early, as far as the occurrence is short or over.  The rest is an amount that was off, or
    an occurrence that is gone.

    Money on the days the forecast had counted already is set against what had moved.  What is
    over pays the planned occurrences it is of first, so a bill marked paid later for a day
    before the forecast is not off at all.  What is left was put in later, but where it only
    moved from one of those days to a day since.

    **Reasons that undo each other are not two reasons.**  A $600.00 item that is gone and
    $620.00 added to the same one is $20.00 more than planned, so where an item's reasons, late
    and early apart, do not all go one way, what they come to is one amount that was off.

    Args:
        had_moved: What the thing had moved by the day the forecast was kept.
        rounds: Its occurrences (:func:`_rounds`).

    Returns:
        ``{reason: amount}``, none of them zero, which add up to all that has moved of it by the
        paycheck's last day, less all the forecast had of it by then; and what of it was early
        or late, ``{days off: amount}``.
    """
    crossed, why = defaultdict(lambda: ZERO), defaultdict(lambda: ZERO)
    days_off = defaultdict(lambda: ZERO)
    unexplained = sum((one.counted for one in rounds), ZERO) - had_moved
    for one in rounds:
        if not one.planned:
            continue
        paid_before = _as_far_as(unexplained, one.counted)
        unexplained -= paid_before
        off = paid_before + one.came - one.due
        its_crossed = _as_far_as(off, one.due_after - one.comes_after)
        is_early = _as_far_as(its_crossed, one.due + one.due_after) != ZERO
        crossed[Why.EARLY if is_early else Why.LATE] += its_crossed
        for days, part in (one.early if is_early else one.late)(its_crossed).items():
            days_off[days] += part
        why[Why.AMOUNT_OFF if one.now else Why.NO_LONGER_PLANNED] += off - its_crossed
    unplanned = sum((one.came for one in rounds if not one.planned), ZERO)
    unexplained += unplanned
    added = _as_far_as(unexplained, unplanned)
    why[Why.ADDED_SINCE] += added
    why[Why.PUT_IN_LATER] += unexplained - added
    if min(why.values()) < ZERO < max(why.values()):
        why = {Why.AMOUNT_OFF: sum(why.values(), ZERO)}
    return (
        {reason: amount for reason, amount in (crossed | why).items() if amount != ZERO},
        days_off,
    )


def _sum(
    amounts: "Iterable[_Amount]", *, after: date = date.min, through: date = date.max,
) -> Decimal:
    """Return what *amounts* come to on the days after *after*, through *through*."""
    return sum((one.net for one in amounts if after < one.day <= through), ZERO)


def _as_far_as(amount: Decimal, limit: Decimal) -> Decimal:
    """Return as much of *amount* as *limit* has the same way: none where the two are opposite."""
    if amount * limit <= ZERO:
        return ZERO
    return min(amount, limit, key=abs)


def _files_reach(account_id: int) -> date | None:
    """Return the last day the bank's files for an account reach, or ``None`` with none."""
    runs = covered_runs(account_id)
    return runs[-1][1] if runs else None


__all__ = [
    "CardDifference",
    "HowClose",
    "ItemDifference",
    "Judged",
    "MONTHS_BEFORE",
    "Shown",
    "Why",
    "how_close",
    "speaks_for",
]
