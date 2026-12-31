"""The bill paid in parts that several test files read: Electric, ``$120.00``, due Jan 16.

``$70.00`` of it is paid on Jan 17 and ``$50.00`` is left, read on Jan 20 (step#6239).  The
calendar is ``seed_periods``': paydays Jan 2, Jan 16, Jan 30 and fortnightly on.
"""

from datetime import date
from decimal import Decimal

from app import ref_cache
from app.extensions import db
from app.services.balance_at import BalanceContext, cash_balance_at
from app.services.cash_ledger import remaining_by_key
from tests._events import paid_in_part, payments_of
from tests._test_helpers import add_txn

JAN_16 = date(2026, 1, 16)
JAN_17 = date(2026, 1, 17)
JAN_20 = date(2026, 1, 20)
JAN_29 = date(2026, 1, 29)

FIFTY = Decimal("50.00")
SEVENTY = Decimal("70.00")


def electric_planned(seed_user, seed_periods):
    """The $120.00 bill due Jan 16, with nothing paid yet, committed."""
    row = add_txn(
        db.session, seed_user, seed_periods[1], "Electric", "120.00", due_date=JAN_16,
    )
    db.session.commit()
    return row


def seventy_paid(row):
    """Pay $70.00 of Electric on Jan 17, committed; Electric again."""
    paid_in_part(row, SEVENTY, on=JAN_17)
    db.session.commit()
    return row


def read_pass(row):
    """A fresh read pass for *row*'s owner."""
    return BalanceContext.build(row.user_id)


def held(row):
    """The payments *row* holds, as ``[(day, amount)]`` in the order they were recorded."""
    return [(one.happened_on, abs(one.amount)) for one in payments_of(row)]


def left_of(row):
    """What is still to come of *row*."""
    return remaining_by_key([row], read_pass(row).amounts())[row.id]


def stands_at(row, status):
    """Whether *row* stands at *status*."""
    return row.status_id == ref_cache.status_id(status)


def paychecks_end(row):
    """What *row*'s account is forecast to hold on Jan 29, the paycheck's last day."""
    return cash_balance_at(row.account, read_pass(row), JAN_29)
