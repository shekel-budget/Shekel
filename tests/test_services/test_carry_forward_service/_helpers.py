"""The helpers and constants every part of this package shares: the module-level helpers of
``tests/test_services/test_carry_forward_service.py``, moved verbatim by ``tools/split``.
"""

from decimal import Decimal

from app.enums import StatusEnum
from app.extensions import db
from app.models.amount_ownership import AmountOwnership
from app.models.ref import Status
from app.services import transfer_service
from tests._test_helpers import add_txn, create_account_of_type, make_expense_template


def _create_transaction(seed_user, seed_periods, *,
                        status_name="Projected",
                        name="Test Expense", amount="100.00"):
    """Create a ONE-OFF test transaction in the first seed period.

    A row of a RECURRING definition is the engine's (:func:`generate_row_of`).
    A case wanting the row soft-deleted sets ``is_deleted`` on the returned
    row, as :func:`one_off_row_of` says.

    Args:
        seed_user: The seed_user fixture dict.
        seed_periods: The seed_periods fixture list; the row goes in its first.
        status_name: Name of the status it is in.  A Received row is income,
            and every other an expense.
        name: Transaction display name.
        amount: Estimated amount as string.

    Returns:
        The created Transaction object (flushed, not committed).
    """
    status = StatusEnum(status_name)
    return add_txn(
        db.session, seed_user, seed_periods[0], name, amount, status_enum=status,
        is_income=status is StatusEnum.RECEIVED, category_key="Groceries",
    )


# ── Transfer Carry Forward Tests ───────────────────────────────────


def _create_savings(seed_user):
    """Create a savings account for transfer tests.

    Through the shared factory rather than the ``AccountType`` lookup +
    ``AccountSpec`` block it used to spell by hand, which is the same four
    lines ``create_account_of_type`` is.  The factory also opens the account's
    BOOKS before anything a fixture dates (plan step X-f3c-2b, ruling
    **R-HG**), which is what the transfers below need: they settle in the
    seeded periods, all of them earlier than the day ``create_account`` would
    otherwise open the books on.
    """
    return create_account_of_type(
        seed_user, db.session, "Savings", "CF Savings",
        anchor_balance=Decimal("0"),
    )


def _create_transfer_in_period(seed_user, seed_periods, period_index=0):
    """Create a Projected $200.00 transfer, Checking to a new Savings, in the given period."""
    savings = _create_savings(seed_user)
    projected = db.session.query(Status).filter_by(name="Projected").one()
    xfer = transfer_service.create_transfer(
        transfer_service.TransferSpec(
            user_id=seed_user["user"].id,
            from_account_id=seed_user["account"].id,
            to_account_id=savings.id,
            pay_period_id=seed_periods[period_index].id,
            scenario_id=seed_user["scenario"].id,
            amount_ownership=AmountOwnership.own(Decimal("200.00")),
            status_id=projected.id,
            category_id=seed_user["categories"]["Rent"].id,
            name="CF Transfer",
        ),
    )
    db.session.flush()
    return xfer


# ── Override-sibling Carry Forward Tests ───────────────────────────


def _create_template(seed_user, name="Recurring Bill",
                     amount="100.00", category_key="Rent"):
    """Create a priced, every-paycheck DISCRETE definition.

    Used by the override-sibling and discrete-branch tests, whose rows are
    the engine's own (:func:`generate_row_of`, plan step balance:X-cf) --
    it built a rule-less template for rows placed by hand until X-cf-3.
    Returns the persisted template.
    """
    return make_expense_template(
        db.session, seed_user, amount=amount,
        name=name, category_key=category_key,
    )


# ── Envelope Carry Forward (Phase 4) ───────────────────────────────
