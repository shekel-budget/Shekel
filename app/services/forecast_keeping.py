"""
Shekel Budget App -- Writing down what Shekel shows for the paychecks ahead

step#7101: a balance shown for a later paycheck is gone at the next edit, so after each payday
the plan ahead is written down (:mod:`app.models.kept_forecast`), for checking and for each
card.  This is the ONE writer of a forecast, and :func:`keep_forecasts_due` is its one door.

**What is written is what the balance is made of**, never a second working out of it: every
step of :func:`app.services.balance_at.itemized_steps`, which add up to the balance the Budget
screen shows.  Through the day it is written, an item's steps are what it has moved; after it,
they are what is still to come, each with its day.

**When one is due** (:func:`_accounts_due`): from the day after a payday, so the whole payday
can have been put in, and once a paycheck an account.  A day missed is made up on the next, and
the forecast says the day it was written, never the one it was due.

**Whoever calls this holds the owner's write lock** (:mod:`app.db_transaction`, which alone may
take it), so of two at once the second finds the first's forecast and writes none.

Boundary discipline (``CLAUDE.md`` Architecture): the read pass in, ORM rows out, no Flask
import, no clock read (the day is the pass's).  :func:`keep_forecasts_due` MUTATES and FLUSHES
and does NOT commit; the caller owns the unit of work.
"""

from __future__ import annotations

import logging
from collections import defaultdict
from collections.abc import Collection
from datetime import date

from app import ref_cache
from app.enums import ItemlessMoneyEnum
from app.extensions import db
from app.models.account import Account
from app.models.kept_forecast import KeptForecast, KeptForecastItem, KeptForecastMove
from app.models.transaction import Transaction
from app.models.transaction_template import TransactionTemplate
from app.models.transfer import Transfer
from app.models.transfer_template import TransferTemplate
from app.models.user import UserSettings
from app.services.account_projection import AccountProjectionKind, classify_account
from app.services.account_resolver import resolve_cash_flow_set
from app.services.balance_at import (
    BalanceContext,
    BalanceStep,
    ItemizedSteps,
    itemized_steps,
)
from app.services.unpaid_item import ItemKey
from app.utils.log_events import BUSINESS, EVT_FORECAST_KEPT, log_event
from app.utils.money import ZERO

_logger = logging.getLogger(__name__)

#: One thing a forecast is made of: which column of a
#: :class:`~app.models.kept_forecast.KeptForecastItem` says what it is, and the number in it.
_Thing = tuple[str, int]

_BILL = "transaction_template_id"
_TRANSFER = "transfer_template_id"
_ONE_TRANSFER = "transfer_id"
_NO_ITEM = "money_kind_id"

#: The column an item with a definition is known by, by the table its rows are in.
_DEFINED_IN = {Transaction.__tablename__: _BILL, Transfer.__tablename__: _TRANSFER}

#: What holds the name of each thing that has one.
_NAMED_BY = {_BILL: TransactionTemplate, _TRANSFER: TransferTemplate, _ONE_TRANSFER: Transfer}


def keep_forecasts_due(
    ctx: BalanceContext, user_settings: UserSettings | None,
) -> list[KeptForecast]:
    """Write down what Shekel shows for the paychecks ahead, for each account that is due one.

    Does NOT commit: the caller owns the unit of work, and holds the owner's write lock (the
    module docstring).  FLUSHES, so each forecast has its id for the log.

    Args:
        ctx: The owner's read pass, whose day is the day written under.  It holds no purchase
            its owner is only trying, and its owner has a pay schedule: a companion, who has
            none, is never asked for.
        user_settings: The owner's settings, which name the account the Budget screen opens on.

    Returns:
        The forecasts written, one an account, or an empty list where none is due.
    """
    plans = [
        (account, itemized_steps(account, ctx))
        for account in _accounts_due(ctx, user_settings)
    ]
    names = _names_today(
        ctx.user_id, {_thing(step.of) for _account, plan in plans for step in plan.steps},
    )
    kept = [_forecast(account, plan, ctx.as_of, names) for account, plan in plans]
    db.session.add_all(kept)
    db.session.flush()
    for forecast in kept:
        log_event(
            _logger, logging.INFO, EVT_FORECAST_KEPT, BUSINESS,
            "What the app shows for the paychecks ahead was written down.",
            user_id=ctx.user_id,
            account_id=forecast.account_id,
            forecast_id=forecast.id,
            kept_on=forecast.kept_on.isoformat(),
            reaches_to=forecast.reaches_to.isoformat(),
            items=len(forecast.items),
        )
    return kept


def _accounts_due(ctx: BalanceContext, user_settings: UserSettings | None) -> list[Account]:
    """Return which of checking and its cards have a forecast to be written on the pass's day.

    None does on a payday itself, before the first payday, or after the last saved paycheck.
    Past those, each account that has had none since the current paycheck's payday does, so a
    card added in the middle of a paycheck gets its own.

    None does either where the Budget screen opens on an account whose balance is more than its
    items: a savings account's interest and an investment's growth are estimated, and belong to
    none, so what its items add up to is not the balance shown.

    Args:
        ctx: The owner's read pass.
        user_settings: The owner's settings.

    Returns:
        The accounts, checking first.
    """
    paycheck = ctx.calendar().period_containing(ctx.as_of)
    if paycheck is None or paycheck.start_date == ctx.as_of:
        return []
    cash_flow = resolve_cash_flow_set(ctx.user_id, user_settings)
    if (
        cash_flow is None
        or classify_account(cash_flow.balance) is not AccountProjectionKind.PLAIN
    ):
        return []
    kept_since_payday = {
        account_id for (account_id,) in db.session.query(KeptForecast.account_id).filter(
            KeptForecast.account_id.in_(cash_flow.member_ids),
            KeptForecast.kept_on >= paycheck.start_date,
        )
    }
    return [account for account in cash_flow.members if account.id not in kept_since_payday]


def _forecast(
    account: Account, plan: ItemizedSteps, kept_on: date, names: "dict[_Thing, str]",
) -> KeptForecast:
    """Return *account*'s forecast, unsaved: each thing its balance is made of, once.

    Args:
        account: The account.
        plan: What its balance is made of, on the pass whose day is *kept_on*.
        kept_on: The day written under.
        names: What each item in *plan* is called.
    """
    steps_of = defaultdict(list)
    for step in plan.steps:
        steps_of[_thing(step.of)].append(step)
    return KeptForecast(
        account_id=account.id,
        kept_on=kept_on,
        reaches_to=plan.through,
        items=[
            _item(thing, steps, kept_on, names.get(thing)) for thing, steps in steps_of.items()
        ],
    )


def _item(
    thing: _Thing, steps: "list[BalanceStep]", kept_on: date, name: str | None,
) -> KeptForecastItem:
    """Return one thing of a forecast, unsaved: what it has moved, and each amount still to come.

    An occurrence's amounts landing on one day are one amount (an envelope's purchases not yet
    at the bank and what is left to spend of it, say), and an amount of $0.00 is kept: the item
    was in the plan.

    Args:
        thing: What it is.
        steps: Every step of it.
        kept_on: The day written under: a step on it or before it has moved.
        name: What it is called, or ``None`` for money no item holds.
    """
    column, number = thing
    ahead = defaultdict(lambda: ZERO)
    for step in steps:
        if step.day > kept_on:
            ahead[(*_occurrence(step.of), step.day)] += step.net
    return KeptForecastItem(
        **{column: number},
        name=name,
        moved=sum((step.net for step in steps if step.day <= kept_on), ZERO),
        moves=[
            KeptForecastMove(
                place_in_line=place, record_id=record_id, lands_on=day, amount=amount,
            )
            for (place, record_id, day), amount in ahead.items()
        ],
    )


def _thing(of: ItemKey | ItemlessMoneyEnum) -> _Thing:
    """Return what a step is of, as a forecast keeps it: an item's occurrences are one thing."""
    if isinstance(of, ItemlessMoneyEnum):
        return _NO_ITEM, ref_cache.itemless_money_kind_id(of)
    if of.definition_id is None:
        return _ONE_TRANSFER, of.record_id
    return _DEFINED_IN[of.table], of.definition_id


def _occurrence(of: ItemKey | ItemlessMoneyEnum) -> tuple[int | None, int | None]:
    """Return which occurrence of its item a step is of, as ``(place_in_line, record_id)``.

    Neither for money no item holds, and for a transfer with no definition, which is its own one
    occurrence and is named by the item itself.
    """
    if isinstance(of, ItemlessMoneyEnum) or of.definition_id is None:
        return None, None
    return of.place, of.record_id


def _names_today(user_id: int, things: "Collection[_Thing]") -> "dict[_Thing, str]":
    """Return what each item among *things* is called now; money no item holds has no name.

    A bill's and a repeating transfer's name is its definition's, and any other transfer's its
    own, which it is given as it is made.

    Args:
        user_id: The owner.
        things: What the forecasts are made of.
    """
    names = {}
    for column, model in _NAMED_BY.items():
        numbers = {number for its_column, number in things if its_column == column}
        rows = db.session.query(model.id, model.name).filter(
            model.user_id == user_id, model.id.in_(numbers),
        )
        names.update({(column, number): name for number, name in rows})
    return names


__all__ = ["keep_forecasts_due"]
