"""
Shekel Budget App -- What moved for a transfer: its event, and each leg's side of it.

The half of :mod:`app.services.transfer_legs` that LOADS.  A paid transfer has one event with a
side on each of its accounts and one share (step#7254), and a leg reads its own side off that
event (:attr:`~TransferLeg.record`, **ruling#1984**).  Every loader here fills the event on the
transfer, so the read costs no query of its own:

* :func:`recorded_transfer_legs`, the legs whose side a caller's clauses select;
* :func:`preload_side_records`, the events of transfers already in hand;
* :func:`transfer_sides`, one transfer's two legs;
* :func:`movement_parent`, the plan of one side in hand, and :func:`movement_parent_loads`,
  what it reads.

:func:`unpaid_leg`, one unpaid transfer asked again by its id, lives here too.  It has no event,
so it reads the transfer alone.

**This module names the event tables because it stands below the one reader of money that
moved** (:mod:`app.services.money_moved`, step#6231).  What a balance, the ledger or a loan asks
of that money it asks the reader.
"""

from __future__ import annotations

from collections.abc import Iterable

from sqlalchemy import inspect, or_
from sqlalchemy.orm import Load, joinedload
from sqlalchemy.orm.attributes import set_committed_value

from app.extensions import db
from app.models.financial_event import EventShare, EventSide, FinancialEvent
from app.models.transfer import Transfer
from app.services.transfer_legs._leg import (
    PlanItem,
    TransferLeg,
    leg_of,
    side_legs,
    transfer_side_leg,
)
from app.utils.balance_predicates import is_projected_clause

#: The relationship a transfer holds its event in, by its name.
_EVENT = Transfer.event.key


def unpaid_leg(transfer_id: int, account_id: int) -> TransferLeg | None:
    """Return *transfer_id*'s leg on *account_id* as it stands now, while it is unpaid.

    For an act on ONE transfer a page offered from the list of what is unpaid
    (:func:`app.services.balance_at.unpaid`): it asks the row again by its id, since
    something else can have paid, deleted or moved it since.

    Args:
        transfer_id: The transfer, one the caller has already shown is its owner's.
        account_id: The account it was offered on.

    Returns:
        The leg, its side's records not pre-loaded; ``None`` once the transfer is paid,
        cancelled or deleted, or no longer has *account_id* at either end.
    """
    transfer = db.session.query(Transfer).filter(
        Transfer.id == transfer_id,
        Transfer.is_deleted.is_(False),
        is_projected_clause(Transfer),
        or_(Transfer.from_account_id == account_id, Transfer.to_account_id == account_id),
    ).one_or_none()
    return None if transfer is None else leg_of(transfer, account_id)


def _whole_event(event: Load) -> Load:
    """Return *event*'s loader path with its sides and its shares loaded in the same statement.

    A transfer's event has two sides and one share, so the rows only double.

    Args:
        event: A ``joinedload`` of an event.
    """
    return event.options(joinedload(FinancialEvent.sides), joinedload(FinancialEvent.shares))


def _hold(transfer: Transfer, event: FinancialEvent | None) -> None:
    """Mark *transfer*'s event loaded with *event*, where nothing has loaded it.

    **It fills only what the database would answer, and leaves the rest to load.**  An event
    already loaded is the session's own truth: it is one the writer has just made, or is gone
    because the writer took it off.  And one staged for delete fills nothing: the read then
    loads it, whose autoflush lands the delete first.

    Args:
        transfer: The transfer.
        event: What the database holds for it, or ``None`` for nothing.
    """
    if _EVENT not in inspect(transfer).unloaded:
        return
    if event is not None and event in db.session.deleted:
        return
    set_committed_value(transfer, _EVENT, event)


def recorded_transfer_legs(*filters, options=()) -> list[TransferLeg]:
    """Return a :class:`TransferLeg` for each side of a transfer the clauses select.

    One statement, each leg's whole event with it, so neither :attr:`~TransferLeg.record` nor
    what the transfer moved costs another.  A LOADER, not a producer: it selects and returns,
    and every figure is the caller's.

    Args:
        *filters: The caller's clauses over :class:`~app.models.financial_event.EventSide` and
            the joined :class:`~app.models.transfer.Transfer`.
        options: Loads the caller's own reads of the transfers cost.

    Returns:
        The legs in the order of their sides' ids; ``[]`` when none match.
    """
    legs = []
    for side, transfer in (
        db.session.query(EventSide, Transfer)
        .join(Transfer, EventSide.transfer_id == Transfer.id)
        .filter(*filters)
        .order_by(EventSide.id)
        .options(_whole_event(joinedload(EventSide.event)), *options)
    ):
        _hold(transfer, side.event)
        legs.append(transfer_side_leg(transfer, is_income=side.to_transfer_id is not None))
    return legs


def preload_side_records(transfers: Iterable[Transfer]) -> None:
    """Load what moved for every one of *transfers* in ONE statement.

    What a reader of many legs' sides or of many transfers' settled figures calls before it
    reads them (**ruling#1984**): each event found unloaded is filled, with ``None`` for a
    transfer that has none.  The batch form of the lazy load one read runs, for transfers the
    caller has ALREADY loaded, which no loader option can take.

    **Called by a reader that READS them, and by no other** (**ruling#2136**): a list of
    transfers still to be paid has no event to read.

    Args:
        transfers: The transfers whose sides or figure are about to be read.  Those whose event
            is loaded cost nothing, and none at all costs no query.
    """
    unloaded = {
        transfer.id: transfer for transfer in transfers
        if _EVENT in inspect(transfer).unloaded
    }
    if not unloaded:
        return
    held = {
        event.transfer_id: event
        for event in db.session.query(FinancialEvent)
        .filter(FinancialEvent.transfer_id.in_(unloaded))
        .options(joinedload(FinancialEvent.sides), joinedload(FinancialEvent.shares))
    }
    for transfer_id, transfer in unloaded.items():
        _hold(transfer, held.get(transfer_id))


def movement_parent(side: EventSide) -> PlanItem:
    """Return what the money on *side* was for: its plan row, or its transfer's LEG.

    **The ONE resolution of a stored side's plan** (leaf ``X-bi-6-4a``, ruling **R-BAL106**).
    A transfer's leg reads this very side back as its :attr:`~TransferLeg.record`.

    Args:
        side: A side with its event reachable.

    Returns:
        The plan row its event's one share is for, or the :class:`TransferLeg` it is the side
        of.
    """
    event = side.event
    if event.transfer_id is None:
        # One event is for one plan until step#6237's splits: no door records another share.
        (share,) = event.shares
        return share.transaction
    _hold(event.transfer, event)
    return transfer_side_leg(event.transfer, is_income=side.to_transfer_id is not None)


def movement_parent_loads() -> tuple[Load, ...]:
    """Return the loader options :func:`movement_parent` reads, rooted at ``EventSide``.

    For a reader that resolves MANY loaded sides' plans and must not load one for each: the
    side's event whole, the plan row its share is for, and its transfer, whose endpoints and
    status ride it (``lazy="joined"``).  Chain it under the caller's path with ``Load.options``.
    """
    event = joinedload(EventSide.event)
    return (
        event.options(
            joinedload(FinancialEvent.sides),
            joinedload(FinancialEvent.shares).joinedload(EventShare.transaction),
            joinedload(FinancialEvent.transfer),
        ),
    )


def transfer_sides(transfer: Transfer) -> "tuple[TransferLeg, TransferLeg]":
    """Return *transfer*'s ``(expense, income)`` legs, what moved for it loaded.

    The transfer writer's view of the pair for an act that reads both sides
    (**ruling#2136**): a move that touches the settled band (``transfer_service._status``,
    behind Mark Paid, a settle, a revert and statement match's accept).  An event the session
    already holds is left as it is, so an act that runs after another in the same request reads
    what that one wrote.

    Args:
        transfer: The parent transfer.

    Returns:
        ``(expense leg, income leg)``, as :func:`~._leg.side_legs` builds them.
    """
    preload_side_records((transfer,))
    return side_legs(transfer)


def grid_transfer_legs(
    transfers: Iterable[Transfer], shown_accounts,
) -> list[TransferLeg]:
    """Return the legs a grid draws for *transfers*, loading nothing.

    The grid-window loader (leaf ``X-bi-6-1``, ruling **R-BAL87**): for each
    transfer, one :class:`TransferLeg` per account *shown_accounts* names for
    it.  Which accounts are shown is the
    caller's rule -- :func:`app.services.cash_flow_set.leg_accounts_shown`
    for the paycheck grid, where a transfer between two members shows once
    from the balance line's side (ruling **R-CC23**) -- taken as a function
    so this loader states no set of its own.

    Args:
        transfers: The parents in the window, loaded by the caller with what its render will
            read: the pricing chain, the endpoints, the category and, for paid ones, what moved
            (:func:`app.services.money_moved.recorded_load`).
        shown_accounts: ``transfer -> the account ids whose leg to draw``.

    Returns:
        The legs, in transfer order then side order; ``[]`` for no transfers.
    """
    return [
        leg_of(transfer, account_id)
        for transfer in transfers
        for account_id in shown_accounts(transfer)
    ]
