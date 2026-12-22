"""Migration ``e11ecf940de6`` -- a record of a made transfer keeps its definition's revision.

task#5699 under step#5047.  What the undo does with the revision is
``test_the_undo``'s; these cases grade the revision's claims about itself: the
models build what it built, a record of a transfer must carry the revision and
no other record may, the revision is positive, and the round trip leaves the
schema and the rows it found.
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
    "e11ecf940de6_a_record_of_a_made_transfer_keeps_its_definitions_revision.py",
)

#: The two CHECKs the revision adds, by the names PostgreSQL holds them under.
_WITH_TRANSFER = "ck_statement_match_creations_transfer_definition_version"
_POSITIVE = "ck_statement_match_creations_definition_version_positive"

#: The scratch schema the models are built into for the comparison.
_MODEL_SCHEMA = "parity_budget"


def _checks(schema="budget"):
    """The two CHECKs' definitions on *schema*'s creations table, by name."""
    return dict(_db.session.execute(text(
        "SELECT c.conname, pg_get_constraintdef(c.oid) "
        "  FROM pg_constraint c JOIN pg_class t ON t.oid = c.conrelid "
        "  JOIN pg_namespace n ON n.oid = t.relnamespace "
        " WHERE n.nspname = :schema "
        "   AND t.relname = 'statement_match_creations' "
        "   AND c.conname IN (:with_transfer, :positive)"
    ), {
        "schema": schema, "with_transfer": _WITH_TRANSFER,
        "positive": _POSITIVE,
    }).all())


def _column(schema="budget"):
    """``(is_nullable, data_type, column_default)`` of the revision, or ``None``."""
    found = _db.session.execute(text(
        "SELECT is_nullable, data_type, column_default "
        "  FROM information_schema.columns "
        " WHERE table_schema = :schema "
        "   AND table_name = 'statement_match_creations' "
        "   AND column_name = 'created_definition_version_id'"
    ), {"schema": schema}).one_or_none()
    return None if found is None else tuple(found)


def _an_act(bundle):
    """One act on *bundle*'s Checking statement, holding no record yet."""
    match = StatementMatch(
        account_id=bundle["account"].id, user_id=bundle["user"].id,
        filed_at_import=False,
    )
    _db.session.add(match)
    _db.session.flush()
    return match


def _a_record(match, **fields):
    """One record that *match* made a subject, at revision 1."""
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
    """The migrated table and the models agree on the column and its two CHECKs.

    ``scripts/init_database.py`` builds a fresh database from the MODELS and
    stamps head, while the suite's template replays the chain, so the models
    are built into a scratch schema and PostgreSQL's own definitions are
    compared, as ``test_a_record_an_act_was_handed_says_so_migration`` does.
    """

    def test_the_models_build_what_the_revision_built(self, app):
        """Nullable integer, no default, and both CHECKs, read off both builds."""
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

        migrated = (_column(), _checks())
        modelled = (_column(_MODEL_SCHEMA), _checks(_MODEL_SCHEMA))
        _db.session.rollback()

        assert migrated == (
            ("YES", "integer", None),
            {
                _WITH_TRANSFER: (
                    "CHECK (((transfer_id IS NULL) = "
                    "(created_definition_version_id IS NULL)))"
                ),
                _POSITIVE: "CHECK ((created_definition_version_id > 0))",
            },
        )
        assert modelled == migrated


class TestTheRevisionGoesWithATransfer:
    """``ck_statement_match_creations_transfer_definition_version`` and its positive twin."""

    def test_a_record_of_a_TRANSFER_carrying_it_is_admitted(
        self, app, db, seed_user,
    ):
        """The Transfer button's record: the transfer, and its definition at revision 1."""
        record = _a_record(
            _an_act(seed_user), transfer_id=_a_transfer(seed_user).id,
            created_definition_version_id=1,
        )

        assert record.created_definition_version_id == 1

    def test_a_record_of_a_TRANSFER_without_it_is_refused(
        self, app, db, seed_user,
    ):
        """Every transfer the button makes has its definition, so its record keeps the revision."""
        match = _an_act(seed_user)

        with pytest.raises(IntegrityError, match=_WITH_TRANSFER):
            _a_record(match, transfer_id=_a_transfer(seed_user).id)
        db.session.rollback()

    def test_a_record_of_a_ROW_carrying_it_is_refused(
        self, app, db, seed_user,
    ):
        """A row's record names no transfer definition, so it holds no such revision."""
        match = _an_act(seed_user)

        with pytest.raises(IntegrityError, match=_WITH_TRANSFER):
            _a_record(
                match, transaction_id=_a_row(seed_user).id,
                created_definition_version_id=1,
            )
        db.session.rollback()

    def test_a_revision_of_ZERO_is_refused(self, app, db, seed_user):
        """A revision is positive, as the subject's own is."""
        match = _an_act(seed_user)

        with pytest.raises(IntegrityError, match=_POSITIVE):
            _a_record(
                match, transfer_id=_a_transfer(seed_user).id,
                created_definition_version_id=0,
            )
        db.session.rollback()


class TestBothDirections:
    """Down takes the revision away and up puts it back; a row's record survives both."""

    def test_the_round_trip_leaves_the_schema_and_the_rows_it_found(
        self, app, db, seed_user,
    ):
        """A record of a row, the only kind the upgrade can meet, survives both ways.

        A record of a transfer would hold no revision after the upgrade and
        fail its CHECK, which is why the revision's docstring rests on none
        existing where it runs: the transfer's arm ships in the same release.
        """
        kept = _a_record(
            _an_act(seed_user), transaction_id=_a_row(seed_user).id,
        )
        # Plain values, read while the mapped column exists: the ORM selects
        # every mapped column on a refresh, so the record cannot be read back
        # between the two directions.
        record = (kept.id, kept.transaction_id, kept.transfer_id)
        held = (_column(), _checks())

        _run(_MIGRATION.downgrade, db.session)

        assert (_column(), _checks()) == (None, {})
        assert db.session.execute(text(
            "SELECT id, transaction_id, transfer_id "
            "  FROM budget.statement_match_creations"
        )).all() == [record]

        _run(_MIGRATION.upgrade, db.session)

        assert (_column(), _checks()) == held
        assert db.session.execute(text(
            "SELECT id, created_definition_version_id "
            "  FROM budget.statement_match_creations"
        )).all() == [(record[0], None)]
