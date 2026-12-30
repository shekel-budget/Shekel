"""What a person changes by hand of a thing a match made, which undoing the match then keeps.

A match can make a purchase, a plan row or a transfer.  Undoing it takes that thing away with
the last bank line that shows it, unless somebody has changed it: then it is theirs, and it
stays (step#7253, after ruling#5423's "Your edit made the transfer yours").

**One date says so**, :attr:`~app.models.statement_match.StatementMatchCreation
.changed_by_hand_at`, set the first time and never moved.  What one match made is one thing: a
name typed for a purchase keeps the envelope that was made to hold it.

**Any change a person makes counts, whatever the field**, so this compares what the thing holds
before and after a save and keeps no list of fields.  Nothing the app does by itself counts:
matching the other account's line, filing a later line into the same envelope, closing it.
Those go through no door that asks here.  Nor does closing or reopening an envelope, which
changes nothing it holds, or a purchase added to it, which is a record of its own.

**An item's name and category are the item's.**  Typed for an item holding one row they are that
row's.  Typed for an item that several share they stay on it whichever row goes, so they change
none of them.

**The doors a person changes such a thing through** (censused 2026-12-29): the purchase list,
whose every change is :func:`~._event.edit`; the bill's popup and the transfer's; a one-time
expense's tick in the average beside Unplanned; and the two pages an item is edited on.  A popup
and a tick write their fields inside ``with HandEdit.before(row):``.  A page, which commits part
way down, asks :meth:`HandEdit.before` before its first write and :meth:`HandEdit.record` after
its last.
"""

from dataclasses import dataclass

from sqlalchemy import inspect

from app.extensions import db
from app.models.statement_match import StatementMatchCreation
from app.models.transaction import Transaction
from app.models.transaction_template import TransactionTemplate
from app.models.transfer import Transfer
from app.models.transfer_template import TransferTemplate

#: What a save's own bookkeeping moves, which says nothing of what the owner typed.
_KEPT_BY_THE_APP = frozenset({"version_id", "updated_at"})

#: What a row of a one-time item holds as a copy of the item's own.
_THE_ITEMS = frozenset({"name", "category_id"})


@dataclass(frozen=True)
class HandEdit:
    """One save by a person, seen from before it writes.

    As a ``with`` block it records at the end, unless an error left the block.  A refusal that
    has rolled back leaves by the end too, and there is then no change to record.

    Attributes:
        match_id: The match that made the thing, or ``None`` where no match did, or somebody
            has changed it already, and there is nothing left to say.
        plan: The row or transfer the save can change.
        alone: Whether it is the only one its item holds, so the item's fields are its own.
        held: What it held before the save (:func:`_holds`).
    """

    match_id: int | None = None
    plan: Transaction | Transfer | None = None
    alone: bool = False
    held: tuple = ()

    @classmethod
    def before(
        cls, edited: Transaction | Transfer | TransactionTemplate | TransferTemplate,
    ) -> "HandEdit":
        """Return the save about to change *edited*, before its first write.

        Args:
            edited: The row or transfer whose popup is saved, or the item whose page is.
        """
        plan = edited
        if isinstance(edited, (TransactionTemplate, TransferTemplate)):
            plan = _its_only_plan(edited)
            if plan is None:
                return cls()
        match_id = _made_by(plan)
        if match_id is None:
            return cls()
        alone = _is_alone(plan)
        return cls(match_id, plan, alone, _holds(plan, alone))

    def __enter__(self) -> None:
        """Begin the save's writes."""

    def __exit__(self, error_type, error, traceback) -> None:
        """Record what the block changed, unless an error left it."""
        if error_type is None:
            self.record()

    def record(self) -> None:
        """Say the owner has changed what the match made, where this save did.

        Flushes, where a match made the thing; does not commit.
        """
        if self.match_id is None:
            return
        db.session.flush()
        if _holds(self.plan, self.alone) != self.held:
            _say_changed(self.match_id)


def purchase_changed(side_id: int) -> None:
    """Say a person changed a purchase, where a match made it.

    Saves nothing by asking: its two days are written one after the other, and the database
    refuses one without the other.

    Args:
        side_id: The purchase (``money_moved.Side.id``).
    """
    with db.session.no_autoflush:
        match_id = _unchanged_so_far(StatementMatchCreation.transaction_entry_id == side_id)
        if match_id is not None:
            _say_changed(match_id)


def _made_by(plan: Transaction | Transfer) -> int | None:
    """Return the match that made *plan*, where nobody has changed what it made."""
    return _unchanged_so_far(
        StatementMatchCreation.transaction_id == plan.id
        if isinstance(plan, Transaction)
        else StatementMatchCreation.transfer_id == plan.id,
    )


def _unchanged_so_far(which) -> int | None:
    """Return the match whose record *which* picks, if it says nobody changed the thing."""
    return (
        db.session.query(StatementMatchCreation.match_id)
        .filter(which, StatementMatchCreation.changed_by_hand_at.is_(None))
        .scalar()
    )


def _say_changed(match_id: int) -> None:
    """Date every record of what the match made that holds no date yet."""
    for record in db.session.query(StatementMatchCreation).filter(
        StatementMatchCreation.match_id == match_id,
        StatementMatchCreation.changed_by_hand_at.is_(None),
    ):
        record.changed_by_hand_at = db.func.now()


def _of_the_item(plan_type: type[Transaction] | type[Transfer], item_id: int):
    """Return the query for every row or transfer an item holds, hidden ones too."""
    names_it = (
        Transaction.template_id if plan_type is Transaction
        else Transfer.transfer_template_id
    )
    return db.session.query(plan_type).filter(names_it == item_id)


def _its_only_plan(
    item: TransactionTemplate | TransferTemplate,
) -> Transaction | Transfer | None:
    """Return the one row or transfer *item* holds, or ``None`` for none or several."""
    plan_type = Transaction if isinstance(item, TransactionTemplate) else Transfer
    held = _of_the_item(plan_type, item.id).limit(2).all()
    return held[0] if len(held) == 1 else None


def _is_alone(plan: Transaction | Transfer) -> bool:
    """Return whether *plan* is the only one its item holds."""
    plan_type = type(plan)
    another = _of_the_item(plan_type, plan.template.id).filter(plan_type.id != plan.id)
    return another.first() is None


def _holds(plan: Transaction | Transfer, alone: bool) -> tuple:
    """Return everything *plan* holds that a person can change, to compare around a save.

    Its own columns; what is said of the day its money moved, for a transfer, whose two sides
    carry it; and its item, where *plan* is all the item holds.  An item counts a change of its
    price, its accounts and its answers in its version, and one to its repeat in ``recurs``.

    Args:
        plan: The row or transfer.
        alone: As :attr:`HandEdit.alone`.
    """
    left_out = _KEPT_BY_THE_APP
    if not alone and plan.is_placed:
        left_out = left_out | _THE_ITEMS
    mapped = inspect(type(plan))
    own = tuple(
        getattr(plan, stored.key) for stored in mapped.column_attrs
        if mapped.local_table.columns.contains_column(stored.columns[0])
        and stored.columns[0].name not in left_out
    )
    said = () if isinstance(plan, Transaction) else tuple(
        (side.id, side.settled_on, side.settled_day_basis_id, side.reconciled_by_id)
        for side in (*plan.expense_movements, *plan.income_movements)
    )
    return own, said, (plan.template.version_id, plan.template.recurs) if alone else None
