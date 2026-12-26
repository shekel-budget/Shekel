"""
Shekel Budget App -- his No: the card's last typed balance does not have a payment

A payment into a card planned by the end of the paycheck after the card's last typed balance
is asked about before it is marked Paid, or as another amount is typed over it (ruling#7164,
step#6682's decision on Paid, a match and a tick).  A test whose subject is something else says
No here, as he would, and the payment is after the balance, as every figure in it was worked.
"""

from app.extensions import db
from app.services import cash_ledger
from app.services.transfer_service import BalanceAnswer
from tests.test_routes.test_card_repeating_row_moved import _save


def not_in_it(row):
    """What *row*'s popup posts for No, beside whatever else the save says."""
    balance = cash_ledger.governing_anchor(row.to_account_id)
    return {"balance_answer": BalanceAnswer(balance.anchor_id, False).posted}


def says_it_is_not_in(client, row):
    """Save No of *row* by its popup, and nothing else."""
    response = _save(client, row, **not_in_it(row))
    assert response.status_code == 200, response.data[:400]
    db.session.refresh(row)
