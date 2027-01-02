"""What NEITHER half of a loan's payments holds: a hidden payment, another scenario's, a plain row.

:func:`app.services.loan_loaders.settled_payments` and
:meth:`app.services.balance_at.Unpaid.transfers_into` are the SETTLED and
UNPAID halves of the payments into a loan, and ``test_the_two_halves.py``
grades that every payment it holds lands in exactly one.  These three cases
grade the other claim, that a row which is not this scenario's live payment
reaches neither half.  They were graded through the loan's priced payment list
(``loan_payment_service.get_payment_history``, in
``test_loan_payment_service/test_the_payment_history.py``) until
task#3388 deleted the list (ruling R-R93), and they ask the partition directly
since: it is the producer every surviving reader -- the fold's event stream
and the escrow forward-only guard -- reaches.
"""

from decimal import Decimal

from app import ref_cache
from app.enums import TxnTypeEnum
from app.extensions import db
from app.models.scenario import Scenario
from app.services import transfer_service
from tests._test_helpers import (
    create_transfer,
    installment_day,
    one_off_row_of,
)

from ._helpers import _PERIOD, _halves, _loan


class TestWhatNeitherHalfHolds:
    """A row that is not this scenario's live payment into the loan is in neither half."""

    def test_a_hidden_payment_is_in_neither_half(self, app, seed_user, seed_periods):
        """An unpaid payment its item's archive hid is in neither half.

        The two halves read the one relation ``budget.transfers``, each
        through its own ``Transfer.is_deleted`` filter, and this grades the PLAN half's
        (``transfer_legs/_records.py``).  The settled half's is graded on a ``$0.00``
        close by ``test_the_two_halves.py``'s
        ``test_a_soft_deleted_zero_dollar_close_is_in_neither_half``.  A paid payment its
        owner deletes is gone from the relation.

        The payment is asserted in its own half FIRST, so an empty answer
        after the hide is the filter and not a fixture that built nothing.
        """
        with app.app_context():
            loan = _loan(seed_user)
            checking = seed_user["account"]
            scenario_id = seed_user["scenario"].id
            period = seed_periods[_PERIOD]
            transfer = create_transfer(
                seed_user, checking, loan, period,
                Decimal("1500.00"),
                due_date=installment_day(loan, period),
            )
            db.session.commit()
            assert _halves(loan, scenario_id) == ([], [transfer.id]), (
                "the payment must be in its half for its hide to grade"
            )

            transfer_service.hide_transfer(transfer.id, seed_user["user"].id)
            db.session.commit()

            assert _halves(loan, scenario_id) == ([], [])

    def test_another_scenarios_payment_is_in_neither_half(
        self, app, seed_user, seed_periods,
    ):
        """The partition is scoped to its scenario: another one's sees nothing.

        The baseline's partition holds the payment first, so the empty answer
        for the other scenario is the scenario filter and not a fixture that
        built nothing.
        """
        with app.app_context():
            loan = _loan(seed_user)
            transfer = create_transfer(
                seed_user, seed_user["account"], loan,
                seed_periods[_PERIOD], Decimal("1500.00"),
                due_date=installment_day(loan, seed_periods[_PERIOD]),
            )
            other_scenario = Scenario(
                user_id=seed_user["user"].id,
                name="What-If",
                is_baseline=False,
            )
            db.session.add(other_scenario)
            db.session.commit()

            assert _halves(loan, seed_user["scenario"].id) == ([], [transfer.id])
            assert _halves(loan, other_scenario.id) == ([], [])

    def test_a_plain_row_on_the_loan_account_is_no_payment(
        self, app, seed_user, seed_periods,
    ):
        """An income row on the loan account that no transfer made is in neither half.

        The partition reads transfers into the loan (``budget.transfers``) and
        no transaction row, so a row on the loan account is not a payment.
        """
        with app.app_context():
            loan = _loan(seed_user)
            one_off_row_of(
                seed_periods[_PERIOD],
                name="Manual Income",
                amount=Decimal("500.00"),
                user_id=seed_user["user"].id,
                account_id=loan.id,
                scenario_id=seed_user["scenario"].id,
                transaction_type_id=ref_cache.txn_type_id(TxnTypeEnum.INCOME),
            )
            db.session.commit()

            assert _halves(loan, seed_user["scenario"].id) == ([], [])
