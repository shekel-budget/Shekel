"""What the cutover's tests plant, run and read.

**The old shapes are planted by** :mod:`tests._legacy_credit`, which repeats the
deleted writers' acts in their order: a row pressed Credit with its CC Payback
in the next paycheck (:func:`old_credit`), and an envelope purchase carrying
the CC flag with the envelope's payback summing it (:func:`old_flagged_purchase`).

**The migration runs below step#1034's column drop.**  The suite's database
is built by the whole chain over no rows, and ``b7bf7238c785`` then drops the
old shape's columns.  So each case steps down through it first
(``below_the_old_credit_drop``, every module's ``pytestmark``), which puts the
columns back empty, plants the old rows there and runs this revision's
``upgrade`` again (:func:`upgrade`), or drives one of its module-level acts
directly.

**The calendar** is ``seed_periods``': paydays Jan 2, Jan 16, Jan 30 2026 and
on, every one in the past.  The owner's card (:func:`tests._cards.add_card`)
opens its books before the first of them.
"""

from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy import text

from app.extensions import db
from app.services import entry_service
from tests._legacy_credit import plant_old_credit, plant_old_flagged_purchase
from tests._test_helpers import (
    add_txn,
    an_entered_day,
    generate_row_of,
    load_migration_module,
    make_expense_template,
    run_migration_callable,
    typed,
)

#: The revision under test.
M = load_migration_module("3dc073ccf390_the_old_credit_rows_go_on_the_card.py")

JAN_3 = date(2026, 1, 3)
JAN_5 = date(2026, 1, 5)
EIGHT_HUNDRED = Decimal("800.00")

#: A movement's columns, each one the conversion writes or must leave alone.
MOVEMENT_COLUMNS = (
    "account_id", "owner_id", "user_id", "amount", "description",
    "purchased_on", "settled_on", "settled_day_basis_id", "reconciled_by_id",
    "is_credit", "covers_settlement", "figure_source_id", "credit_payback_id",
)


def groceries(seed_user, period, *, due_date=JAN_3, account=None):
    """A Projected $800.00 Groceries row on checking (or *account*), dated *due_date*, flushed."""
    return add_txn(
        db.session, seed_user, period, "Groceries", EIGHT_HUNDRED,
        due_date=due_date, category_key="Groceries", account=account,
    )


def old_credit(seed_user, period, **kwargs):
    """A :func:`groceries` row put in the old Credit shape, committed.

    Returns:
        ``(row, payback)``: the row in status Credit and its live CC Payback,
        a Projected $800.00 expense in the paycheck after *period*.
    """
    row = groceries(seed_user, period, **kwargs)
    payback = plant_old_credit(row)
    db.session.commit()
    return row, payback


def recurring_bill(seed_user, period, *, name="Internet"):
    """A Projected $80.00 row of an every-paycheck bill on checking, in *period*, flushed."""
    template = make_expense_template(db.session, seed_user, amount="80.00", name=name)
    return generate_row_of(template, period)


def undo_the_payback(row):
    """Delete *row*'s CC Payback by SQL, as the old doors did before they moved *row* on."""
    db.session.execute(text(
        "DELETE FROM budget.transactions WHERE credit_payback_for_id = :id"
    ), {"id": row.id})


def deleted_old_credit(seed_user, period):
    """A :func:`recurring_bill` in the old Credit shape, then deleted, committed.

    What the row delete left of one until step#1034 (its soft arm, the row's
    definition recurring): the CC Payback gone, the row hidden, its status
    Credit still.  No door writes it now, so the two acts are staged by SQL.

    Returns:
        The row.
    """
    row = recurring_bill(seed_user, period)
    plant_old_credit(row)
    undo_the_payback(row)
    db.session.execute(text(
        "UPDATE budget.transactions SET is_deleted = true WHERE id = :id"
    ), {"id": row.id})
    db.session.commit()
    db.session.expire_all()
    return row


def envelope(seed_user, period, name="Weekly Groceries"):
    """A Projected $500.00 Groceries envelope of a definition, in *period*, flushed."""
    template = make_expense_template(
        db.session, seed_user, amount="500.00", name=name,
        category_key="Groceries", is_envelope=True,
    )
    return generate_row_of(template, period)


def purchase_details(amount="60.00", *, description="Kroger", on=JAN_5):
    """A purchase of *amount* bought and taken from its account on *on*."""
    return entry_service.EntryDetails(
        figure=typed(Decimal(amount)), description=description,
        purchased_on=on, settle_day=an_entered_day(on),
    )


def old_flagged_purchase(row, user_id, amount="60.00", *, on=JAN_5):
    """Record a purchase under the envelope *row* carrying the old CC flag, flushed.

    Its posting day is *on*, on the ``entered`` basis, as a flagged line could
    carry: the conversion voids it.  The envelope's CC Payback is created or
    re-priced by the old sync.

    Returns:
        The purchase.
    """
    return plant_old_flagged_purchase(
        row.id, user_id, purchase_details(amount, on=on),
    )


def refused(match):
    """Assert the conversion's refusals refuse, the message matching *match*."""
    with pytest.raises(RuntimeError, match=match):
        M.refuse_unconvertible(db.session.connection())


def admitted():
    """Assert every refusal of the conversion passes."""
    assert M.refuse_unconvertible(db.session.connection()) is None


def upgrade():
    """Run the revision's ``upgrade`` on the test connection, committed; expire the session."""
    run_migration_callable(M.upgrade, db.session)
    db.session.expire_all()


def scalar(statement, **params):
    """Run one SELECT and return its one value."""
    return db.session.execute(text(statement), params).scalar()


def row_record(row_id):
    """``(status name, settled_on, basis name)`` of ``budget.transactions`` *row_id*, by SQL."""
    return tuple(db.session.execute(text(
        "SELECT s.name, t.settled_on, b.name FROM budget.transactions t "
        "JOIN ref.statuses s ON s.id = t.status_id "
        "LEFT JOIN ref.settled_day_bases b ON b.id = t.settled_day_basis_id "
        "WHERE t.id = :id"
    ), {"id": row_id}).one())


def is_hidden(row_id):
    """Whether ``budget.transactions`` *row_id* is deleted and kept, by SQL."""
    return scalar("SELECT is_deleted FROM budget.transactions WHERE id = :id", id=row_id)


def movements_of(row_id):
    """Each movement filed under *row_id* as ``{column: value}``, by id, by SQL."""
    return [
        dict(movement) for movement in db.session.execute(text(
            f"SELECT {', '.join(MOVEMENT_COLUMNS)} FROM budget.transaction_entries "
            "WHERE transaction_id = :id ORDER BY id"
        ), {"id": row_id}).mappings()
    ]


def movement(entry_id):
    """``budget.transaction_entries`` *entry_id* as ``{column: value}``, or ``None``, by SQL."""
    found = db.session.execute(text(
        f"SELECT {', '.join(MOVEMENT_COLUMNS)} FROM budget.transaction_entries "
        "WHERE id = :id"
    ), {"id": entry_id}).mappings().one_or_none()
    return None if found is None else dict(found)


def row_exists(row_id):
    """Whether ``budget.transactions`` holds *row_id*, soft-deleted or not."""
    return scalar(
        "SELECT EXISTS (SELECT 1 FROM budget.transactions WHERE id = :id)",
        id=row_id,
    )


def ref_id(table, name):
    """The id of ``ref.<table>``'s row *name*, by SQL, as the migration resolves it."""
    return scalar(f"SELECT id FROM ref.{table} WHERE name = :name", name=name)


def database_today():
    """The owner's civil today by the DATABASE's clock, which the migration reads."""
    return scalar("SELECT (now() AT TIME ZONE 'America/New_York')::date")
