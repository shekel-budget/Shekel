"""One day's purchases under a row list in the order they were entered, on every read (step#2289).

``Transaction.entries`` ordered by the day a purchase was made and nothing
after it, so two purchases of one day came back in whatever order the database
read them: the grid's list changed its order from one page load to the next
with no change to the data.

**How the database's order is made to part from the order they were entered.**
The three purchases are written with the HIGHER id first, so a scan of the
table and a scan of ``idx_transaction_entries_txn_id`` both meet them in the
wrong order.  Editing a purchase after the fact would not do it: no index holds
a purchase's description, amount or days, so while its page has room, as a
test's does, the new version stays where an index scan met the old one, and
such a test passes on the broken order.  The fixture then reads the rows by the
day alone, as each loader finds them, and requires the wrong list: a change of
plan that undid the arrangement fails every case here by name.

The names and the third purchase rule out the other orders that would look
right: by name, by id alone, and by the order written.
"""

import re
from datetime import date, timedelta
from decimal import Decimal

import pytest
from sqlalchemy.orm import selectinload

from app.extensions import db
from app.models.transaction import Transaction
from app.models.transaction_entry import TransactionEntry
from app.services.pay_period_locks import movements_held_in
from tests._test_helpers import (
    current_pay_period,
    figure_source_columns,
    generate_row_of,
    make_expense_template,
)

#: The purchase made the day before the other two, entered last of the three.
_DAY_BEFORE_ID = 900_003

#: The two purchases of one day, in the order they were entered.
_FIRST_ID, _SECOND_ID = 900_001, 900_002

#: The one right list: the earlier day, then the shared day in id order.
_IN_ORDER = [_DAY_BEFORE_ID, _FIRST_ID, _SECOND_ID]

#: What the day alone gives on these rows: the shared day in the order written.
_BY_THE_DAY_ALONE = [_DAY_BEFORE_ID, _SECOND_ID, _FIRST_ID]

_NAMES = {_DAY_BEFORE_ID: "Kroger", _FIRST_ID: "Walmart", _SECOND_ID: "Aldi"}

#: A purchase's name in ``grid/_transaction_entries.html``'s display row.
_LISTED_NAME = re.compile(r'<div class="text-truncate me-2 mw-px-100">\s*(.*?)\s*</div>')


def _purchase(row: Transaction, entry_id: int, made_on: date) -> None:
    """Write one ``$10.00`` purchase under *row* with the id it is given.

    Flushed by itself, so the table holds the purchases in the order this is
    called in.
    """
    db.session.add(TransactionEntry(
        **figure_source_columns(),
        id=entry_id, transaction_id=row.id, account_id=row.account_id,
        owner_id=row.user_id, user_id=row.user_id, amount=Decimal("10.00"),
        description=_NAMES[entry_id], purchased_on=made_on,
    ))
    db.session.flush()


@pytest.fixture(name="row_id")
def _row_id(app, seed_user, seed_periods_today) -> int:  # pylint: disable=unused-argument
    """Return an envelope's id in the current paycheck, its purchases written out of order.

    Pylint: ``unused-argument`` -- *seed_periods_today* is asked for the
    paychecks it saves, which the row is filed in.
    """
    with app.app_context():
        period = current_pay_period(seed_user["user"].id)
        row = generate_row_of(
            make_expense_template(
                db.session, seed_user, amount="500.00", name="Weekly Groceries",
                category_key="Groceries", is_envelope=True,
            ),
            period,
        )
        day = period.start_date
        _purchase(row, _SECOND_ID, day)
        _purchase(row, _FIRST_ID, day)
        _purchase(row, _DAY_BEFORE_ID, day - timedelta(days=1))
        db.session.commit()
        for on_the_row in (
            TransactionEntry.transaction_id == row.id,
            TransactionEntry.transaction_id.in_([row.id]),
        ):
            by_the_day_alone = [
                entry_id for (entry_id,) in db.session.query(TransactionEntry.id)
                .filter(on_the_row)
                .order_by(TransactionEntry.purchased_on)
            ]
            assert by_the_day_alone == _BY_THE_DAY_ALONE, (
                "the rows no longer arrive out of order: these cases prove nothing"
            )
        return row.id


def test_a_rows_own_read_lists_one_days_purchases_as_entered(app, row_id):
    """The lazy load, which a purchase's save redraws the list through."""
    with app.app_context():
        row = db.session.get(Transaction, row_id)

        assert [entry.id for entry in row.purchases] == _IN_ORDER


def test_the_eager_load_lists_one_days_purchases_as_entered(app, row_id):
    """``selectinload``, which the grid and every page of many rows loads through."""
    with app.app_context():
        row = (
            db.session.query(Transaction)
            .options(selectinload(Transaction.entries))
            .filter(Transaction.id == row_id)
            .one()
        )

        assert [entry.id for entry in row.purchases] == _IN_ORDER


def test_the_refusal_to_remove_a_paycheck_names_them_as_the_row_lists_them(app, row_id):
    """``movements_held_in``, which the refusal's sentence is written from.

    It named a row's purchases by id alone, so Kroger, bought the day before
    and entered last, came last there and first on the grid.
    """
    with app.app_context():
        held = movements_held_in([db.session.get(Transaction, row_id).pay_period_id])

        assert [movement.description for movement in held] == ["Kroger", "Walmart", "Aldi"]


@pytest.mark.parametrize("path", ["/grid", "/transactions/{row_id}/entries"])
def test_the_screen_lists_one_days_purchases_as_entered(auth_client, row_id, path):
    """The grid's first draw and the list's own refresh name them in one order.

    Kroger the day before, then Walmart and Aldi as they were entered.
    """
    response = auth_client.get(path.format(row_id=row_id))

    assert response.status_code == 200
    listed = _LISTED_NAME.findall(response.get_data(as_text=True))
    assert listed == ["Kroger", "Walmart", "Aldi"]
