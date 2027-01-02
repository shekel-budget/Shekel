"""Recording money that moved, and correcting what was recorded of it.

An event is what moved: a purchase, a bill's or a paycheck's payment, or a transfer.  It has
one side for each of the owner's accounts it moved on, so a transfer has two, and one share
for the plan it moved for.

**What is stored is what somebody said** (the Decisions on step#7254).  A day only a bank line
or a ticked balance gives is read from the line or the balance each time, so an act that knows
no more than that stores no day.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from uuid import UUID

from app.enums import SettledDayBasisEnum
from app.extensions import db
from app.models.financial_event import EventShare, EventSide, FinancialEvent
from app.models.tax_return_estimate import TaxReturnEstimate
from app.models.transaction import Transaction
from app.models.transfer import Transfer
from app.services.cash_ledger import reject_movement_before_books_open
from app.services.settle_day import SettleDay
from app.services.transfer_legs import was_out_by_then

from ._bank_day import owner_denies, write_day
from ._by_hand import purchase_changed
from ._matched import BanksWord, reject_unsaying_the_bank
from ._records import (
    is_purchase,
    raise_plans_version,
    raise_versions,
    records,
    share_on,
    which_payment,
)


@dataclass(frozen=True)
class NewSide:
    """One of the owner's accounts the money moved on.

    Attributes:
        account_id: The account.
        bank_day: The day its bank took it.  ``None`` for a purchase it has not been seen to
            take, and for a transfer's side nobody gave a day, which is worked out as it is
            read (``money_moved``).
    """

    account_id: int
    bank_day: SettleDay | None


@dataclass(frozen=True)
class NewEvent:
    """What is said of money that moved, whichever accounts it moved on.

    Attributes:
        amount: How much: against its plan's direction when negative, a refund.
        by_user_id: Who recorded it: a companion's purchase is the owner's money under the
            companion's name.
        is_purchase: Whether it is something bought, and not a payment of its plan or a
            transfer.  With no default, since only the act knows, and kept for good: nothing of
            the plan says it (Decision on step#6239).
        name: What it is called.  A transfer is called by its two accounts, so none is given.
        own_day: The day it happened, where somebody said: the day a purchase was made, or
            the day a transfer was paid, which places a side nobody gave a day.  ``None``
            for a bill's payment, whose one day he says is its bank day.
        form_key: The add form's key, which a second press of it repeats.
        refund_estimated: What the tax return it settles was estimated to come to, below zero
            where tax was owed.  ``None`` for all other money, and where nobody could say.
    """

    amount: Decimal
    by_user_id: int
    is_purchase: bool
    name: str | None = None
    own_day: date | None = None
    form_key: UUID | None = None
    refund_estimated: Decimal | None = None


@dataclass(frozen=True)
class Recorded:
    """What :func:`record` made, whose ids the database gives when the save is flushed."""

    _event: FinancialEvent

    @property
    def side_ids(self) -> tuple[int, ...]:
        """Return the new records' ids (``money_moved.Side.id``), after a flush."""
        return tuple(side.id for side in self._event.sides)

    @property
    def amount(self) -> Decimal:
        """Return how much was recorded, in the plan's own direction."""
        (share,) = self._event.shares
        return share.amount


def record(
    plan: Transaction | Transfer, sides: Sequence[NewSide], said: NewEvent,
) -> Recorded:
    """Record money that moved for *plan*.

    Every side's day is checked against its account's opening before any is written.

    A new record names its plan twice, by the relationship, which puts it on the plan's loaded
    list, and by the id, which later reads of the same save ask before a flush fills it in.

    Does not flush: the status code has more of the plan to write, and one save raises its
    version once.  A purchase raises none of its envelope's (:func:`~._records.raise_versions`).

    Args:
        plan: The bill, paycheck, envelope or transfer it moved for.
        sides: The account it moved on; a transfer's two, the paying one first.
        said: What is said of it.

    Returns:
        The new records.

    Raises:
        ValidationError: When a side's day is on or before its account's opening, naming a
            transfer's payment too.  Nothing is written.
    """
    transfer = plan if isinstance(plan, Transfer) else None
    for side in sides:
        if side.bank_day is not None:
            reject_movement_before_books_open(
                side.account_id, side.bank_day.day, about=which_payment(transfer),
            )
    event = FinancialEvent(
        owner_id=plan.user_id, recorded_by_id=said.by_user_id,
        occurred_on=said.own_day, description=said.name, form_key=said.form_key,
        sides=[
            EventSide(
                owner_id=plan.user_id, account_id=side.account_id,
                **_said_of_its_bank(side.bank_day),
            )
            for side in sides
        ],
        shares=[EventShare(
            owner_id=plan.user_id, amount=said.amount, is_purchase=said.is_purchase,
        )],
    )
    if said.refund_estimated is not None:
        (share,) = event.shares
        share.tax_return_estimate = TaxReturnEstimate(refund=said.refund_estimated)
    for row, side in zip(event.sides, sides, strict=True):
        day = side.bank_day
        if day is not None and day.basis is SettledDayBasisEnum.OBSERVED:
            row.await_its_line(day=day.day, spent_on=said.own_day or day.day)
    if transfer is None:
        (share,) = event.shares
        share.transaction, share.transaction_id = plan, plan.id
        event.occurred_on = _day_on_one_account(sides[0].bank_day, said.own_day)
    else:
        _name_its_ends(event, transfer)
    db.session.add(event)
    if not said.is_purchase:
        raise_plans_version(plan)
    return Recorded(event)


def _said_of_its_bank(day: SettleDay | None) -> dict[str, object]:
    """Return the columns of a new side that keep what *day* says: his word, or a tick."""
    if day is None or day.basis is SettledDayBasisEnum.OBSERVED:
        return {}
    if day.balance_id is not None:
        return {"in_balance_id": day.balance_id}
    return {"stated_bank_day": day.day}


def _day_on_one_account(bank_day: SettleDay | None, own_day: date | None) -> date | None:
    """Return the day to keep a purchase or a bill's payment as having happened on.

    **None where a bank line gives it** (step#7254's Decision): a purchase made from a line,
    and a bill a line paid, happened when the line says.

    A bill he marked Paid says one day, which is kept as both of its days until step#6238
    parts the two.  One ticked in a balance says none of its own, nor does one put on a card
    on the date the app filled in (step#6537): that is the card's day, and never his.

    Args:
        bank_day: The day its bank took it, or ``None``.
        own_day: The day he says it happened, which only a purchase has.
    """
    if bank_day is not None and bank_day.basis is SettledDayBasisEnum.OBSERVED:
        return None
    if own_day is None and bank_day is not None and bank_day.is_his:
        return bank_day.day
    return own_day


def _name_its_ends(event: FinancialEvent, transfer: Transfer) -> None:
    """Make *event* the one of *transfer*, each side naming the end it is on.

    What he said of either account's balances while it was unpaid is the event's from here on.

    Args:
        event: The unsaved event, its paying side first.
        transfer: The transfer.
    """
    # Read before the event is the transfer's: from then on it is asked of the event.
    not_out_of, not_in = transfer.paying_after_balance_id, transfer.after_balance_id
    transfer.paying_after_balance_id = transfer.after_balance_id = None
    paying, arriving = event.sides
    paying.from_transfer_id = arriving.to_transfer_id = transfer.id
    event.transfer_id, transfer.event = transfer.id, event
    if not was_out_by_then(not_out_of, paying.stated_bank_day):
        paying.after_balance_id = not_out_of
    arriving.after_balance_id = not_in


def edit(
    side_id: int, *, amount: Decimal | None = None, name: str | None = None,
    own_day: date | None = None, day_beneath: SettleDay | None = None,
) -> bool:
    """Correct how much moved, what it is called, or the day it happened.

    What is not given is left alone, and an edit that restates what is recorded writes
    nothing.  A transfer's amount is one for both sides, so either names it.

    **The amount a matched bank line says is restated by every save of its page and never
    stored** (step#7252): put down as $40.00 and matched to a line of $41.50, a purchase is
    shown at $41.50, and a save that renames it says $41.50 again.  A bought day posted back
    is the save's to drop (``entry_service.update_entry``).

    **A purchase changed here is changed by a person**: its list is the one door that asks, and a
    purchase a match made is then theirs (:mod:`._by_hand`).

    Does not flush.

    Args:
        side_id: The record.
        amount: How much.
        name: What it is called; never given for a transfer's side.
        own_day: The day a purchase was made, where the owner changed it.
        day_beneath: The posting day *own_day* gives the purchase beneath the bank line
            matched to it, where it gives one.  Written only while a line is matched:
            otherwise the posting day is :func:`state_bank_day`'s.

    Returns:
        Whether anything was written.

    Raises:
        ValidationError: When *amount* is another amount and a bank line is matched to the
            record, or to a transfer's other side; or *day_beneath* is on or before its
            account's opening.  Nothing is written.
    """
    (side,) = records([side_id])
    event, share = side.event, share_on(side)
    if amount is not None:
        if amount != share.moved:
            reject_unsaying_the_bank([one.id for one in event.sides], BanksWord.AMOUNT)
        if any(one.line_day is not None for one in event.sides):
            amount = None
    beneath_a_line = own_day is not None and side.line_day is not None
    if beneath_a_line and day_beneath is not None:
        reject_movement_before_books_open(side.account_id, day_beneath.day)
    changed = _assign(share, "amount", amount)
    changed = _assign(event, "description", name) or changed
    if own_day is not None:
        changed = _happened(side, own_day) or changed
        if beneath_a_line:
            _follow_beneath_the_line(side, own_day, day_beneath)
    if changed:
        if is_purchase(side):
            purchase_changed(event.id)
        raise_versions(side)
    return changed


def _assign(row: FinancialEvent | EventShare, column: str, value: object) -> bool:
    """Write *value* where it differs; say whether it did.  ``None`` states nothing."""
    if value is None or getattr(row, column) == value:
        return False
    setattr(row, column, value)
    return True


def _happened(purchase: EventSide, bought: date) -> bool:
    """Keep the day *purchase* was made; say whether that changed it.

    **A tick the new day denies ends.**  Its line posted Jan 22, so its tick in the balance
    typed for Jan 20 stood, and it is then put right to Jan 21: a balance cannot have had
    money not yet spent.

    Args:
        purchase: The purchase.
        bought: The day.
    """
    changed = _assign(purchase.event, "occurred_on", bought)
    if owner_denies(purchase.in_balance_id, bought):
        purchase.in_balance_id = None
        changed = True
    return changed


def _follow_beneath_the_line(
    purchase: EventSide, bought: date, given: SettleDay | None,
) -> None:
    """Put the posting day he gave *purchase*, beneath its bank line, right with its bought day.

    The pages show the line's day, the new bought day is held against that one, and his own
    posting day stands underneath, to be read again once the match is undone.  Where the new
    day gives it one (*given*), it moves there.  Where it gives none, one before the day it is
    now bought ends, since the database refuses the two together
    (:mod:`app.event_infrastructure`).

    Args:
        purchase: The purchase, its new bought day written.
        bought: That day.
        given: The posting day it gives, or ``None``.
    """
    if given is not None:
        write_day(purchase, given)
    elif purchase.stated_bank_day is not None and purchase.stated_bank_day < bought:
        purchase.stated_bank_day = None
