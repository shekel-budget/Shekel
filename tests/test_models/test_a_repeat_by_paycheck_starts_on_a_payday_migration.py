"""Migration ``7e2f9b04c5a8``: a repeat by paycheck starts on the payday its start already meant.

step#5216's task#6624.  Each direction is EXECUTED on this test's own clone, over rules and
bills the application wrote.  Paydays are every second Friday from Jan 2 to May 8, 2026
(... Jan 30, Feb 13 ...).
"""

from datetime import date

import pytest

from app.enums import PaycheckLineKindEnum
from app.extensions import db
from app.models.recurrence_rule import RecurrenceRule
from app.services.recurrence import DueOn
from tests._recurring_items import every_row_of, recurring_item
from tests._test_helpers import (
    give_the_rules_their_sets_again,
    load_migration_module,
    make_cadence_rule,
    make_flat_paycheck_line,
    make_salary_profile,
    put_the_terms_back_on_the_rule,
    rebuild_calendar,
    run_migration_callable,
)
from tests.oracles.recurrence_baseline import EVERY_PERIOD, MONTHLY

_MIGRATION = load_migration_module(
    "7e2f9b04c5a8_a_repeat_by_paycheck_starts_on_a_payday.py",
)
_JAN_30 = date(2026, 1, 30)
_FEB_4 = date(2026, 2, 4)
_FEB_13 = date(2026, 2, 13)
_MAY_8 = date(2026, 5, 8)
_MAY_13 = date(2026, 5, 13)

pytestmark = pytest.mark.usefixtures("seed_periods")


@pytest.fixture(name="kind", params=["bill", "transfer"])
def _kind(request):
    """Whose rows the case is over."""
    return request.param


def _starts_on(rule, day):
    """Store *day* as *rule*'s start with no door asked, and commit."""
    rule.newest.starts_on = day
    db.session.commit()
    return rule.id


def _run(direction):
    """Run one *direction* of the migration on the rule's own columns, and commit it.

    Head keeps them in a table of their own (step#5218), where every case reads them, so they
    go back on the rule for it and come off again.
    """
    put_the_terms_back_on_the_rule(db.session)
    run_migration_callable(direction, db.session)
    give_the_rules_their_sets_again(db.session)


def _start_of(rule_id):
    """The start the rule stores, read back."""
    db.session.expire_all()
    return db.session.get(RecurrenceRule, rule_id).newest.starts_on


def _dates(definition):
    """``[(place, the day it answers, the day it is due)]`` of its first three rows."""
    return sorted(
        (row.place_in_line, row.occurs_on, row.due_date) for row in every_row_of(
            definition,
        ).values()
    )[:3]


class TestTheUpgrade:
    """What a start meant is what it stores."""

    @pytest.mark.parametrize("stored, after", [
        # The two ends of Jan 30's paycheck, Jan 30 to Feb 12, and the payday after it.
        (_JAN_30, _JAN_30), (date(2026, 1, 31), _JAN_30), (date(2026, 2, 12), _JAN_30),
        (_FEB_13, _FEB_13),
        # Before the first recorded payday, Jan 2, and after the last, May 8, with no bill.
        (date(2025, 12, 30), date(2025, 12, 30)), (_MAY_13, _MAY_13),
        (date(2026, 7, 17), date(2026, 7, 17)),
    ])
    def test_the_start(self, seed_user, kind, stored, after):
        """A day between two recorded paydays is the earlier; no other moves, nor any row."""
        bill = recurring_item(seed_user, kind, EVERY_PERIOD, _JAN_30, "100.00")
        rows = _dates(bill)
        rule_id = _starts_on(bill.recurrence_rule, stored)

        _run(_MIGRATION.upgrade)

        assert _start_of(rule_id) == after
        assert _dates(bill) == rows

    def test_a_paycheck_lines(self, seed_user):
        """Its owner is the salary's, and it holds no row."""
        line = make_flat_paycheck_line(
            make_salary_profile(seed_user, db.session), "Dental", "20.00",
            PaycheckLineKindEnum.PRE_TAX_DEDUCTION,
        )
        rule_id = _starts_on(
            make_cadence_rule(line, EVERY_PERIOD, starts_on=_JAN_30), _FEB_4,
        )

        _run(_MIGRATION.upgrade)

        assert _start_of(rule_id) == _JAN_30

    def test_another_unit(self, seed_user, kind):
        """A monthly bill due the 4th starts Feb 4."""
        bill = recurring_item(seed_user, kind, MONTHLY, _FEB_4, "100.00")
        rule_id = bill.recurrence_rule.id

        _run(_MIGRATION.upgrade)

        assert _start_of(rule_id) == _FEB_4

    def test_only_its_owners_paydays_are_read(self, seed_user, seed_second_user, kind):
        """Another owner is paid every week from Jan 2, Feb 6 among them: not this one."""
        rebuild_calendar(seed_second_user["user"].id, date(2026, 1, 2), 10, 7)
        bill = recurring_item(seed_user, kind, EVERY_PERIOD, _JAN_30, "100.00")
        rule_id = _starts_on(bill.recurrence_rule, date(2026, 2, 9))

        _run(_MIGRATION.upgrade)

        assert _start_of(rule_id) == _JAN_30


class TestTheDowngrade:
    """A typed day, which the code below cannot hold, and the bill due on it."""

    @pytest.mark.parametrize("typed, payday, others", [
        (_FEB_4, _JAN_30, [(2, _FEB_13, _FEB_13), (3, date(2026, 2, 27), date(2026, 2, 27))]),
        # In the last recorded paycheck, which its bill shows covers it.
        (_MAY_13, _MAY_8, []),
    ])
    def test_a_typed_day(self, seed_user, kind, typed, payday, others):
        """The bill keeps the day it is due, answers the payday, and no other is touched."""
        bill = recurring_item(seed_user, kind, EVERY_PERIOD, DueOn(typed), "100.00")
        rule_id = bill.recurrence_rule.id
        assert _dates(bill) == [(1, typed, typed), *others]

        _run(_MIGRATION.downgrade)

        assert _start_of(rule_id) == payday
        assert _dates(bill) == [(1, payday, typed), *others]

        _run(_MIGRATION.upgrade)

        assert _start_of(rule_id) == payday
        assert _dates(bill) == [(1, payday, typed), *others]
