"""The OLD Credit shapes, planted: a Credit row, and a purchase carrying the CC flag.

**The row**: status Credit and a live CC Payback next paycheck.

What ``credit_workflow.mark_as_credit`` wrote until task#2929, which
makes a Credit press put the row on the card instead (ruling#2887,
ruling#2888) and writes no payback.  step#1034's migration converts every row
still in that shape (ruling#5552), and the tests of that conversion, and of
the readers that still read the old shape until the card deletes it, plant it
here, by the same steps in the same order the deleted writer took.

**Its first step writes the status column itself** since task#3057
took the state machine's edge into Credit away (finding#2133), so the
seam refuses the move the deleted writer made.  The column and the ``status``
expiry are what the seam did on that move: Projected to Credit settles
nothing, so it wrote no day and no record.

**The purchase**: a purchase on its row's account carrying ``is_credit``, the
envelope's CC Payback next paycheck summing every such purchase.  What the add
door wrote for a CC tick until task#2930, which files a ticked
purchase ON the card instead (ruling#2888) and writes no flag
(:func:`plant_old_flagged_purchase`).

**The flag put on a recorded purchase**: what the edit door's CC tick wrote
until task#3142, which moves the purchase onto the card instead.
The tests of the state it left on a MATCHED purchase -- finding CC-380's, the
purchase flagged with its match standing -- plant it here
(:func:`flag_old_purchase`).

**No app code writes any of it** since step#1034's task#5585 deleted the
envelope purchases' payback sync (``entry_credit_workflow``) and the payback's
constructor in ``credit_workflow``, so the payback, its category and the
purchases' links are written here, as those writers wrote them: the payback a
PROJECTED EXPENSE in the paycheck after its source's, in the owner's "Credit
Card: Payback" category, named ``CC Payback: <source>``, owning its figure,
linked by ``credit_payback_for_id``; each flagged purchase linked to it by
``credit_payback_id`` (:func:`sync_old_payback`).  **Its payment is planted too**
(:func:`pay_old_payback`): the Paid door asks a row's definition whether closing it
records only its purchases (step#6129), and a payback names none.

**Below step#1034's column drop, and by SQL where a dropped column is
written or read.**  Migration ``b7bf7238c785`` dropped ``is_credit``,
``credit_payback_id`` and ``credit_payback_for_id`` and made ``template_id``
and ``due_date`` NOT NULL, and the models lost the columns with it.  So a case
planting here steps down first (``below_the_old_credit_drop``), and this module
writes and reads those three columns in SQL: the payback is INSERTed whole,
since ``ck_transactions_one_pricing_link`` refuses a row naming no definition
unless the same statement names its source.
"""

from datetime import date
from decimal import Decimal

from sqlalchemy import text
from sqlalchemy.orm import selectinload

from app import ref_cache
from app.enums import StatusEnum, TxnTypeEnum
from app.extensions import db
from app.models.category import Category
from app.models.transaction import Transaction
from app.models.transaction_entry import TransactionEntry
from app.services import entry_service
from app.services.amount_ownership import state_own_amount
from app.services.cash_ledger import amounts_by_key, derived_amount_basis
from app.services.pay_calendar import FiledRow, calendar_for
from app.services.status_seam import Settlement, apply_status_change
from app.utils.balance_predicates import is_projected
from tests._test_helpers import an_entered_day, priced_alone, typed

#: The category the deleted writers filed every CC Payback under.
PAYBACK_GROUP = "Credit Card"
PAYBACK_ITEM = "Payback"


def live_payback(source: Transaction) -> Transaction | None:
    """Return *source*'s live (not soft-deleted) CC Payback, or ``None``.

    The deleted ``credit_workflow.get_active_payback``'s definition: the row
    naming *source* by ``credit_payback_for_id`` that is not soft-deleted, at
    most one (``uq_transactions_credit_payback_unique``).

    Args:
        source: The row the payback repays.

    Returns:
        The payback, its ``entries`` loaded, or ``None``.
    """
    payback_id = db.session.execute(
        text(
            "SELECT id FROM budget.transactions "
            "WHERE credit_payback_for_id = :source AND NOT is_deleted"
        ),
        {"source": source.id},
    ).scalar_one_or_none()
    if payback_id is None:
        return None
    return (
        db.session.query(Transaction)
        .filter(Transaction.id == payback_id)
        .options(selectinload(Transaction.entries))
        .one()
    )


def payback_category(user_id: int) -> Category:
    """Return *user_id*'s "Credit Card: Payback" category, made where it is missing.

    Args:
        user_id: The owner.

    Returns:
        The category, flushed.
    """
    category = (
        db.session.query(Category)
        .filter_by(user_id=user_id, group_name=PAYBACK_GROUP, item_name=PAYBACK_ITEM)
        .one_or_none()
    )
    if category is None:
        category = Category(
            user_id=user_id, group_name=PAYBACK_GROUP, item_name=PAYBACK_ITEM,
        )
        db.session.add(category)
        db.session.flush()
    return category


def _new_payback(source: Transaction, amount: Decimal) -> Transaction:
    """Write *source*'s CC Payback at *amount*, in the paycheck after *source*'s.

    The deleted constructor's columns, in its order: the source's owner,
    account and scenario, no template, the next paycheck off the owner's
    calendar, Projected, ``CC Payback: <name>``, the payback category, an
    expense owning *amount*, linked to *source*.  One INSERT, the link in it
    (the module docstring says why).

    Args:
        source: The row the payback repays.
        amount: The payback's figure.

    Returns:
        The payback, flushed.

    Raises:
        AssertionError: *source* has no paycheck after its own, which the
            deleted writers refused.
    """
    calendar = calendar_for(source.user_id)
    next_period = calendar.period_starting_after(
        calendar.require_period(FiledRow.for_row(source)).start_date,
    )
    assert next_period is not None, "the old payback needed a next paycheck"
    payback_id = db.session.execute(
        text(
            "INSERT INTO budget.transactions ("
            "  user_id, account_id, template_id, pay_period_id, scenario_id,"
            "  status_id, name, category_id, transaction_type_id,"
            "  estimated_amount, amount_source_id, credit_payback_for_id"
            ") VALUES ("
            "  :user_id, :account_id, NULL, :pay_period_id, :scenario_id,"
            "  :status_id, :name, :category_id, :transaction_type_id,"
            "  :amount, NULL, :source"
            ") RETURNING id"
        ),
        {
            "user_id": source.user_id,
            "account_id": source.account_id,
            "pay_period_id": next_period.period_id,
            "scenario_id": source.scenario_id,
            "status_id": ref_cache.status_id(StatusEnum.PROJECTED),
            "name": f"CC Payback: {source.name}",
            "category_id": payback_category(source.user_id).id,
            "transaction_type_id": ref_cache.txn_type_id(TxnTypeEnum.EXPENSE),
            "amount": amount,
            "source": source.id,
        },
    ).scalar_one()
    return db.session.get(Transaction, payback_id)


def _credit_status_id() -> int:
    """Credit's ``ref.statuses`` id, by name: no enum member names it since step#1034.

    The row is back where a case stepped down below that card's drops
    (``41dcb2a1f33f``'s downgrade, first in ``below_the_old_credit_drop``).
    """
    return db.session.execute(
        text("SELECT id FROM ref.statuses WHERE name = 'Credit'")
    ).scalar_one()


def plant_old_credit(txn: Transaction) -> Transaction:
    """Put *txn* in the old Credit shape and return its live payback.

    The deleted writer's acts, in its order: the status to Credit (the
    column, as the seam wrote it), the paycheck after the row's off the
    owner's calendar, the payback at the row's resolved figure in the user's
    CC Payback category.  The writer reconciled the source's stored
    postings last until task#3097 deleted that with the stored
    ledger's transaction doors.  A row already in that shape returns its
    payback, as the writer's idempotency did.

    Args:
        txn: A Projected expense row whose purchases are not tracked.

    Returns:
        The payback :class:`~app.models.transaction.Transaction`, flushed.

    Raises:
        AssertionError: The row has no paycheck after its own, or is not
            Projected, each of which the deleted writer refused (the second
            through the seam's state machine); a test that needs that
            refusal has no old shape to plant.
    """
    credit_id = _credit_status_id()
    if txn.status_id == credit_id:
        existing = live_payback(txn)
        if existing is not None:
            return existing
    else:
        assert is_projected(txn), "the old Credit was pressed on a Projected row"
        txn.status_id = credit_id
        db.session.flush()
        db.session.expire(txn, ["status"])
    amount = priced_alone(
        amounts_by_key, txn,
        derived_amount_basis(txn.account.user_id, txn.scenario_id),
    )
    return _new_payback(txn, amount)


def pay_old_payback(
    payback: Transaction, on: date, figure: Decimal | None = None,
) -> None:
    """Mark *payback* Paid on *on*, as the Paid door did while a row could name no definition.

    The door's last act: Paid, on the day the owner gave, at the payback's own figure, or at
    *figure* as he typed it where that is another.  A payback held no purchases, so nothing
    else chose what it recorded.

    Args:
        payback: The Projected payback.
        on: The day the owner said it was paid.
        figure: What he typed, or ``None`` for the payback's own figure.
    """
    planned = payback.estimated_amount
    apply_status_change(
        payback, ref_cache.status_id(StatusEnum.DONE), settle_day=an_entered_day(on),
        settlement=Settlement.from_settle(
            planned, None if figure in (None, planned) else typed(figure),
        ),
    )


def sync_old_payback(txn: Transaction) -> Transaction:
    """Write the envelope *txn*'s CC Payback at the sum of its flagged purchases.

    The deleted sync's two arms an old flagged purchase took: no live
    payback, so one is written in the next paycheck; or a live one, re-priced
    to the new sum, the envelope's figure stated as its own as the sync stated
    it.  Either way every flagged purchase is linked to it.  The sync's
    other arms -- a zero sum deleting the payback, a negative one refused, a
    settled payback refused -- were its refusals and teardowns, not the shape,
    so a plant never takes them.

    Args:
        txn: The envelope, holding at least one flagged purchase whose sum
            is above ``$0.00``.

    Returns:
        The live payback, flushed.
    """
    db.session.expire(txn, ["entries"])
    flagged_ids = set(db.session.execute(
        text(
            "SELECT id FROM budget.transaction_entries "
            "WHERE transaction_id = :row AND is_credit"
        ),
        {"row": txn.id},
    ).scalars())
    flagged = [entry for entry in txn.purchases if entry.id in flagged_ids]
    total = sum((entry.amount for entry in flagged), Decimal("0"))
    assert total > 0, "an old payback repaid flagged purchases summing above $0.00"
    payback = live_payback(txn)
    if payback is None:
        payback = _new_payback(txn, total)
    else:
        state_own_amount(payback, total)
    db.session.flush()
    db.session.execute(
        text(
            "UPDATE budget.transaction_entries SET credit_payback_id = :payback "
            "WHERE id = ANY(:ids)"
        ),
        {"payback": payback.id, "ids": sorted(flagged_ids)},
    )
    return payback


def plant_old_flagged_purchase(
    transaction_id: int, user_id: int, details: "entry_service.EntryDetails",
) -> TransactionEntry:
    """Record the purchase *details* says under the row, carrying the old CC flag.

    The deleted writer's acts, in its order: the purchase written on its row's
    account carrying the flag (the row's owner its owner, *user_id* its
    author, the figure and its source, the posting day pair through its one
    writer), flushed; and the envelope's CC Payback written or re-priced
    (:func:`sync_old_payback`).  The writer also reconciled the family's
    stored postings until task#3097.  The door's refusals are not asked: what
    is planted is a shape the old door admitted.  A tick on the card is not
    this shape, so *details* names no card and no other account.

    Args:
        transaction_id: The envelope's id.
        user_id: The recording user (the owner, or a companion).
        details: The purchase, its ``on_card`` unset.

    Returns:
        The purchase, flushed.
    """
    assert not details.on_card and details.account_id is None, (
        "an old flagged line sat on its row's account, named by no tick"
    )
    txn = db.session.get(Transaction, transaction_id)
    entry = TransactionEntry(
        transaction_id=txn.id,
        account_id=txn.account_id,
        owner_id=txn.user_id,
        user_id=user_id,
        amount=details.figure.amount,
        description=details.description,
        purchased_on=details.purchased_on,
        figure_source_id=ref_cache.movement_figure_source_id(details.figure.source),
    )
    if details.settle_day is not None:
        entry.settled_on = details.settle_day.day
        entry.settled_day_basis_id = details.settle_day.basis_id
    db.session.add(entry)
    db.session.flush()
    _flag(entry)
    sync_old_payback(txn)
    return entry


def flag_old_purchase(entry: TransactionEntry) -> TransactionEntry:
    """Put the old CC flag on the recorded purchase *entry*, as the edit door's tick did.

    The deleted writer's acts, in its order: the flag set and the clearing
    link released (a flagged purchase clears nowhere,
    ``ck_transaction_entries_card_purchase_clears_nowhere``), flushed; and the
    envelope's CC Payback written or re-priced (:func:`sync_old_payback`; and
    the family's stored postings reconciled, until task#3097).  Its
    match is left standing, which is finding CC-380's state when *entry* was
    matched: the door withdrew none.

    Args:
        entry: A purchase on its row's account, carrying no flag.

    Returns:
        *entry*, flushed.
    """
    assert not _is_flagged(entry) and entry.account_id == entry.transaction.account_id, (
        "the old tick flagged a purchase on its row's account"
    )
    entry.reconciled_by_id = None
    db.session.flush()
    _flag(entry)
    sync_old_payback(entry.transaction)
    return entry


def _is_flagged(entry: TransactionEntry) -> bool:
    """Return whether *entry* carries the old CC flag, by SQL (the module docstring says why)."""
    return db.session.execute(
        text("SELECT is_credit FROM budget.transaction_entries WHERE id = :id"),
        {"id": entry.id},
    ).scalar_one()


def _flag(entry: TransactionEntry) -> None:
    """Set the old CC flag on the flushed *entry*, by SQL (the module docstring says why)."""
    db.session.execute(
        text("UPDATE budget.transaction_entries SET is_credit = true WHERE id = :id"),
        {"id": entry.id},
    )
