"""``fk_transactions_closed_is_settled``: only a settled row says the day it was closed.

``budget.transactions.closed_on`` is the day a plan was closed with no payment: an envelope on its
purchases, a bill at $0.00 (step#6236).  A row its payment closed says none, since the payment
says its own.  The key is asked of rows written around the seam.
"""

from datetime import date, timedelta
from decimal import Decimal
from typing import NamedTuple

import pytest
from sqlalchemy import exc as sa_exc
from sqlalchemy import text

from app import ref_cache
from app.enums import StatusEnum
from app.extensions import db
from app.models.transaction import Transaction
from tests._events import bought, paid, payment_of
from tests._test_helpers import (
    constraint_name_from,
    create_envelope_txn,
    generate_row_of,
    make_expense_template,
)

_KEY = "fk_transactions_closed_is_settled"


class Made(NamedTuple):
    """The ids of one item of each kind, and the day each was paid or closed."""

    bill: int
    envelope: int
    at_nothing: int
    open: int
    day: date


@pytest.fixture(name="made")
def _made(seed_user):
    """A bill paid from Checking, an envelope and a bill closed with no payment, and one open."""
    period = seed_user["bootstrap_period"]
    day = period.start_date + timedelta(days=2)
    bill, nothing, waiting = (
        generate_row_of(
            make_expense_template(
                db.session, seed_user, amount="120.00", name=name, category_key="Rent",
            ),
            period,
        )
        for name in ("Rent", "Gym", "Phone")
    )
    envelope = create_envelope_txn(
        seed_user, db.session, period, "Groceries", Decimal("80.00"),
    )
    bought(envelope, Decimal("48.98"), day)
    paid(bill, on=day)
    paid(envelope, on=day)
    paid(nothing, on=day, amount=Decimal("0.00"))
    db.session.commit()
    return Made(bill.id, envelope.id, nothing.id, waiting.id, day)


def _closed_days():
    """``{row id: the day it says it was closed}``, for each row that says one."""
    return dict(db.session.execute(text(
        "SELECT id, closed_on FROM budget.transactions WHERE closed_on IS NOT NULL"
    )).all())


def _refused(sql, **values):
    """Expect the key to refuse *sql* as it is written."""
    with pytest.raises(sa_exc.IntegrityError) as excinfo:
        db.session.execute(text(sql), values)
    db.session.rollback()
    assert constraint_name_from(excinfo.value) == _KEY


def test_a_closed_day_on_an_open_row_is_refused(made):
    """The Phone bill is Projected."""
    _refused(
        "UPDATE budget.transactions SET closed_on = :day WHERE id = :id",
        day=made.day, id=made.open,
    )


@pytest.mark.parametrize("status", [StatusEnum.PROJECTED, StatusEnum.CANCELLED])
def test_a_closed_row_leaving_paid_with_its_day_is_refused(made, status):
    """The row's side: its status moves and its closed day stays."""
    _refused(
        "UPDATE budget.transactions SET status_id = :status WHERE id = :id",
        status=ref_cache.status_id(status), id=made.envelope,
    )


@pytest.mark.usefixtures("made")
def test_a_status_that_stops_meaning_settled_is_refused():
    """``ref.statuses`` cannot be edited out from under a closed row."""
    _refused(
        "UPDATE ref.statuses SET is_settled = FALSE WHERE id = :id",
        id=ref_cache.status_id(StatusEnum.DONE),
    )


def test_a_paid_bill_says_none_and_is_admitted(made):
    """CONTROL: the payment says its day, so the key asks nothing of the row."""
    assert payment_of(db.session.get(Transaction, made.bill)).happened_on == made.day
    assert _closed_days() == {made.envelope: made.day, made.at_nothing: made.day}
