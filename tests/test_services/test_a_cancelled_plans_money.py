"""Money that moved counts whatever became of its plan (step#6230, ruling#2033).

Checking opens at $1,000.00.  Groceries plans $100.00 this paycheck and holds one $40.00
purchase, so the forecast for the paycheck's last day is ``1,000.00 - 100.00 = $900.00``.
Cancelling Groceries says that no more will be spent: the other $60.00 comes back and the
forecast is ``1,000.00 - 40.00 = $960.00``.  It says nothing about the $40.00.

The app refuses to cancel a plan that holds a purchase, so each case writes the cancel by
hand: the readers must be right with no door's help.
"""

from decimal import Decimal

import pytest

from app.extensions import db
from app.services import balance_at
from app.services.balance_at import BalanceContext
from app.services.statement_match import RowKind
from app.utils.dates import display_today
from tests._events import bought
from tests._test_helpers import (
    cancelled_by_hand,
    create_envelope_txn,
    last_covered_day,
)

# Pylint: ``shekel-private-module-import`` -- the one way a test reads what a statement's
# lines may be matched to (``tests/_matched_payment.py`` imports the builders so too).
# pylint: disable=shekel-private-module-import
from tests.test_services.test_statement_match._builders import a_scope


def _this_paycheck(periods):
    """The one of *periods* today falls in."""
    today = display_today()
    return next(
        period for period in periods
        if period.start_date <= today <= last_covered_day(period)
    )


def _balance(seed_user, day):
    """Checking's balance on *day*, read afresh."""
    return balance_at.balance_at(
        seed_user["account"], BalanceContext.build(seed_user["user"].id), day,
    )


def _purchases_offered(seed_user):
    """The purchases a line of checking's statement may be matched to, by id."""
    return [
        row.row_id for row in a_scope(seed_user).candidates.rows
        if row.kind is RowKind.PURCHASE
    ]


@pytest.mark.parametrize(
    ("at_the_bank", "today_reads"),
    [(True, Decimal("960.00")), (False, Decimal("1000.00"))],
    ids=["the bank took it", "still on its way"],
)
def test_a_cancel_moves_only_what_was_still_expected(
    app, db, seed_user, seed_periods_today, at_the_bank, today_reads,
):  # pylint: disable=unused-argument,redefined-outer-name
    """Today's balance stands, and the forecast gives back the unspent $60.00 alone.

    A purchase the bank has taken is out of today's balance ($960.00); one still on its way
    is not ($1,000.00), and the forecast holds it back.  Both end the paycheck at $900.00
    under an open plan and at $960.00 under a cancelled one.  With the plan's state asked
    of the purchase, the cancel would have read $1,000.00 in all four places.
    """
    paycheck = _this_paycheck(seed_periods_today)
    groceries = create_envelope_txn(
        seed_user, db.session, paycheck, "Groceries", Decimal("100.00"),
    )
    today, last = display_today(), last_covered_day(paycheck)
    purchase = bought(
        groceries, Decimal("40.00"), today, bank_day=today if at_the_bank else None,
    )
    db.session.commit()
    assert _balance(seed_user, today) == today_reads
    assert _balance(seed_user, last) == Decimal("900.00")
    assert _purchases_offered(seed_user) == [purchase.ref]

    cancelled_by_hand(db.session, groceries)

    assert _balance(seed_user, today) == today_reads
    assert _balance(seed_user, last) == Decimal("960.00")
    assert _purchases_offered(seed_user) == [purchase.ref]
