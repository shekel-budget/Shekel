"""The rows behind the ids an act is given, which no act hands back."""

from collections.abc import Collection

from sqlalchemy import inspect
from sqlalchemy.orm.attributes import flag_modified
from sqlalchemy.orm.util import identity_key

from app.extensions import db
from app.models.transaction_entry import TransactionEntry
from app.models.transfer import Transfer


def records(side_ids: Collection[int]) -> list[TransactionEntry]:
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
        if (row := db.session.identity_map.get(
            identity_key(TransactionEntry, side_id),
        )) is not None
    }
    absent = set(side_ids) - held.keys()
    if absent:
        held.update(
            (row.id, row) for row in
            db.session.query(TransactionEntry)
            .filter(TransactionEntry.id.in_(absent))
        )
    return [held[side_id] for side_id in side_ids]


def transfer_of(record: TransactionEntry) -> Transfer | None:
    """Return the transfer *record* is a side of; a purchase or a bill's payment has none."""
    return record.expense_transfer or record.income_transfer


def which_payment(transfer: Transfer | None) -> str:
    """Return the sentence a refused day ends on: which payment it was, for a transfer's.

    A tick on one account's list dates both sides, so the opening in the way can be the
    other account's, whose name alone would not say what was refused (finding#3050).
    Empty for a purchase and a bill's payment, which move on one account, the one the refusal
    names already.
    """
    return "" if transfer is None else f"The payment is {transfer.name}."


def raise_plans_version(record: TransactionEntry) -> None:
    """Raise the version of the bill or transfer whose popup shows *record*.

    The popup posts its plan's version, so a save drawn before this change must find it
    raised, whatever the plan's own columns did.  Never an envelope's for a purchase: what a
    match made is taken back only while its version stands, so an envelope a purchase had
    raised would outlive the undo that should remove it.

    ``status_id`` is written again at its own value.

    Args:
        record: A record this act changed.
    """
    plan = transfer_of(record)
    if plan is None and record.covers_settlement:
        plan = record.transaction
    if plan is None:
        return
    if "status_id" in inspect(plan).unloaded:
        # A commit let the plan's columns go, and only one that is held can be flagged.
        db.session.refresh(plan, ["status_id"])
    flag_modified(plan, "status_id")
