"""A press that is refused is answered from the books as they are after it.

The refusal rolls the press back, and with it goes the lock that kept the owner's
other tabs out, so a bill can be paid between the page's first read and the answer
(a Decision on step#6233).  Drawn from the first read, the answer would still offer
that bill to a bank line as unpaid.
"""

import pytest
from sqlalchemy.exc import OperationalError

from app.exceptions import ValidationError
from app.extensions import db
from app.models.statement_import import BankStatementLine
from app.models.transaction import Transaction
from app.routes.accounts import statement_reconcile
from app.services.statement_match import Verb
from tests._events import paid
from tests._plans import a_plan
from tests.test_routes._bank_page import BankPage
from tests.test_routes._statement_upload import upload_statement

from ._helpers import _ENTRIES, _payload


@pytest.mark.parametrize("refusal", [
    ValidationError("The whole pass was refused."),
    OperationalError("statement", {}, Exception("the database went away")),
], ids=["refused", "database-error"])
def test_a_bill_paid_meanwhile_is_not_offered_as_unpaid(
    auth_client, seed_user, monkeypatch, refusal,
):
    """The other tab pays Power while this press is in flight, and this press is refused.

    The service call is replaced by the other tab's commit and the refusal, since no act
    refuses a whole press today.  The line answering offers Power as money already paid.
    """
    account, posted = seed_user["account"], seed_user["bootstrap_period"].start_date
    upload_statement(auth_client, account.id, _payload(entries=[
        (posted, *_ENTRIES[0][1:]),
    ]))
    line = db.session.query(BankStatementLine).one()
    power_id = a_plan(seed_user, "Power", str(-line.amount)).id
    db.session.commit()
    page = BankPage.opened(auth_client, account)
    assert "your Power, not marked paid yet" in page.row(line.id)

    def _paid_elsewhere(*_args, **_kwargs):
        """The other tab's press, whose commit lands while this one is refused."""
        paid(db.session.get(Transaction, power_id), on=posted)
        db.session.commit()
        raise refusal

    monkeypatch.setattr(statement_reconcile, "apply_reviewed", _paid_elsewhere)

    answer = BankPage.answering(auth_client, auth_client.post(
        f"/accounts/{account.id}/statements/reconcile",
        data={f"act-{line.id}": Verb.SKIP.value}, headers={"HX-Request": "true"},
    ))

    assert answer.status == 400
    assert "your Power" in answer.row(line.id)
    assert "not marked paid yet" not in answer.row(line.id)
