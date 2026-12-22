"""Migration ``846687c4c05e`` -- an act can record the transfer it made.

task#5267 under step#5047.  What the new arm refuses is
``test_statement_match_schema``'s; what the readers answer for a record of a
transfer is ``test_a_transfer_the_act_made``'s.  These cases grade the
revision's claims about itself: the models build what it built, the round trip
leaves the schema and the rows it found, and the downgrade refuses exactly
while a record names a transfer, changing nothing.
"""

from __future__ import annotations

from decimal import Decimal

import pytest
from sqlalchemy import text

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
    "846687c4c05e_an_act_can_record_the_transfer_it_made.py",
)

#: The revision above it that builds on its column (task#5650): its CHECK
#: names ``transfer_id``, so a rewind steps down through it first and replays
#: it last, as Alembic would, and the round trip is taken at this revision.
#: Developer confirmation 2026-12-21 (rule 5), asked whether to commit this
#: setup change with every assertion unchanged: "Yes, setup only
#: (Recommended)".
_THE_NEXT = load_migration_module(
    "b5e1d8c3a7f2_a_record_an_act_was_handed_says_so.py",
)

#: The revision above that one, which builds on the column too (task#5699):
#: its two CHECKs name ``transfer_id``, and dropping the column would take
#: them silently, so the rewind steps down through it before ``_THE_NEXT``
#: and replays it after.  Developer confirmation 2026-12-22 (rule 5), asked
#: whether to commit this setup change with every assertion unchanged: "Yes,
#: setup only (Recommended)".
_THE_LAST = load_migration_module(
    "e11ecf940de6_a_record_of_a_made_transfer_keeps_its_definitions_revision.py",
)

#: The two tables whose constraints the revision touches.
_TABLES = ("statement_match_creations", "transfers")

#: What the revision adds or rewrites, each by the name PostgreSQL holds it
#: under: three constraints and the index beside them.
_ITS_CONSTRAINTS = (
    "ck_statement_match_creations_one_subject",
    "fk_statement_match_creations_transfer_owner",
    "uq_transfers_id_user",
)
_ITS_INDEX = "uq_statement_match_creations_transfer"

#: The scratch schema the models are built into for the comparison.
_MODEL_SCHEMA = "parity_budget"


def _constraints(schema="budget"):
    """``{(table, name): definition}`` of every constraint on the two tables."""
    return {
        (table, name): definition.replace(f"{schema}.", "S.")
        for table, name, definition in _db.session.execute(text(
            "SELECT t.relname, c.conname, pg_get_constraintdef(c.oid) "
            "  FROM pg_constraint c JOIN pg_class t ON t.oid = c.conrelid "
            "  JOIN pg_namespace n ON n.oid = t.relnamespace "
            " WHERE n.nspname = :schema AND t.relname = ANY(:tables)"
        ), {"schema": schema, "tables": list(_TABLES)})
    }


def _indexes(schema="budget"):
    """``{name: definition}`` of every index on the two tables."""
    return {
        name: definition.replace(f"{schema}.", "S.")
        for name, definition in _db.session.execute(text(
            "SELECT indexname, indexdef FROM pg_indexes "
            " WHERE schemaname = :schema AND tablename = ANY(:tables)"
        ), {"schema": schema, "tables": list(_TABLES)})
    }


def _transfer_column():
    """``(is_nullable, data_type)`` of the new column, or ``None`` when absent."""
    return _db.session.execute(text(
        "SELECT is_nullable, data_type FROM information_schema.columns "
        " WHERE table_schema = 'budget' "
        "   AND table_name = 'statement_match_creations' "
        "   AND column_name = 'transfer_id'"
    )).one_or_none()


def _savings(bundle):
    """The owner's savings account, the transfer's other side."""
    return create_account_of_type(
        bundle, _db.session, "Savings", "Savings",
        anchor_balance=Decimal("0.00"),
    )


def _an_act(bundle):
    """One act on *bundle*'s Checking statement, holding no record yet."""
    match = StatementMatch(
        account_id=bundle["account"].id, user_id=bundle["user"].id,
        filed_at_import=False,
    )
    _db.session.add(match)
    _db.session.flush()
    return match


def _a_record(match, **subject):
    """One record that *match* made *subject*, at revision 1.

    A transfer's carries its definition's revision too, 1 as well
    (task#5699, ``ck_statement_match_creations_transfer_definition_version``).
    Developer confirmation 2026-12-22 (rule 5), asked whether to commit this
    setup change with every assertion unchanged: "Yes, setup only
    (Recommended)".
    """
    if subject.get("transfer_id") is not None:
        subject["created_definition_version_id"] = 1
    creation = StatementMatchCreation(
        match_id=match.id, account_id=match.account_id,
        user_id=match.user_id, created_version_id=1, **subject,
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
    """One Projected transfer from *bundle*'s Checking to its savings."""
    transfer = create_transfer(
        bundle, bundle["account"], _savings(bundle),
        bundle["bootstrap_period"], amount=Decimal("500.00"),
    )
    _db.session.flush()
    return transfer


class TestTheTables:
    """The migrated tables and the models agree on everything the revision adds.

    ``scripts/init_database.py`` builds a fresh database from the MODELS and
    stamps head, while the suite's template replays the chain.  Alembic's
    ``compare_metadata`` reads neither a CHECK nor a partial index's
    predicate, so the models are built into a scratch schema and PostgreSQL's
    own definitions are compared, as
    ``test_a_transfer_side_s_payment_hangs_off_the_transfer`` does.
    """

    def test_the_models_build_what_the_revision_built(self, app):
        """Three constraints, the index and the column, read off both builds."""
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

        def its_objects(schema):
            constraints = _constraints(schema)
            return (
                {key: value for key, value in constraints.items()
                 if key[1] in _ITS_CONSTRAINTS},
                _indexes(schema)[_ITS_INDEX],
            )

        migrated = its_objects("budget")
        modelled = its_objects(_MODEL_SCHEMA)
        _db.session.rollback()

        assert migrated == (
            {
                ("statement_match_creations",
                 "ck_statement_match_creations_one_subject"): (
                    "CHECK ((((((transaction_id IS NOT NULL))::integer + "
                    "((transaction_entry_id IS NOT NULL))::integer) + "
                    "((transfer_id IS NOT NULL))::integer) = 1))"
                ),
                ("statement_match_creations",
                 "fk_statement_match_creations_transfer_owner"): (
                    "FOREIGN KEY (transfer_id, user_id) REFERENCES "
                    "S.transfers(id, user_id) ON DELETE CASCADE"
                ),
                ("transfers", "uq_transfers_id_user"): "UNIQUE (id, user_id)",
            },
            "CREATE UNIQUE INDEX uq_statement_match_creations_transfer ON "
            "S.statement_match_creations USING btree (transfer_id) "
            "WHERE (transfer_id IS NOT NULL)",
        )
        assert modelled == migrated
        assert tuple(_transfer_column()) == ("YES", "integer")


class TestBothDirections:
    """Down takes the arm away and up puts it back; the rows stay as they were."""

    def test_the_round_trip_leaves_the_schema_and_the_rows_it_found(
        self, app, db, seed_user,
    ):
        """A record of a ROW, which both shapes hold, survives both ways."""
        kept = _a_record(_an_act(seed_user), transaction_id=_a_row(seed_user).id)
        record = (kept.id, kept.transaction_id, kept.transaction_entry_id)
        _run(_THE_LAST.downgrade, db.session)
        _run(_THE_NEXT.downgrade, db.session)
        after = (_constraints(), _indexes())

        _run(_MIGRATION.downgrade, db.session)

        before = (_constraints(), _indexes())
        assert {
            key: before[0][key] for key in before[0].keys() - after[0].keys()
        } == {}
        assert {
            key: after[0][key] for key in after[0].keys() - before[0].keys()
        } == {
            ("statement_match_creations",
             "fk_statement_match_creations_transfer_owner"): (
                "FOREIGN KEY (transfer_id, user_id) REFERENCES "
                "S.transfers(id, user_id) ON DELETE CASCADE"
            ),
            ("transfers", "uq_transfers_id_user"): "UNIQUE (id, user_id)",
        }
        assert before[0][(
            "statement_match_creations",
            "ck_statement_match_creations_one_subject",
        )] == (
            "CHECK (((((transaction_id IS NOT NULL))::integer + "
            "((transaction_entry_id IS NOT NULL))::integer) = 1))"
        )
        # The superkey's own index goes with it: a UNIQUE constraint is
        # backed by an index of its name.
        assert after[1].keys() - before[1].keys() == {
            _ITS_INDEX, "uq_transfers_id_user",
        }
        assert _transfer_column() is None

        _run(_MIGRATION.upgrade, db.session)

        assert (_constraints(), _indexes()) == after
        _run(_THE_NEXT.upgrade, db.session)
        _run(_THE_LAST.upgrade, db.session)
        assert db.session.execute(text(
            "SELECT id, transaction_id, transaction_entry_id "
            "  FROM budget.statement_match_creations"
        )).all() == [record]


class TestTheDowngradeRefuses:
    """A record of a transfer is the owner's to undo, never a downgrade's."""

    def test_while_a_record_names_a_transfer(self, app, db, seed_user):
        """One such record, beside one of a row: the count is the transfer's alone."""
        _a_record(_an_act(seed_user), transaction_id=_a_row(seed_user).id)
        _a_record(_an_act(seed_user), transfer_id=_a_transfer(seed_user).id)
        held = (_constraints(), _indexes())

        with pytest.raises(
            RuntimeError, match=r"^1 statement match\(es\) made a transfer",
        ):
            _run(_MIGRATION.downgrade, db.session)

        assert (_constraints(), _indexes()) == held
        assert tuple(_transfer_column()) == ("YES", "integer")
