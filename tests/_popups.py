"""A bill's popup as the page draws it, and what a press of it left recorded (step#5160)."""

from datetime import date
from decimal import Decimal

from flask.testing import FlaskClient

from app.extensions import db
from app.models.transaction import Transaction
from app.utils.balance_predicates import settled_status_ids
from tests._events import payment_of


def bills_popup(client: FlaskClient, row: Transaction) -> str:
    """*row*'s popup, for :func:`tests._form_controls.press` to press."""
    drawn = client.get(f"/transactions/{row.id}/full-edit")
    assert drawn.status_code == 200
    return drawn.get_data(as_text=True)


def recorded(row_id: int) -> tuple[int, Decimal | None, int | None, date | None]:
    """``(status, amount paid, account it moved through, day it happened)`` of a bill.

    A bill set back to open keeps its payment, on the account it would next leave, and
    nothing has moved: it answers no amount and no day, and fails if the payment kept one.
    """
    db.session.expire_all()
    row = db.session.get(Transaction, row_id)
    payment = payment_of(row)
    if payment is None:
        return row.status_id, None, None, None
    if row.status_id not in settled_status_ids():
        assert payment.side.bank_day is None, f"open, and its payment has a day: {payment}"
        return row.status_id, None, payment.side.account_id, None
    return row.status_id, payment.amount, payment.side.account_id, payment.happened_on
