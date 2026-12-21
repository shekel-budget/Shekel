"""Migration ``e7b4a91d05c2`` -- how firmly a balance is held is worked out, not stored.

Plan task task#5054, on **ruling#5086**.  Driven through the revision's own two
callables over a database that HOLDS rows (the template is built empty, so the
downgrade's UPDATE would otherwise reach none), and graded on its claims about
itself: no balance, day or release changes either way, every row comes back held
as the docstring says, and the refusal the downgrade lifts is back on.
"""

from __future__ import annotations

from datetime import date

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from app.extensions import db
from app.services.statement_import import bank_levels
from tests._test_helpers import (
    load_migration_module,
    run_migration_callable as _run,
)
from tests.test_services.test_statement_import._placement_builder import (
    _seed_import,
)

_MIGRATION = load_migration_module(
    "e7b4a91d05c2_how_firmly_a_balance_is_held_is_not_stored.py",
)

#: Every column of the relation this revision does not touch.
_KEPT = (
    "id, account_id, anchor_balance, observed_on, recorded_on, "
    "statement_import_id, created_at"
)


def _sql(statement, **params):
    """Run one statement and return every row."""
    return db.session.execute(text(statement), params).all()


def _levels():
    """Every row of the relation, over the columns that stay."""
    return _sql(
        f"SELECT {_KEPT} FROM budget.account_anchor_history ORDER BY id"
    )


def _shape():
    """The two tables' columns, constraints and triggers, from the catalogue."""
    return {
        "columns": _sql(
            "SELECT table_name, column_name, data_type, is_nullable, "
            "       column_default FROM information_schema.columns "
            " WHERE table_name IN ('account_anchor_history', "
            "                      'statement_balance_evidence') "
            " ORDER BY 1, 2"
        ),
        "constraints": _sql(
            "SELECT conname, pg_get_constraintdef(oid) FROM pg_constraint "
            " WHERE conrelid = 'budget.account_anchor_history'::regclass "
            " ORDER BY 1"
        ),
        "triggers": _sql(
            "SELECT tgname, tgenabled FROM pg_trigger "
            " WHERE tgrelid = 'budget.account_anchor_history'::regclass "
            "   AND NOT tgisinternal ORDER BY 1"
        ),
    }


def _held():
    """``{file name or None: rung}`` as the older schema stores it."""
    return dict(_sql(
        "SELECT i.file_name, e.name "
        "  FROM budget.account_anchor_history h "
        "  JOIN ref.statement_balance_evidence e ON e.id = h.evidence_id "
        "  LEFT JOIN budget.statement_imports i ON i.id = h.statement_import_id"
    ))


def _the_world(account):
    """The owner's opening, a balance its file proves, and one it confirms.

    `$1,085.00` proved on 03-03; `$1,080.00` on 03-05, `$5.00` later, whose own
    file proves nothing, so it is corroborated by the first.
    """
    _seed_import(
        db, account, stated="1085.00", effective_on=date(2026, 3, 3),
        proved=True, file_name="proved.csv",
        lines=[(date(2026, 3, 1), "100.00"), (date(2026, 3, 3), "-15.00")],
    )
    _seed_import(
        db, account, stated="1080.00", effective_on=date(2026, 3, 5),
        file_name="agrees.csv",
        lines=[(date(2026, 3, 4), "-2.00"), (date(2026, 3, 5), "-3.00")],
    )
    db.session.commit()


class TestTheRoundTrip:
    """Head -> down -> up, over an owner's level and two of the bank's."""

    def test_down_restores_what_can_be_known_and_moves_no_balance(
        self, db, seed_user,
    ):
        """The proved level is ``file_chain`` again; the one it confirmed, and
        the owner's own, are ``uncorroborated``."""
        _the_world(seed_user["account"])
        before = _levels()
        releases = _sql("SELECT * FROM budget.anchor_releases")

        _run(_MIGRATION.downgrade, db.session)

        assert _held() == {
            None: "uncorroborated",
            "proved.csv": "file_chain",
            "agrees.csv": "uncorroborated",
        }
        assert _levels() == before
        assert _sql("SELECT * FROM budget.anchor_releases") == releases
        assert {row[0] for row in _sql(
            "SELECT name FROM ref.statement_balance_evidence"
        )} == {"file_chain", "corroborated", "uncorroborated"}

        _run(_MIGRATION.upgrade, db.session)

    def test_the_older_schema_is_the_one_it_left(self, db, seed_user):
        """The column is NOT NULL with no default left on it, its key is named
        as it was, and the update refusal is on again."""
        _the_world(seed_user["account"])

        _run(_MIGRATION.downgrade, db.session)

        shape = _shape()
        assert (
            "account_anchor_history", "evidence_id", "integer", "NO", None,
        ) in shape["columns"]
        assert dict(shape["constraints"])[
            "fk_account_anchor_history_evidence"
        ] == (
            "FOREIGN KEY (evidence_id) REFERENCES "
            "ref.statement_balance_evidence(id) ON DELETE RESTRICT"
        )
        assert dict(shape["triggers"])["ck_append_only"] in ("O", b"O")
        with pytest.raises(DBAPIError, match="append-only"):
            db.session.execute(text(
                "UPDATE budget.account_anchor_history SET anchor_balance = 1.00"
            ))
        db.session.rollback()

        _run(_MIGRATION.upgrade, db.session)

    def test_up_leaves_the_schema_and_the_rows_it_found(self, db, seed_user):
        """Down and up again is the schema at head and every row as it was."""
        _the_world(seed_user["account"])
        before, shape = _levels(), _shape()

        _run(_MIGRATION.downgrade, db.session)
        _run(_MIGRATION.upgrade, db.session)

        assert _shape() == shape
        assert _levels() == before
        assert _sql("SELECT to_regclass('ref.statement_balance_evidence')") == [
            (None,),
        ]
        # The model reads the relation as it is.
        db.session.expire_all()
        assert len(bank_levels(seed_user["account"].id)) == 2
