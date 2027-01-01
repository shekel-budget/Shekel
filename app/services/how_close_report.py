"""
Shekel Budget App -- What the How close tab shows, and which paychecks open it

step#7101, ruling#7896: Analytics' How close tab sets a finished paycheck beside what Shekel had
shown for it months before, with the paychecks around it, and Budget's end balance of such a
paycheck opens it there.  What one paycheck came to, and why, is
:mod:`app.services.forecast_comparison`'s; WHICH paychecks have an answer is this module's, so
the tab, its arrows and Budget's links can never name different ones.

**A finished paycheck has one where a forecast speaks for its last day**
(:func:`app.services.forecast_comparison.speaks_for`).  The past is never rebuilt, so one
that ended before the first forecast was written has none.

Boundary discipline (``CLAUDE.md`` Architecture): the read pass in, plain values out, no Flask
import, no write, no clock read.
"""

from __future__ import annotations

from datetime import date
from typing import NamedTuple

from app.extensions import db
from app.models.account import Account
from app.models.kept_forecast import KeptForecast
from app.models.user import UserSettings
from app.services.account_resolver import resolve_grid_account
from app.services.balance_at import BalanceContext
from app.services.forecast_comparison import HowClose, Judged, how_close, speaks_for
from app.services.pay_calendar import DerivedPeriod

#: How many finished paychecks the tab sets side by side.
PAYCHECKS_BESIDE = 13


class FinishedPaycheck(NamedTuple):
    """A finished paycheck, how close it came to a forecast, and whether that is close.

    Attributes:
        paycheck: The paycheck.
        close: What was shown for it, what it came to and what made the difference.
        judged: Whether that is close, by the owner's two settings.
    """

    paycheck: DerivedPeriod
    close: HowClose
    judged: Judged


class HowCloseReport(NamedTuple):
    """What the How close tab shows.

    Attributes:
        beside: The finished paychecks set side by side, the earliest first: the last
            :data:`PAYCHECKS_BESIDE`, or that many from the chosen one on where it is older.
        place: Where the chosen one stands among them.
        before: The one before it that has an answer too, or ``None``.
        after: The one after it, or ``None``.
    """

    beside: "tuple[FinishedPaycheck, ...]"
    place: int
    before: DerivedPeriod | None
    after: DerivedPeriod | None

    @property
    def chosen(self) -> FinishedPaycheck:
        """The paycheck the tab is about."""
        return self.beside[self.place]


class StillToCome(NamedTuple):
    """What there is to say where no finished paycheck has an answer yet.

    Attributes:
        kept_on: The day the newest forecast was written, or ``None`` where none is.
        ends_on: The last day of the paycheck the owner is in, or ``None`` past the last saved.
    """

    kept_on: date | None
    ends_on: date | None


def how_close_report(
    ctx: BalanceContext, user_settings: UserSettings, period_id: int | None = None,
    forecasts_back: int | None = None,
) -> HowCloseReport | None:
    """Return what the How close tab shows for one finished paycheck.

    Args:
        ctx: The owner's read pass, holding no purchase its owner is only trying.
        user_settings: The owner's settings: the account Budget opens on, and what is close.
        period_id: The paycheck's id, or ``None`` for the last one that has an answer.
        forecasts_back: Which forecast every paycheck is compared with, counted back from its
            own newest at 0, or ``None`` for the one three months before
            (:func:`~app.services.forecast_comparison.how_close`).

    Returns:
        The :class:`HowCloseReport`; ``None`` where that paycheck has no answer, or none has.
    """
    finished = _with_an_answer(ctx, resolve_grid_account(ctx.user_id, user_settings))
    if period_id is None:
        place = len(finished) - 1
    else:
        place = next(
            (place for place, one in enumerate(finished) if one.period_id == period_id), -1,
        )
    if place < 0:
        return None
    first = min(place, max(len(finished) - PAYCHECKS_BESIDE, 0))
    beside = []
    for paycheck in finished[first:first + PAYCHECKS_BESIDE]:
        close = how_close(ctx, user_settings, paycheck.end_date, forecasts_back)
        beside.append(FinishedPaycheck(paycheck, close, close.judged_by(user_settings)))
    return HowCloseReport(
        beside=tuple(beside),
        place=place - first,
        before=finished[place - 1] if place > 0 else None,
        after=finished[place + 1] if place + 1 < len(finished) else None,
    )


def still_to_come(ctx: BalanceContext, user_settings: UserSettings) -> StillToCome:
    """Return what to say of an owner none of whose finished paychecks has an answer yet.

    Args:
        ctx: The owner's read pass.
        user_settings: The owner's settings, which name the account Budget opens on.
    """
    kept = _forecasts_of(resolve_grid_account(ctx.user_id, user_settings))
    paycheck = ctx.calendar().period_containing(ctx.as_of)
    return StillToCome(
        kept_on=max((forecast.kept_on for forecast in kept), default=None),
        ends_on=paycheck.end_date if paycheck is not None else None,
    )


def paychecks_that_open_it(
    ctx: BalanceContext, user_settings: UserSettings | None, account: Account | None,
) -> "frozenset[int]":
    """Return the id of each paycheck whose end balance on Budget opens the How close tab.

    Args:
        ctx: The read pass Budget is drawn from.
        user_settings: The owner's settings.
        account: The account whose balances Budget shows, or ``None`` for an owner with none.
            On any but the one it opens on, no balance does: the tab is about that one's.
    """
    opens_on = resolve_grid_account(ctx.user_id, user_settings)
    if account is None or opens_on is None or account.id != opens_on.id:
        return frozenset()
    return frozenset(paycheck.period_id for paycheck in _with_an_answer(ctx, opens_on))


def _with_an_answer(
    ctx: BalanceContext, account: Account | None,
) -> "list[DerivedPeriod]":
    """Return each finished paycheck a forecast of *account* speaks for, the earliest first."""
    kept = _forecasts_of(account)
    return [
        paycheck for paycheck in ctx.reported_periods()
        if paycheck.end_date < ctx.as_of
        and any(speaks_for(forecast, paycheck.end_date) for forecast in kept)
    ]


def _forecasts_of(account: Account | None) -> "list[KeptForecast]":
    """Return every forecast written for *account*, without what each is made of."""
    if account is None:
        return []
    return db.session.query(KeptForecast).filter_by(account_id=account.id).all()


__all__ = [
    "FinishedPaycheck",
    "HowCloseReport",
    "PAYCHECKS_BESIDE",
    "StillToCome",
    "how_close_report",
    "paychecks_that_open_it",
    "still_to_come",
]
