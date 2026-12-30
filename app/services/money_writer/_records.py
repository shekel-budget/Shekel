"""The rows behind the ids an act is given, which no act hands back."""

from collections.abc import Collection

from sqlalchemy import inspect
from sqlalchemy.orm.attributes import flag_modified
from sqlalchemy.orm.util import identity_key

from app.extensions import db
from app.models.financial_event import EventShare, EventSide
from app.models.transaction import Transaction
from app.models.transfer import Transfer


def records(side_ids: Collection[int]) -> list[EventSide]:
    """Return these records, in the order given.

    Asks the database once at most, and only for what the session does not hold: a save has
    nearly always read the record it changes, and Reconcile ticks many at a time.

    Args:
        side_ids: Their ids (``money_moved.Side.id``), each proven the caller's.

    Returns:
        One row each.

    Raises:
        KeyError: For an id naming none: a programming error.
    """
    held = {
        side_id: row for side_id in side_ids
        if (row := db.session.identity_map.get(identity_key(EventSide, side_id))) is not None
    }
    absent = set(side_ids) - held.keys()
    if absent:
        held.update(
            (row.id, row) for row in
            db.session.query(EventSide).filter(EventSide.id.in_(absent))
        )
    return [held[side_id] for side_id in side_ids]


def transfer_of(side: EventSide) -> Transfer | None:
    """Return the transfer *side* is a side of; a purchase or a bill's payment has none."""
    return side.event.transfer


def share_on(side: EventSide) -> EventShare:
    """Return the share the money on *side* is counted by: its event's one.

    An event is for one plan until step#6240's splits: no act here records another share.
    """
    (share,) = side.event.shares
    return share


def is_purchase(side: EventSide) -> bool:
    """Return whether *side* is a purchase's, and not a payment's or a transfer's.

    Told by the plan's own state (:attr:`app.models.transaction.Transaction.holds_payments`).
    """
    plan = share_on(side).transaction
    return plan is not None and not plan.holds_payments


def which_payment(transfer: Transfer | None) -> str:
    """Return the sentence a refused day ends on: which payment it was, for a transfer's.

    A tick on one account's list dates both sides, so the opening in the way can be the
    other account's, whose name alone would not say what was refused (finding#3050).
    Empty for a purchase and a bill's payment, which move on one account, the one the refusal
    names already.
    """
    return "" if transfer is None else f"The payment is {transfer.name}."


def raise_versions(side: EventSide) -> None:
    """Raise the version of what *side* belongs to, and of the plan whose popup shows it.

    A form posts the version it was drawn at, so one drawn before this change must find it
    raised, whatever columns the change wrote: a purchase's list posts its event's, and a
    popup its plan's.

    **Never an envelope's for a purchase**: the popup saves its purchases one at a time, and its
    own Save after them would be refused as out of date.

    Args:
        side: A record this act changed.
    """
    side.event.bump_for_its_rows()
    if not is_purchase(side):
        raise_plans_version(transfer_of(side) or share_on(side).transaction)


def raise_plans_version(plan: Transaction | Transfer) -> None:
    """Raise the version of a bill or transfer whose payment was made, changed or taken away.

    ``status_id`` is written again at its own value.

    Args:
        plan: The bill or transfer.
    """
    if "status_id" in inspect(plan).unloaded:
        # A commit let the plan's columns go, and only one that is held can be flagged.
        db.session.refresh(plan, ["status_id"])
    flag_modified(plan, "status_id")
