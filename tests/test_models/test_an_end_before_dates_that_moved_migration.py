"""Migration ``d35977b39d66``: an end may come before a schedule's dates once they moved.

step#5216's task#6411, ruling#6587.  Each direction is EXECUTED on this test's own clone, over
rules the application wrote, their terms put back on the rule first: step#5218 moved them to
a table of their own, and the CHECK, which reads both, went with them.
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
    "d35977b39d66_an_end_may_come_before_dates_that_moved.py",
)
_CHECK = "ck_recurrence_rules_valid_window"
_APR_20 = date(2026, 4, 20)
_FEB_28 = date(2026, 2, 28)


@pytest.fixture(name="rule_id")
def _rule_id(request, seed_user):
    """A monthly bill's rule whose dates begin Apr 20 at its third place, its terms on it."""
    request.getfixturevalue("seed_periods")
    rule = make_cadence_rule(
        bare_expense_template(db.session, seed_user), MONTHLY, starts_on=_APR_20,
    )
    db.session.flush()
    rule.newest.from_place = 3
    db.session.commit()
    rule_id = rule.id
    put_the_terms_back_on_the_rule(db.session)
    return rule_id


def _check():
    """The CHECK's own words, ``None`` where it is gone."""
    return db.session.execute(text(
        "SELECT pg_get_constraintdef(oid) FROM pg_constraint WHERE conname = :check"
    ), {"check": _CHECK}).scalar_one_or_none()


def _rules():
    """Every rule as stored, by its id."""
    return {
        row["id"]: dict(row) for row in db.session.execute(
            text("SELECT * FROM budget.recurrence_rules"),
        ).mappings()
    }


def _audited():
    """How many audit rows the rules have."""
    return db.session.execute(text(
        "SELECT count(*) FROM system.audit_log WHERE table_name = 'recurrence_rules'"
    )).scalar_one()


def _ends(rule_id, end_date, *, at_place):
    """End *rule_id* on *end_date*, its dates and its repeat beginning at *at_place*."""
    db.session.execute(text(
        "UPDATE budget.recurrence_rules SET end_date = :end_date, starts_at_place = :at_place, "
        "rhythm_starts_at_place = :at_place WHERE id = :rule_id"
    ), {"end_date": end_date, "at_place": at_place, "rule_id": rule_id})


def test_the_round_trip(rule_id):
    """Down narrows it and up widens it again, with no rule and no audit row written."""
    head, rules, audited = _check(), _rules(), _audited()
    assert "starts_at_place > 1" in head
    assert rule_id in rules

    run_migration_callable(_MIGRATION.downgrade, db.session)
    assert "starts_at_place" not in _check()
    with pytest.raises(IntegrityError) as refused:
        _ends(rule_id, _FEB_28, at_place=3)
    assert constraint_name_from(refused.value) == _CHECK
    db.session.rollback()

    run_migration_callable(_MIGRATION.upgrade, db.session)

    assert _check() == head
    assert (_rules(), _audited()) == (rules, audited)


def test_an_end_before_dates_that_moved_is_held(rule_id):
    """Feb 28, before Apr 20, the third place's: February and March came before it."""
    _ends(rule_id, _FEB_28, at_place=3)
    db.session.commit()

    assert _rules()[rule_id]["end_date"] == _FEB_28


def test_the_same_end_at_the_first_place_is_refused(rule_id):
    """Apr 20 is then the first bill of all, and an end before it names none."""
    with pytest.raises(IntegrityError) as refused:
        _ends(rule_id, _FEB_28, at_place=1)
    assert constraint_name_from(refused.value) == _CHECK


def test_the_downgrade_names_what_it_cannot_hold(rule_id):
    """It is refused with nothing written, and goes ahead once the end is taken away."""
    _ends(rule_id, _FEB_28, at_place=3)
    db.session.commit()
    head, rules = _check(), _rules()

    with pytest.raises(RuntimeError) as refused:
        run_migration_callable(_MIGRATION.downgrade, db.session)
    said = str(refused.value)
    assert said.startswith("1 recurrence rule(s) end before their current dates begin")
    owner = rules[rule_id]["transaction_template_id"]
    assert f"[({rule_id}, {owner}, None, None, '2026-02-28', '2026-04-20')]" in said
    db.session.rollback()
    assert (_check(), _rules()) == (head, rules)

    _ends(rule_id, None, at_place=3)
    db.session.commit()
    run_migration_callable(_MIGRATION.downgrade, db.session)
    assert "starts_at_place" not in _check()
