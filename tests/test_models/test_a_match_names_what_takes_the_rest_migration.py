"""Migration ``a7c41e9b5d20`` -- a match names the record that takes the rest of its line.

step#7250.  Which record a new match names is the match door's tests'.  These grade the
revision's claims about the matches it finds: of several records it names the one whose amount
is the bank's, else the newest, and it refuses by name one holding no record; the key refuses a
record of another match; and down and up again names the same ones.
"""

from __future__ import annotations

from decimal import Decimal

import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from tests._events import payment_of, shown
from tests._test_helpers import load_migration_module, run_migration_callable as _run
from tests.test_services.test_statement_match._builders import a_transaction
from tests.test_services.test_statement_match.test_residual._helpers import _bills_on_one_line

_MIGRATION = load_migration_module(
    "a7c41e9b5d20_a_match_names_the_record_that_takes_the_rest.py",
)


def _named(db):
    """``{match: the record it names}``, off the database."""
    return dict(db.session.execute(text(
        "SELECT id, rest_entry_id FROM budget.statement_matches ORDER BY id"
    )).tuples().all())


def _has_the_column(db):
    """Whether the matches table holds the column now."""
    return db.session.execute(text(
        "SELECT count(*) FROM information_schema.columns "
        " WHERE table_schema = 'budget' AND table_name = 'statement_matches' "
        "   AND column_name = 'rest_entry_id'"
    )).scalar_one() == 1


def _refs(bills):
    """Each bill's payment, by its ref, in the bills' order."""
    return [payment_of(bill).ref for bill in bills]


class TestTheMatchesItFinds:
    """Down takes the names away; up works each one out again from the records."""

    def test_each_is_named_as_the_match_door_named_it(self, app, db, seed_user):
        """One record; two, the older at the bank's figure; two, neither so."""
        alone = a_transaction(seed_user, name="Water", amount="25.00")
        shown(alone, Decimal("-25.00"), seed_user["bootstrap_period"].start_date)
        _line, changed = _bills_on_one_line(
            seed_user, "-200.05", 2, difference="-0.05", lands_on=0,
        )
        _line, agreed = _bills_on_one_line(seed_user, "-200.00", 2)
        db.session.commit()
        held = _named(db)
        assert list(held.values()) == [
            payment_of(alone).ref, _refs(changed)[0], _refs(agreed)[1],
        ]

        _run(_MIGRATION.downgrade, db.session)
        assert not _has_the_column(db)
        _run(_MIGRATION.upgrade, db.session)

        assert _named(db) == held


    def test_one_holding_no_record_stops_the_upgrade_by_name(self, app, db, seed_user):
        """A match of nothing, which no door makes and the old table could hold."""
        shown(
            a_transaction(seed_user, name="Water", amount="25.00"), Decimal("-25.00"),
            seed_user["bootstrap_period"].start_date,
        )
        db.session.commit()
        _run(_MIGRATION.downgrade, db.session)
        empty = db.session.execute(text(
            "INSERT INTO budget.statement_matches (account_id, user_id, filed_at_import) "
            "VALUES (:account, :owner, false) RETURNING id"
        ), {
            "account": seed_user["account"].id, "owner": seed_user["user"].id,
        }).scalar_one()
        db.session.commit()

        with pytest.raises(RuntimeError, match=rf"take the rest of the bank line: \[{empty}\]"):
            _run(_MIGRATION.upgrade, db.session)
        db.session.rollback()

        assert not _has_the_column(db)


class TestTheKey:
    """``fk_statement_matches_rest_member``: only a record of the match itself."""

    def test_a_record_of_another_match_is_refused(self, app, db, seed_user):
        """Both records are real and matched; only the pairing is wrong."""
        start = seed_user["bootstrap_period"].start_date
        for name, amount in (("Water", "25.00"), ("Power", "40.00")):
            shown(
                a_transaction(seed_user, name=name, amount=amount), -Decimal(amount), start,
            )
        (first, _), (_, other_record) = _named(db).items()

        db.session.execute(
            text("UPDATE budget.statement_matches SET rest_entry_id = :other WHERE id = :id"),
            {"other": other_record, "id": first},
        )
        with pytest.raises(IntegrityError, match="fk_statement_matches_rest_member"):
            db.session.execute(text("SET CONSTRAINTS ALL IMMEDIATE"))
        db.session.rollback()
