"""Migration ``a4c81f0e6d25``: a rule says where the way it repeats now began in its line.

step#5216's task#6405.  Each direction is EXECUTED on this test's own clone, over rules the
application wrote.  That the model builds the same table is ``test_schema_parity``'s case.
"""

from datetime import date

import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from app.extensions import db
from tests._test_helpers import (
    bare_expense_template,
    constraint_name_from,
    load_migration_module,
    make_cadence_rule,
    put_the_terms_back_on_the_rule,
    run_migration_callable,
)
from tests.oracles.recurrence_baseline import MONTHLY

_MIGRATION = load_migration_module(
    "a4c81f0e6d25_a_rule_says_where_its_repeat_began.py",
)
_CHECK = "ck_recurrence_rules_rhythm_starts_at_place_range"


@pytest.fixture(name="rule_id")
def _rule_id(request, seed_user):
    """A monthly bill's rule whose dates start at its 6th place, its terms on the rule."""
    request.getfixturevalue("seed_periods")
    bill = bare_expense_template(db.session, seed_user)
    rule = make_cadence_rule(bill, MONTHLY, starts_on=date(2026, 2, 25))
    db.session.flush()
    rule.newest.from_place = 6
    db.session.commit()
    rule_id = rule.id
    put_the_terms_back_on_the_rule(db.session)
    return rule_id


def _schema():
    """``(is_nullable, column_default, the CHECK)`` of the column, ``None`` where it is gone."""
    return db.session.execute(text(
        "SELECT is_nullable, column_default, (SELECT pg_get_constraintdef(oid) "
        "FROM pg_constraint WHERE conname = :check) "
        "FROM information_schema.columns WHERE table_schema = 'budget' "
        "AND table_name = 'recurrence_rules' AND column_name = 'rhythm_starts_at_place'"
    ), {"check": _CHECK}).one_or_none()


def _rules():
    """Every rule as stored, by its id, without the column."""
    return {
        row["id"]: {
            name: value for name, value in row.items()
            if name != "rhythm_starts_at_place"
        }
        for row in db.session.execute(
            text("SELECT * FROM budget.recurrence_rules"),
        ).mappings()
    }


def _audited():
    """How many audit rows the rules have."""
    return db.session.execute(text(
        "SELECT count(*) FROM system.audit_log WHERE table_name = 'recurrence_rules'"
    )).scalar_one()


def test_the_round_trip(rule_id):
    """Down drops it and nothing else; up gives every rule 1, with no row or audit row written."""
    head, rules = _schema(), _rules()
    assert head[:2] == ("NO", "1")
    assert "rhythm_starts_at_place" in head[2]

    run_migration_callable(_MIGRATION.downgrade, db.session)
    assert _schema() is None
    assert _rules() == rules
    audited = _audited()

    run_migration_callable(_MIGRATION.upgrade, db.session)

    assert _schema() == head
    assert _rules() == rules and rule_id in rules
    assert _audited() == audited
    assert set(db.session.execute(text(
        "SELECT rhythm_starts_at_place FROM budget.recurrence_rules"
    )).scalars()) == {1}


@pytest.mark.parametrize("began", [0, 7])
def test_what_the_check_refuses(rule_id, began):
    """Before the line's first place, and past the 6th, where the rule's dates start."""
    with pytest.raises(IntegrityError) as refused:
        db.session.execute(text(
            "UPDATE budget.recurrence_rules SET rhythm_starts_at_place = :began "
            "WHERE id = :rule_id"
        ), {"began": began, "rule_id": rule_id})
    assert constraint_name_from(refused.value) == _CHECK
