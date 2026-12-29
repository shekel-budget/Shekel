"""Recording money that moved, and correcting what was recorded of it.

An event is what moved: a purchase, a bill's or a paycheck's payment, or a transfer.  It has
one side for each of the owner's accounts it moved on, so a transfer has two.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from uuid import UUID

from app import ref_cache
from app.enums import MovementFigureSourceEnum, SettledDayBasisEnum
from app.extensions import db
from app.models.settled_figure import SettledFigure
from app.models.transaction import Transaction
from app.models.transaction_entry import TransactionEntry
from app.models.transfer import Transfer
from app.services.cash_ledger import reject_movement_before_books_open
from app.services.settle_day import SettleDay
from app.services.transfer_legs import leg_label, was_out_by_then

from ._bank_day import owner_denies, write_day
from ._by_hand import purchase_changed
from ._matched import BanksWord, reject_unsaying_the_bank
from ._records import raise_plans_version, records, transfer_of, which_payment


@dataclass(frozen=True)
class Figure:
    """How much moved, and who said so.

    Attributes:
        amount: What moved: against its plan's direction when negative, a refund.
        source: A person, the bank's line, or the app's own pricing of the plan.
    """

    amount: Decimal
    source: MovementFigureSourceEnum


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
        figure: How much, and who said so.
        by_user_id: Who recorded it: a companion's purchase is the owner's money under the
            companion's name.
        name: What it is called.  A transfer's sides are each named for the other account,
            so none is given.
        own_day: The day it happened where that is kept: the day a purchase was made, or
            the day a transfer was paid, which places a side nobody gave a day.  ``None``
            for a bill's payment, known by its bank day alone.
        form_key: The add form's key, which a second press of it repeats.
    """

    figure: Figure
    by_user_id: int
    name: str | None = None
    own_day: date | None = None
    form_key: UUID | None = None


@dataclass(frozen=True)
class Recorded:
    """What :func:`record` made, whose ids the database gives when the save is flushed."""

    _rows: tuple[TransactionEntry, ...]

    @property
    def side_ids(self) -> tuple[int, ...]:
        """Return the new records' ids (``money_moved.Side.id``), after a flush."""
        return tuple(row.id for row in self._rows)


def record(
    plan: Transaction | Transfer, sides: Sequence[NewSide], said: NewEvent,
) -> Recorded:
    """Record money that moved for *plan*.

    Every side's day is checked against its account's opening before any is written.

    A new record names its plan twice, by the relationship, which puts it on the plan's loaded
    list, and by the id, which later reads of the same save ask before a flush fills it in.

    Does not flush: the status code has more of the plan to write, and one save raises its
    version once.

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
    refused_as = which_payment(plan if isinstance(plan, Transfer) else None)
    for side in sides:
        if side.bank_day is not None:
            reject_movement_before_books_open(
                side.account_id, side.bank_day.day, about=refused_as,
            )
    if isinstance(plan, Transfer):
        rows = _sides_of_a_transfer(plan, sides, said)
        state_figure(plan, said.figure)
    else:
        (side,) = sides
        rows = (TransactionEntry(
            transaction=plan, transaction_id=plan.id,
            description=said.name, amount=said.figure.amount,
            figure_source_id=ref_cache.movement_figure_source_id(said.figure.source),
            form_key=said.form_key,
            **_common(plan, side, said),
        ),)
    db.session.add_all(rows)
    raise_plans_version(rows[0])
    return Recorded(rows)


def _sides_of_a_transfer(
    transfer: Transfer, sides: Sequence[NewSide], said: NewEvent,
) -> tuple[TransactionEntry, ...]:
    """Return a transfer's two unsaved records, each on its side's list."""
    paying, receiving = sides
    paid_to, came_from = leg_label(transfer.from_account, transfer.to_account)
    # What he said while it was unpaid is the record's from here on.
    not_out_of, transfer.paying_after_balance_id = transfer.paying_after_balance_id, None
    if was_out_by_then(
        not_out_of, None if paying.bank_day is None else paying.bank_day.day,
    ):
        not_out_of = None
    return (
        TransactionEntry(
            expense_transfer=transfer, expense_transfer_id=transfer.id,
            description=paid_to, after_balance_id=not_out_of,
            **_common(transfer, paying, said),
        ),
        TransactionEntry(
            income_transfer=transfer, income_transfer_id=transfer.id,
            description=came_from,
            **_common(transfer, receiving, said),
        ),
    )


def _common(
    plan: Transaction | Transfer, side: NewSide, said: NewEvent,
) -> dict[str, object]:
    """Return the columns every new record states alike.

    A payment given its bank's day is said to have happened on it, a transfer's side among
    them: Paid is often pressed days after the bank took the money, and no record's bank day
    is before the day it happened (``ck_transaction_entries_settled_not_before_purchase``).

    Args:
        plan: What it moved for, whose owner it is filed under.
        side: Its account and day.
        said: What is said of the event.
    """
    day = side.bank_day
    is_purchase = isinstance(plan, Transaction) and said.own_day is not None
    return {
        "account_id": side.account_id,
        "owner_id": plan.user_id,
        "user_id": said.by_user_id,
        "covers_settlement": not is_purchase,
        "purchased_on": said.own_day if is_purchase or day is None else day.day,
        "settled_on": None if day is None else day.day,
        "settled_day_basis_id": None if day is None else day.basis_id,
    }


def edit(
    side_id: int, *, figure: Figure | None = None, name: str | None = None,
    own_day: date | None = None, day_beneath: SettleDay | None = None,
) -> bool:
    """Correct how much moved, what it is called, or the day it happened.

    What is not given is left alone, and an edit that restates what is recorded writes
    nothing.  A transfer's amount is one figure for both sides, so either names it, and both
    sides' names follow its accounts'.

    **The amount a matched bank line says is restated by every save of its page and never
    stored** (step#7252): put down as $40.00 and matched to a line of $41.50, a purchase is
    shown at $41.50, and a save that renames it says $41.50 again.  A bought day posted back
    is the save's to drop (``entry_service.update_entry``): the CC tick frees the line first.

    **A purchase changed here is changed by a person**: its list is the one door that asks, and a
    purchase a match made is then theirs (:mod:`._by_hand`).

    Does not flush.

    Args:
        side_id: The record.
        figure: How much, and who said so.  The bank's own, stated for a paid transfer as a
            line is matched to it, is read off the line from then on and is not stored.
        name: What it is called; never given for a transfer's side.
        own_day: The day a purchase was made, where the owner changed it.
        day_beneath: The posting day *own_day* gives the purchase beneath the bank line
            matched to it, where it gives one.  Written only while a line is matched:
            otherwise the posting day is :func:`state_bank_day`'s.

    Returns:
        Whether anything was written.

    Raises:
        ValidationError: When *figure* is another amount and a bank line is matched to the
            record, or to a transfer's other side; or *day_beneath* is on or before its
            account's opening.  Nothing is written.
    """
    (row,) = records([side_id])
    transfer = transfer_of(row)
    if figure is not None and _the_bank_says(row, transfer, figure):
        figure = None
    if transfer is not None:
        changed = _name_the_sides(transfer)
        changed = (figure is not None and state_figure(transfer, figure)) or changed
    else:
        beneath_a_line = own_day is not None and row.line_day is not None
        if beneath_a_line and day_beneath is not None:
            reject_movement_before_books_open(row.account_id, day_beneath.day)
        stated = {"description": name, "purchased_on": own_day}
        if figure is not None:
            stated |= {
                "amount": figure.amount,
                "figure_source_id": ref_cache.movement_figure_source_id(figure.source),
            }
        if own_day is not None and owner_denies(row.reconciled_by_id, own_day):
            # Its line posted Jan 22, so its tick in the balance typed for Jan 20 stood, and
            # it is then put right to Jan 21: a balance cannot have had money not yet spent.
            row.reconciled_by_id = None
        changed = _assign(row, stated)
        if beneath_a_line:
            _follow_beneath_the_line(row, own_day, day_beneath)
        if changed and not row.covers_settlement:
            purchase_changed(side_id)
    if changed:
        raise_plans_version(row)
    return changed


def _the_bank_says(
    row: TransactionEntry, transfer: Transfer | None, figure: Figure,
) -> bool:
    """Return whether *figure* is a bank line's, and refuse another where a line gives it.

    A transfer moved one amount, so a line matched on either of its accounts gives it.  The
    amount recorded is the one the pages show, which a matched line gives.

    **A match states the bank's amount for a paid transfer before its line is joined**, in
    the call that hears what he says of the transfer (``statement_match``), so its source
    says whose it is.

    Args:
        row: The record.
        transfer: The transfer it is a side of, or ``None``.
        figure: The amount stated, and who said so.

    Raises:
        ValidationError: As :func:`~._matched.reject_unsaying_the_bank`.
    """
    if transfer is None:
        recorded, sides = row.moved, [row]
    else:
        recorded = transfer.settled_figure
        sides = [*transfer.expense_movements, *transfer.income_movements]
    if figure.amount != recorded:
        reject_unsaying_the_bank([side.id for side in sides], BanksWord.AMOUNT)
    return any(side.line_day is not None for side in sides) or (
        transfer is not None and figure.source is MovementFigureSourceEnum.OBSERVED
    )


def _follow_beneath_the_line(
    purchase: TransactionEntry, bought: date, given: SettleDay | None,
) -> None:
    """Put the posting day stored beneath *purchase*'s bank line right with its bought day.

    The pages show the line's day, the new bought day is held against that one, and his own
    posting day stands underneath, to be read again once the match is undone.  Where the new
    day gives it one (*given*), it moves there.  Where it gives none, one before the day it is
    now bought ends, since the database refuses the two together
    (``ck_transaction_entries_settled_not_before_purchase``): a purchase still ticked in a
    balance is taken to have posted the day it was bought; of any other nobody has said a day
    that still holds.

    Args:
        purchase: The purchase, its new bought day and its tick written.
        bought: That day.
        given: The posting day it gives, or ``None``.
    """
    if given is not None:
        write_day(purchase, given)
        return
    if purchase.settled_on is None or purchase.settled_on >= bought:
        return
    ticked = purchase.reconciled_by_id is not None
    posted = SettleDay(bought, SettledDayBasisEnum.ASSERTED) if ticked else None
    purchase.settled_on = None if posted is None else posted.day
    purchase.settled_day_basis_id = None if posted is None else posted.basis_id


def _assign(row: TransactionEntry, stated: dict[str, object]) -> bool:
    """Write each stated column that differs; say whether any did.  ``None`` states nothing."""
    changed = {
        column: value for column, value in stated.items()
        if value is not None and getattr(row, column) != value
    }
    for column, value in changed.items():
        setattr(row, column, value)
    return bool(changed)


def _name_the_sides(transfer: Transfer) -> bool:
    """Name each side for the other account, as the accounts are called now."""
    paid_to, came_from = leg_label(transfer.from_account, transfer.to_account)
    changed = [
        _assign(row, {"description": name})
        for rows, name in (
            (transfer.expense_movements, paid_to), (transfer.income_movements, came_from),
        )
        for row in rows
    ]
    return any(changed)


def state_figure(transfer: Transfer, figure: Figure) -> bool:
    """Store a transfer's one amount and who said it; say whether either differed."""
    stated = SettledFigure(
        figure.amount, ref_cache.movement_figure_source_id(figure.source),
    )
    if transfer.settled_figure_pair == stated:
        return False
    transfer.settled_figure_pair = stated
    return True


def close_at_nothing(
    transfer: Transfer, source: MovementFigureSourceEnum | None,
) -> None:
    """Say a transfer was marked Paid and nothing moved, or that it no longer is.

    Stored on the transfer until step#6237, after which Paid with no event says it, as it
    does for a bill.

    Args:
        transfer: The transfer, holding no record.
        source: Who said nothing moved, or ``None`` when it is unpaid again.
    """
    if source is None:
        if transfer.settled_figure_pair is not None:
            transfer.settled_figure_pair = None
        return
    state_figure(transfer, Figure(Decimal("0.00"), source))
