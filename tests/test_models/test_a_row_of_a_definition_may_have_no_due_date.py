"""
Shekel Budget App -- a row of a definition may state no due date (step#6536)

Until step#6536 both row tables refused one (plan step balance:X-bv-2, ruling
**R-BAL17**, finding **BAL-463**, migration ``4d7123cd9803``)::

    ck_transactions_template_row_needs_due_date
        template_id IS NULL OR due_date IS NOT NULL
    ck_transfers_template_row_needs_due_date
        transfer_template_id IS NULL OR due_date IS NOT NULL

because amount rule 3 prices such a row from its definition's series *as of the
row's own date*.  The rule made a one-time item given no date store its paycheck's
first day as if its owner had given it.  Migration ``e5a91c7d3f28`` dropped both
(**ruling#6883**), and the day a row is priced on is worked out where none is stated
(``app/models/_due_date.py``).  So the cases that were refusals here store the row and
say what day it shows.  A row naming no definition is still refused, by
``template_id``'s own NOT NULL.

Every row here is built BARE, for the reason ``test_settle_day_basis`` gives:
a control routed through a door helper would grade the helper and never the
column.
A bare ``Transfer`` is the shape ``test_amount_ownership``'s
Core-insert probe and its ad-hoc arm use, while a transfer OF A DEFINITION
anywhere else in the suite is the engine's (``generate_transfer_of``, plan
step X-ch).  **The transfer link-arrival case assigns the link onto an
existing row** (``xfer.transfer_template_id = ...``), which is the pattern
ledger row BAL-480's closing census greps for: it is that census's one
deliberate exception, because what an empty date means once the link arrives
cannot be graded any other way.  The transaction table has no such case
since the family's cutover (plan step ``balance:X-bi-7d-2``): a bare row --
no definition, no transfer, no credit source -- is unstorable, so nothing
exists for a link to arrive on.

The last class drives ``4d7123cd9803``'s own ``downgrade()`` and ``upgrade()`` over
this test's private database clone, stepped down below step#1034's drop first, where
both CHECKs stand, so the refusal the upgrade makes on a violating row is FIRED once
per table, rather than left as the one path a green suite never runs.
"""
# Pylint: ``redefined-outer-name`` -- pytest fixture pattern
# pylint: disable=redefined-outer-name

from datetime import date
from decimal import Decimal
from unittest.mock import patch

import pytest
import sqlalchemy
from alembic import op
from alembic.operations import Operations
from alembic.runtime.migration import MigrationContext

from app import ref_cache
from app.enums import StatusEnum
from app.extensions import db
from app.models.amount_ownership import AmountOwnership
from app.models.ref import TransactionType
from app.models.transaction import Transaction
from app.models.transfer import Transfer
from app.utils.db_errors import sqlstate_of
from tests._test_helpers import (
    create_savings_account,
    load_migration_module,
    make_expense_template,
    make_transfer_template,
    step_down_through_the_old_credit_drop,
)

_TXN_CONSTRAINT = "ck_transactions_template_row_needs_due_date"
_XFER_CONSTRAINT = "ck_transfers_template_row_needs_due_date"

#: PostgreSQL's SQLSTATE for a NOT NULL refusal (``not_null_violation``).
_NOT_NULL_SQLSTATE = "23502"

_MIGRATION = load_migration_module("4d7123cd9803_a_template_row_is_dated.py")


def _make_transaction(seed_user, seed_periods, **overrides):
    """Return an UNFLUSHED Projected expense row that OWNS its figure.

    Args:
        seed_user: The ``seed_user`` fixture payload.
        seed_periods: The ``seed_periods`` fixture list; the row lands in the
            first.
        **overrides: Column values to set or replace -- ``template_id`` and
            ``due_date`` are what the cases vary.

    Returns:
        The unflushed :class:`~app.models.transaction.Transaction`.

    **BARE on purpose.**  The subject is a CHECK on ``budget.transactions``,
    and a control that reached the row through a door would grade the door.
    Every case that stores a row passes ``template_id=`` (the row's
    definition); the one case that does not is the bare row's refusal
    control (plan step ``balance:X-bi-7d-2``, ruling **R-BAL20**).
    """
    expense_type = (
        db.session.query(TransactionType).filter_by(name="Expense").one()
    )
    fields = {
        "user_id": seed_periods[0].user_id,
        "pay_period_id": seed_periods[0].id,
        "scenario_id": seed_user["scenario"].id,
        "series_number": 1,
        "account_id": seed_user["account"].id,
        "status_id": ref_cache.status_id(StatusEnum.PROJECTED),
        "name": "Dated-row control",
        "category_id": seed_user["categories"]["Rent"].id,
        "transaction_type_id": expense_type.id,
        "amount_ownership": AmountOwnership.own(Decimal("300.00")),
    }
    fields.update(overrides)
    return Transaction(**fields)


def _savings(seed_user):
    """Return a flushed savings account for the seed user, a transfer's far end."""
    return create_savings_account(
        seed_user, db.session, "Dated-row savings", Decimal("0.00"),
    )


def _make_transfer(seed_user, seed_periods, savings, **overrides):
    """Return an UNFLUSHED Projected transfer that OWNS its figure.

    Args:
        seed_user: The ``seed_user`` fixture payload.
        seed_periods: The ``seed_periods`` fixture list; the transfer lands
            in the first.
        savings: The account the money arrives at
            (``ck_transfers_different_accounts``).
        **overrides: Column values to set or replace --
            ``transfer_template_id`` and ``due_date`` are what the cases vary.

    Returns:
        The unflushed :class:`~app.models.transfer.Transfer`.
    """
    fields = {
        "user_id": seed_periods[0].user_id,
        "from_account_id": seed_user["account"].id,
        "to_account_id": savings.id,
        "pay_period_id": seed_periods[0].id,
        "scenario_id": seed_user["scenario"].id,
        "series_number": 1,
        "status_id": ref_cache.status_id(StatusEnum.PROJECTED),
        "name": "Dated-transfer control",
        "category_id": seed_user["categories"]["Rent"].id,
        "amount_ownership": AmountOwnership.own(Decimal("200.00")),
    }
    fields.update(overrides)
    return Transfer(**fields)


def _constraint_is_bound(table, name):
    """Return whether the CHECK *name* exists on ``budget.<table>`` right now."""
    return bool(db.session.execute(sqlalchemy.text(
        "SELECT EXISTS ("
        "  SELECT 1 FROM pg_constraint c"
        "  JOIN pg_class t ON t.oid = c.conrelid"
        "  JOIN pg_namespace n ON n.oid = t.relnamespace"
        "  WHERE n.nspname = 'budget' AND t.relname = :table"
        "    AND c.contype = 'c' AND c.conname = :name"
        ")"
    ), {"table": table, "name": name}).scalar())


def _both_bound():
    """Return ``(transactions bound, transfers bound)``."""
    return (
        _constraint_is_bound("transactions", _TXN_CONSTRAINT),
        _constraint_is_bound("transfers", _XFER_CONSTRAINT),
    )


def _run(step):
    """Drive one of the migration's steps over this test's own connection.

    The idiom ``test_c41_baseline_unique_migration`` established: Alembic's
    ``op`` proxy needs an operations context, and ``op.get_bind`` is patched so
    a step that asks for the bind gets the session's connection rather than a
    second one.  The caller commits or rolls back.

    Args:
        step: ``_MIGRATION.upgrade`` or ``_MIGRATION.downgrade``.
    """
    connection = db.session.connection()
    ctx = MigrationContext.configure(connection=connection)
    with Operations.context(ctx):
        with patch.object(op, "get_bind", return_value=connection):
            step()


def _flush_refused_by(constraint):
    """Flush, asserting the database refuses it naming *constraint*."""
    with pytest.raises(sqlalchemy.exc.IntegrityError) as exc:
        db.session.flush()
    assert constraint in str(exc.value)


def _flush_refused_as_null(column):
    """Flush, asserting ``budget.transactions``' NOT NULL on *column* refuses it.

    The SQLSTATE and the message's column both: a NOT NULL names no constraint
    in its error (``constraint_name_from`` reads ``None``), so the column is
    what says WHICH refused (``test_c13a_transaction_owner_key``'s form).
    """
    with pytest.raises(sqlalchemy.exc.IntegrityError) as exc:
        db.session.flush()
    assert sqlstate_of(exc.value) == _NOT_NULL_SQLSTATE, sqlstate_of(exc.value)
    assert f'null value in column "{column}" of relation "transactions"' in str(exc.value)


class TestATransactionMayStateNoDueDate:
    """``budget.transactions.due_date`` is empty where nobody gave one."""

    def test_a_row_given_no_date_is_stored_and_due_on_its_payday(
        self, app, db, seed_user, seed_periods,
    ):
        """The column stays empty; the row shows its paycheck's first day."""
        with app.app_context():
            template = make_expense_template(db.session, seed_user)
            txn = _make_transaction(
                seed_user, seed_periods,
                template_id=template.id, stated_due_date=None,
            )
            db.session.add(txn)
            db.session.commit()

            assert txn.stated_due_date is None
            assert txn.due_date == seed_periods[0].start_date

    def test_clearing_the_date_puts_the_row_back_on_its_payday(
        self, app, db, seed_user, seed_periods,
    ):
        """The UPDATE direction: a day given on Mar 15, taken away."""
        with app.app_context():
            template = make_expense_template(db.session, seed_user)
            txn = _make_transaction(
                seed_user, seed_periods,
                template_id=template.id, stated_due_date=date(2026, 3, 15),
            )
            db.session.add(txn)
            db.session.commit()

            txn.stated_due_date = None
            db.session.commit()

            assert txn.due_date == seed_periods[0].start_date

    def test_an_undated_row_that_names_no_link_at_all_is_refused(
        self, app, db, seed_user, seed_periods,
    ):
        """A BARE row is unstorable: ``template_id`` is NOT NULL.

        Until the family's cutover (plan step ``balance:X-bi-7d-2``) this
        was the control against over-refusal -- a link-less one-off could
        carry no date -- and the one-link CHECK read ``<= 1``.  The cutover
        minted every such row a definition and re-cut the CHECK to ``= 1``,
        and step#1034 made that the column's own NOT NULL.
        """
        with app.app_context():
            txn = _make_transaction(seed_user, seed_periods, stated_due_date=None)
            db.session.add(txn)
            _flush_refused_as_null("template_id")

    def test_a_dated_row_that_names_a_definition_is_accepted(
        self, app, db, seed_user, seed_periods,
    ):
        """The shape every generated row has: linked, and dated."""
        with app.app_context():
            template = make_expense_template(db.session, seed_user)
            txn = _make_transaction(
                seed_user, seed_periods,
                template_id=template.id, stated_due_date=date(2026, 3, 15),
            )
            db.session.add(txn)
            db.session.commit()
            assert txn.id is not None


class TestATransferMayStateNoDueDate:
    """``budget.transfers``, case for case with the transaction class above."""

    def test_a_transfer_given_no_date_is_stored_and_due_on_its_payday(
        self, app, db, seed_user, seed_periods,
    ):
        """The column stays empty; the transfer shows its paycheck's first day."""
        with app.app_context():
            savings = _savings(seed_user)
            template = make_transfer_template(db.session, seed_user, savings)
            xfer = _make_transfer(
                seed_user, seed_periods, savings,
                transfer_template_id=template.id, stated_due_date=None,
            )
            db.session.add(xfer)
            db.session.commit()

            assert xfer.stated_due_date is None
            assert xfer.due_date == seed_periods[0].start_date

    def test_clearing_the_date_puts_the_transfer_back_on_its_payday(
        self, app, db, seed_user, seed_periods,
    ):
        """The UPDATE direction: a day given on Mar 15, taken away."""
        with app.app_context():
            savings = _savings(seed_user)
            template = make_transfer_template(db.session, seed_user, savings)
            xfer = _make_transfer(
                seed_user, seed_periods, savings,
                transfer_template_id=template.id, stated_due_date=date(2026, 3, 15),
            )
            db.session.add(xfer)
            db.session.commit()

            xfer.stated_due_date = None
            db.session.commit()

            assert xfer.due_date == seed_periods[0].start_date

    def test_an_undated_transfer_takes_its_payday_once_it_names_a_definition(
        self, app, db, seed_user, seed_periods,
    ):
        """What the empty date means turns on the definition alone."""
        with app.app_context():
            savings = _savings(seed_user)
            template = make_transfer_template(db.session, seed_user, savings)
            xfer = _make_transfer(seed_user, seed_periods, savings, stated_due_date=None)
            db.session.add(xfer)
            db.session.commit()

            assert xfer.due_date is None

            xfer.transfer_template_id = template.id
            db.session.commit()

            assert xfer.due_date == seed_periods[0].start_date

    def test_an_undated_transfer_that_names_no_definition_is_accepted(
        self, app, db, seed_user, seed_periods,
    ):
        """The control against over-refusal: an ad-hoc transfer may carry no date."""
        with app.app_context():
            savings = _savings(seed_user)
            xfer = _make_transfer(seed_user, seed_periods, savings, stated_due_date=None)
            db.session.add(xfer)
            db.session.commit()
            assert xfer.id is not None
            assert xfer.due_date is None

    def test_a_dated_transfer_that_names_a_definition_is_accepted(
        self, app, db, seed_user, seed_periods,
    ):
        """The shape every generated transfer has: linked, and dated."""
        with app.app_context():
            savings = _savings(seed_user)
            template = make_transfer_template(db.session, seed_user, savings)
            xfer = _make_transfer(
                seed_user, seed_periods, savings,
                transfer_template_id=template.id, stated_due_date=date(2026, 3, 15),
            )
            db.session.add(xfer)
            db.session.commit()
            assert xfer.id is not None


class TestTheMigrationRoundTrips:
    """``4d7123cd9803``'s two steps, driven over this test's own clone."""

    def test_the_downgrade_drops_both_and_the_upgrade_refuses_a_violating_row_on_either_table(
        self, app, db, seed_user, seed_periods,
    ):
        """Down, plant one forbidden row per table in turn, up REFUSES each, then up BINDS.

        Each phase is graded by what the database then ADMITS rather than by
        the constraint's name alone: after the downgrade the undated linked
        row must be storable on each table (so the drop was real), and after
        the final upgrade the same insert must be refused again on each (so
        the bind was).  The two violations are planted ONE AT A TIME so each
        refusal is shown to be its own table's: with a transaction planted the
        upgrade dies on the first ``ALTER TABLE``; with only a transfer
        planted the first succeeds and the second dies, and the rollback must
        take the first back with it.
        """
        with app.app_context():
            step_down_through_the_old_credit_drop(db.session)
            assert _both_bound() == (True, True)

            _run(_MIGRATION.downgrade)
            db.session.commit()
            assert _both_bound() == (False, False)

            savings = _savings(seed_user)
            txn_template = make_expense_template(db.session, seed_user)
            xfer_template = make_transfer_template(
                db.session, seed_user, savings,
            )
            db.session.commit()

            # Phase 1: an undated linked TRANSACTION is storable, and the
            # upgrade refuses naming the transactions constraint.
            undated_txn = _make_transaction(
                seed_user, seed_periods,
                template_id=txn_template.id, stated_due_date=None,
            )
            db.session.add(undated_txn)
            db.session.commit()
            planted_txn_id = undated_txn.id
            assert planted_txn_id is not None

            with pytest.raises(sqlalchemy.exc.IntegrityError) as exc:
                _run(_MIGRATION.upgrade)
            assert _TXN_CONSTRAINT in str(exc.value)
            db.session.rollback()
            assert _both_bound() == (False, False), (
                "a refused upgrade must leave both constraints unbound"
            )
            db.session.execute(sqlalchemy.text(
                "DELETE FROM budget.transactions WHERE id = :id"
            ), {"id": planted_txn_id})
            db.session.commit()

            # Phase 2: an undated linked TRANSFER is storable, and the upgrade
            # refuses naming the transfers constraint -- after the
            # transactions ALTER TABLE has already succeeded inside the same
            # transaction, so the rollback is what un-binds it.
            undated_xfer = _make_transfer(
                seed_user, seed_periods, savings,
                transfer_template_id=xfer_template.id, stated_due_date=None,
            )
            db.session.add(undated_xfer)
            db.session.commit()
            planted_xfer_id = undated_xfer.id
            assert planted_xfer_id is not None

            with pytest.raises(sqlalchemy.exc.IntegrityError) as exc:
                _run(_MIGRATION.upgrade)
            assert _XFER_CONSTRAINT in str(exc.value)
            db.session.rollback()
            assert _both_bound() == (False, False), (
                "a refused upgrade must leave both constraints unbound, "
                "including the one whose ALTER TABLE had already succeeded"
            )
            db.session.execute(sqlalchemy.text(
                "DELETE FROM budget.transfers WHERE id = :id"
            ), {"id": planted_xfer_id})
            db.session.commit()

            # Clean: the upgrade binds both, and each table refuses again.
            _run(_MIGRATION.upgrade)
            db.session.commit()
            assert _both_bound() == (True, True)

            db.session.add(_make_transaction(
                seed_user, seed_periods,
                template_id=txn_template.id, stated_due_date=None,
            ))
            _flush_refused_by(_TXN_CONSTRAINT)
            db.session.rollback()

            db.session.add(_make_transfer(
                seed_user, seed_periods, savings,
                transfer_template_id=xfer_template.id, stated_due_date=None,
            ))
            _flush_refused_by(_XFER_CONSTRAINT)
