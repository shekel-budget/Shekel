"""Deletion's cascades and restricts, the credit workflow and carry forward at their edges, and the
Numeric(12,2) boundaries.
"""

from decimal import Decimal

import pytest
from sqlalchemy.exc import IntegrityError

from tests._test_helpers import (
    constraint_name_from,
    generate_row_of,
    make_expense_template,
    one_off_row_of,
    resolved_amount,
    settlement_if_settling,
)

from app.extensions import db
from app.models.account import Account
from app.models.category import Category
from app.models.ref import Status, TransactionType
from app.models.transaction import Transaction
from app.models.transfer_template import TransferTemplate
from app.services.balance_at import BalanceContext
from app.services import (
    carry_forward_service,
    credit_workflow,
    status_seam,
    transaction_service,
)
from tests._cards import add_card
from tests._legacy_credit import plant_old_credit

from ._helpers import _make_transaction, _make_savings_account


# ══════════════════════════════════════════════════════════════════════
# 2. Referential Integrity
# ══════════════════════════════════════════════════════════════════════


class TestReferentialIntegrity:
    """Probe FK cascade/restrict behavior on deletion."""

    def test_delete_account_with_transfers_blocked(self, app, auth_client, seed_user, seed_periods):
        """Deactivating an account with active transfer templates is blocked.

        The route checks for active transfer templates referencing the account
        and returns a flash warning instead of proceeding.
        """
        with app.app_context():
            savings = _make_savings_account(seed_user)
            checking = seed_user["account"]
            checking_id = checking.id

            # Create a transfer template referencing both accounts.
            template = TransferTemplate(
                user_id=seed_user["user"].id,
                from_account_id=checking_id,
                to_account_id=savings.id,
                name="Monthly Savings",
                is_active=True,
            )
            db.session.add(template)
            db.session.commit()

            resp = auth_client.post(f"/accounts/{checking_id}/archive")
            # Current behavior: route blocks archiving with a flash warning.
            assert resp.status_code == 302  # Redirect back to list

            # Follow redirect to verify the flash message.
            follow = auth_client.get(resp.headers["Location"])
            assert b"Cannot archive" in follow.data

            # Re-query to verify account is still active.
            acct = db.session.get(Account, checking_id)
            assert acct.is_active is True

    def test_delete_category_with_transactions_blocked(self, app, auth_client, seed_user, seed_periods):
        """DELETE category when transactions reference it -- blocked by route guard.

        The route checks for templates and transactions using the category
        before allowing deletion.
        """
        with app.app_context():
            _make_transaction(seed_user, seed_periods, category_key="Rent")
            db.session.commit()

            rent_cat = seed_user["categories"]["Rent"]
            resp = auth_client.post(f"/categories/{rent_cat.id}/delete")
            # Current behavior: route blocks with flash warning.
            assert resp.status_code == 302

            # Follow redirect to verify the flash message.
            follow = auth_client.get(resp.headers["Location"])
            assert b"in use" in follow.data

            # Category still exists.
            cat = db.session.get(Category, rent_cat.id)
            assert cat is not None

    def test_delete_pay_period_cascades_transactions(self, app, auth_client, seed_user, seed_periods):
        """DELETE period → all transactions silently destroyed (CASCADE).

        Bug: Transaction.pay_period_id has ondelete='CASCADE'.  Deleting a
        period destroys all its transactions without any application-level
        warning.  This documents the cascading data loss.

        Note: Must use raw SQL to bypass ORM relationship handling, and
        must use a non-anchor period (period 2) since the anchor period
        is FK-referenced by the account.
        """
        with app.app_context():
            # Use period index 2 (not the anchor period at index 0).
            txn = _make_transaction(seed_user, seed_periods, period_index=2)
            db.session.commit()
            txn_id = txn.id
            period_id = seed_periods[2].id

            # Use raw SQL to trigger DB-level CASCADE (ORM intercepts otherwise).
            db.session.execute(
                db.text("DELETE FROM budget.pay_periods WHERE id = :pid"),
                {"pid": period_id},
            )
            db.session.commit()

            # Expire cached objects so we get fresh DB state.
            db.session.expire_all()

            # Transaction cascaded away.
            assert db.session.get(Transaction, txn_id) is None

    def test_a_definition_with_a_row_cannot_be_deleted(self, app, auth_client, seed_user, seed_periods):
        """DELETE template under a row -> REFUSED; the row keeps its link.

        ``Transaction.template_id`` was ``ON DELETE SET NULL`` until the
        one-definition cutover (plan step ``balance:X-bi-7d-2``, ruling
        **R-BAL20**): a row survived its definition's deletion as a
        zero-link row.  ``ck_transactions_one_pricing_link`` reads ``= 1``
        and the key is ``RESTRICT`` now, so the same act is refused -- the
        ORM's flush nulls the child's link first and the CHECK refuses
        that, and a raw ``DELETE`` meets the key -- and the row keeps its
        definition.  ``definition_delete`` removes a definition's rows
        BEFORE the definition for exactly this reason.
        """
        with app.app_context():
            # A definition and its own row (the engine's, plan step
            # balance:X-cf-4).
            template = make_expense_template(
                db.session, seed_user, amount="1500.00", name="Rent Template",
            )
            txn = generate_row_of(template, seed_periods[0])
            db.session.commit()
            txn_id, template_id = txn.id, template.id

            db.session.delete(template)
            with pytest.raises(IntegrityError) as exc:
                db.session.commit()
            assert constraint_name_from(exc.value) in {
                "ck_transactions_one_pricing_link", "fk_transactions_template_id",
            }
            db.session.rollback()

            txn = db.session.get(Transaction, txn_id)
            assert txn is not None
            assert txn.template_id == template_id


# ══════════════════════════════════════════════════════════════════════
# 3. Credit Workflow Edge Cases
# ══════════════════════════════════════════════════════════════════════


class TestCreditWorkflowEdgeCases:
    """Probe credit_workflow.py for data loss and nonsensical states."""

    def test_unmark_credit_deletes_done_payback(self, app, auth_client, seed_user, seed_periods):
        """Unmark credit on a transaction whose payback is already marked done.

        Bug: unmark_credit deletes the payback regardless of its status.
        If the payback was already paid (done), this represents real money
        lost from the tracking -- data loss.
        """
        with app.app_context():
            txn = _make_transaction(seed_user, seed_periods, period_index=0)
            db.session.commit()

            # The old Credit shape, a payback in the next period.
            payback = plant_old_credit(txn)
            db.session.commit()
            payback_id = payback.id

            # Simulate: payback was paid.
            # Through the real seam, which writes the whole settlement record
            # in one act -- a bare status assign leaves the row settled with no
            # day and no figure, which the record's own CHECKs refuse.
            done_status = db.session.query(Status).filter_by(name="Paid").one()
            status_seam.apply_status_change(
                payback, done_status.id,
                settlement=settlement_if_settling(payback, done_status.id),
            )
            db.session.commit()

            # Unmark credit -- payback is deleted even though it was done.
            credit_workflow.unmark_credit(txn.id, seed_user["user"].id)
            db.session.commit()

            # Current behavior: done payback is deleted. Data loss.
            assert db.session.get(Transaction, payback_id) is None

    def test_mark_credit_on_income_transaction(self, app, auth_client, seed_user, seed_periods):
        """Mark credit on an income transaction -- rejected by service.

        The service correctly raises ValidationError for income.
        """
        with app.app_context():
            txn = _make_transaction(
                seed_user, seed_periods, txn_type_name="Income",
                name="Paycheck", category_key="Salary", amount="3000.00",
            )
            db.session.commit()

            from app.exceptions import ValidationError
            with pytest.raises(ValidationError, match="Cannot mark income as credit"):
                transaction_service.mark_as_credit(txn)

    def test_mark_credit_on_last_period(self, app, auth_client, seed_user, seed_periods):
        """A row in the LAST pay period goes on the card all the same.

        The old press refused it ("No next pay period"), because it wrote a
        payback into the paycheck after.  Since plan task plan#2929 the press
        puts the row on the card (rulings plan#2887, plan#2888) and writes no
        payback, so it needs no next paycheck: the $100.00 moves on the card.
        """
        with app.app_context():
            card = add_card(seed_user)
            last_period_idx = len(seed_periods) - 1
            txn = _make_transaction(
                seed_user, seed_periods, period_index=last_period_idx,
            )
            db.session.commit()

            transaction_service.mark_as_credit(txn)
            db.session.commit()

            movement = status_seam.covering_movement_of(txn)
            assert (movement.account_id, movement.amount) == (
                card.id, Decimal("100.00"),
            )
            assert db.session.query(Transaction).filter_by(
                credit_payback_for_id=txn.id,
            ).count() == 0


# ══════════════════════════════════════════════════════════════════════
# 4. Carry Forward Edge Cases
# ══════════════════════════════════════════════════════════════════════


class TestCarryForwardEdgeCases:
    """Probe carry_forward_service for source==target and credit handling."""

    def test_carry_forward_source_equals_target(self, app, auth_client, seed_user, seed_periods):
        """Carry forward with source == target period returns 0 without modification.

        The source==target guard returns early, preventing the previous bug
        of setting is_override=True on template-linked transactions.
        """
        with app.app_context():
            # A definition's own row in period 0 (the engine's, plan step
            # balance:X-cf-4).
            template = make_expense_template(
                db.session, seed_user, amount="1500.00", name="Rent Template",
            )
            txn = generate_row_of(template, seed_periods[0])
            db.session.commit()

            # Carry forward from period 0 to period 0.
            period_id = seed_periods[0].id
            count = carry_forward_service.carry_forward_unpaid(
                period_id, period_id, seed_user["scenario"].id,
                balance_ctx=BalanceContext.build(seed_user["user"].id),
            )
            db.session.commit()

            # Guard returns 0 -- no items processed, no side effects.
            assert count == 0
            db.session.refresh(txn)
            assert txn.pay_period_id == period_id
            assert txn.is_override is False  # Not modified by the guard

    def test_carry_forward_preserves_credit_transactions(self, app, auth_client, seed_user, seed_periods):
        """Carry forward should NOT move credit-status transactions.

        Credit transactions are settled via their payback mechanism.
        carry_forward_unpaid only moves 'projected' status items, so
        credit-status items are correctly excluded.
        """
        with app.app_context():
            # A transaction in the old Credit shape (status Credit, a payback).
            txn = _make_transaction(seed_user, seed_periods, period_index=0)
            db.session.commit()
            plant_old_credit(txn)
            db.session.commit()

            # Also create a projected transaction in the same period.
            projected_txn = _make_transaction(
                seed_user, seed_periods, period_index=0, name="Groceries",
                category_key="Groceries",
            )
            db.session.commit()

            # Carry forward from period 0 to period 2.
            count = carry_forward_service.carry_forward_unpaid(
                seed_periods[0].id, seed_periods[2].id, seed_user["scenario"].id,
                balance_ctx=BalanceContext.build(seed_user["user"].id),
            )
            db.session.commit()

            # Only the projected transaction should be moved.
            assert count == 1
            db.session.refresh(projected_txn)
            assert projected_txn.pay_period_id == seed_periods[2].id

            # Credit transaction stays in its original period.
            db.session.refresh(txn)
            assert txn.pay_period_id == seed_periods[0].id


# ══════════════════════════════════════════════════════════════════════
# 7. Numeric Edge Cases
# ══════════════════════════════════════════════════════════════════════


class TestNumericEdgeCases:
    """Probe Numeric(12,2) field boundaries."""

    def test_transaction_amount_at_db_max(self, app, auth_client, seed_user, seed_periods):
        """Decimal("9999999999.99") -- at the Numeric(12,2) max.

        Should store OK: 10 digits before decimal + 2 after = 12 total.  The
        figure is stored on the one-off's definition (its price version,
        ``Numeric(12,2)`` too) and read back through the resolver (R-BAL60).
        """
        with app.app_context():
            txn = _make_transaction(
                seed_user, seed_periods, amount="9999999999.99",
            )
            db.session.commit()
            db.session.refresh(txn)
            assert resolved_amount(txn) == Decimal("9999999999.99")

    def test_transaction_amount_exceeds_db_max(self, app, auth_client, seed_user, seed_periods):
        """Decimal("99999999999.99") -- exceeds Numeric(12,2).

        Bug: No application-level guard.  PostgreSQL raises a
        NumericValueOutOfRange (DataError) on flush.  The figure lands on
        the one-off's DEFINITION first (``transaction_templates.default_
        amount``, ``Numeric(12,2)`` too) and the producer flushes, so the
        refusal fires inside the placement, before the price series is
        opened (plan step balance:X-bi-7c).
        """
        with app.app_context():
            from sqlalchemy.exc import DataError

            txn_type = db.session.query(TransactionType).filter_by(name="Expense").one()

            # Current behavior: DB raises DataError on flush/commit.
            # Ideal: schema-level max value check would catch this first.
            with pytest.raises(DataError):
                one_off_row_of(
                    seed_periods[0],
                    name="Overflow Test",
                    amount=Decimal("99999999999.99"),
                    user_id=seed_periods[0].user_id,
                    account_id=seed_user["account"].id,
                    scenario_id=seed_user["scenario"].id,
                    transaction_type_id=txn_type.id,
                    category_id=seed_user["categories"]["Rent"].id,
                )
            db.session.rollback()

    def test_schema_rejects_negative_amount(self, app, seed_user, seed_periods):
        """TransactionCreateSchema with negative estimated_amount.

        The schema has validate.Range(min=0) which should reject negatives.
        """
        with app.app_context():
            from app.schemas.validation import TransactionCreateSchema
            schema = TransactionCreateSchema()

            expense_type = db.session.query(TransactionType).filter_by(name="Expense").one()

            errors = schema.validate({
                "name": "Bad Item",
                "estimated_amount": "-50.00",
                "pay_period_id": str(seed_periods[0].id),
                "scenario_id": str(seed_user["scenario"].id),
                "category_id": str(seed_user["categories"]["Rent"].id),
                "transaction_type_id": str(expense_type.id),
            })
            assert "estimated_amount" in errors
