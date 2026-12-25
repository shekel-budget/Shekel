"""
Shekel Budget App -- the day a row states and the day it shows have two names

``DueDatedMixin`` (task#6875 under step#6536).  Every reader asks ``due_date`` and a
writer names ``stated_due_date``.  What is pinned is that nothing can assign the first,
on either table and by any of the three ways a mapped row is written: an edit that read
a day the app worked out and wrote it back would store it as one the owner gave.
"""
from datetime import date
from decimal import Decimal

import pytest

from app import ref_cache
from app.enums import TxnTypeEnum
from app.extensions import db as _db
from app.models.transaction import Transaction
from app.models.transfer import Transfer
from tests._test_helpers import (
    create_savings_account,
    create_transfer,
    one_off_row_of,
)

_TYPED = date(2026, 1, 9)
_ANOTHER_DAY = date(2026, 1, 12)
_BOTH_TABLES = pytest.mark.parametrize("model", [Transaction, Transfer])


@pytest.fixture(name="rows")
def _rows(app, db, seed_user, seed_periods):
    """A bill and a transfer in the first paycheck, each due on a day typed on it."""
    with app.app_context():
        bill = one_off_row_of(
            seed_periods[0], name="Tires", amount=Decimal("100.00"),
            user_id=seed_user["user"].id, account_id=seed_user["account"].id,
            scenario_id=seed_user["scenario"].id,
            transaction_type_id=ref_cache.txn_type_id(TxnTypeEnum.EXPENSE),
            category_id=seed_user["categories"]["Rent"].id, due_date=_TYPED,
        )
        savings = create_savings_account(
            seed_user, db.session, "Rainy Day", Decimal("0.00"),
        )
        transfer = create_transfer(
            seed_user, seed_user["account"], savings, seed_periods[0],
            due_date=_TYPED,
        )
        db.session.commit()
        yield {Transaction: bill, Transfer: transfer}


@_BOTH_TABLES
class TestNothingAssignsTheDayShown:
    """Assigning ``due_date`` raises, whichever way it is reached."""

    def test_an_assignment_raises_and_changes_nothing(self, rows, model):
        """The row still states the day it was given."""
        with pytest.raises(AttributeError):
            rows[model].due_date = _ANOTHER_DAY

        assert rows[model].stated_due_date == _TYPED

    def test_a_write_by_field_name_raises(self, rows, model):
        """The recurrence engine and the edit card write a field held in a variable."""
        field = "due_date"
        with pytest.raises(AttributeError):
            setattr(rows[model], field, _ANOTHER_DAY)

    def test_the_constructor_raises(self, rows, model):
        """A new row is dated by the name it states the day under."""
        del rows
        with pytest.raises(AttributeError):
            model(due_date=_TYPED)


@_BOTH_TABLES
class TestTheDayShown:
    """What a reader gets from ``due_date``."""

    def test_a_stated_day_is_the_one_shown(self, rows, model):
        """A day typed is read back as typed."""
        rows[model].stated_due_date = _ANOTHER_DAY

        assert rows[model].due_date == _ANOTHER_DAY

    def test_a_query_filters_on_it(self, rows, model):
        """The class-level name keys a query as the column did."""
        found = _db.session.query(model).filter(model.due_date == _TYPED).all()

        assert found == [rows[model]]


@_BOTH_TABLES
def test_the_payday_follows_a_move_before_it_is_saved(rows, seed_periods, model):
    """A door that writes the paycheck then asks its first day gets the new one's.

    ``pay_period`` goes on naming the old paycheck until the row is reloaded, so it is
    read first here, as the page that drew the card reads it.
    """
    row = rows[model]
    assert row.pay_period.start_date == seed_periods[0].start_date

    row.pay_period_id = seed_periods[1].id

    assert row.payday == seed_periods[1].start_date
