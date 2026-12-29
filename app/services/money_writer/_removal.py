"""Taking money off the books: the one function that deletes a record of it.

**The order**: out of every match first, while the records still stand for their matches to
be read and for the page's named lines to be checked; then each record deleted, and taken
out of the list its plan loaded it into, so a later read in the same request never meets
one that is gone.

**It is the only delete of a record there is** (ruling **R-CC64**): no key cascades to one,
so no delete of a plan, single or in bulk, can take money with it.  Deleted AND taken out of
the list, never the second alone: a record that only leaves its list is saved naming no
plan, which ``ck_transaction_entries_one_parent`` refuses.

**It says nothing of the plan.**  Whether a bill stays, goes or waits to be paid again is
its caller's.
"""

from collections.abc import Collection

from app.extensions import db
from app.models.transaction import Transaction
from app.models.transaction_entry import TransactionEntry
from app.models.transfer import Transfer
from app.services import transfer_legs
from app.services.cash_ledger import account_opening_fact
from app.services.match_press import Press
from app.services.match_withdrawal import MatchWithdrawal

from ._freeing import free_lines
from ._records import raise_plans_version, records, transfer_of


def remove(
    side_ids: Collection[int], owner_id: int, *, because: str, press: Press | None,
    plans_leaving: Collection[Transaction | Transfer] = (),
) -> MatchWithdrawal:
    """Take these records off the books, and free the bank lines they explained.

    *press* has no default (ruling **R-CC81**): a door says what its page named, ``None``
    for nothing, and a line that page did not name refuses the save before anything is
    written.

    Flushes only when a match named one of them, never the deletes: the status code runs
    this inside its callers' ``no_autoflush`` blocks, and a door that deletes the plan next
    has its deletes ordered by the session, or flushes itself.

    Args:
        side_ids: The records (``money_moved.Side.id``): the whole set one press takes.
            Both sides of a transfer, or neither.
        owner_id: Whose books they are, already proven by the caller: the owner, not
            necessarily who pressed.
        because: The event's sentence (:data:`~._freeing.LEFT_THE_BOOKS`,
            :data:`~._freeing.RE_RECORDED`, :data:`~._freeing.UNDONE`).
        press: The save's open press, or ``None``.
        plans_leaving: The bills or transfers the caller deletes in the same press, soft or
            hard (ruling **R-CC84**).  What a match made of them is not said to stay, and a
            transfer among them keeps its figure for the act that ends it.

    Returns:
        What came free: all zeroes when no match named one, which is nearly every removal.

    Raises:
        PageOutOfDate: When this would free a line the page did not name.
        ValidationError: A companion's press, when it would free any (ruling **R-CC130**).
        ValueError: When handed one side of a transfer whose other side holds a record: a
            programming error.
    """
    leaving = records(side_ids)
    transfers = _whole_transfers(leaving)
    not_out_of = {
        record.expense_transfer_id: record.after_balance_id for record in leaving
        if _is_said_of_its_opening(record)
    }
    freed = free_lines(
        side_ids, owner_id, because=because, press=press, plans_leaving=plans_leaving,
    )
    for record in leaving:
        if (transfer_of(record) or record.transaction) not in plans_leaving:
            raise_plans_version(record)
        # The list is read first: loaded after the delete is staged, its own flush would
        # delete the record and load a list it is no longer in.
        beside = transfer_legs.parent_entries(record)
        db.session.delete(record)
        beside.remove(record)
    for transfer in transfers:
        if transfer not in plans_leaving:
            # What moved is stored once, on the transfer, and goes with its records.
            transfer.settled_figure_pair = None
            transfer.paying_after_balance_id = not_out_of.get(transfer.id)
    return freed


def _is_said_of_its_opening(record: TransactionEntry) -> bool:
    """Return whether *record* says its money was not in what its account was opened with.

    The transfer keeps that answer as it is unpaid again (step#7251): it has not left, and its
    popup shows the answer and lets him change it.  One about a balance typed since goes with
    the record, since no page of an unpaid transfer shows it.

    Args:
        record: A record about to be deleted.
    """
    return record.after_balance_id is not None and (
        record.after_balance_id == account_opening_fact(record.account_id).balance_id
    )


def _whole_transfers(leaving: list[TransactionEntry]) -> list[Transfer]:
    """Return the transfers these records are the sides of, each with every side it holds.

    Money that left one account arrived in another, so one side alone is never removed.

    Args:
        leaving: The records going.

    Returns:
        Each transfer once; empty when they are purchases and bills' payments.

    Raises:
        ValueError: When a transfer's other side holds a record not among them.
    """
    transfers = {
        transfer.id: transfer
        for record in leaving
        if (transfer := transfer_of(record)) is not None
    }
    going = {record.id for record in leaving}
    for transfer in transfers.values():
        left = {
            record.id
            for record in (*transfer.expense_movements, *transfer.income_movements)
        } - going
        if left:
            raise ValueError(
                f"Transfer {transfer.id}'s sides leave the books together: "
                f"{sorted(left)} would stay behind {sorted(going)}."
            )
    return list(transfers.values())
