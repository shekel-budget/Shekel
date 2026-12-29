"""The helpers and constants every part of this package shares: the module-level helpers of
``tests/test_services/test_loan_settled_legs.py``, moved verbatim by ``tools/split``.
"""

from datetime import date
from decimal import Decimal

from app.extensions import db
from app.models.scenario import Scenario
from app.services import loan_loaders
from app.services.balance_at import unpaid
from tests._test_helpers import create_loan_account, LoanSpec, read_pass


#: The loan's origination and contractual due day.
_ORIGINATION = date(2026, 2, 1)


_PAYMENT_DAY = 1


#: The installment every payment below satisfies, and the period holding it
#: (``seed_periods[4]`` runs 2026-02-27 .. 03-12).
_DUE = date(2026, 3, 1)


_PERIOD = 4


#: The day a close or a movement is stated on, four days after the installment.
_CLOSED_ON = date(2026, 3, 5)


def _loan(seed_user):
    """A $100,000.00 loan at 6% from 2026-02-01, due on the 1st."""
    loan = create_loan_account(
        seed_user, db.session,
        LoanSpec(
            name="Settled Leg Loan", principal=Decimal("100000.00"), rate=Decimal("0.06000"),
            term=360, origination_date=_ORIGINATION, payment_day=_PAYMENT_DAY,
        ),
    )
    db.session.commit()
    return loan


def _halves(loan, scenario_id):
    """Return ``(settled, projected)``: the transfer ids in each half of *loan*'s payments."""
    return (
        [
            payment.leg.transfer.id
            for payment in loan_loaders.settled_payments(loan.id, scenario_id)
        ],
        [
            side.plan.transfer.id for side in unpaid(read_pass(
                loan, db.session.get_one(Scenario, scenario_id), _CLOSED_ON,
            )).transfers_into(loan.id)
        ],
    )
