"""
Shekel Budget App -- What a kept forecast is made of, and what each thing in it is called

step#7101: a forecast is written down by item (:mod:`app.services.forecast_keeping`) and later
set beside what came, by item again (:mod:`app.services.forecast_comparison`).  Which item a
step of a balance is of, and which occurrence of it, is answered HERE for both, so a payment
cannot be filed under one thing as it is written and another as it is compared.

Boundary discipline (``CLAUDE.md`` Architecture): plain values, no Flask import, no write.
"""

from __future__ import annotations

from collections.abc import Collection, Iterable
from typing import NamedTuple

from app import ref_cache
from app.enums import ItemlessMoneyEnum
from app.extensions import db
from app.models.joined_item import JoinedItem
from app.models.kept_forecast import KeptForecastItem, KeptForecastMove
from app.models.transaction import Transaction
from app.models.transaction_template import TransactionTemplate
from app.models.transfer import Transfer
from app.models.transfer_template import TransferTemplate
from app.services.unpaid_item import ItemKey
from app.utils.leftover import LeftoverSetting

_BILL = "transaction_template_id"
_TRANSFER = "transfer_template_id"
_ONE_TRANSFER = "transfer_id"
_NO_ITEM = "money_kind_id"

#: The column an item with a definition is known by, by the table its rows are in.
_DEFINED_IN = {Transaction.__tablename__: _BILL, Transfer.__tablename__: _TRANSFER}

#: What holds the name of each thing that has one.
_NAMED_BY = {_BILL: TransactionTemplate, _TRANSFER: TransferTemplate, _ONE_TRANSFER: Transfer}


class Thing(NamedTuple):
    """One thing a balance is made of: an item, every occurrence of it, or money no item holds.

    Attributes:
        column: The column of a :class:`~app.models.kept_forecast.KeptForecastItem` that says
            what it is.
        number: The number in it.
    """

    column: str
    number: int

    @property
    def money_kind(self) -> ItemlessMoneyEnum | None:
        """Which money no item holds it is, or ``None`` for an item."""
        if self.column != _NO_ITEM:
            return None
        return ref_cache.itemless_money_kind_member(self.number)

    @property
    def is_transfer(self) -> bool:
        """Whether it is a transfer, so each amount of it may be on two accounts at once."""
        return self.column in (_TRANSFER, _ONE_TRANSFER)


class Occurrence(NamedTuple):
    """Which of a thing's occurrences an amount is of.

    Neither is set for money no item holds, and for a transfer with no definition, which is its
    own one occurrence and is named by the thing itself.

    Attributes:
        place_in_line: Its place in its item's line, where it has one.
        record_id: Its own row's number, where it has no place.
    """

    place_in_line: int | None
    record_id: int | None


#: The one occurrence of a thing that comes round but once, or of money no item holds.
THE_ONLY_ONE = Occurrence(None, None)


def money_of(kind: ItemlessMoneyEnum) -> Thing:
    """Return the thing money of *kind*, which no item holds, is."""
    return Thing(_NO_ITEM, ref_cache.itemless_money_kind_id(kind))


def bill_of(template_id: int) -> Thing:
    """Return the thing a bill or an income of the definition *template_id* is."""
    return Thing(_BILL, template_id)


def thing_of(of: ItemKey | ItemlessMoneyEnum) -> Thing:
    """Return which thing a step of a balance is of."""
    if isinstance(of, ItemlessMoneyEnum):
        return money_of(of)
    if of.definition_id is None:
        return Thing(_ONE_TRANSFER, of.record_id)
    return Thing(_DEFINED_IN[of.table], of.definition_id)


def occurrence_of(of: ItemKey | ItemlessMoneyEnum) -> Occurrence:
    """Return which occurrence of its thing a step of a balance is of."""
    if isinstance(of, ItemlessMoneyEnum) or of.definition_id is None:
        return THE_ONLY_ONE
    return Occurrence(of.place, of.record_id)


def things_kept(
    user_id: int, items: "Iterable[KeptForecastItem]",
) -> "dict[int, Thing]":
    """Return which thing each of *items*, the parts of forecasts written down, is now.

    One joined into another since is that one (:mod:`app.models.joined_item`), so two of a
    forecast can be one thing.

    Args:
        user_id: The owner of the forecasts.
        items: The parts.

    Returns:
        Each thing, by its part's id.
    """
    kept = {item.id: _thing_kept(item) for item in items}
    joined = db.session.query(
        JoinedItem.gone_item_id, JoinedItem.transaction_template_id,
    ).join(
        TransactionTemplate, TransactionTemplate.id == JoinedItem.transaction_template_id,
    ).filter(
        TransactionTemplate.user_id == user_id,
        JoinedItem.gone_item_id.in_({
            thing.number for thing in kept.values() if thing.column == _BILL
        }),
    )
    now = {bill_of(gone): bill_of(stays) for gone, stays in joined}
    return {part: now.get(thing, thing) for part, thing in kept.items()}


def _thing_kept(item: KeptForecastItem) -> Thing:
    """Return which thing *item*, a part of a forecast, was as it was written down."""
    return next(
        Thing(column, number)
        for column in (_BILL, _TRANSFER, _ONE_TRANSFER, _NO_ITEM)
        if (number := getattr(item, column)) is not None
    )


def occurrence_kept(move: KeptForecastMove) -> Occurrence:
    """Return which occurrence *move*, an amount a forecast had still to come, is of."""
    return Occurrence(move.place_in_line, move.record_id)


def names_today(user_id: int, things: "Collection[Thing]") -> "dict[Thing, str]":
    """Return what each item among *things* is called now.

    A bill's and a repeating transfer's name is its definition's, and any other transfer's its
    own, which it is given as it is made.  An item deleted since, and money no item holds, are
    absent.

    Args:
        user_id: The owner.
        things: What to name.
    """
    names = {}
    for column, model in _NAMED_BY.items():
        numbers = {thing.number for thing in things if thing.column == column}
        rows = db.session.query(model.id, model.name).filter(
            model.user_id == user_id, model.id.in_(numbers),
        )
        names.update({Thing(column, number): name for number, name in rows})
    return names


def leftovers_today(
    user_id: int, things: "Collection[Thing]",
) -> "dict[Thing, LeftoverSetting]":
    """Return what each bill or income among *things* says happens to money left over.

    It is what tells an envelope, whose money is spent through its paycheck, from a bill.  An
    item deleted since is absent, and so is anything that is not a bill or an income.

    Args:
        user_id: The owner.
        things: What to ask of.
    """
    numbers = {thing.number for thing in things if thing.column == _BILL}
    definitions = db.session.query(TransactionTemplate).filter(
        TransactionTemplate.user_id == user_id, TransactionTemplate.id.in_(numbers),
    )
    return {bill_of(one.id): one.leftover_setting for one in definitions}


__all__ = [
    "Occurrence",
    "THE_ONLY_ONE",
    "Thing",
    "bill_of",
    "leftovers_today",
    "money_of",
    "names_today",
    "occurrence_kept",
    "occurrence_of",
    "thing_of",
    "things_kept",
]
