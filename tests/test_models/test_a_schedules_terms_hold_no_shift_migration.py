"""
Shekel Budget App -- migration ``4a9e6c1d7b35``: a schedule's terms hold no shift

step#1253, task#7750.  What is pinned, on this test's own clone:

* the DOWNGRADE puts the column back NOT NULL, keyed to the three shifts and ``none`` on every
  set of terms, and moves nothing else on a row;
* the UPGRADE takes it and its key off again and leaves the row as it was;
* the shifts themselves stay, for the pay schedule that reads them.
"""

from sqlalchemy import text

from app.extensions import db
from tests._test_helpers import (
    bare_expense_template,
    load_migration_module,
    make_cadence_rule,
    run_migration_callable,
)
from tests.oracles.recurrence_baseline import EVERY_PERIOD, MONTHLY

_MIGRATION = load_migration_module("4a9e6c1d7b35_a_schedules_terms_hold_no_shift.py")


def _sets():
    """Every set of terms' whole row, read off the table, by id."""
    return {
        row["id"]: dict(row) for row in db.session.execute(text(
            "SELECT * FROM budget.recurrence_stretches"
        )).mappings()
    }


def _column():
    """``(may be empty, default)`` of the column, or ``None`` where the table has none."""
    found = db.session.execute(text(
        "SELECT is_nullable, column_default FROM information_schema.columns "
        "WHERE table_schema = 'budget' AND table_name = 'recurrence_stretches' "
        "AND column_name = 'shift_id'"
    )).one_or_none()
    return None if found is None else tuple(found)


def _key():
    """What the column's key says, or ``None`` where there is no such key."""
    return db.session.execute(text(
        "SELECT pg_get_constraintdef(oid) FROM pg_constraint "
        "WHERE conname = 'fk_recurrence_stretches_shift_id'"
    )).scalar_one_or_none()


def _shifts():
    """The three shifts, ``{name: id}``."""
    return dict(db.session.execute(text(
        "SELECT name, id FROM ref.business_day_shifts"
    )).all())


def test_down_and_up_again(seed_user, seed_periods):
    """Two sets of terms go down at ``none`` and come up with no shift, otherwise untouched."""
    assert seed_periods
    for name, cadence in (("Rent", MONTHLY), ("Lunch", EVERY_PERIOD)):
        make_cadence_rule(bare_expense_template(db.session, seed_user, name=name), cadence)
    db.session.commit()
    before = _sets()
    shifts = _shifts()
    assert len(before) == 2
    assert (_column(), _key()) == (None, None)

    run_migration_callable(_MIGRATION.downgrade, db.session)
    assert _column() == ("NO", None)
    assert _key() == (
        "FOREIGN KEY (shift_id) REFERENCES ref.business_day_shifts(id) ON DELETE RESTRICT"
    )
    assert _sets() == {
        key: {**row, "shift_id": shifts["none"]} for key, row in before.items()
    }

    run_migration_callable(_MIGRATION.upgrade, db.session)
    assert (_column(), _key()) == (None, None)
    assert _sets() == before
    assert _shifts() == shifts
    assert set(shifts) == {"none", "prior", "next"}
