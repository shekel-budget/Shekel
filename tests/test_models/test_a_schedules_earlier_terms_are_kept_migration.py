"""Migration ``b3e7d14a9c52``: a schedule's earlier terms are kept, each from its first place.

step#5218's task#7043, **ruling#5374**.  Each direction is EXECUTED on this test's own clone,
over rules the application wrote.  That the models build the same tables is
``test_schema_parity``'s case, and
``test_recurrence_authoring/test_what_the_door_stores.py`` grades what the write door keeps.
"""

from datetime import date

import pytest
from sqlalchemy import text

from app import ref_cache
from app.enums import RecurrenceUnitEnum
from app.extensions import db
from app.models.pay_period import PayPeriod
from app.models.recurrence_rule import RecurrenceRule
from app.models.transaction import Transaction
from app.services.template_amount_service import open_next_series
from tests._test_helpers import (
    bare_expense_template,
    load_migration_module,
    make_cadence_rule,
    populate_in_a_fresh_pass,
    run_migration_callable,
)
from tests.oracles.recurrence_baseline import EVERY_PERIOD, MONTHLY

_MIGRATION = load_migration_module("b3e7d14a9c52_a_schedules_earlier_terms_are_kept.py")
_JAN_25, _MAR_10, _JUN_12 = date(2026, 1, 25), date(2026, 3, 10), date(2026, 6, 12)


@pytest.fixture(name="rule_id")
def _rule_id(request, seed_user):
    """A bill on the 25th from Jan 25, committed."""
    request.getfixturevalue("seed_periods")
    rule = make_cadence_rule(
        bare_expense_template(db.session, seed_user), MONTHLY, starts_on=_JAN_25,
    )
    db.session.commit()
    return rule.id


def _holding(rule_id, *places):
    """Give the rule's bill a row at each of *places*, ascending, and no other.

    Its own generated rows, Jan to Apr, renumbered from the last back so that no two ever
    hold one place, with those left over removed.
    """
    template = db.session.get(RecurrenceRule, rule_id).transaction_template
    populate_in_a_fresh_pass(template.user_id, [
        period.id for period in
        db.session.query(PayPeriod).filter_by(user_id=template.user_id)
    ])
    rows = db.session.query(Transaction).filter_by(
        template_id=template.id,
    ).order_by(Transaction.place_in_line).all()
    assert len(rows) >= len(places), [row.place_in_line for row in rows]
    for row in rows[len(places):]:
        db.session.delete(row)
    db.session.flush()
    for row, place in reversed(list(zip(rows, places))):
        row.place_in_line = place
        db.session.flush()
    db.session.commit()


def _down():
    """Step this test's database down to the columns."""
    run_migration_callable(_MIGRATION.downgrade, db.session)


def _up():
    """Step it up again."""
    run_migration_callable(_MIGRATION.upgrade, db.session)


def _sets(rule_id):
    """``[(first place, last place, first date, price series)]`` of each set of the terms."""
    return [tuple(row) for row in db.session.execute(text(
        "SELECT from_place, until_place, starts_on, series_number "
        "FROM budget.recurrence_stretches "
        "WHERE rule_id = :rule ORDER BY from_place"
    ), {"rule": rule_id})]


def _end_of(rule_id):
    """``(end date, first place it may stop)`` of the rule."""
    return tuple(db.session.execute(text(
        "SELECT end_date, end_from_place FROM budget.recurrence_rules WHERE id = :rule"
    ), {"rule": rule_id}).one())


def _write(rule_id, **stated):
    """Write *stated* over the rule's columns, as the write door below this revision does."""
    db.session.execute(text(
        "UPDATE budget.recurrence_rules SET "
        + ", ".join(f"{name} = :{name}" for name in stated) + " WHERE id = :rule"
    ), {"rule": rule_id, **stated})
    db.session.commit()


def _shape(table):
    """The table's columns and constraints, by catalogue."""
    columns = db.session.execute(text(
        "SELECT column_name, data_type, is_nullable, column_default "
        "FROM information_schema.columns "
        "WHERE table_schema = 'budget' AND table_name = :table ORDER BY column_name"
    ), {"table": table}).all()
    constraints = db.session.execute(text(
        "SELECT c.conname, pg_get_constraintdef(c.oid) FROM pg_constraint c "
        "WHERE c.conrelid = to_regclass('budget.' || :table) ORDER BY c.conname"
    ), {"table": table}).all()
    return [tuple(row) for row in columns], [tuple(row) for row in constraints]


def test_the_round_trip(seed_user, rule_id):
    """Down puts one set of terms on each rule, up takes it off, and nothing else moves.

    A rule paying every paycheck beside the monthly bill, so each reading of a start is
    carried.
    """
    make_cadence_rule(bare_expense_template(db.session, seed_user), EVERY_PERIOD)
    db.session.commit()
    everything = text(
        "SELECT rule_id, from_place, series_number, interval_n, unit_id, "
        "unit_has_day_of_month, max_per_month, placement_id, shift_id, starts_on, "
        "nominal_day, weekday_reading FROM budget.recurrence_stretches ORDER BY 1, 2"
    )
    shapes = _shape("recurrence_rules"), _shape("recurrence_stretches")
    stored = db.session.execute(everything).all()
    assert [row.from_place for row in stored] == [1, 1]

    _down()
    assert _shape("recurrence_stretches") == ([], [])
    held = db.session.execute(text(
        "SELECT starts_on, starts_at_place, rhythm_starts_at_place "
        "FROM budget.recurrence_rules WHERE id = :rule"
    ), {"rule": rule_id}).one()
    assert tuple(held) == (_JAN_25, 1, 1)
    _up()

    assert (_shape("recurrence_rules"), _shape("recurrence_stretches")) == shapes
    assert db.session.execute(everything).all() == stored


def test_a_day_moved_twice_gives_three_sets(rule_id):
    """The 25th for the first two, the 10th from the 3rd and the 12th from the 6th.

    One repeat throughout, so all three read the one price series.  A bill holds the last
    place before each change, so each set runs up to the next.
    """
    _holding(rule_id, 2, 5)
    _down()
    _write(rule_id, starts_on=_MAR_10, starts_at_place=3)
    _write(rule_id, starts_on=_JUN_12, starts_at_place=6)
    _up()

    assert _sets(rule_id) == [
        (1, None, _JAN_25, 1), (3, None, _MAR_10, 1), (6, None, _JUN_12, 1),
    ]


def test_a_set_reaches_its_last_bill(rule_id):
    """Bills at the 1st, 3rd and 4th: the 2nd and the 5th were given up, and stay so.

    A set that ran on to the next change would plan both again.
    """
    _holding(rule_id, 1, 3, 4)
    _down()
    _write(rule_id, starts_on=_MAR_10, starts_at_place=3)
    _write(rule_id, starts_on=_JUN_12, starts_at_place=6)
    _up()

    assert _sets(rule_id) == [
        (1, 1, _JAN_25, 1), (3, 4, _MAR_10, 1), (6, None, _JUN_12, 1),
    ]


def test_a_set_with_no_bill_is_not_written(rule_id):
    """No bill from before either change is left: only the newest says anything."""
    _holding(rule_id, 7)
    _down()
    _write(rule_id, starts_on=_MAR_10, starts_at_place=3)
    _write(rule_id, starts_on=_JUN_12, starts_at_place=6)
    _up()

    assert _sets(rule_id) == [(6, None, _JUN_12, 1)]


def test_a_day_moved_back_past_another_change_drops_it(rule_id):
    """From the 6th on the 12th, then from the 3rd on the 10th: the 12th governs nothing."""
    _holding(rule_id, 2, 7)
    _down()
    _write(rule_id, starts_on=_JUN_12, starts_at_place=6)
    _write(rule_id, starts_on=_MAR_10, starts_at_place=3)
    _up()

    assert _sets(rule_id) == [(1, None, _JAN_25, 1), (3, None, _MAR_10, 1)]


def test_a_change_of_how_often_takes_the_next_prices(rule_id):
    """Monthly, then weekly from the 4th at a price of its own, whose day then moves.

    The first set keeps the first series; both weekly ones read the second.
    """
    bill = db.session.get(RecurrenceRule, rule_id).transaction_template
    assert open_next_series(bill) == 2
    _holding(rule_id, 3, 5)
    _down()
    _write(
        rule_id, starts_on=date(2026, 4, 3), starts_at_place=4, rhythm_starts_at_place=4,
        unit_id=ref_cache.recurrence_unit_id(RecurrenceUnitEnum.WEEK),
        unit_has_day_of_month=False,
    )
    _write(rule_id, starts_on=date(2026, 4, 18), starts_at_place=6)
    _up()

    assert _sets(rule_id) == [
        (1, None, _JAN_25, 1), (4, None, date(2026, 4, 3), 2),
        (6, None, date(2026, 4, 18), 2),
    ]


def test_an_end_changed_alone_adds_no_set(rule_id):
    """An end is the line's: stating one leaves the two sets as they were.

    It may stop none of the bills from before the current dates, which no pass asked it of.
    """
    _holding(rule_id, 2)
    _down()
    _write(rule_id, starts_on=_MAR_10, starts_at_place=3)
    _write(rule_id, end_date=date(2026, 9, 30))
    _up()

    assert _sets(rule_id) == [(1, None, _JAN_25, 1), (3, None, _MAR_10, 1)]
    assert _end_of(rule_id) == (date(2026, 9, 30), 3)


def test_a_line_with_no_end_has_no_place_for_one(rule_id):
    """The place an end may stop from is an end's alone."""
    _down()
    _up()

    assert _end_of(rule_id) == (None, None)


def test_a_log_that_no_longer_reaches_gives_the_newest_alone(rule_id):
    """The log's older half cleaned away: what the first two were due on is not guessed."""
    _down()
    _write(rule_id, starts_on=_MAR_10, starts_at_place=3)
    db.session.execute(text(
        "DELETE FROM system.audit_log WHERE table_name = 'recurrence_rules'"
    ))
    db.session.commit()
    _up()

    assert _sets(rule_id) == [(3, None, _MAR_10, 1)]


def test_down_says_where_the_repeat_began(rule_id):
    """Three sets, the last two weekly at the second price: it began at the 4th place.

    The rule takes the newest set's terms, and the earlier ones are forgotten.
    """
    db.session.execute(text(
        "INSERT INTO budget.recurrence_stretches (rule_id, from_place, series_number, "
        "unit_id, unit_has_day_of_month, placement_id, shift_id, starts_on) "
        "SELECT s.rule_id, stated.place, 2, :week, false, s.placement_id, s.shift_id, "
        "stated.day FROM budget.recurrence_stretches s, "
        "(VALUES (4, DATE '2026-04-03'), (6, DATE '2026-04-18')) stated(place, day) "
        "WHERE s.rule_id = :rule"
    ), {
        "rule": rule_id, "week": ref_cache.recurrence_unit_id(RecurrenceUnitEnum.WEEK),
    })
    db.session.commit()
    _down()

    held = db.session.execute(text(
        "SELECT starts_on, starts_at_place, rhythm_starts_at_place "
        "FROM budget.recurrence_rules WHERE id = :rule"
    ), {"rule": rule_id}).one()
    assert tuple(held) == (date(2026, 4, 18), 6, 4)

    _up()
    assert _sets(rule_id) == [(6, None, date(2026, 4, 18), 1)]
