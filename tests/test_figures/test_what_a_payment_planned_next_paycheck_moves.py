"""What step#6682's module says a card payment planned for the next paycheck says on its page.

Graded as the runner asks it (:mod:`tests.figures.expect`), on made-up payments of 100.00: 300.00
owed is typed for the card on the fourth payday, and 2,000.00 for checking.
"""

import json
from datetime import timedelta
from decimal import Decimal

import pytest

from app.extensions import db
from app.models.ref import AccountType
from app.services import account_service, cash_anchor_service, transfer_service
from tests._test_helpers import create_account_of_type, create_transfer
from tests.test_figures._expecting import MODULES, expect

_ASKS = MODULES / "a_payment_planned_next_paycheck_asks_about_the_balance.py"

#: The payment and its amount box, as the page of an unpaid payment says them.
_PLAIN = "100.00, 100.00"
#: What each account holds by the balances typed on the fourth payday.
_TYPED = {"card": Decimal("-300.00"), "checking": Decimal("2000.00")}


@pytest.fixture(name="accounts")
def _accounts(seed_user, seed_periods_today):
    """The card and checking, both typed on the fourth payday, and two accounts opened that day.

    The records of those two start with their only balance, so no payment can be inside it.
    """
    read_on = seed_periods_today[3].start_date

    def opened_that_day(kind, name, holds):
        return account_service.create_account(account_service.AccountSpec(
            user_id=seed_user["user"].id, name=name, anchor_balance=Decimal(holds),
            observed_on=read_on, account_type_id=db.session.query(AccountType).filter_by(
                name=kind, user_id=None).one().id,
        ))

    accounts = {
        "checking": seed_user["account"],
        "card": create_account_of_type(
            seed_user, db.session, "Credit Card", "Visa", anchor_balance=Decimal("0.00"),
            observed_on=seed_periods_today[0].start_date,
        ),
        "savings": opened_that_day("Savings", "Opened that day", "100.00"),
        "new card": opened_that_day("Credit Card", "Opened that day too", "-50.00"),
    }
    db.session.commit()
    for name, holds in _TYPED.items():
        cash_anchor_service.apply_anchor_true_up(
            account=accounts[name], new_balance=holds, observed_on=read_on)
    return accounts


def test_it_asks_about_both_balances(seed_user, seed_periods_today, accounts, tmp_path):
    """Planned from the day after the 300.00's to the next paycheck's end: the page says both.

    Paid from the savings opened that day, it says the 300.00 alone.  What stays: one planned by
    the 300.00's own day, which asked already; one for the payday after that paycheck; one paid;
    one into checking, which is no card; and one into the card opened that day.
    """
    paydays = [period.start_date for period in seed_periods_today]
    last_day = paydays[5] - timedelta(days=1)

    def page_of(planned_for, filed, *, into="card", paid_from="checking", is_paid=False):
        """The page of 100.00 planned for *planned_for*, in the paycheck *filed*."""
        xfer = create_transfer(
            seed_user, accounts[paid_from], accounts[into], seed_periods_today[filed],
            Decimal("100.00"), due_date=planned_for,
        )
        db.session.commit()
        if is_paid:
            transfer_service.settle_transfer(xfer.id, xfer.user_id)
            db.session.commit()
        return f"page/transfers/transfer-{xfer.id}/full-edit"

    moves = {
        page_of(paydays[3] + timedelta(days=1), 3): f"{_PLAIN}, 300.00, 2000.00",
        page_of(last_day, 4): f"{_PLAIN}, 300.00, 2000.00",
        page_of(last_day, 4, paid_from="savings"): f"{_PLAIN}, 300.00",
    }
    kept = {
        page_of(paydays[3], 2): f"{_PLAIN}, 300.00, 2000.00",
        page_of(paydays[5], 5): _PLAIN,
        page_of(last_day, 1, is_paid=True): f"{_PLAIN}, 100.00",
        page_of(last_day, 4, into="checking", paid_from="savings"): _PLAIN,
        page_of(last_day, 4, into="new card"): _PLAIN,
        "balance/1/x": "610.00",
    }

    done, written = expect(
        tmp_path, _ASKS.read_text(encoding="utf-8"), {**kept, **dict.fromkeys(moves, _PLAIN)},
    )

    assert done.returncode == 0, done.stderr
    assert json.loads(written.read_text(encoding="utf-8")) == {**kept, **moves}
