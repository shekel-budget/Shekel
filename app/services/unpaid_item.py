"""
Shekel Budget App -- An UNPAID item: one bill, income or transfer still to be paid.

The one value for "this is still to be paid" (step#5219).  Until it, an unpaid item was a saved
row inside the saved paychecks and a second kind of value past them, so a reader needing both
joined them itself and every other reader knew the rows alone.

* :class:`UnpaidItem` is the item: which definition it is of, its place in that definition's
  line, its paychecks, the day it is due, the accounts it moves money in.  Its saved row is
  :attr:`~UnpaidItem.record`, ``None`` where nothing is saved for it.
* :class:`UnpaidSide` is what ONE account sees of it.  A bill has one side.  A transfer has two:
  money leaves one account and reaches the other.

**A field is settled once, where the item is made**, from the saved row where there is one
(:func:`unpaid_on`) and from the definition's terms where there is not
(:func:`app.services.balance_at._definition_walk.as_its_item`), so no reader asks whether an
item has a row in order to learn its day, its accounts or its paycheck.

**It names two paychecks** (step#6533, :class:`ItemPaychecks`): the one it was planned for and
the one it is in.  They are the same one today.  Unpaid items are to wait in the current
paycheck (step#6538), and then what a screen asks and what a forecast asks have two answers.

**It carries no price.**  An item has several figures (its own, that with money carried into it,
what its envelope has left, what paying it would book), and a card payment's comes out of the
card's running balance, which reads these items.  A reader asks the amount model for the one it
needs.

**Which items are unpaid is** :func:`app.services.balance_at.unpaid`'s answer.  This module holds
the value alone, below the amount model and the balance seam, since both take it.

Services-boundary discipline (``CLAUDE.md`` Architecture): plain values; no query, no write and
no Flask symbol.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import NamedTuple

from app.models.transaction import Transaction
from app.models.transaction_template import TransactionTemplate
from app.models.transfer import Transfer
from app.models.transfer_template import TransferTemplate
from app.services.definition_accounts import MoneyAccounts, accounts_on
from app.services.pay_calendar import DerivedPeriod
from app.services.recurrence import is_reached
from app.services.saved_money_day import money_day_of
from app.services.transfer_legs import PlanItem, transfer_side_leg

#: What an item is one of: a repeating one, or a one-time item's own.
Definition = TransactionTemplate | TransferTemplate

#: An item's saved row.
Record = Transaction | Transfer


class ItemKey(NamedTuple):
    """Which item one is, the same before and after a row is saved for it.

    Attributes:
        table: The table its row is in, or would be: a bill and a transfer may share every
            number below.
        definition_id: Its definition, or ``None`` for a transfer that has none.
        place: Its place in the definition's line, which one live row of a scenario holds at
            most (``idx_transactions_template_scenario_place`` and its transfer twin); ``None``
            where it has none.
        record_id: Its row, where it has no place to be known by: a one-time item, the money
            Carry Forward put in a paycheck its definition's line does not name, and a row its
            owner deleted, whose place another can take (:func:`key_of`).
    """

    table: str
    definition_id: int | None
    place: int | None
    record_id: int | None


class ItemDays(NamedTuple):
    """The four days an item has, which a card, a closed bank or an owner can set apart.

    Attributes:
        occurrence: The date its definition's repeat names it by, a row's ``occurs_on``;
            ``None`` where it names none.
        due_date: The day it is due: a day given, else the one its terms give its place, never
            earlier than the day it came onto its card.  ``None`` only for a transfer with no
            definition and no day, whose loan reads that as its own monthly day
            (:attr:`~app.models._due_date.DueDatedMixin.due_date`).
        priced_on: The day its price is read on: the day it is due, but for one a card dated
            later, which keeps the price of its own day
            (:attr:`~app.models._due_date.DueDatedMixin.priced_on`).
        money_day: The day its money moves: the day it is due, but for one its bank is closed
            on (:mod:`app.utils.money_day`).  ``None`` where :attr:`due_date` is.
    """

    occurrence: date | None
    due_date: date | None
    priced_on: date | None
    money_day: date | None


class ItemPaychecks(NamedTuple):
    """The two paychecks an item has: a reader says which it means by the name it takes.

    Attributes:
        planned_for: The one it was planned for.  Its forecast day, its price, a loan's
            installment and whether it is an envelope are read here, and waiting changes none
            of them.
        now_in: The one it is in: where a screen draws it, and the paycheck whose total holds
            it.
    """

    planned_for: DerivedPeriod
    now_in: DerivedPeriod


@dataclass(frozen=True)
class UnpaidItem:
    """One bill, income or transfer still to be paid.

    Attributes:
        key: Which one it is.
        definition: What it is one of; ``None`` for a transfer that has none.
        days: The date it is named by, the day it is due, the day it is priced on and the day
            its money moves.
        paychecks: The one it was planned for and the one it is in.
        accounts: The account or accounts it moves money in.
        series_number: The price series it is priced from
            (:func:`~app.services.recurrence.price_series_at`); ``None`` for a transfer with no
            definition.
        record: Its saved row, or ``None``.
    """

    key: ItemKey
    definition: Definition | None
    days: ItemDays
    paychecks: ItemPaychecks
    accounts: MoneyAccounts
    series_number: int | None
    record: Record | None

    @property
    def _names_it(self) -> Record | Definition:
        """What says its name and which way its money goes: its row, if saved."""
        return self.definition if self.record is None else self.record

    @property
    def is_transfer(self) -> bool:
        """Whether it moves money between two of the owner's accounts."""
        return self.accounts.account_id is None

    @property
    def tracks_purchases(self) -> bool:
        """Whether it is an envelope, by what its definition says of its planned paycheck.

        What its row answers (:attr:`~app.models.transaction.Transaction.tracks_purchases`),
        read off the definition, which holds the setting.  A transfer is none.
        """
        return not self.is_transfer and self.definition.leftover_setting.is_envelope_on(
            self.paychecks.planned_for.start_date,
        )

    @property
    def name(self) -> str | None:
        """What it is called.  A transfer's two sides are shown under names of their own."""
        return self._names_it.name

    @property
    def place_in_line(self) -> int | None:
        """Its place in its definition's line, or ``None``."""
        return self.key.place

    def is_reached(self, through: date) -> bool:
        """Whether a list of its definition's items through *through* holds it.

        :func:`~app.services.recurrence.is_reached`'s answer, for a reader that takes the
        beginning of a longer list.

        Args:
            through: The last day asked about.
        """
        return is_reached(self.days.occurrence, self.paychecks.planned_for, through)

    @property
    def saved_row(self) -> Record:
        """Its saved row.

        **The bridge for a reader that acts on what is saved**: a button needs an id and a
        version, which an item with no row has none of.  Any other reader reads the item.

        Raises:
            ValueError: When nothing is saved for the item.
        """
        if self.record is None:
            raise ValueError(
                f"{self.key} has no saved row, so it has no id and no version to act on."
            )
        return self.record

    def sides(self) -> tuple[UnpaidSide, ...]:
        """Return each account's view of it: a bill's one, or a transfer's payer then payee."""
        if self.is_transfer:
            return (
                UnpaidSide(self, self.accounts.from_account_id, False),
                UnpaidSide(self, self.accounts.to_account_id, True),
            )
        return (UnpaidSide(self, self.accounts.account_id, self._names_it.is_income),)


@dataclass(frozen=True)
class UnpaidSide:
    """An unpaid item as ONE account sees it.

    Attributes:
        item: The item.
        account_id: The account looking.
        is_income: Whether the money arrives there.
    """

    item: UnpaidItem
    account_id: int
    is_income: bool

    @property
    def name(self) -> str:
        """What it is shown as on this account: a transfer's side names the other account."""
        return self.plan.name if self.item.is_transfer else self.item.name

    @property
    def plan(self) -> PlanItem:
        """Its saved row (:attr:`UnpaidItem.saved_row`), or its transfer's leg on this account.

        Raises:
            ValueError: When nothing is saved for the item.
        """
        record = self.item.saved_row
        if isinstance(record, Transfer):
            return transfer_side_leg(record, is_income=self.is_income)
        return record


def table_of(definition: Definition) -> str:
    """Return the name of the table a row of *definition* is in (:attr:`ItemKey.table`)."""
    model = Transfer if isinstance(definition, TransferTemplate) else Transaction
    return model.__tablename__


def key_of(record: Record) -> ItemKey:
    """Return which item *record* is of, whatever has become of it.

    Args:
        record: A row, paid or not.  One its owner deleted is known by its own id: the place
            it left can be another row's, and money recorded on it is not that row's.

    Returns:
        The :class:`ItemKey`.
    """
    is_transfer = isinstance(record, Transfer)
    definition_id = record.transfer_template_id if is_transfer else record.template_id
    has_a_place = (
        definition_id is not None and record.place_in_line is not None
        and not record.is_deleted
    )
    return ItemKey(
        table=type(record).__tablename__,
        definition_id=definition_id,
        place=record.place_in_line if has_a_place else None,
        record_id=None if has_a_place else record.id,
    )


def waits_in(planned_for: DerivedPeriod) -> DerivedPeriod:
    """Return the paycheck an unpaid item planned for *planned_for* is in.

    **The one rule for it**, applied where an item is made (:func:`paychecks_planned_for`),
    so a reader takes the answer off the item and never asks this.  The paycheck it was
    planned for, until step#6538 has it wait in the current one.
    """
    return planned_for


def paychecks_planned_for(period: DerivedPeriod) -> ItemPaychecks:
    """Return the two paychecks of an unpaid item planned for *period*."""
    return ItemPaychecks(planned_for=period, now_in=waits_in(period))


def unpaid_on(record: Record, planned_for: DerivedPeriod) -> UnpaidItem:
    """Return the item *record* is saved for.

    Args:
        record: An unpaid row.
        planned_for: The paycheck it is planned for, its stored one.

    Returns:
        The :class:`UnpaidItem`, every answer the row's own.
    """
    return UnpaidItem(
        key=key_of(record),
        definition=record.template,
        days=ItemDays(
            record.occurs_on, record.due_date, record.priced_on, money_day_of(record),
        ),
        paychecks=paychecks_planned_for(planned_for),
        accounts=accounts_on(record),
        series_number=record.series_number,
        record=record,
    )


__all__ = [
    "Definition",
    "ItemDays",
    "ItemKey",
    "ItemPaychecks",
    "Record",
    "UnpaidItem",
    "UnpaidSide",
    "key_of",
    "paychecks_planned_for",
    "table_of",
    "unpaid_on",
]
