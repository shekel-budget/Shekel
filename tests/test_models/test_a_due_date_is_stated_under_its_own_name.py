"""
Shekel Budget App -- the day a row states and the day it shows have two names

``DueDatedMixin`` (task#6875 under step#6536).  Every reader asks ``due_date`` and a
writer names ``stated_due_date``.  What is pinned is that nothing can assign the first,
on either table and by any of the three ways a mapped row is written: an edit that read
a day the app worked out and wrote it back would store it as one the owner gave.

And what the second one answers where nobody gave a day.  A page reads it in Python and
a query filters on it in SQL, so each case here asks both.
"""
from datetime import date, timedelta
from decimal import Decimal

import pytest

from app import ref_cache
from app.enums import TxnTypeEnum
from app.extensions import db as _db
from app.models.pay_period import PayPeriod
from app.models.transaction import Transaction
from app.models.transfer import Transfer
from app.services.one_time_transfer import (
    OneTimeTransferToPlace,
    place_one_time_transfer,
)
from app.services.pay_calendar import calendar_for
from tests._test_helpers import (
    capture_sql_statements,
    create_savings_account,
    create_transfer,
    one_off_row_of,
)

_TYPED = date(2026, 1, 9)
_ANOTHER_DAY = date(2026, 1, 12)
_BOTH_TABLES = pytest.mark.parametrize("model", [Transaction, Transfer])


def _savings(seed_user):
    """A savings account for a transfer to go into, flushed."""
    return create_savings_account(
        seed_user, _db.session, "Rainy Day", Decimal("0.00"),
    )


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
        transfer = place_one_time_transfer(
            OneTimeTransferToPlace(
                user_id=seed_user["user"].id,
                from_account_id=seed_user["account"].id,
                to_account_id=_savings(seed_user).id, name="To savings",
                amount=Decimal("100.00"), category_id=None,
            ),
            calendar_for(seed_user["user"].id).period_by_id(seed_periods[0].id),
            scenario_id=seed_user["scenario"].id, due_date=_TYPED,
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


def _shown(row):
    """The day *row* shows, once Python and PostgreSQL are seen to agree on it."""
    _db.session.commit()
    model = type(row)
    in_sql = _db.session.query(model.due_date).filter(model.id == row.id).scalar()
    assert row.due_date == in_sql, (row.due_date, in_sql)
    return in_sql


@_BOTH_TABLES
class TestTheDayShown:
    """What a reader gets from ``due_date``, from the row and from a query alike."""

    def test_a_day_given_is_the_one_shown(self, rows, model):
        """Whatever its paycheck and its card say."""
        rows[model].stated_due_date = _ANOTHER_DAY
        rows[model].on_card_from = _ANOTHER_DAY + timedelta(days=1)

        assert _shown(rows[model]) == _ANOTHER_DAY

    def test_with_none_given_it_is_the_first_day_of_its_paycheck(
        self, rows, seed_periods, model,
    ):
        """And goes with it to another."""
        rows[model].stated_due_date = None
        assert _shown(rows[model]) == seed_periods[0].start_date

        rows[model].pay_period_id = seed_periods[1].id
        assert _shown(rows[model]) == seed_periods[1].start_date

    @pytest.mark.parametrize("days, shown", [(-7, 0), (0, 0), (3, 3)])
    def test_on_a_card_it_is_the_day_it_came_on_where_that_is_later(
        self, rows, seed_periods, model, days, shown,
    ):
        """Added a week before its paycheck began, on the day, and three days in."""
        payday = seed_periods[0].start_date
        rows[model].stated_due_date = None
        rows[model].on_card_from = payday + timedelta(days=days)

        assert _shown(rows[model]) == payday + timedelta(days=shown)

    def test_a_query_that_joins_the_paychecks_reads_each_rows_own(
        self, rows, seed_periods, model,
    ):
        """Asked beside every paycheck there is, the row still shows its own payday."""
        rows[model].stated_due_date = None
        _db.session.commit()

        shown = _db.session.query(model.due_date).join(
            PayPeriod, PayPeriod.user_id == model.user_id,
        ).filter(model.id == rows[model].id).all()

        assert len(shown) >= len(seed_periods) > 1
        assert set(shown) == {(seed_periods[0].start_date,)}


def test_a_transfer_naming_no_definition_and_given_no_day_shows_none(
    app, seed_user, seed_periods,
):
    """Its loan reads that as its own monthly day, which no paycheck answers."""
    with app.app_context():
        transfer = create_transfer(
            seed_user, seed_user["account"], _savings(seed_user), seed_periods[0],
        )

        assert _shown(transfer) is None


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

    _db.session.flush()

    assert row.payday == seed_periods[1].start_date


def test_a_row_not_saved_yet_has_the_payday_of_the_paycheck_it_names(
    app, seed_user, seed_periods,
):
    """A door asks what a row it is about to add would show."""
    with app.app_context():
        row = Transaction(
            user_id=seed_user["user"].id, pay_period_id=seed_periods[1].id,
        )

        assert row.payday == seed_periods[1].start_date


@_BOTH_TABLES
def test_the_day_shown_costs_no_statement_of_its_own(rows, seed_periods, model):
    """It comes with the row, so a page of undated rows asks for none of their paychecks."""
    rows[model].stated_due_date = None
    _db.session.commit()
    row_id = rows[model].id
    _db.session.expunge_all()
    row = _db.session.get(model, row_id)

    shown, statements = capture_sql_statements(lambda: row.due_date)

    assert (shown, statements) == (seed_periods[0].start_date, [])
