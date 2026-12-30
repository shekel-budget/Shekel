"""Migration ``b5e1d8c3a7f2`` -- a record an act was handed says so.

task#5650 under step#5047, fixing finding#5644.  The app reads the flag no more: step#7253's
``a27c4e9b1f83`` drops it, and every case steps down to below that first.  These cases grade
the revision's claims about itself: every record it finds reads ``false``, only a record of a
transfer may read ``true``, and the round trip leaves the schema and the rows it found.
"""

from __future__ import annotations

from decimal import Decimal

import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from app.extensions import db
from tests._test_helpers import (
    a_record_of_what_a_match_made,
    a_match_of_one_purchase,
    create_account_of_type,
    create_transfer,
    generate_row_of,
    keep_the_version_of_what_a_match_made,
    load_migration_module,
    make_expense_template,
    run_migration_callable as _run,
)

_MIGRATION = load_migration_module(
    "b5e1d8c3a7f2_a_record_an_act_was_handed_says_so.py",
)

#: The CHECK the revision adds, by the name PostgreSQL holds it under.
_ITS_CHECK = "ck_statement_match_creations_inherited_transfer"


@pytest.fixture(name="_below_the_date", autouse=True)
def _below_the_date_fixture(seed_user):
    """Every case runs where a record keeps versions and the flag (step#7253)."""
    assert seed_user
    keep_the_version_of_what_a_match_made(db.session)


def _check():
    """The CHECK's definition on the creations table, or ``None``."""
    return db.session.execute(text(
        "SELECT pg_get_constraintdef(c.oid) "
        "  FROM pg_constraint c JOIN pg_class t ON t.oid = c.conrelid "
        "  JOIN pg_namespace n ON n.oid = t.relnamespace "
        " WHERE n.nspname = 'budget' "
        "   AND t.relname = 'statement_match_creations' "
        "   AND c.conname = :name"
    ), {"name": _ITS_CHECK}).scalar_one_or_none()


def _column():
    """``(is_nullable, data_type, column_default)`` of the flag, or ``None``."""
    found = db.session.execute(text(
        "SELECT is_nullable, data_type, column_default "
        "  FROM information_schema.columns "
        " WHERE table_schema = 'budget' "
        "   AND table_name = 'statement_match_creations' "
        "   AND column_name = 'inherited'"
    )).one_or_none()
    return None if found is None else tuple(found)


def _an_act(bundle):
    """One act on *bundle*'s Checking statement, having made nothing yet."""
    return a_match_of_one_purchase(bundle)


def _a_record(match, **columns):
    """The id of one record that *match* made a subject, at revision 1, its item's too."""
    if "transfer_id" in columns:
        columns["created_definition_version_id"] = 1
    return a_record_of_what_a_match_made(db.session, match, **columns)


def _says_inherited(record_id):
    """What the record says of itself, as stored."""
    return db.session.execute(text(
        "SELECT inherited FROM budget.statement_match_creations WHERE id = :id"
    ), {"id": record_id}).scalar_one()


def _a_row(bundle):
    """One row of an expense definition on *bundle*'s Checking."""
    return generate_row_of(
        make_expense_template(
            db.session, bundle, amount="25.00", name="Water",
            category_key="Groceries",
        ),
        bundle["bootstrap_period"],
    )


def _a_transfer(bundle):
    """One Projected $500.00 transfer from *bundle*'s Checking to a savings."""
    savings = create_account_of_type(
        bundle, db.session, "Savings", "Savings",
        anchor_balance=Decimal("0.00"),
    )
    transfer = create_transfer(
        bundle, bundle["account"], savings, bundle["bootstrap_period"],
        amount=Decimal("500.00"),
    )
    db.session.flush()
    return transfer


class TestOnlyATransfersRecordIsInherited:
    """``ck_statement_match_creations_inherited_transfer``: no other record passes on."""

    def test_a_record_of_a_transfer_may_say_it(self, seed_user):
        """The one record an undo hands on (ruling#5259) is admitted."""
        record = _a_record(
            _an_act(seed_user), transfer_id=_a_transfer(seed_user).id,
            inherited=True,
        )

        assert _says_inherited(record) is True

    def test_a_record_of_a_row_may_not(self, seed_user):
        """A row is never handed on, so the table refuses one that says so."""
        match = _an_act(seed_user)

        with pytest.raises(IntegrityError, match=_ITS_CHECK):
            _a_record(
                match, transaction_id=_a_row(seed_user).id, inherited=True,
            )
        db.session.rollback()

    def test_a_record_written_without_it_is_its_acts_own(self, seed_user):
        """The one writer states nothing, and the record reads ``False``: the server's default."""
        record = _a_record(
            _an_act(seed_user), transfer_id=_a_transfer(seed_user).id,
        )

        assert _says_inherited(record) is False


class TestBothDirections:
    """Down takes the flag away and up puts it back, false for what it finds."""

    def test_the_round_trip_leaves_the_schema_and_the_rows_it_found(self, seed_user):
        """A record of a row and one of a transfer survive both ways, each ``false``.

        The transfer's record was inherited before the downgrade: the
        upgrade cannot know that again, and reads it as its act's own,
        which is why the revision's docstring rests the default on no such
        record existing where it runs.
        """
        row, transfer = _a_row(seed_user), _a_transfer(seed_user)
        rows = [
            (_a_record(_an_act(seed_user), transaction_id=row.id), row.id, None),
            (
                _a_record(_an_act(seed_user), transfer_id=transfer.id, inherited=True),
                None, transfer.id,
            ),
        ]
        held = (_column(), _check())
        assert held == (
            ("NO", "boolean", "false"),
            "CHECK (((transfer_id IS NOT NULL) OR (NOT inherited)))",
        )

        _run(_MIGRATION.downgrade, db.session)

        assert (_column(), _check()) == (None, None)
        assert db.session.execute(text(
            "SELECT id, transaction_id, transfer_id "
            "  FROM budget.statement_match_creations ORDER BY id"
        )).all() == rows

        _run(_MIGRATION.upgrade, db.session)

        assert (_column(), _check()) == held
        assert db.session.execute(text(
            "SELECT id, inherited FROM budget.statement_match_creations "
            " ORDER BY id"
        )).all() == [(rows[0][0], False), (rows[1][0], False)]
