"""A refund that came before its paycheck is received by matching its bank line on the page.

step#7648, task#7779.  ``tests/_tax_returns.py``'s filer: 2026's federal return gives $130.06 back,
planned for 2027-03-15, and the bank shows $125.00 on February 24, today.  Which lines are offered
the row is ``test_statement_match/test_a_refund_off_its_paycheck.py``'s.
"""

from datetime import date
from decimal import Decimal

import pytest

from app import ref_cache
from app.enums import StatusEnum
from app.extensions import db
from app.models.tax_return_estimate import TaxReturnEstimate
from app.models.transaction import Transaction
from app.services.balance_at import BalanceContext, cash_balance_at
from tests._events import payment_of
from tests._statement_forms import choosing, pressing, reconcile_form_fields
from tests._tax_returns import (
    FEDERAL,
    FEDERAL_2026,
    REFUND_CAME,
    REFUND_DAY,
    refund_line,
    row_of,
    tax_return_item,
    years_of_pay,
)
from tests._test_helpers import freeze_today
from tests._the_only import the_only
from tests.test_routes._reconcile_page import press_apply, priced_pane, reconcile_page, row_tokens


@pytest.fixture(name="refund")
def _refund(monkeypatch, seed_user):
    """2026's federal refund, planned for March 15; today is the day it comes."""
    freeze_today(monkeypatch, REFUND_DAY)
    years_of_pay(seed_user, saved=60)
    return row_of(tax_return_item(seed_user, FEDERAL, date(2027, 3, 15)))


def _checking_on(owner, day):
    """What checking holds on *day*, on a fresh read pass."""
    db.session.expire_all()
    return cash_balance_at(owner["account"], BalanceContext.build(owner["user"].id), day)


def test_matched_on_the_page_it_is_received_once(seed_user, refund, auth_client):
    """The bank's $125.00 on February 24, the estimate kept beside it, and no second deposit.

    Every balance from March 15 on had $130.06 of it, and has $125.00.
    """
    line = refund_line(seed_user)
    before = _checking_on(seed_user, date(2027, 6, 30))
    page = reconcile_page(auth_client, seed_user)
    token = the_only(row_tokens(priced_pane(auth_client, seed_user, line), line.id))
    pane = priced_pane(auth_client, seed_user, line, rows=[token])

    fields = choosing(reconcile_form_fields(page), f"rows-{line.id}", token)
    fields = choosing(fields, f"consent-{line.id}", "-5.06")
    answer = press_apply(
        auth_client, seed_user, pressing(fields, line.id, "match"), page, pane,
    )
    assert answer.status_code == 200

    db.session.expire_all()
    row = db.session.get(Transaction, refund.id)
    paid = payment_of(row)
    assert row.status_id == ref_cache.status_id(StatusEnum.RECEIVED)
    assert (paid.amount, paid.side.bank_day.day) == (REFUND_CAME, REFUND_DAY)
    assert db.session.query(TaxReturnEstimate.refund).scalar() == FEDERAL_2026
    assert _checking_on(seed_user, date(2027, 6, 30)) == before - Decimal("5.06")
