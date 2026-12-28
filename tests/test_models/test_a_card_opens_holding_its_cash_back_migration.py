"""
Shekel Budget App -- a card's books open holding its cash back (step#1038, task#5574)

Migration ``3141e81d0aae`` adds ``budget.account_openings.opening_rewards``
(nullable: NULL is "not stated", ruling#5567) and its check, NULL or zero and
more.  Graded from every side, on this test's own clone:

* the upgraded schema the test database is baked at holds the column with no
  default, and the check refuses a negative figure by name while taking NULL,
  zero and a stated figure (a backstop the forms' schemas reach first, so it
  is exercised here directly, in raw SQL);
* the DOWNGRADE drops both, and the UPGRADE brings them back with every
  existing row unstated, the check firing by name;
* the downgrade REFUSES while a row states cash back, naming it and the
  revision to restore to, and drops nothing; the refusal is FIRED here rather
  than left as the one path a green suite never runs.

The migration's two steps are driven through ``_run`` on the session's own
connection, the idiom ``test_a_job_holds_its_nc_4_migration`` uses.  A row is
appended in raw SQL as a copy of the account's governing opening with only the
figure set, so the books-boundary trigger judges the same day it already holds
and only the column under test differs.
"""
from decimal import Decimal
from unittest.mock import patch

import pytest
import sqlalchemy
from alembic import op
from alembic.autogenerate import compare_metadata
from alembic.operations import Operations
from alembic.runtime.migration import MigrationContext

from app.extensions import db
from app.models.account_opening import AccountOpening
from tests._empty import EMPTY_LIST
from tests._test_helpers import load_migration_module

_MIGRATION = load_migration_module("3141e81d0aae_a_card_opens_holding_its_cash_back.py")

_COLUMN = "opening_rewards"
_CHECK = "ck_account_openings_opening_rewards"


def _column():
    """Return ``(is_nullable, default)`` for the column, or ``None`` when it is absent."""
    row = db.session.execute(sqlalchemy.text(
        "SELECT is_nullable = 'YES' AS nullable, column_default "
        "FROM information_schema.columns WHERE table_schema = 'budget' "
        "AND table_name = 'account_openings' AND column_name = :name"
    ), {"name": _COLUMN}).one_or_none()
    return None if row is None else (row.nullable, row.column_default)


def _has_check():
    """Return whether the table holds the check, by name."""
    return db.session.execute(sqlalchemy.text(
        "SELECT EXISTS (SELECT 1 FROM pg_constraint WHERE contype = 'c' "
        "AND conrelid = 'budget.account_openings'::regclass AND conname = :name)"
    ), {"name": _CHECK}).scalar_one()


def _run(step):
    """Drive one of the migration's steps over this test's own connection."""
    connection = db.session.connection()
    ctx = MigrationContext.configure(connection=connection)
    with Operations.context(ctx):
        with patch.object(op, "get_bind", return_value=connection):
            step()


def _append_stating(account_id, figure):
    """Append a copy of *account_id*'s governing opening stating *figure*; return its id.

    Raw SQL, so the database alone judges the figure: the copy keeps the
    governing row's day, capital and provenance, so the deferred books-boundary
    trigger judges a day the account already holds.
    """
    return db.session.execute(sqlalchemy.text(
        "INSERT INTO budget.account_openings "
        "(account_id, balance_id, opened_on, opening_equity, source_id, opening_rewards) "
        "SELECT account_id, balance_id, opened_on, opening_equity, source_id, :figure "
        "FROM budget.account_openings WHERE account_id = :account_id "
        "ORDER BY id DESC LIMIT 1 RETURNING id"
    ), {"account_id": account_id, "figure": figure}).scalar_one()


def _stated_figures(account_id):
    """Return every opening row's figure for *account_id*, oldest first."""
    return list(db.session.execute(sqlalchemy.text(
        f"SELECT {_COLUMN} FROM budget.account_openings "
        "WHERE account_id = :account_id ORDER BY id"
    ), {"account_id": account_id}).scalars())


@pytest.mark.usefixtures("seed_periods")
class TestTheUpgradedSchema:
    """The schema the test database is baked at."""

    def test_the_column_and_its_check_are_there(self, app):
        """Nullable with no default, and the check present by name."""
        with app.app_context():
            assert _column() == (True, None)
            assert _has_check() is True

    def test_the_model_matches_the_migrated_table(self, app):
        """Alembic's own comparison, scoped to this table, finds no drift.

        Over the test database, which is migrated and never ``create_all``'d,
        with types and server defaults compared, so a model column the
        revision does not add (or adds differently) is a failure.  A CHECK is
        outside its sight; the test below covers it.
        """
        with app.app_context():
            ctx = MigrationContext.configure(
                connection=db.session.connection(),
                opts={
                    "compare_type": True,
                    "compare_server_default": True,
                    "include_schemas": True,
                    # Filters both sides, so another table's drift stays out
                    # of this test's verdict.
                    "include_object": lambda obj, name, type_, *_: (
                        type_ != "table"
                        or (obj.schema, name) == ("budget", "account_openings")
                    ),
                },
            )
            assert compare_metadata(ctx, db.metadata) == EMPTY_LIST

    def test_the_model_and_the_migration_state_the_same_check(self, app):
        """The model's CHECK SQL equals the revision's predicate, by name."""
        with app.app_context():
            model_checks = {
                c.name: str(c.sqltext)
                for c in AccountOpening.__table__.constraints
                if isinstance(c, sqlalchemy.CheckConstraint)
            }
            # Pylint: ``protected-access`` -- the revision's DDL constants are
            # module-private, as every migration's are; reading them is the
            # comparison.
            # pylint: disable=protected-access
            assert model_checks[_MIGRATION._CHECK] == _MIGRATION._PREDICATE

    def test_the_check_refuses_a_negative_figure(self, app, seed_user):
        """-$0.01 of cash back: refused by the check, by name."""
        with app.app_context():
            with pytest.raises(sqlalchemy.exc.IntegrityError) as refused:
                _append_stating(seed_user["account"].id, Decimal("-0.01"))
            assert _CHECK in str(refused.value)
            db.session.rollback()

    def test_the_check_takes_unstated_zero_and_a_stated_figure(self, app, seed_user):
        """NULL, $0.00 and $6.37: each stored as written, after the account's own rows."""
        with app.app_context():
            account_id = seed_user["account"].id
            # The account's own rows come first, every one unstated: no door
            # wrote a figure for them.
            before = _stated_figures(account_id)
            assert before and set(before) == {None}
            for figure in (None, Decimal("0.00"), Decimal("6.37")):
                _append_stating(account_id, figure)
                db.session.commit()
            assert _stated_figures(account_id) == before + [
                None, Decimal("0.00"), Decimal("6.37"),
            ]


@pytest.mark.usefixtures("seed_periods")
class TestTheMigrationRoundTrips:
    """``3141e81d0aae``'s two steps, driven over this test's own clone."""

    def test_the_downgrade_drops_both_and_the_upgrade_brings_them_back_unstated(
        self, app, seed_user,
    ):
        """Down: the column and the check gone.  Up: back, every row unstated, the check firing."""
        with app.app_context():
            account_id = seed_user["account"].id
            rows = len(_stated_figures(account_id))

            _run(_MIGRATION.downgrade)
            db.session.commit()
            assert _column() is None
            assert _has_check() is False

            _run(_MIGRATION.upgrade)
            db.session.commit()
            assert _column() == (True, None)
            assert _has_check() is True
            assert _stated_figures(account_id) == [None] * rows
            with pytest.raises(sqlalchemy.exc.IntegrityError) as refused:
                _append_stating(account_id, Decimal("-1.00"))
            assert _CHECK in str(refused.value)
            db.session.rollback()

    def test_the_downgrade_refuses_while_a_row_states_cash_back(self, app, seed_user):
        """$6.37 stated: refused, naming the row and the revision to restore; nothing dropped."""
        with app.app_context():
            account_id = seed_user["account"].id
            before = _stated_figures(account_id)
            row_id = _append_stating(account_id, Decimal("6.37"))
            db.session.commit()

            with pytest.raises(RuntimeError) as refused:
                _run(_MIGRATION.downgrade)
            message = str(refused.value)
            assert message.startswith(
                "Cannot downgrade: 1 books opening record(s) state the cash "
                "back a card held when its books opened "
                f"(id={row_id} account_id={account_id} opening_rewards=6.37)",
            )
            assert f"revision {_MIGRATION.down_revision}" in message
            db.session.rollback()
            assert _column() == (True, None)
            assert _has_check() is True
            assert _stated_figures(account_id) == before + [Decimal("6.37")]
