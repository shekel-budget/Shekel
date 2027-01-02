"""
Shekel Budget App -- migration ``d27c9e41b6f0``: a plan says for itself whether a schedule wrote it

task#8006, **ruling#7985**, **ruling#8004**.  What is pinned, each on a test's own clone:

* the UPGRADE gives each row a schedule wrote the day it answers or is due, and none to the
  row money left over waits on or to a one-time item's;
* a day somebody gave is stored once after it, and written back by the DOWNGRADE;
* after it two purchases of one name may share a day and a paycheck, which the downgrade
  refuses and names.

The owner is paid every 14 days from Friday Jan 2 2026 (``seed_periods``).
"""

from datetime import date
from decimal import Decimal

import pytest
import sqlalchemy
from sqlalchemy.exc import IntegrityError

from app.extensions import db
from app.services.one_off import place_row_of
from tests._recurring_items import (
    empty_savings,
    monthly_bill,
    monthly_transfer,
    row_answering,
)
from tests._test_helpers import (
    add_txn,
    constraint_name_from,
    derived_span,
    load_migration_module,
    row_to_place,
    run_migration_callable,
)

_MIGRATION = load_migration_module("d27c9e41b6f0_a_plan_says_who_wrote_it.py")
#: The one after it, whose rule on a plan no schedule wrote stands on the column it adds.
_AFTER_IT = load_migration_module(
    "8c3f5a7e19d4_a_plan_no_schedule_wrote_keeps_its_own_amount.py",
)

_JAN_20 = date(2026, 1, 20)
_JAN_22 = date(2026, 1, 22)
_FEB_20 = date(2026, 2, 20)
_MAR_20 = date(2026, 3, 20)
_APR_20 = date(2026, 4, 20)


def _down():
    """Take the database to the shape the older code reads."""
    run_migration_callable(_AFTER_IT.downgrade, db.session)
    run_migration_callable(_MIGRATION.downgrade, db.session)


def _up():
    """Bring it back to head."""
    run_migration_callable(_MIGRATION.upgrade, db.session)
    run_migration_callable(_AFTER_IT.upgrade, db.session)


def _write(table, row_id, **columns):
    """Write *columns* onto one row past the ORM, as the older code left it."""
    stated = ", ".join(f"{name} = :{name}" for name in columns)
    db.session.execute(
        sqlalchemy.text(f"UPDATE budget.{table} SET {stated} WHERE id = :row_id"),
        {**columns, "row_id": row_id},
    )
    db.session.commit()


def _days(table, row_id):
    """``(occurs_on, due_date, first_due_on)`` of one row, read off the table."""
    return tuple(db.session.execute(sqlalchemy.text(
        f"SELECT occurs_on, due_date, first_due_on FROM budget.{table} WHERE id = :row_id"
    ), {"row_id": row_id}).one())


def _keys():
    """The names of the transactions' two dropped indexes that stand."""
    return set(db.session.execute(sqlalchemy.text(
        "SELECT indexname FROM pg_indexes WHERE schemaname = 'budget' "
        "AND tablename = 'transactions' "
        "AND (indexname LIKE '%\\_occurrence' OR indexname LIKE '%\\_undated')"
    )).scalars())


def _another(row, period, due_date):
    """A second purchase of *row*'s item in *period*, due *due_date* or given no day."""
    second = place_row_of(
        row.template, derived_span(period), row_to_place("50.00", due_date=due_date),
        scenario_id=row.scenario_id,
    )
    db.session.commit()
    return second


class TestTheUpgrade:
    """Which rows a schedule wrote, asked of rows the older code left."""

    @pytest.mark.usefixtures("seed_periods")
    def test_a_schedules_rows_take_a_day_and_a_carrys_takes_none(self, seed_user):
        """A monthly bill from Jan 20, three of its rows as older code wrote them.

        Jan 20's was paid before rows recorded their day, so it is due Jan 20 and answers
        nothing; Feb 20's was moved to be due Feb 27 and still answers Feb 20; Mar 20's is
        made the row Carry Forward leaves money waiting on, `$0.00` of its own; Apr 20's
        was re-priced to `$75.00` by hand and answers no day.
        """
        bill = monthly_bill(seed_user, seed_user["account"], _JAN_20)
        paid, moved, carried, repriced = (
            row_answering(bill, day).id for day in (_JAN_20, _FEB_20, _MAR_20, _APR_20)
        )
        _down()
        legacy = {"place_in_line": None, "first_due_on": None}
        _write("transactions", paid, occurs_on=None, **legacy)
        _write("transactions", moved, due_date=date(2026, 2, 27), **legacy)
        for row_id, figure in ((carried, "0.00"), (repriced, "75.00")):
            _write(
                "transactions", row_id, occurs_on=None, is_override=True,
                amount_source_id=None, estimated_amount=Decimal(figure), **legacy,
            )

        _up()

        assert _days("transactions", paid) == (None, _JAN_20, _JAN_20)
        assert _days("transactions", moved) == (_FEB_20, date(2026, 2, 27), _FEB_20)
        assert _days("transactions", carried) == (None, _MAR_20, None)
        assert _days("transactions", repriced) == (None, _APR_20, _APR_20)

    @pytest.mark.usefixtures("seed_periods")
    def test_a_repeating_transfers_row_takes_the_day_it_is_due(self, seed_user):
        """One hidden with its archived item, answering no day, due Jan 20."""
        saving = monthly_transfer(seed_user, empty_savings(seed_user), _JAN_20)
        hidden = row_answering(saving, _JAN_20).id
        _down()
        _write(
            "transfers", hidden, occurs_on=None, place_in_line=None, first_due_on=None,
            is_deleted=True,
        )

        _up()

        assert _days("transfers", hidden) == (None, _JAN_20, _JAN_20)

    def test_a_row_due_another_day_than_it_answers_stops_it(self, seed_user, seed_periods):
        """A one-time purchase due Jan 22 that answers Jan 20: no writer makes one."""
        gift = add_txn(
            db.session, seed_user, seed_periods[1], "Gift", "50.00", due_date=_JAN_22,
        ).id
        db.session.commit()
        _down()
        _write("transactions", gift, occurs_on=_JAN_20)

        with pytest.raises(RuntimeError, match="1 one-time rows are due another day") as said:
            _up()
        db.session.rollback()

        assert str(gift) in str(said.value)
        assert _days("transactions", gift) == (_JAN_20, _JAN_22, None)


class TestADaySomebodyGave:
    """It is stored once after the upgrade, and twice again below it."""

    def test_it_goes_down_and_up_and_a_row_given_none_holds_none(
        self, seed_user, seed_periods,
    ):
        """One purchase due Jan 20 and one nobody gave a day."""
        given, undated = (
            add_txn(
                db.session, seed_user, seed_periods[1], name, "50.00", due_date=day,
            ).id for name, day in (("Gift", _JAN_20), ("Card", None))
        )
        db.session.commit()
        assert _days("transactions", given) == (None, _JAN_20, None)

        _down()
        assert _days("transactions", given) == (_JAN_20, _JAN_20, None)
        assert _days("transactions", undated) == (None, None, None)

        _up()
        assert _days("transactions", given) == (None, _JAN_20, None)
        assert _days("transactions", undated) == (None, None, None)

    def test_a_row_no_schedule_wrote_answers_no_day_of_one(self, seed_user, seed_periods):
        """The CHECK refuses the second home of a day somebody gave."""
        gift = add_txn(
            db.session, seed_user, seed_periods[1], "Gift", "50.00", due_date=_JAN_20,
        ).id
        db.session.commit()

        with pytest.raises(IntegrityError) as refused:
            _write("transactions", gift, occurs_on=_JAN_20)
        db.session.rollback()

        assert constraint_name_from(refused.value) == (
            "ck_transactions_occurrence_is_a_schedules"
        )


class TestTwoPurchasesOfOneName:
    """Two on a day and two in a paycheck are stored at head, and refused going down."""

    def test_both_rules_come_off_and_go_back_on(self):
        """The two indexes stand below the revision alone."""
        assert _keys() == set()
        _down()
        assert _keys() == {
            "idx_transactions_template_scenario_occurrence",
            "idx_transactions_template_scenario_undated",
        }
        _up()
        assert _keys() == set()

    @pytest.mark.parametrize("due_date", [_JAN_20, None], ids=["one day", "no day"])
    def test_the_downgrade_names_the_two(self, seed_user, seed_periods, due_date):
        """`$50.00` and `$50.00` in one paycheck: both due Jan 20, or neither given a day."""
        first = add_txn(
            db.session, seed_user, seed_periods[1], "Gift", "50.00", due_date=due_date,
        )
        second = _another(first, seed_periods[1], due_date)
        pair = [first.id, second.id]

        with pytest.raises(RuntimeError, match="1 items hold two purchases") as said:
            _down()
        db.session.rollback()

        assert str(pair) in str(said.value)
        assert _keys() == set()
        assert _days("transactions", pair[1]) == (None, due_date, None)
