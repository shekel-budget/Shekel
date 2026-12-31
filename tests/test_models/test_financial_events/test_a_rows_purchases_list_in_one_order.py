"""One day's purchases under a row list in the order they were entered, on every read (step#2289).

A row's purchases were ordered by the day each was made and nothing after it, so two purchases of
one day came back in whatever order the database read them: the grid's list changed its order from
one page load to the next with no change to the data.

**How the database's order is made to part from the order they were entered.**  The three purchases
are written with the HIGHER ids first, so a scan of any of the three tables, and of the index that
finds a row's shares, meets them in the wrong order.  The fixture reads them by the day alone and
requires the wrong list: a change of plan that undid the arrangement fails every case here by name.

The names and the third purchase rule out the other orders that would look right: by name, by id
alone, and by the order written.
"""

import re
from datetime import date, timedelta

import pytest
from sqlalchemy import text
from sqlalchemy.orm import selectinload

from app.extensions import db
from app.models.financial_event import EventShare, FinancialEvent
from app.models.transaction import Transaction
from app.services.money_moved import purchases_of
from app.services.pay_period_locks import movements_held_in
from tests._test_helpers import current_pay_period, generate_row_of, make_expense_template

#: The purchase made the day before the other two, entered last of the three.
_DAY_BEFORE_ID = 900_003

#: The two purchases of one day, in the order they were entered.
_FIRST_ID, _SECOND_ID = 900_001, 900_002

#: The one right list: the earlier day, then the shared day in id order.
_IN_ORDER = [_DAY_BEFORE_ID, _FIRST_ID, _SECOND_ID]

#: What the day alone gives on these rows: the shared day in the order written.
_BY_THE_DAY_ALONE = [_DAY_BEFORE_ID, _SECOND_ID, _FIRST_ID]

_NAMES = {_DAY_BEFORE_ID: "Kroger", _FIRST_ID: "Walmart", _SECOND_ID: "Aldi"}

_PURCHASE = text("""
    WITH made AS (
        INSERT INTO budget.financial_events
               (id, owner_id, recorded_by_id, occurred_on, description)
        VALUES (:id, :owner, :owner, :made_on, :name)
    ), side AS (
        INSERT INTO budget.financial_event_sides (id, event_id, owner_id, account_id)
        VALUES (:id, :id, :owner, :account)
    )
    INSERT INTO budget.financial_event_shares
           (id, event_id, owner_id, transaction_id, amount, is_purchase)
    VALUES (:id, :id, :owner, :plan, 10.00, TRUE)
""")

#: A purchase's name in a companion's list (``grid/_transaction_entries.html``).
_ON_THEIR_PAGE = re.compile(r'<div class="text-break me-2">\s*(.*?)\s*</div>')

#: A purchase's name in the owner's window (``item_window/_purchase_list.html``).
_IN_THE_WINDOW = re.compile(r'<span class="item-window__store">(.*?)<')


def _purchase(row: Transaction, given_id: int, made_on: date) -> None:
    """Write one ``$10.00`` purchase under *row*, its event, side and share with the id given.

    By itself, so each table holds the purchases in the order this is called in.
    """
    db.session.execute(_PURCHASE, {
        "id": given_id, "owner": row.user_id, "account": row.account_id, "plan": row.id,
        "made_on": made_on, "name": _NAMES[given_id],
    })


@pytest.fixture(name="row_id")
def _row_id(request, seed_user) -> int:
    """Return an envelope's id in the current paycheck, its purchases written out of order.

    *seed_periods_today* is asked for the paychecks it saves, which the row is filed in.
    """
    request.getfixturevalue("seed_periods_today")
    period = current_pay_period(seed_user["user"].id)
    row = generate_row_of(
        make_expense_template(
            db.session, seed_user, amount="500.00", name="Weekly Groceries",
            category_key="Groceries", is_envelope=True, companion_visible=True,
        ),
        period,
    )
    _purchase(row, _SECOND_ID, period.start_date)
    _purchase(row, _FIRST_ID, period.start_date)
    _purchase(row, _DAY_BEFORE_ID, period.start_date - timedelta(days=1))
    db.session.commit()
    for on_the_row in (
        EventShare.transaction_id == row.id, EventShare.transaction_id.in_([row.id]),
    ):
        by_the_day_alone = [
            share_id for (share_id,) in db.session.query(EventShare.id)
            .join(FinancialEvent, FinancialEvent.id == EventShare.event_id)
            .filter(on_the_row)
            .order_by(FinancialEvent.occurred_on)
        ]
        assert by_the_day_alone == _BY_THE_DAY_ALONE, (
            "the rows no longer arrive out of order: these cases prove nothing"
        )
    row_id = row.id
    db.session.expunge_all()
    return row_id


def _listed(row: Transaction) -> list[int]:
    """The purchases of *row* as every list of them asks for them."""
    return [share.side.id for share in purchases_of(row)]


def test_a_rows_own_read_lists_one_days_purchases_as_entered(row_id):
    """The lazy load, which a purchase's save redraws the list through."""
    assert _listed(db.session.get(Transaction, row_id)) == _IN_ORDER


def test_the_eager_load_lists_one_days_purchases_as_entered(row_id):
    """``selectinload``, which the grid and every page of many rows loads through."""
    row = (
        db.session.query(Transaction)
        .options(selectinload(Transaction.shares))
        .filter(Transaction.id == row_id)
        .one()
    )

    assert _listed(row) == _IN_ORDER


def test_the_refusal_to_remove_a_paycheck_names_them_as_the_row_lists_them(row_id):
    """``movements_held_in``, which the refusal's sentence is written from.

    It named a row's purchases by id alone, so Kroger, bought the day before and entered last, came
    last there and first on the grid.
    """
    held = movements_held_in([db.session.get(Transaction, row_id).pay_period_id])

    assert [movement.description for movement in held] == ["Kroger", "Walmart", "Aldi"]


@pytest.mark.parametrize("path", ["/companion/", "/transactions/{row_id}/entries?host=tp"])
def test_a_companions_page_lists_one_days_purchases_as_entered(companion_client, row_id, path):
    """Their page's first draw and the list's own refresh name them in one order.

    Kroger the day before, then Walmart and Aldi as they were entered.
    """
    response = companion_client.get(path.format(row_id=row_id))

    assert response.status_code == 200
    listed = _ON_THEIR_PAGE.findall(response.get_data(as_text=True))
    assert listed == ["Kroger", "Walmart", "Aldi"]


def test_the_window_lists_the_newest_first(auth_client, row_id):
    """The same order backwards (step#7758): Aldi entered last, Walmart, then the day before's."""
    response = auth_client.get(f"/transactions/{row_id}/entries")

    assert response.status_code == 200
    listed = _IN_THE_WINDOW.findall(response.get_data(as_text=True))
    assert listed == ["Aldi", "Walmart", "Kroger"]
