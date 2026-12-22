"""
Shekel Budget App -- a job holds its NC-4's two entries (step#2682, task#5245)

Migration ``d1d2e5807413`` adds ``salary.salary_profiles.state_withholding_allowances``
(nullable: NULL is "no NC-4 on file", ruling#5241) and
``state_extra_withholding`` (NOT NULL, 0, whole dollars: ruling#5240),
each with its check, and a third check that an amount needs the allowances
answered (task#5325).  Graded from every side, on this test's own clone:

* the upgraded schema the test database is baked at holds both columns, and
  each check refuses what the doors refuse (a backstop the doors never
  reach, so it is exercised here directly);
* the DOWNGRADE drops both, and the UPGRADE brings them back blank with
  their checks, each one firing by name;
* the downgrade REFUSES while a job has answered either entry, naming it and
  the UPDATE that clears it, and drops nothing; the refusal is FIRED here
  rather than left as the one path a green suite never runs.

The migration's two steps are driven through ``_run`` on the session's own
connection, the idiom ``test_definition_may_carry_no_category`` uses.
"""
from decimal import Decimal
from unittest.mock import patch

import pytest
import sqlalchemy
from alembic import op
from alembic.operations import Operations
from alembic.runtime.migration import MigrationContext

from app.extensions import db
from tests._test_helpers import load_migration_module, make_salary_profile

_MIGRATION = load_migration_module("d1d2e5807413_a_job_holds_its_nc_4.py")

_COLUMNS = ("state_extra_withholding", "state_withholding_allowances")
#: In the order the catalog query sorts them, by name.
_CHECKS = (
    "ck_salary_profiles_nonneg_state_withholding_allowances",
    "ck_salary_profiles_state_extra_withholding_needs_allowances",
    "ck_salary_profiles_state_extra_withholding_whole_dollars",
)


def _columns():
    """Return ``{column: (is_nullable, default)}`` for the two columns, from the catalog."""
    rows = db.session.execute(sqlalchemy.text(
        "SELECT column_name, is_nullable = 'YES' AS nullable, column_default "
        "FROM information_schema.columns WHERE table_schema = 'salary' "
        "AND table_name = 'salary_profiles' AND column_name IN :names "
        "ORDER BY column_name"
    ).bindparams(sqlalchemy.bindparam("names", expanding=True)), {"names": list(_COLUMNS)})
    return {row.column_name: (row.nullable, row.column_default) for row in rows}


def _checks():
    """Return the names of the three checks the table holds, sorted."""
    query = sqlalchemy.text(
        "SELECT conname FROM pg_constraint WHERE contype = 'c' "
        "AND conrelid = 'salary.salary_profiles'::regclass AND conname IN :names "
        "ORDER BY conname"
    ).bindparams(sqlalchemy.bindparam("names", expanding=True))
    return tuple(db.session.execute(query, {"names": list(_CHECKS)}).scalars())


def _run(step):
    """Drive one of the migration's steps over this test's own connection."""
    connection = db.session.connection()
    ctx = MigrationContext.configure(connection=connection)
    with Operations.context(ctx):
        with patch.object(op, "get_bind", return_value=connection):
            step()


def _write(profile_id, **values):
    """Write *values* onto profile *profile_id* in raw SQL, so the database alone judges them."""
    assignments = ", ".join(f"{column} = :{column}" for column in values)
    db.session.execute(sqlalchemy.text(
        f"UPDATE salary.salary_profiles SET {assignments} WHERE id = :id"
    ), {"id": profile_id, **values})


@pytest.mark.usefixtures("seed_periods")
class TestTheUpgradedSchema:
    """The schema the test database is baked at."""

    def test_both_columns_and_checks_are_there(self, app):
        """Allowances nullable with no default; the amount NOT NULL at 0; all three checks."""
        with app.app_context():
            columns = _columns()
            assert columns["state_withholding_allowances"] == (True, None)
            nullable, default = columns["state_extra_withholding"]
            assert nullable is False
            assert default.startswith("0")
            assert _checks() == _CHECKS

    # Each amount the whole-dollar check is graded on sits beside 0
    # allowances, so the pair check stays satisfied and the refusal named is
    # the one under test.
    @pytest.mark.parametrize("values, check", [
        (
            {"state_withholding_allowances": -1},
            "ck_salary_profiles_nonneg_state_withholding_allowances",
        ),
        (
            {"state_withholding_allowances": 0,
             "state_extra_withholding": Decimal("20.50")},
            "ck_salary_profiles_state_extra_withholding_whole_dollars",
        ),
        (
            {"state_withholding_allowances": 0,
             "state_extra_withholding": Decimal("-1.00")},
            "ck_salary_profiles_state_extra_withholding_whole_dollars",
        ),
        (
            {"state_withholding_allowances": None,
             "state_extra_withholding": Decimal("20.00")},
            "ck_salary_profiles_state_extra_withholding_needs_allowances",
        ),
    ])
    def test_each_check_refuses_what_the_doors_refuse(self, app, seed_user, values, check):
        """-1 allowances, $20.50, -$1, and $20 with no NC-4: each refused by its check, by name."""
        with app.app_context():
            profile = make_salary_profile(seed_user, db.session)
            db.session.commit()
            with pytest.raises(sqlalchemy.exc.IntegrityError) as refused:
                _write(profile.id, **values)
            assert check in str(refused.value)
            db.session.rollback()

    def test_the_checks_take_a_blank_zero_and_whole_dollars(self, app, seed_user):
        """NULL and 0 allowances, $0 and $20: each stored as written."""
        with app.app_context():
            profile = make_salary_profile(seed_user, db.session)
            db.session.commit()
            for allowances, additional in ((None, "0"), (0, "20"), (4, "20.00")):
                _write(
                    profile.id, state_withholding_allowances=allowances,
                    state_extra_withholding=Decimal(additional),
                )
                db.session.commit()
                db.session.refresh(profile)
                assert profile.state_withholding_allowances == allowances
                assert profile.state_extra_withholding == Decimal(additional)


@pytest.mark.usefixtures("seed_periods")
class TestTheMigrationRoundTrips:
    """``d1d2e5807413``'s two steps, driven over this test's own clone."""

    def test_the_downgrade_drops_both_and_the_upgrade_brings_them_back_blank(
        self, app, seed_user,
    ):
        """Down: both columns and the checks gone.  Up: back, the job blank, each check firing."""
        with app.app_context():
            profile_id = make_salary_profile(seed_user, db.session).id
            db.session.commit()

            _run(_MIGRATION.downgrade)
            db.session.commit()
            assert not _columns()
            assert not _checks()

            _run(_MIGRATION.upgrade)
            db.session.commit()
            assert _columns()["state_withholding_allowances"] == (True, None)
            assert _checks() == _CHECKS
            row = db.session.execute(sqlalchemy.text(
                "SELECT state_withholding_allowances, state_extra_withholding "
                "FROM salary.salary_profiles WHERE id = :id"
            ), {"id": profile_id}).one()
            assert row.state_withholding_allowances is None
            assert row.state_extra_withholding == Decimal("0.00")
            for values, check in (
                ({"state_withholding_allowances": -1}, _CHECKS[0]),
                ({"state_extra_withholding": Decimal("20.00")}, _CHECKS[1]),
                (
                    {"state_withholding_allowances": 0,
                     "state_extra_withholding": Decimal("20.50")},
                    _CHECKS[2],
                ),
            ):
                with pytest.raises(sqlalchemy.exc.IntegrityError) as refused:
                    _write(profile_id, **values)
                assert check in str(refused.value)
                db.session.rollback()

    @pytest.mark.parametrize("values, shown", [
        (
            {"state_withholding_allowances": 4},
            "state_withholding_allowances=4 state_extra_withholding=0.00",
        ),
        (
            {"state_withholding_allowances": 0},
            "state_withholding_allowances=0 state_extra_withholding=0.00",
        ),
        (
            {"state_withholding_allowances": 0,
             "state_extra_withholding": Decimal("20")},
            "state_withholding_allowances=0 state_extra_withholding=20.00",
        ),
    ])
    def test_the_downgrade_refuses_while_a_job_has_answered(
        self, app, seed_user, values, shown,
    ):
        """4 allowances, 0, or 0 and $20: refused, naming job and UPDATE; none dropped."""
        with app.app_context():
            profile = make_salary_profile(seed_user, db.session)
            db.session.commit()
            _write(profile.id, **values)
            db.session.commit()

            with pytest.raises(RuntimeError) as refused:
                _run(_MIGRATION.downgrade)
            message = str(refused.value)
            assert message.startswith(
                "Cannot downgrade: 1 salary profile(s) hold an answered NC-4 "
                f"(id={profile.id} user_id={seed_user['user'].id} {shown})",
            )
            assert (
                "UPDATE salary.salary_profiles SET state_withholding_allowances = NULL, "
                f"state_extra_withholding = 0 WHERE id IN ({profile.id});"
            ) in message
            assert "revision e7b4a91d05c2" in message
            db.session.rollback()
            assert _checks() == _CHECKS
            assert len(_columns()) == 2
