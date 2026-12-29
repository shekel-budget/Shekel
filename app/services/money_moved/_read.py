"""The loads: today's tables read into shares, and nothing above this names them.

**Whose movements, in which tier, in which scenario** are the only questions a
load of an account's money asks, each one clause here: an account's own
(:func:`_on_account`) or every account one owner holds (:func:`_of_owner`); seen
by the bank (:func:`_dated`) or not (:func:`_undated`), or either; and the plan's
scenario (:func:`_in_scenario`).  :func:`shares_of` asks none of them: it reads
again the movements a caller names.

**A movement hangs off a plan row or off a transfer's side**, so each load has
two arms and joins them into one list.  A side's money always has a day, given or
worked out (:mod:`._worked_out`), so money on its way has the first arm alone.
"""

from __future__ import annotations

from collections.abc import Collection, Iterable
from datetime import date

from sqlalchemy import ColumnElement, not_, or_
from sqlalchemy.orm import contains_eager, joinedload
from sqlalchemy.orm.interfaces import LoaderOption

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
from app.services.settle_day import recorded_settle_day
from app.utils.amount_relationships import transfer_period_load_option
from app.utils.dates import utc_instant
from app.utils.kinds_of_day import MovedOn

from ._days import _bank_day, _happened
from ._figure import movement_cash_leg
from ._made import days_payments_were_made
from ._share import Share, Side
from ._worked_out import days_nobody_said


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


def _given_a_day() -> ColumnElement[bool]:
    """Return the clause of the movements somebody gave a bank day.

    Its line, where one is matched, or a day put down: what
    :func:`app.services.settle_day.recorded_settle_day` answers with, in SQL.
    """
    return or_(
        TransactionEntry.settled_on.isnot(None), TransactionEntry.line_day.isnot(None),
    )


def _dated() -> ColumnElement[bool]:
    """Return the clause of the movements the bank was seen to take (ruling **R-FM**).

    A payment always, since it is recorded because its money moved: a transfer's side
    nobody gave a day has one worked out.  A purchase only once it is given one.
    """
    return or_(TransactionEntry.covers_settlement.is_(True), _given_a_day())


def _undated() -> ColumnElement[bool]:
    """Return the clause of the purchases the bank has not been seen to take."""
    return not_(_dated())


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
    entry: TransactionEntry, plan: PlanItem, sent_on: date | None,
    worked_out: MovedOn | None,
) -> Share:
    """Return *entry* as the share it is: the one place a stored movement becomes one.

    Args:
        entry: The movement.
        plan: What it is for: its plan row, or the transfer leg whose record it
            is.
        sent_on: The day its bank line says it was sent, for a payment into a card
            (:mod:`._made`); ``None`` for every other movement.
        worked_out: The day worked out for a transfer's side nobody gave one
            (:mod:`._worked_out`); ``None`` for every other movement.

    Returns:
        The :class:`~._share.Share`.
    """
    bank_day = _bank_day(entry, worked_out)
    return Share(
        side=Side(
            id=entry.id,
            account_id=entry.account_id,
            bank_day=bank_day,
            balance_id=entry.reconciled_by_id,
            after_balance_id=(
                None if isinstance(plan, Transaction) else plan.after_balance_id
            ),
            sent_on=sent_on,
            recorded_at=(
                None if entry.created_at is None else utc_instant(entry.created_at)
            ),
        ),
        plan=plan,
        amount=movement_cash_leg(plan, entry),
        is_purchase=not entry.covers_settlement,
        happened=_happened(entry, bank_day),
        name=entry.description,
        version=entry.version_id,
    )


def shares_for(recorded: Collection[tuple[TransactionEntry, PlanItem]]) -> list[Share]:
    """Return movements as the shares they are, each handed over with what it is for.

    **The one door to a share**, so none is built without asking the day a payment into
    a card was sent (step#6768, :func:`~._made.days_payments_were_made`), nor without
    working out the day of a transfer's side nobody gave one (step#7250,
    :func:`~._worked_out.days_nobody_said`).  Each asks the database once for them all,
    and not at all where no movement here needs it: a caller with many asks once, never one
    at a time.

    Args:
        recorded: Each movement with its plan row, or the transfer leg whose record it
            is.

    Returns:
        The shares, in the order given.
    """
    sent = days_payments_were_made(
        plan for _, plan in recorded if isinstance(plan, TransferLeg)
    )
    worked_out = days_nobody_said(
        plan for entry, plan in recorded
        if isinstance(plan, TransferLeg) and recorded_settle_day(entry) is None
    )
    return [
        _share(
            entry, plan, sent.get(entry.id),
            None if isinstance(plan, Transaction) else worked_out.get(plan.cell_key),
        )
        for entry, plan in recorded
    ]


def shares_in_hand(entries: Iterable[TransactionEntry]) -> list[Share]:
    """Return movements already in hand as their shares.

    Args:
        entries: The movements, each with its plan row or its side's transfer reachable
            (:func:`app.services.transfer_legs.movement_parent`).

    Returns:
        The shares, in the order given.
    """
    return shares_for([(entry, movement_parent(entry)) for entry in entries])


def share_of(entry: TransactionEntry) -> Share:
    """Return one movement already in hand as its share: :func:`shares_in_hand` of one.

    Args:
        entry: The movement.

    Returns:
        The :class:`~._share.Share`.
    """
    (share,) = shares_in_hand((entry,))
    return share


def _row_shares(
    *of: ColumnElement[bool], options: tuple[LoaderOption, ...] = (),
) -> list[Share]:
    """Return the shares recorded against PLAN ROWS, each with its row loaded.

    The row rides along on the join that scopes the query (``contains_eager``),
    so no share costs a second SELECT for its direction or its paycheck.  The
    row's STATE is not asked, cancelled and deleted included (step#6230): what
    the bank did is no fact about the plan.

    Args:
        *of: Which movements: this module's clauses.
        options: What else the caller reads off each row, loaded with it.

    Returns:
        The shares, unordered.
    """
    entries = (
        db.session.query(TransactionEntry)
        .join(Transaction, TransactionEntry.transaction_id == Transaction.id)
        .options(contains_eager(TransactionEntry.transaction).options(*options))
        .filter(*of)
    )
    return shares_for([(entry, entry.transaction) for entry in entries])


def _side_shares(
    *of: ColumnElement[bool], options: tuple[LoaderOption, ...] = (),
) -> list[Share]:
    """Return the shares that are one side of a TRANSFER, each with its transfer loaded.

    :func:`_row_shares` for the other kind of plan, and it asks nothing of the
    transfer's state either.

    Args:
        *of: Which movements: this module's clauses.
        options: What else the caller reads off each transfer, loaded with it.

    Returns:
        The shares, ascending by side.
    """
    return shares_for([
        (leg.record, leg)
        for leg in recorded_transfer_legs(*of, options=options)
    ])


def _moved(whose: ColumnElement[bool], scenario_id: int) -> list[Share]:
    """Return every share the bank was seen to take, over plan rows and transfers.

    Args:
        whose: :func:`_on_account` or :func:`_of_owner`.
        scenario_id: The scenario read.

    Returns:
        The shares, unordered.
    """
    return (
        _row_shares(whose, _dated(), _in_scenario(Transaction, scenario_id))
        + _side_shares(whose, _dated(), _in_scenario(Transfer, scenario_id))
    )


def recorded_on(
    account_ids: Collection[int], scenario_id: int,
) -> list[Share]:
    """Return everything recorded on any of *account_ids*, seen by the bank or not.

    :func:`moved_on` and :func:`on_its_way` in one read, over several accounts at
    once, for the match page: a bank line is offered whatever the owner recorded
    on the account, and a purchase the bank has not been seen to take is what it
    most often shows.  Whether a line already explains one is
    :func:`~._explained.explained`'s to say, afresh at each act.

    A plan row's definition is loaded with it, which is what says it is an
    envelope (``Transaction.tracks_purchases``).

    Args:
        account_ids: The accounts the money is on.
        scenario_id: The budget scenario its plans are in.

    Returns:
        One :class:`~._share.Share` per movement, ascending by side.
    """
    whose = TransactionEntry.account_id.in_(account_ids)
    return sorted(
        _row_shares(
            whose, _in_scenario(Transaction, scenario_id),
            options=(joinedload(Transaction.template),),
        )
        + _side_shares(whose, _in_scenario(Transfer, scenario_id)),
        key=lambda share: share.side.id,
    )


def transferred_on(account_id: int, scenario_id: int) -> list[Share]:
    """Return *account_id*'s side of each transfer that moved money, either way.

    The part of :func:`recorded_on` a bank line that pays another of the owner's
    accounts could be, read without the rest: the grid's badge asks it on every
    page.  :func:`reached_by_transfer` is the arriving half.

    Args:
        account_id: The account the money is on.
        scenario_id: The budget scenario its transfers are in.

    Returns:
        One :class:`~._share.Share` per transfer, its ``plan`` the
        :class:`~app.services.transfer_legs.TransferLeg` on this account,
        ascending by side.
    """
    return _side_shares(
        _on_account(account_id), _in_scenario(Transfer, scenario_id),
    )


def every_transfer_on(account_id: int) -> list[Share]:
    """Return *account_id*'s side of each transfer that moved money, in every scenario.

    :func:`transferred_on` for an account's opening, which is one for them all.

    Args:
        account_id: The account the money is on.

    Returns:
        One :class:`~._share.Share` per transfer, ascending by side, its paycheck loaded.
    """
    return _side_shares(
        _on_account(account_id), options=(transfer_period_load_option(),),
    )


def shares_of(side_ids: Collection[int]) -> dict[int, Share]:
    """Return the shares of the sides named, as they are stored now.

    For an act that decides on a few records a page named: it reads them again,
    with this request's own changes to them saved first, and a side no longer
    there is absent.  It asks no scenario and no account, since the ids say which
    records are meant; whose they are is the caller's to have settled.

    Args:
        side_ids: The sides (:attr:`~._share.Side.id`).

    Returns:
        ``{side id: its share}``; empty, with no query, when none is named.
    """
    if not side_ids:
        return {}
    named = TransactionEntry.id.in_(side_ids)
    return {
        share.side.id: share
        for share in _row_shares(named) + _side_shares(named)
    }


def share_owned_by(owner_id: int, side_id: int) -> Share | None:
    """Return the share of the side named, where *owner_id* owns its record.

    For a door handed an id by a page: one that is not theirs answers as one that is
    not there, so the door cannot say it exists.

    Args:
        owner_id: Whose budget the door acts on.
        side_id: The side (:attr:`~._share.Side.id`).

    Returns:
        The share as it is stored now, or ``None``.
    """
    theirs = (TransactionEntry.id == side_id, _of_owner(owner_id))
    found = _row_shares(*theirs) + _side_shares(*theirs)
    return found[0] if found else None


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
    return _side_shares(
        TransactionEntry.account_id.in_(account_ids),
        TransactionEntry.income_transfer_id.isnot(None),
        _in_scenario(Transfer, scenario_id), _dated(),
        options=(transfer_period_load_option(),),
    )


def first_day_worked_out_on(account_id: int) -> date | None:
    """Return the first day money is worked out to have moved on *account_id*, or ``None``.

    Of the transfers' sides there that nobody gave a day, in every scenario.  No column holds
    their day, so what the database refuses of an opening it cannot refuse of these: the
    doors that date an account's opening ask here as well
    (``cash_ledger.earliest_recorded_movement_day``).

    Args:
        account_id: The account.
    """
    return min(
        (
            share.side.bank_day.civil
            for share in _side_shares(_on_account(account_id), not_(_given_a_day()))
        ),
        default=None,
    )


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
        _row_shares(
            _on_account(account_id), _undated(),
            _in_scenario(Transaction, scenario_id),
        ),
        key=lambda share: share.side.id,
    )


def rows_moving_money_on(*account_ids: int) -> ColumnElement[bool]:
    """Return the clause selecting the plan rows with money on any of *account_ids*.

    A row with at least one movement on one of the accounts, on its way or taken,
    WHATEVER account the row is filed on: a Savings bill paid from checking has
    its money on checking.  A screen that counts an account's money loads such a
    row though it is on no account of the set (ruling#4938), so a figure its
    totals count has a line.  The scenario is the loader's own
    (``cash_flow_set._scoped``).

    Args:
        account_ids: The accounts the money moved on, at least one.

    Returns:
        A SQLAlchemy boolean clause over :class:`~app.models.transaction.Transaction`.
    """
    return Transaction.entries.any(or_(*map(_on_account, account_ids)))
