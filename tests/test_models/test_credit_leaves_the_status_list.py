"""step#1034's migration ``41dcb2a1f33f``: Credit leaves ``ref.statuses`` (ruling#5810).

The suite's database is built at head, where the row is gone
(``test_ref_cache/test_the_cache_and_the_statuses.py`` pins the four that are
left), so each case runs the shipped ``downgrade`` first, which puts it back,
and grades what the shipped ``upgrade`` does from there: it deletes the row,
and while any transaction or transfer is stored in it the status key refuses.

The hand revert that reads the restored row under its new id is graded beside
the migration it belongs to
(``test_the_old_credit_cutover/test_the_conversion.py``).
"""

from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from app import ref_cache
from app.enums import StatusEnum
from app.extensions import db
from app.models.amount_ownership import AmountOwnership
from app.services import transfer_service
from tests._test_helpers import (
    add_txn,
    constraint_name_from,
    create_savings_account,
    load_migration_module,
    run_migration_callable,
)

M = load_migration_module("41dcb2a1f33f_credit_leaves_the_status_list.py")

_FLAGS_SQL = text(
    "SELECT is_settled, is_immutable, excludes_from_balance "
    "FROM ref.statuses WHERE name = 'Credit'"
)


def _credit_flags():
    """Every Credit row's ``(is_settled, is_immutable, excludes_from_balance)``, by SQL."""
    return [tuple(row) for row in db.session.execute(_FLAGS_SQL)]


@pytest.fixture(autouse=True)
def _with_credit_back(db):  # pylint: disable=redefined-outer-name
    """Step the case's database down through the revision, so Credit is a status again.

    Pylint: ``redefined-outer-name`` -- the canonical pytest fixture pattern.
    """
    run_migration_callable(M.downgrade, db.session)


class TestTheRow:
    """What the two directions do to the one row."""

    def test_the_downgrade_puts_it_back_with_its_flags_and_the_upgrade_deletes_it(self):
        """Not settled, locked, out of every balance; then gone; then back the same."""
        assert _credit_flags() == [(False, True, True)]

        run_migration_callable(M.upgrade, db.session)
        assert _credit_flags() == []

        run_migration_callable(M.downgrade, db.session)
        assert _credit_flags() == [(False, True, True)]


class TestARowStillInCreditRefusesTheUpgrade:
    """The status keys are the refusal: a deploy over such a row changes nothing."""

    @pytest.mark.parametrize("is_deleted", [False, True])
    def test_a_transaction_in_it_a_hidden_one_too(
        self, seed_user, seed_periods, is_deleted,
    ):
        """A $45.00 row in Credit, live or soft-deleted: refused by the status key."""
        row = add_txn(
            db.session, seed_user, seed_periods[0], "Cube storage",
            Decimal("45.00"), due_date=date(2026, 1, 3),
        )
        db.session.flush()
        self._store_in_credit("transactions", row.id, is_deleted=is_deleted)

        self._refused_by("transactions_status_id_fkey")

    def test_a_transfer_in_it(self, seed_user, seed_periods):
        """The transfers' own key refuses too, though no door ever stored one there."""
        savings = create_savings_account(
            seed_user, db.session, "Savings", Decimal("0.00"),
        )
        transfer = transfer_service.create_transfer(transfer_service.TransferSpec(
            user_id=seed_user["user"].id,
            from_account_id=seed_user["account"].id,
            to_account_id=savings.id,
            pay_period_id=seed_periods[0].id,
            scenario_id=seed_user["scenario"].id,
            amount_ownership=AmountOwnership.own(Decimal("75.00")),
            status_id=ref_cache.status_id(StatusEnum.PROJECTED),
            category_id=seed_user["categories"]["Rent"].id,
            name="To savings",
        ))
        db.session.flush()
        self._store_in_credit("transfers", transfer.id)

        self._refused_by("transfers_status_id_fkey")

    @staticmethod
    def _store_in_credit(table, row_id, *, is_deleted=False):
        """Store ``budget.<table>`` *row_id* in Credit by SQL, as no door does, committed."""
        db.session.execute(text(
            f"UPDATE budget.{table} SET is_deleted = :gone, status_id = "
            "(SELECT id FROM ref.statuses WHERE name = 'Credit') WHERE id = :id"
        ), {"gone": is_deleted, "id": row_id})
        db.session.commit()

    @staticmethod
    def _refused_by(constraint):
        """Assert the upgrade is refused by *constraint* and Credit's row is still there."""
        with pytest.raises(IntegrityError) as raised:
            run_migration_callable(M.upgrade, db.session)
        assert constraint_name_from(raised.value) == constraint
        db.session.rollback()
        assert _credit_flags() == [(False, True, True)]
