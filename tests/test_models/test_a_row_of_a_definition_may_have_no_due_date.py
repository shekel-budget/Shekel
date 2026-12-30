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
"""

from datetime import date
from decimal import Decimal

import pytest
import sqlalchemy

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
    make_expense_template,
    make_transfer_template,
)

#: PostgreSQL's SQLSTATE for a NOT NULL refusal (``not_null_violation``).
_NOT_NULL_SQLSTATE = "23502"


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
        self, app, seed_user, seed_periods,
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

    def test_clearing_the_date_puts_the_row_back_on_its_payday(self, app, seed_user, seed_periods):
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
        self, app, seed_user, seed_periods,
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

    def test_a_dated_row_that_names_a_definition_is_accepted(self, app, seed_user, seed_periods):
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
        self, app, seed_user, seed_periods,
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
        self, app, seed_user, seed_periods,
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
        self, app, seed_user, seed_periods,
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
        self, app, seed_user, seed_periods,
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
        self, app, seed_user, seed_periods,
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
