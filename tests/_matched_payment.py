"""
Shekel Budget App -- test helper: a matched payment a Projected row still holds.

A row Paid on checking and matched to its bank line, then set back to
Projected, kept its payment un-dated and the match naming it (ruling
R-BAL61) until step#6229, whose undo removes the payment; a database can hold
such rows until task#6500 deletes what reads them.  A Credit press then puts that
payment on the card, which takes it out of the match (ruling R-CC46), so the press must name the line first
(ruling R-CC127), the popover names it beside Credit (task#3056),
and the C key and the palette open the popover there rather than press
(ruling#3112, task#3114).  The one spelling of that state for the three
suites that grade it.
"""

from __future__ import annotations

from datetime import timedelta

from app.enums import SettledDayBasisEnum
from app.extensions import db
from app.services import transaction_service
from app.services.settle_day import SettleDay
from app.services.statement_match import accept_match, matched_subjects
from tests._cards import add_card
from tests._test_helpers import leave_a_kept_payment

# Pylint: ``shekel-private-module-import`` -- the one way a test stages a bank
# line, a scope and an accepted act as the app does (``test_statement_reconcile``'s).
# pylint: disable=shekel-private-module-import
from tests.test_services.test_statement_match._builders import (
    a_bank_line,
    a_scope,
    a_submission,
    a_transaction,
    an_import,
)


def matched_and_reverted(seed_user, *, card=True):
    """$120 Hotel Paid on checking, matched to its HOTEL -$120.00 line, its payment then kept.

    Paid the day after the seeded paycheck opens, the bank line posted that
    day, the match accepted on checking's screen, then left as a revert left
    it (``leave_a_kept_payment``): the row is Projected, its $120.00 payment
    un-dated on checking, and the match still names it.  Committed.

    Args:
        seed_user: The ``seed_user`` fixture dict.
        card: Whether the owner has a card (a Visa, added first).

    Returns:
        The row, its bank line, and the Visa (``None`` without *card*).
    """
    visa = add_card(seed_user) if card else None
    bank_day = seed_user["bootstrap_period"].start_date + timedelta(days=1)
    txn = a_transaction(seed_user, name="Hotel", amount="120.00")
    db.session.commit()
    transaction_service.settle_transaction(
        txn, settle_day=SettleDay(day=bank_day, basis=SettledDayBasisEnum.ENTERED),
    )
    db.session.commit()
    line = a_bank_line(
        seed_user, an_import(seed_user), amount="-120.00",
        posted_on=bank_day, description="HOTEL",
    )
    db.session.commit()
    scope = a_scope(seed_user)
    accept_match(a_submission(scope, lines=[line], transactions=[txn]), scope)
    db.session.commit()
    leave_a_kept_payment(txn)
    db.session.commit()
    assert matched_subjects(seed_user["account"].id).lines == {line.id}, (
        "precondition: matched on checking"
    )
    return txn, line, visa
