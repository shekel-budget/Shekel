"""
Shekel Budget App -- The How close tab's figures, as its template draws them

Turns :func:`app.services.how_close_report.how_close_report`'s answer into words, magnitudes and
the two charts' series, so the template says "$25.00 higher" and works nothing out (step#7101,
ruling#7896).

**Every amount is said the way its reader thinks of it**: a bill's $100.00 is $100.00 planned,
not minus $100.00, and only what it did to the balance has a plus or a minus.

Route-tier: no query and no write.  The one ``float`` is at each chart's JSON, where the money is
drawn and never added up again.
"""

import json
from datetime import date
from decimal import Decimal
from typing import NamedTuple

from app.enums import ItemlessMoneyEnum
from app.models.user import UserSettings
from app.routes.analytics_view import diverging_bar
from app.services.forecast_comparison import HowClose, ItemDifference, Shown, Why
from app.services.how_close_report import FinishedPaycheck, HowCloseReport
from app.utils.dates import add_months, day_with_year_if_not_this, months_between
from app.utils.money import ZERO, money_text

#: The fewest whole months a forecast is said to be old in months; under that it is in days.
_SAID_IN_MONTHS_FROM = 2

#: How many of a reason's items are listed before the rest are folded away.
_LISTED_AT_FIRST = 6

#: How many names a reason's caption gives, where it has more items than this.
_NAMED_IN_A_LONG_CAPTION = 2

#: What money no item holds is called: Budget's own names for it.
_ITEMLESS_NAMES = {
    ItemlessMoneyEnum.OPENING: "What the account opened with",
    ItemlessMoneyEnum.TYPED_BALANCE: "Book vs bank",
    ItemlessMoneyEnum.CARD_INTEREST: "Card interest",
    ItemlessMoneyEnum.CASH_BACK: "Cash back",
}


class Off(NamedTuple):
    """How far off something is, as "$25.00 higher" says it.

    Attributes:
        amount: By how much, never below zero.
        word: ``"higher"``, ``"lower"``, or ``None`` where it is not off at all.
    """

    amount: Decimal
    word: str | None

    @classmethod
    def by(cls, signed: Decimal) -> "Off":
        """Return *signed*, below zero where it is lower, as an :class:`Off`."""
        if signed == ZERO:
            return cls(ZERO, None)
        return cls(abs(signed), "higher" if signed > ZERO else "lower")

    def __str__(self) -> str:
        """As a sentence has it: ``$25.00 higher``, or ``Exactly as shown``."""
        if self.word is None:
            return "Exactly as shown"
        return f"{money_text(self.amount)} {self.word}"


class Line(NamedTuple):
    """One item under a reason.

    Attributes:
        name: What it is called.
        amount: What this reason of it did to the balance, signed.
        planned: What was planned of it, where the reason is the amount; else ``None``.
        came: What it came to, the same.
    """

    name: str
    amount: Decimal
    planned: Decimal | None = None
    came: Decimal | None = None


class Row(NamedTuple):
    """One line of What made the difference: a reason with its items, or what is owed on a card.

    Attributes:
        title: The reason, or the card.
        caption: The items it is of in short, or what the card's amount means.
        amount: What it did to the balance, signed.
        side: Which side of the middle line its bar is on (:func:`~.analytics_view.diverging_bar`).
        bar_pct: How long the bar is.
        about: What the reason means in days, or ``None`` where its title says it all.
        lines: Its items, the largest first; none for a card.
        smaller: The rest of them, folded away.
        smaller_amount: What those come to together, signed.
    """

    title: str
    caption: str
    amount: Decimal
    side: str | None
    bar_pct: float
    about: str | None = None
    lines: tuple[Line, ...] = ()
    smaller: tuple[Line, ...] = ()
    smaller_amount: Decimal = ZERO


class Points(NamedTuple):
    """The slider over every forecast written for the paycheck, and the line above it.

    Attributes:
        oldest: The slider's left end: how many forecasts the oldest is from the newest, below
            zero.  Its right end is the newest, 0.
        at: Where the slider is, counted the same.
        said: What the forecast it is on showed, in words.
        chart_json: The line's series.
    """

    oldest: int
    at: int
    said: str
    chart_json: str


class HowCloseShown(NamedTuple):
    """Everything the tab draws for one finished paycheck.

    Attributes:
        paycheck: The paycheck, by its first and last day.
        ends_on: Its last day.
        close: What the service found, for the figures shown as they are.
        off: How far what it came to is from what was shown.
        how_long_before: How long before that day the forecast was written.
        written_on: The day it was.
        files_reach: The day the bank's files reach, where this may still change, or ``None``.
        is_close: Whether it is close.
        apart: How far off it is with timing set aside.
        points: The slider and its line, or ``None`` where only one forecast speaks for it.
        rows: What made the difference.
        beside_json: The bars' series.
    """

    paycheck: str
    ends_on: str
    close: HowClose
    off: Off
    how_long_before: str
    written_on: str
    files_reach: str | None
    is_close: bool
    apart: Off
    points: Points | None
    rows: tuple[Row, ...]
    beside_json: str


def how_close_shown(report: HowCloseReport) -> HowCloseShown:
    """Return the How close tab's figures for *report* as its template draws them."""
    paycheck, close, judged = report.chosen
    return HowCloseShown(
        paycheck=_paycheck(report.chosen),
        ends_on=_day(paycheck.end_date),
        close=close,
        off=Off.by(close.difference),
        how_long_before=_how_long_before(close.compared, paycheck.end_date),
        written_on=_day(close.compared.kept_on),
        files_reach=_day(close.files_reach) if close.files_reach is not None else None,
        is_close=judged.is_close,
        apart=Off.by(judged.apart_from_timing),
        points=_points(close, paycheck.end_date),
        rows=_rows(close, paycheck.end_date),
        beside_json=_beside_json(report),
    )


def settings_said(user_settings: UserSettings) -> dict[str, object]:
    """Return the owner's two settings as the tab names them.

    Args:
        user_settings: The owner's settings.

    Returns:
        ``close_within`` and whether it has ``close_within_cents``, and ``days_allowed``.
    """
    within = user_settings.close_within_amount
    return {
        "close_within": within,
        "close_within_cents": within != within.to_integral_value(),
        "days_allowed": user_settings.early_late_days,
    }


def _day(day: date) -> str:
    """Return *day* as the tab names one, whose paycheck above says the year: ``Dec 30``."""
    return f"{day:%b} {day.day}"


def _paycheck(one: FinishedPaycheck) -> str:
    """Return a paycheck by its first and last day: ``Dec 17 - Dec 30``, a year not this one's."""
    first, last = one.paycheck.start_date, one.paycheck.end_date
    return f"{_day(first)} - {day_with_year_if_not_this(last)}"


def _how_long_before(shown: Shown, ends_on: date) -> str:
    """Return how long before *ends_on* a forecast was written: ``3 months before``.

    In whole months from two up, and in days under that: 28 days is not "0 months", and "1 month"
    would say the same of 31 days and of 59.

    Args:
        shown: What the forecast showed.
        ends_on: The paycheck's last day.
    """
    months = months_between(shown.kept_on, ends_on)
    if add_months(ends_on, -months) < shown.kept_on:
        months -= 1
    if months >= _SAID_IN_MONTHS_FROM:
        return f"{months} months before"
    days = (ends_on - shown.kept_on).days
    return f"{days} day{'' if days == 1 else 's'} before"


def _points(close: HowClose, ends_on: date) -> Points | None:
    """Return the slider and the line of what each forecast showed; ``None`` with only one."""
    if len(close.forecasts) < 2:  # One point is no line, and a slider with nowhere to go.
        return None
    newest = len(close.forecasts) - 1
    said = [
        f"{_day(shown.kept_on)}, {_how_long_before(shown, ends_on)}: {money_text(shown.balance)}"
        for shown in close.forecasts
    ]
    chosen = close.forecasts.index(close.compared)
    return Points(
        oldest=-newest,
        at=chosen - newest,
        said=said[chosen],
        chart_json=json.dumps({
            "days": [_day(shown.kept_on) for shown in close.forecasts],
            # Money leaves Decimal here for the line's drawing, and is only drawn from here on.
            "shown": [float(shown.balance) for shown in close.forecasts],
            "came_to": float(close.came_to),
            "came_to_said": f"came to {money_text(close.came_to)}",
            "said": said,
        }),
    )


def _beside_json(report: HowCloseReport) -> str:
    """Return the bars' series: how far off each paycheck came, timing apart from the rest."""
    return json.dumps({
        "days": [_day(one.paycheck.end_date) for one in report.beside],
        # Money leaves Decimal here for the bars' drawing, and is only drawn from here on.
        "apart": [float(one.judged.apart_from_timing) for one in report.beside],
        "timing": [float(one.judged.timing) for one in report.beside],
        "off": [_signed_dollars(one.close.difference) for one in report.beside],
        "is_close": [one.judged.is_close for one in report.beside],
        "titles": [_paycheck(one) for one in report.beside],
        "said": [_said_of(one) for one in report.beside],
        "period_ids": [one.paycheck.period_id for one in report.beside],
        "chosen": report.place,
    })


def _said_of(one: FinishedPaycheck) -> list[str]:
    """Return the lines a bar's own box says."""
    shown = one.close.compared
    so_far = "" if one.close.files_reach is None else ", so far"
    return [
        f"Shown {money_text(shown.balance)}, {_how_long_before(shown, one.paycheck.end_date)}",
        f"Came to {money_text(one.close.came_to)}{so_far}",
        str(Off.by(one.close.difference)),
        f"{Off.by(one.judged.apart_from_timing)} with timing set aside",
    ]


def _signed_dollars(amount: Decimal) -> str:
    """Return *amount* in whole dollars with its plus or minus, as a bar is labelled."""
    sign = "+" if amount > ZERO else "-" if amount < ZERO else ""
    return f"{sign}${abs(amount):,.0f}"


def _rows(close: HowClose, ends_on: date) -> tuple[Row, ...]:
    """Return what made the difference: each reason, the largest first, then each card.

    Args:
        close: What the service found.
        ends_on: The paycheck's last day.
    """
    by_reason = {}
    for item in close.items:
        for why, amount in item.why.items():
            by_reason.setdefault(why, []).append(_line(item, why, amount))
    totals = {why: sum((line.amount for line in lines), ZERO) for why, lines in by_reason.items()}
    owed = [card for card in close.cards if card.more_owed != ZERO]
    largest = max(
        (abs(amount) for amount in (*totals.values(), *(card.more_owed for card in owed))),
        default=ZERO,
    )
    said = _said_of_reasons(_day(close.compared.kept_on), _day(ends_on))
    return tuple(
        _reason_row(*said[why], by_reason[why], totals[why], largest)
        for why in sorted(totals, key=lambda why: (-abs(totals[why]), why.value))
    ) + tuple(
        Row(
            f"Owed on {card.card.name}",
            f"more than shown, so it was still in {close.account.name}"
            if card.more_owed > ZERO
            else f"less than shown, so it had already left {close.account.name}",
            card.more_owed,
            *diverging_bar(card.more_owed, largest),
        )
        for card in owed
    )


def _said_of_reasons(written_on: str, ends_on: str) -> dict[Why, tuple[str, str | None]]:
    """Return each reason's title, and what it means in days where the title does not say.

    Args:
        written_on: The day the forecast was written, in words.
        ends_on: The paycheck's last day, in words.
    """
    return {
        Why.EARLY: ("Came early", f"planned for after {ends_on}"),
        Why.LATE: ("Came late", f"planned by {ends_on}, came after or not yet"),
        Why.NO_LONGER_PLANNED: ("No longer planned", None),
        Why.AMOUNT_OFF: ("More or less than planned", None),
        Why.ADDED_SINCE: (f"Added since {written_on}", None),
        Why.PUT_IN_LATER: ("Put in later", f"for {written_on} or a day before it"),
    }


def _reason_row(
    title: str, about: str | None, lines: list[Line], amount: Decimal, largest: Decimal,
) -> Row:
    """Return the row of one reason.

    Args:
        title: What the reason is called.
        about: What it means in days, or ``None``.
        lines: Its items, in no order.
        amount: What they come to, signed.
        largest: The largest amount any row has, up or down.
    """
    lines = sorted(lines, key=lambda line: -abs(line.amount))
    # One item left over is listed: "show 1 smaller one" takes the room it would.
    listed = len(lines) if len(lines) <= _LISTED_AT_FIRST + 1 else _LISTED_AT_FIRST
    smaller = tuple(lines[listed:])
    return Row(
        title,
        _names_in_short([line.name for line in lines]),
        amount,
        *diverging_bar(amount, largest),
        about=about,
        lines=tuple(lines[:listed]),
        smaller=smaller,
        smaller_amount=sum((line.amount for line in smaller), ZERO),
    )


def _names_in_short(names: list[str]) -> str:
    """Return a reason's caption: every name, or the first two ``and 12 more``."""
    named = list(dict.fromkeys(names))
    if len(named) <= _NAMED_IN_A_LONG_CAPTION + 1:
        return ", ".join(named)
    more = len(named) - _NAMED_IN_A_LONG_CAPTION
    return f"{', '.join(named[:_NAMED_IN_A_LONG_CAPTION])} and {more} more"


def _line(item: ItemDifference, why: Why, amount: Decimal) -> Line:
    """Return one item under one of its reasons.

    Where the reason is the amount, it says what was planned and what it came to, each as its
    reader thinks of it: a bill's are what is paid and an income's what is received, so only one
    that went the other way has a minus.
    """
    name = item.name if item.name is not None else _ITEMLESS_NAMES[item.thing.money_kind]
    if why is not Why.AMOUNT_OFF:
        return Line(name, amount)
    planned, came = item.amount_off
    way = 1 if (came if planned == ZERO else planned) > ZERO else -1
    return Line(name, amount, planned * way, came * way)


__all__ = ["HowCloseShown", "how_close_shown", "settings_said"]
