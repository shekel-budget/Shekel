"""From the items a reader took off the list of what is unpaid to the rows they are saved as.

The list answers items (:func:`app.services.balance_at.unpaid`); a page that draws a button for
one, or settles it, acts on its row (:func:`app.services.unpaid_rows.unpaid_rows`, step#5219).
"""

from datetime import date
from decimal import Decimal

from sqlalchemy import inspect
from sqlalchemy.orm import joinedload

from app.extensions import db
from app.models.transaction import Transaction
from app.models.transfer import Transfer
from app.services.balance_at import BalanceContext, unpaid
from app.services.unpaid_rows import unpaid_rows
from tests._card_payments import one_off_payment
from tests._card_terms import a_visa
from tests._ledger_rows import a_transaction


def _taken(seed_user):
    """Return what a fresh pass, on a session holding nothing, lists on checking."""
    owner_id, checking_id = seed_user["user"].id, seed_user["account"].id
    db.session.commit()
    db.session.expunge_all()
    return unpaid(BalanceContext.build(owner_id)).on(checking_id)


def test_each_table_s_rows_come_back_once_and_by_id(seed_user, seed_periods):
    """Two bills and a payment, every side handed over twice, last first."""
    card = a_visa(seed_user)
    bills = [
        a_transaction(seed_user, name=name, amount="60.00", period=seed_periods[1]).id
        for name in ("Water", "Electricity")
    ]
    one_off_payment(seed_user, card, seed_periods[1], "100.00", date(2026, 1, 16))
    sides = list(reversed(_taken(seed_user))) * 2

    assert [row.id for row in unpaid_rows(sides, Transaction)] == sorted(bills)
    assert [row.amount for row in unpaid_rows(sides, Transfer)] == [Decimal("100.00")]


def test_what_the_reader_asks_for_is_loaded_with_the_rows(seed_user, seed_periods):
    """The paycheck is off the row until it is asked for: no statement for each row later."""
    a_transaction(seed_user, name="Water", amount="60.00", period=seed_periods[1])
    sides = _taken(seed_user)

    (plain,) = unpaid_rows(sides, Transaction)
    assert "pay_period" in inspect(plain).unloaded

    (loaded,) = unpaid_rows(sides, Transaction, (joinedload(Transaction.pay_period),))
    assert "pay_period" not in inspect(loaded).unloaded
