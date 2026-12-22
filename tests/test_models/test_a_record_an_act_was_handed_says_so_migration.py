"""Migration ``b5e1d8c3a7f2`` -- a record an act was handed says so.

task#5650 under step#5047, fixing finding#5644.  What the flag changes on the
screens is ``test_a_handed_record``'s and the Reconcile route's; these cases
grade the revision's claims about itself: the models build what it built,
every record it finds reads ``false``, only a record of a transfer may read
``true``, and the round trip leaves the schema and the rows it found.
"""

from __future__ import annotations

from decimal import Decimal

import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from app.extensions import db as _db
from app.models.statement_match import StatementMatch, StatementMatchCreation
from tests._test_helpers import (
    create_account_of_type,
    create_transfer,
    generate_row_of,
    load_migration_module,
    make_expense_template,
    run_migration_callable as _run,
)

_MIGRATION = load_migration_module(
    "b5e1d8c3a7f2_a_record_an_act_was_handed_says_so.py",
)

#: The CHECK the revision adds, by the name PostgreSQL holds it under.
_ITS_CHECK = "ck_statement_match_creations_inherited_transfer"

#: The scratch schema the models are built into for the comparison.
_MODEL_SCHEMA = "parity_budget"


def _check(schema="budget"):
    """The CHECK's definition on *schema*'s creations table, or ``None``."""
    return _db.session.execute(text(
        "SELECT pg_get_constraintdef(c.oid) "
        "  FROM pg_constraint c JOIN pg_class t ON t.oid = c.conrelid "
        "  JOIN pg_namespace n ON n.oid = t.relnamespace "
        " WHERE n.nspname = :schema "
        "   AND t.relname = 'statement_match_creations' "
        "   AND c.conname = :name"
    ), {"schema": schema, "name": _ITS_CHECK}).scalar_one_or_none()


def _column(schema="budget"):
    """``(is_nullable, data_type, column_default)`` of the flag, or ``None``."""
    found = _db.session.execute(text(
        "SELECT is_nullable, data_type, column_default "
        "  FROM information_schema.columns "
        " WHERE table_schema = :schema "
        "   AND table_name = 'statement_match_creations' "
        "   AND column_name = 'inherited'"
    ), {"schema": schema}).one_or_none()
    return None if found is None else tuple(found)


def _an_act(bundle):
    """One act on *bundle*'s Checking statement, holding no record yet."""
    match = StatementMatch(
        account_id=bundle["account"].id, user_id=bundle["user"].id,
        applied_by_rule=False,
    )
    _db.session.add(match)
    _db.session.flush()
    return match


def _a_record(match, **fields):
    """One record that *match* made a subject, at revision 1.

    A transfer's carries its definition's revision too, 1 as well
    (task#5699, ``ck_statement_match_creations_transfer_definition_version``).
    Developer confirmation 2026-12-22 (rule 5), asked whether to commit this
    setup change with every assertion unchanged: "Yes, setup only
    (Recommended)".
    """
    if fields.get("transfer_id") is not None:
        fields["created_definition_version_id"] = 1
    creation = StatementMatchCreation(
        match_id=match.id, account_id=match.account_id,
        user_id=match.user_id, created_version_id=1, **fields,
    )
    _db.session.add(creation)
    _db.session.flush()
    return creation


def _a_row(bundle):
    """One row of an expense definition on *bundle*'s Checking."""
    return generate_row_of(
        make_expense_template(
            _db.session, bundle, amount="25.00", name="Water",
            category_key="Groceries",
        ),
        bundle["bootstrap_period"],
    )


def _a_transfer(bundle):
    """One Projected $500.00 transfer from *bundle*'s Checking to a savings."""
    savings = create_account_of_type(
        bundle, _db.session, "Savings", "Savings",
        anchor_balance=Decimal("0.00"),
    )
    transfer = create_transfer(
        bundle, bundle["account"], savings, bundle["bootstrap_period"],
        amount=Decimal("500.00"),
    )
    _db.session.flush()
    return transfer


class TestTheTables:
    """The migrated table and the models agree on the column and its CHECK.

    ``scripts/init_database.py`` builds a fresh database from the MODELS and
    stamps head, while the suite's template replays the chain, so the models
    are built into a scratch schema and PostgreSQL's own definitions are
    compared, as ``test_an_act_can_record_the_transfer_it_made_migration``
    does.
    """

    def test_the_models_build_what_the_revision_built(self, app):
        """NOT NULL, boolean, default false, and the CHECK, read off both builds."""
        del app
        _db.session.execute(text(f"CREATE SCHEMA {_MODEL_SCHEMA}"))
        _db.metadata.create_all(
            bind=_db.session.connection().execution_options(
                schema_translate_map={"budget": _MODEL_SCHEMA},
            ),
            tables=[
                table for table in _db.metadata.sorted_tables
                if table.schema == "budget"
            ],
        )

        migrated = (_column(), _check())
        modelled = (_column(_MODEL_SCHEMA), _check(_MODEL_SCHEMA))
        _db.session.rollback()

        assert migrated == (
            ("NO", "boolean", "false"),
            "CHECK (((transfer_id IS NOT NULL) OR (NOT inherited)))",
        )
        assert modelled == migrated


class TestOnlyATransfersRecordIsInherited:
    """``ck_statement_match_creations_inherited_transfer``: no other record passes on."""

    def test_a_record_of_a_TRANSFER_may_say_it(self, app, db, seed_user):
        """The one record an undo hands on (ruling#5259) is admitted."""
        record = _a_record(
            _an_act(seed_user), transfer_id=_a_transfer(seed_user).id,
            inherited=True,
        )

        assert record.inherited is True

    def test_a_record_of_a_ROW_may_not(self, app, db, seed_user):
        """A row is never handed on, so the table refuses one that says so."""
        match = _an_act(seed_user)

        with pytest.raises(IntegrityError, match=_ITS_CHECK):
            _a_record(
                match, transaction_id=_a_row(seed_user).id, inherited=True,
            )
        db.session.rollback()

    def test_a_record_written_without_it_is_its_acts_own(
        self, app, db, seed_user,
    ):
        """The one writer states nothing, and the record reads ``False``.

        Read back from the database, not off the staged object, so the
        server's default is what is graded rather than only the ORM's.
        """
        record = _a_record(
            _an_act(seed_user), transfer_id=_a_transfer(seed_user).id,
        )
        db.session.commit()

        assert db.session.execute(text(
            "SELECT inherited FROM budget.statement_match_creations "
            " WHERE id = :id"
        ), {"id": record.id}).scalar_one() is False


class TestBothDirections:
    """Down takes the flag away and up puts it back, false for what it finds."""

    def test_the_round_trip_leaves_the_schema_and_the_rows_it_found(
        self, app, db, seed_user,
    ):
        """A record of a row and one of a transfer survive both ways, each ``false``.

        The transfer's record was inherited before the downgrade: the
        upgrade cannot know that again, and reads it as its act's own,
        which is why the revision's docstring rests the default on no such
        record existing where it runs.
        """
        row_record = _a_record(
            _an_act(seed_user), transaction_id=_a_row(seed_user).id,
        )
        transfer_record = _a_record(
            _an_act(seed_user), transfer_id=_a_transfer(seed_user).id,
            inherited=True,
        )
        # Plain values, read while the mapped column exists: the ORM selects
        # every mapped column on a refresh, so the records cannot be read
        # back between the two directions.
        rows = [
            (row_record.id, row_record.transaction_id, None),
            (transfer_record.id, None, transfer_record.transfer_id),
        ]
        held = (_column(), _check())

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
