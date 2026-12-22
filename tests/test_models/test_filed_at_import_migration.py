"""``budget.statement_matches.filed_at_import``: the no-press flag, renamed for what it holds.

step#1038, task#5737, finding#5736 and **ruling#6042** (migration
``f1a6c93e7b20``).  The column was ``applied_by_rule`` while a standing rule
was the one thing an import filed a line for; since ruling#5675 a card's cash
back is recorded at import too, with no rule.  A rename and nothing else: the
type, NOT NULL, the absence of a default and every value carry over in both
directions.

* :class:`TestTheColumn` -- the head build holds the new name only, as the
  model declares it.
* :class:`TestTheRoundTrip` -- both directions run on this test's own
  database, each carrying an act of either kind across.
"""

import pytest
import sqlalchemy

from app.extensions import db
from app.models.statement_match import StatementMatch
from tests._test_helpers import load_migration_module, run_migration_callable

_MIGRATION = load_migration_module(
    "f1a6c93e7b20_the_no_press_flag_says_filed_at_import.py",
)

_OLD = "applied_by_rule"
_NEW = "filed_at_import"

#: ``(data_type, is_nullable, column_default)`` under either name.
_SHAPE = ("boolean", "NO", None)


def _the_column(name):
    """Return the shape of ``budget.statement_matches.<name>``, or ``None``.

    Asked of ``information_schema``, so it reads the database and not the model.
    """
    return db.session.execute(sqlalchemy.text(
        "SELECT data_type, is_nullable, column_default "
        "FROM information_schema.columns "
        "WHERE table_schema = 'budget' AND table_name = 'statement_matches' "
        "AND column_name = :name"
    ), {"name": name}).one_or_none()


def _values(column):
    """Return ``{match_id: value}`` of ``budget.statement_matches.<column>``, by SQL.

    Through a table clause rather than the model, because between the
    downgrade and the upgrade the model names a column the database does not
    hold.
    """
    matches = sqlalchemy.table(
        "statement_matches", sqlalchemy.column("id"), sqlalchemy.column(column),
        schema="budget",
    )
    return dict(db.session.execute(
        sqlalchemy.select(matches.c.id, matches.c[column])
    ).all())


def _two_acts(seed_user):
    """Commit one act a person ticked and one an import filed.

    Returns:
        ``(ticked_id, filed_id)``.
    """
    acts = [
        StatementMatch(
            account_id=seed_user["account"].id, user_id=seed_user["user"].id,
            filed_at_import=filed,
        )
        for filed in (False, True)
    ]
    db.session.add_all(acts)
    db.session.commit()
    return tuple(act.id for act in acts)


class TestTheColumn:
    """The head build holds the new name only."""

    def test_the_model_and_the_database_name_it_filed_at_import(self):
        """A NOT NULL boolean with no default under the new name; the old is gone."""
        assert _NEW in StatementMatch.__table__.columns
        assert _OLD not in StatementMatch.__table__.columns
        assert _the_column(_NEW) == _SHAPE
        assert _the_column(_OLD) is None


@pytest.mark.usefixtures("db")
class TestTheRoundTrip:
    """Both directions run on this test's own database (the ``db`` fixture's clone)."""

    def test_the_downgrade_restores_the_old_name_with_every_value(self, seed_user):
        """Down: the old name says which act was ticked and which was filed."""
        ticked, filed = _two_acts(seed_user)

        run_migration_callable(_MIGRATION.downgrade, db.session)

        assert _the_column(_NEW) is None
        assert _the_column(_OLD) == _SHAPE
        assert _values(_OLD) == {ticked: False, filed: True}

    def test_the_upgrade_carries_every_value_back(self, seed_user):
        """Down, then up: the new name holds what it held, in the same shape."""
        ticked, filed = _two_acts(seed_user)

        run_migration_callable(_MIGRATION.downgrade, db.session)
        run_migration_callable(_MIGRATION.upgrade, db.session)

        assert _the_column(_OLD) is None
        assert _the_column(_NEW) == _SHAPE
        assert _values(_NEW) == {ticked: False, filed: True}
        db.session.expire_all()
        assert db.session.get(StatementMatch, filed).filed_at_import is True
