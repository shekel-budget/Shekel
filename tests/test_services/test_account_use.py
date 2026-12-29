"""What uses an account is told apart by kind as well as by number.

:mod:`app.services.account_use` answers which bills and which transfers an account's Archive and
Delete name.  The two are numbered apart, so one number may be a bill's and a transfer's both.  A
test's own tables start far apart so that a mix-up shows, so the case brings them together.
"""

from datetime import date

import pytest
from sqlalchemy import text

from app.extensions import db
from app.models.transaction_template import TransactionTemplate
from app.models.transfer_template import TransferTemplate
from app.services.account_use import bills_using, transfers_using
from app.services.balance_at import BalanceContext
from tests._empty import EMPTY_LIST
from tests._recurring_items import empty_savings, monthly_bill, monthly_transfer

_JAN_16 = date(2026, 1, 16)
_JAN_20 = date(2026, 1, 20)


@pytest.mark.usefixtures("seed_periods")
def test_a_bills_number_names_no_transfer_nor_the_other_way(seed_user):
    """A bill on one savings account and a transfer to another, both of one number."""
    billed = empty_savings(seed_user, "Car fund")
    paid_into = empty_savings(seed_user, "Holiday fund")
    bill = monthly_bill(seed_user, billed, _JAN_20)
    db.session.execute(text(
        "SELECT setval(pg_get_serial_sequence('budget.transfer_templates', 'id'), :next, false)"
    ), {"next": bill.id})
    transfer = monthly_transfer(seed_user, paid_into, _JAN_20)
    assert bill.id == transfer.id, "the case is a number both have"

    ctx = BalanceContext.build(seed_user["user"].id, as_of=_JAN_16)

    def using(account):
        return [
            [(type(item), item.id) for item in asked(account.id, ctx, _JAN_16)]
            for asked in (bills_using, transfers_using)
        ]

    assert using(billed) == [[(TransactionTemplate, bill.id)], EMPTY_LIST]
    assert using(paid_into) == [EMPTY_LIST, [(TransferTemplate, transfer.id)]]
