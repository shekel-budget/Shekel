"""The loads: today's tables read into shares, and nothing above this names them.

**Whose movements, in which tier, in which scenario** are the only questions a
load asks, each one clause here: an account's own (:func:`_on_account`) or every
account one owner holds (:func:`_of_owner`); seen by the bank (:func:`_dated`)
or not (:func:`_undated`); and the plan's scenario (:func:`_in_scenario`).

**A movement hangs off a plan row or off a transfer's side**, so each load has
two arms and joins them into one list.  A side's record is always dated
(``ck_transaction_entries_payment_record_is_dated``), so money on its way has the
first arm alone.
"""

from __future__ import annotations

from collections.abc import Collection
from datetime import date

from sqlalchemy import ColumnElement
from sqlalchemy.orm import contains_eager

from app.extensions import db
from app.models.transaction import Transaction
from app.models.transaction_entry import TransactionEntry
from app.models.transfer import Transfer
from app.services.transfer_legs import (
    PlanItem,
    TransferLeg,
    movement_parent,
    recorded_transfer_legs,
)
from app.utils.amount_relationships import transfer_period_load_option

from ._days import _bank_day, _happened
from ._figure import movement_cash_leg
from ._made import days_payments_were_made
from ._share import Share, Side


def _on_account(account_id: int) -> ColumnElement[bool]:
    """Return the clause of the movements ON *account_id*.

    **The movement's own account, never its plan's** (ruling **R-BAL75**): money
    is counted where it moved, and a plan row's ``account_id`` is where it was
    EXPECTED to be paid from.
    """
    return TransactionEntry.account_id == account_id


def _of_owner(owner_id: int) -> ColumnElement[bool]:
    """Return the clause of one owner's movements.

    **The movement's own ``owner_id``, never a plan's ``user_id``**: a transfer
    side's record names no plan row.  The column is held to its account's owner
    (``fk_transaction_entries_owner_account``), so these are exactly the union of
    :func:`_on_account` over the accounts the owner holds.
    """
    return TransactionEntry.owner_id == owner_id


def _dated() -> ColumnElement[bool]:
    """Return the clause of the movements the bank was seen to take (ruling **R-FM**)."""
    return TransactionEntry.settled_on.isnot(None)


def _undated() -> ColumnElement[bool]:
    """Return the clause of the purchases the bank has not been seen to take."""
    return TransactionEntry.settled_on.is_(None)


def _in_scenario(
    plan: type[Transaction] | type[Transfer], scenario_id: int,
) -> ColumnElement[bool]:
    """Return the clause of the movements whose *plan* is in *scenario_id*.

    **The one place money that moved is read by scenario** (the Decision on
    step#6231).  Only a baseline exists, so nothing is hidden.  Counting money
    in every scenario instead waits for someone to say what a what-if copies:
    while a purchase uses up a budget only under its own plan row, a copy of the
    plans alone would count a $40.00 purchase from a $400.00 envelope beside the
    whole $400.00.

    Args:
        plan: The table the movement hangs off.
        scenario_id: The scenario read.
    """
    return plan.scenario_id == scenario_id


def _share(
    entry: TransactionEntry, plan: PlanItem, made_on: date | None = None,
) -> Share:
    """Return *entry* as the share it is: the one place a stored movement becomes one.

    Args:
        entry: The movement.
        plan: What it is for: its plan row, or the transfer leg whose record it
            is.
        made_on: The day its bank line says it was sent, for a payment into a card
            (:mod:`._made`); ``None`` for every other movement.

    Returns:
        The :class:`~._share.Share`.
    """
    bank_day = _bank_day(entry)
    return Share(
        side=Side(
            id=entry.id,
            account_id=entry.account_id,
            bank_day=bank_day,
            balance_id=entry.reconciled_by_id,
            after_balance_id=(
                None if isinstance(plan, Transaction) else plan.after_balance_id
            ),
            sent_on=made_on,
        ),
        plan=plan,
        amount=movement_cash_leg(plan, entry),
        is_purchase=not entry.covers_settlement,
        happened=_happened(entry, bank_day),
        name=entry.description,
        version=entry.version_id,
    )


def share_of(entry: TransactionEntry) -> Share:
    """Return one movement already in hand as its share.

    Args:
        entry: The movement, its plan row or its side's transfer reachable
            (:func:`app.services.transfer_legs.movement_parent`).

    Returns:
        The :class:`~._share.Share`.
    """
    return _share_under(entry, movement_parent(entry))


def _share_under(entry: TransactionEntry, plan: PlanItem) -> Share:
    """Return one movement as its share, asking its bank line where its plan is a leg.

    Args:
        entry: The movement.
        plan: Its plan row, or the transfer leg whose record it is.

    Returns:
        The :class:`~._share.Share`, the same for whoever asks: by the movement
        (:func:`share_of`) or by the plan (:func:`~._plan.payment_of`).
    """
    if isinstance(plan, Transaction):
        return _share(entry, plan)
    return _leg_shares([plan])[0]


def _leg_shares(legs: list[TransferLeg]) -> list[Share]:
    """Return the shares recorded against transfers' SIDES, each leg with its record.

    One query beyond the legs', and only where one of them is a payment into a card its
    bank has posted (:func:`~._made.days_payments_were_made`).

    Args:
        legs: The legs, each holding its record.

    Returns:
        The shares, in the legs' order.
    """
    made = days_payments_were_made(legs)
    return [_share(leg.record, leg, made.get(leg.record.id)) for leg in legs]


def _row_shares(
    whose: ColumnElement[bool], tier: ColumnElement[bool], scenario_id: int,
) -> list[Share]:
    """Return the shares recorded against PLAN ROWS, each with its row loaded.

    The row rides along on the join that scopes the query (``contains_eager``),
    so no share costs a second SELECT for its direction or its paycheck.  The
    row's STATE is not asked, cancelled and deleted included (step#6230): what
    the bank did is no fact about the plan.

    Args:
        whose: :func:`_on_account` or :func:`_of_owner`.
        tier: :func:`_dated` or :func:`_undated`.
        scenario_id: The scenario read.

    Returns:
        The shares, unordered.
    """
    entries = (
        db.session.query(TransactionEntry)
        .join(Transaction, TransactionEntry.transaction_id == Transaction.id)
        .options(contains_eager(TransactionEntry.transaction))
        .filter(whose, tier, _in_scenario(Transaction, scenario_id))
    )
    return [_share(entry, entry.transaction) for entry in entries]


def _moved(whose: ColumnElement[bool], scenario_id: int) -> list[Share]:
    """Return every share the bank was seen to take, over plan rows and transfers.

    Args:
        whose: :func:`_on_account` or :func:`_of_owner`.
        scenario_id: The scenario read.

    Returns:
        The shares, unordered.
    """
    return _row_shares(whose, _dated(), scenario_id) + _leg_shares(
        recorded_transfer_legs(
            whose, _in_scenario(Transfer, scenario_id), _dated(),
        ),
    )


def moved_on(account_id: int, scenario_id: int) -> list[Share]:
    """Return the money the bank was seen to take through *account_id*.

    What a balance is the sum of, over the account's opening (ruling
    **R-BAL80**): every purchase and payment with a bank day, whatever became of
    its plan, and nothing else.  It takes no window of days or paychecks, because
    a balance over part of the movements is a balance of another account.

    Args:
        account_id: The account the money moved through.
        scenario_id: The budget scenario its plans are in.

    Returns:
        One :class:`~._share.Share` per movement, ascending by the bank's day and
        then by side.  The second key moves no figure, since a day is summed
        whole, and keeps the list the same on every read.
    """
    return _in_bank_order(_moved(_on_account(account_id), scenario_id))


def _in_bank_order(shares: list[Share]) -> list[Share]:
    """Return *shares*, each with a bank day, ascending by that day and then by side."""
    return sorted(
        shares, key=lambda share: (share.side.bank_day, share.side.id),
    )


def moved_for_owner(owner_id: int, scenario_id: int) -> list[Share]:
    """Return the money the bank was seen to take through every account of one owner.

    :func:`moved_on` over all of an owner's accounts in the same two statements,
    for the worked-out ledger, which books each movement's lines and walks each
    account from one load (ruling#2623).

    Args:
        owner_id: The owner.
        scenario_id: The budget scenario the plans are in.

    Returns:
        One :class:`~._share.Share` per movement, ascending by side.
    """
    return sorted(
        _moved(_of_owner(owner_id), scenario_id), key=lambda share: share.side.id,
    )


def reached_by_transfer(
    account_ids: Collection[int], scenario_id: int,
) -> list[Share]:
    """Return the money that reached any of *account_ids* by transfer.

    What a loan's payments and an investment's contributions are: the arriving
    side of a transfer, and nothing else the bank took through the account.
    Money that LEFT it, and a bill or a purchase recorded on it, are in
    :func:`moved_on` and are no payment into it.

    One statement for any number of accounts, and one for the paychecks of the
    transfers found, which every reader of a payment into an account orders by.

    Args:
        account_ids: The accounts the money reached.
        scenario_id: The budget scenario its transfers are in.

    Returns:
        One :class:`~._share.Share` per transfer, its ``plan`` the arriving
        :class:`~app.services.transfer_legs.TransferLeg`, ascending by side.
    """
    return _leg_shares(recorded_transfer_legs(
        TransactionEntry.account_id.in_(account_ids),
        TransactionEntry.income_transfer_id.isnot(None),
        _in_scenario(Transfer, scenario_id), _dated(),
        options=(transfer_period_load_option(),),
    ))


def by_account(shares: list[Share]) -> dict[int, list[Share]]:
    """Return an owner's shares filed under the account each moved through.

    Args:
        shares: What :func:`moved_for_owner` returned.

    Returns:
        ``{account id: its shares}``, each list equal to :func:`moved_on`'s for
        that account, its order included.  An account nothing moved through is
        absent.
    """
    filed: dict[int, list[Share]] = {}
    for share in shares:
        filed.setdefault(share.side.account_id, []).append(share)
    return {
        account_id: _in_bank_order(held) for account_id, held in filed.items()
    }


def on_its_way(account_id: int, scenario_id: int) -> list[Share]:
    """Return the money spent through *account_id* that the bank has not been seen to take.

    A purchase recorded with no bank day (ruling **R-BAL77**): it happened, so no
    budget holds it back any more, and it has not left the account, so no
    balance at the bank counts it.  The forecast does.  :func:`moved_on` and this
    split one set, so no movement is in both or in neither.

    Args:
        account_id: The account the money will leave.
        scenario_id: The budget scenario its plans are in.

    Returns:
        One :class:`~._share.Share` per purchase, its side holding no bank day,
        ascending by side.
    """
    return sorted(
        _row_shares(_on_account(account_id), _undated(), scenario_id),
        key=lambda share: share.side.id,
    )


def rows_moving_money_on(account_id: int) -> ColumnElement[bool]:
    """Return the clause selecting the plan rows with money on *account_id*.

    A row with at least one movement on the account, on its way or taken,
    WHATEVER account the row is filed on: a Savings bill paid from checking has
    its money on checking.  The analytics calendar loads such a row though it is
    on no account of the set (ruling#4938), so a figure its totals count has a
    line.  The scenario is the loader's own (``cash_flow_set._scoped``).

    Args:
        account_id: The account the money moved on.

    Returns:
        A SQLAlchemy boolean clause over :class:`~app.models.transaction.Transaction`.
    """
    return Transaction.entries.any(_on_account(account_id))
