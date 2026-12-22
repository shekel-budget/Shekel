"""The mark-as-credit workflow: the row on the card and the card's payoff row paying it next
paycheck, leaving checking unaffected now, and its edge cases (a row done or cancelled, an income
row refused).

**Since task#2929 the press writes no payback**: it puts the row on the card
(ruling#2887, ruling#2888), graded in
``tests/test_services/test_credit_puts_the_row_on_the_card.py``, and since task#2933
the card is made with its payoff row, which pays it.  The first
test presses Credit and reads checking to the cent as it read when the press wrote a payback
(ruling#2888).  The edge cases of an OLD Credit row (a press on one, its Undo CC deleting its
payback) went at step#1034, whose migration put every such row on the card (ruling#5552).
"""

from decimal import Decimal

import pytest

from app import ref_cache
from app.enums import StatusEnum
from app.models.ref import Status, TransactionType
from app.models.transfer import Transfer
from app.models.transfer_template import TransferTemplate
from app.services import status_seam, transaction_service
from app.services import balance_at
from app.services.balance_at import BalanceContext
from app.services.cash_ledger import amounts_by_key
from tests._cards import add_card_with_its_payoff
from tests._legacy_credit import live_payback
from tests._test_helpers import one_off_row_of, priced_alone


class TestCreditPaybackBalance:
    """Credit → the card's payoff row pays it next paycheck → checking unaffected now."""

    def test_credit_is_paid_off_next_paycheck_and_zeroes_effective(
        self, app, db, seed_user, seed_periods,
    ):
        """Credit puts the $75.00 on the card, and the card's payoff row pays it next paycheck.

        Named ``test_credit_creates_payback_and_zeroes_effective`` while the
        press wrote a CC Payback row (until task#2929).  The card is
        added on Jan 2, the first payday, with its one payment
        (task#2933): a payoff row each payday paying what the card owes the day
        before.  Dinner Out has no date, so Credit puts it on the card on its
        paycheck's first day, Jan 2 (``credit_day``).  Checking reads as it read
        with the payback (ruling#2888, to the cent):

        * Jan 2's payoff row pays what the card owed at the end of Jan 1, $0.00,
          so period 0 is 1,000.00 - 0.00 = $1,000.00;
        * Jan 16's pays what it owed at the end of Jan 15, the $75.00, so
          period 1 is 1,000.00 - 75.00 = $925.00.
        """
        with app.app_context():
            card = add_card_with_its_payoff(
                seed_user, added_on=seed_periods[0].start_date,
            )
            expense_type = db.session.query(TransactionType).filter_by(name="Expense").one()

            txn = one_off_row_of(
                seed_periods[0],
                name="Dinner Out",
                amount=Decimal("75.00"),
                user_id=seed_periods[0].user_id,
                account_id=seed_user["account"].id,
                scenario_id=seed_user["scenario"].id,
                transaction_type_id=expense_type.id,
                category_id=seed_user["categories"]["Groceries"].id,
            )
            db.session.commit()

            transaction_service.mark_as_credit(txn)
            db.session.commit()

            db.session.refresh(txn)

            # Drawn as Credit, its $75.00 moved on the card and none on checking.
            assert status_seam.drawn_status_id(txn) == ref_cache.status_id(
                StatusEnum.CREDIT,
            )
            assert [(m.account_id, m.amount) for m in txn.entries] == [
                (card.id, Decimal("75.00")),
            ]
            assert live_payback(txn) is None

            # The payoff row pays nothing in period 0 and the $75.00 in period 1.
            ctx = BalanceContext.build(
                seed_user["user"].id, as_of=seed_periods[0].start_date,
            )
            template = db.session.query(TransferTemplate).filter_by(
                to_account_id=card.id,
            ).one()
            payoff = {
                row.pay_period_id: priced_alone(amounts_by_key, row, ctx.amounts())
                for row in db.session.query(Transfer).filter_by(
                    transfer_template_id=template.id,
                )
            }
            assert payoff[seed_periods[0].id] == Decimal("0.00")
            assert payoff[seed_periods[1].id] == Decimal("75.00")

            # Balance: read through the seam (plan step X-g4b), so the fold
            # loads the account's own rows and the payoff row's legs.
            balances = balance_at.cash_balance_map(seed_user["account"], ctx)
            # Period 0: the row is on the card, so checking stays 1000.
            assert balances[seed_periods[0].id] == Decimal("1000.00")
            # Period 1: the payoff row of $75 leaves checking.
            assert balances[seed_periods[1].id] == Decimal("925.00")


# ── Credit Workflow Tests ────────────────────────────────────────────


class TestCreditWorkflowEdgeCases:
    """Edge-case scenarios for the mark-as-credit workflow."""

    def test_mark_as_credit_on_done_transaction(self, app, db, seed_user, seed_periods):
        """Cannot mark a 'done' transaction as credit -- raises ValidationError.

        Only projected transactions can be newly marked as credit. The
        source code raises ValidationError for any non-projected status.
        """
        with app.app_context():
            done = db.session.query(Status).filter_by(name="Paid").one()
            expense_type = db.session.query(TransactionType).filter_by(name="Expense").one()

            txn = one_off_row_of(
                seed_periods[0],
                name="Already Paid",
                amount=Decimal("100.00"),
                user_id=seed_periods[0].user_id,
                account_id=seed_user["account"].id,
                scenario_id=seed_user["scenario"].id,
                transaction_type_id=expense_type.id,
                category_id=seed_user["categories"]["Groceries"].id,
            )
            txn.status_id = done.id
            db.session.commit()

            from app.exceptions import ValidationError as ShekelValidationError
            with pytest.raises(ShekelValidationError, match="Cannot mark a 'Paid' transaction"):
                transaction_service.mark_as_credit(txn)

    def test_mark_as_credit_on_cancelled_transaction(self, app, db, seed_user, seed_periods):
        """Cannot mark a 'Cancelled' transaction as credit -- raises ValidationError.

        Cancelled transactions should not generate payback entries.
        """
        with app.app_context():
            cancelled = db.session.query(Status).filter_by(name="Cancelled").one()
            expense_type = db.session.query(TransactionType).filter_by(name="Expense").one()

            txn = one_off_row_of(
                seed_periods[0],
                name="Cancelled Order",
                amount=Decimal("60.00"),
                user_id=seed_periods[0].user_id,
                account_id=seed_user["account"].id,
                scenario_id=seed_user["scenario"].id,
                transaction_type_id=expense_type.id,
                category_id=seed_user["categories"]["Groceries"].id,
            )
            txn.status_id = cancelled.id
            db.session.commit()

            from app.exceptions import ValidationError as ShekelValidationError
            with pytest.raises(ShekelValidationError, match="Cannot mark a 'Cancelled' transaction"):
                transaction_service.mark_as_credit(txn)

    def test_mark_as_credit_income_raises_validation_error(
        self, app, db, seed_user, seed_periods,
    ):
        """Cannot mark income as credit -- raises ValidationError.

        Marking a paycheck as 'credit' makes no financial sense.
        """
        with app.app_context():
            income_type = db.session.query(TransactionType).filter_by(name="Income").one()

            txn = one_off_row_of(
                seed_periods[0],
                name="Paycheck",
                amount=Decimal("2500.00"),
                user_id=seed_periods[0].user_id,
                account_id=seed_user["account"].id,
                scenario_id=seed_user["scenario"].id,
                transaction_type_id=income_type.id,
                category_id=seed_user["categories"]["Salary"].id,
            )
            db.session.commit()

            from app.exceptions import ValidationError as ShekelValidationError
            with pytest.raises(ShekelValidationError, match="Cannot mark income as credit"):
                transaction_service.mark_as_credit(txn)
