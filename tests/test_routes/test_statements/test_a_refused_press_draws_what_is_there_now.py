"""A press that is refused draws the page from the books as they are after it.

The refusal rolls the press back, and with it goes the lock that kept the owner's
other tabs out, so a bill can be paid between the page's first read and the answer
(a Decision on step#6233).  Drawn from the first read, the answer would still offer
that bill to a bank line as unpaid.
"""

import pytest
from sqlalchemy.exc import OperationalError

from app import ref_cache
from app.enums import TxnTypeEnum
from app.exceptions import ValidationError
from app.extensions import db
from app.models.statement_import import BankStatementLine
from app.routes.accounts import statement_reconcile
from app.services.statement_match import Verb
from tests._events import paid
from tests._test_helpers import one_off_row_of
from tests.test_routes._statement_upload import upload_statement

from ._helpers import _payload


@pytest.mark.parametrize("refusal", [
    ValidationError("The whole pass was refused."),
    OperationalError("statement", {}, Exception("the database went away")),
], ids=["refused", "database-error"])
def test_a_bill_paid_meanwhile_is_not_offered_as_unpaid(
    auth_client, seed_user, seed_periods, monkeypatch, refusal,
):
    """The other tab pays Power while this press is in flight, and this press is refused.

    The service call is replaced by the other tab's commit and the refusal, since no act
    refuses a whole pass today.  The page answering offers Power as money already paid.
    """
    account_id = seed_user["account"].id
    upload_statement(auth_client, account_id, _payload())
    line = db.session.query(BankStatementLine).filter(BankStatementLine.amount < 0).one()
    power = one_off_row_of(
        seed_periods[0], name="Power", amount=str(-line.amount),
        user_id=seed_user["user"].id, account_id=account_id,
        scenario_id=seed_user["scenario"].id,
        transaction_type_id=ref_cache.txn_type_id(TxnTypeEnum.EXPENSE),
    )
    db.session.commit()
    drawn = []
    real = statement_reconcile.reconcile_page

    def _drawn(scope, *args, **kwargs):
        """Keep what each drawing of the page offers of Power."""
        drawn.append([
            row.is_settled for row in scope.candidates.rows if row.name == "Power"
        ])
        return real(scope, *args, **kwargs)

    def _paid_elsewhere(*_args, **_kwargs):
        paid(db.session.get(type(power), power.id))
        db.session.commit()
        raise refusal

    monkeypatch.setattr(statement_reconcile, "reconcile_page", _drawn)
    monkeypatch.setattr(statement_reconcile, "apply_reviewed", _paid_elsewhere)

    response = auth_client.post(
        f"/accounts/{account_id}/statements/reconcile",
        data={"ok": str(line.id), f"verb-{line.id}": Verb.SKIP.value},
    )

    assert response.status_code == 400
    assert drawn == [[True]]
