"""The helpers and constants every part of this package shares: the module-level helpers of
``tests/test_routes/test_grid_entries.py``, moved verbatim by ``tools/split``.
"""

from datetime import date
from decimal import Decimal

from app.extensions import db
from app.models.ref import TransactionType
from app.routes._render_helpers import fragment_basis
from app.services.cash_ledger import money_by_key
from app.services.movement_account import OwnerAccounts, owner_accounts
from app.services.entry_service import (
    ListViewer,
    build_entry_lists_dict,
    build_entry_sums_dict,
)
from app.services.pay_calendar import calendar_for

from tests._events import bought
from tests._test_helpers import (
    generate_row_of,
    make_expense_template,
    one_off_row_of,
    parts_of,
)


def _owners_accounts(rows):
    """Return the accounts of *rows*' owner, as every route passes them, empty for no row.

    Every row here is one owner's (plan step credit_card:CC-5-2, task#3232).
    """
    return owner_accounts(rows[0].user_id) if rows else OwnerAccounts({})


def _money(rows):
    """Return what each of *rows* was to cost and what was used of it, by its key.

    Priced as a fragment prices one.
    """
    money = {}
    for row in rows:
        money.update(money_by_key([row], fragment_basis(row)))
    return money


def _sums(rows):
    """``build_entry_sums_dict`` with the map of figures its caller must supply.

    The builder takes ``{transaction_id: its figures}`` since plan step
    X-au-c2b -- it read ``txn.estimated_amount``, the COLUMN a derived row does
    not carry -- so every route that renders a cell resolves its rows once and
    hands the map down.  These tests resolve through the app's own door
    (:func:`_money`) rather than passing a literal, so the figures they assert
    are the ones the app would show.

    Args:
        rows: The rows to aggregate.

    Returns:
        ``{txn_id: sums}``: each row here has a part in one paycheck alone.
    """
    sums = build_entry_sums_dict(parts_of(*rows), _money(rows), _owners_accounts(rows))
    return {part.plan: figures for part, figures in sums.items()}


def _lists(rows):
    """``build_entry_lists_dict`` with the same map of figures (see :func:`_sums`).

    Args:
        rows: The rows to build entry-list contexts for.

    Returns:
        ``{txn_id: PurchaseList}``, as :func:`_sums` names each.
    """
    if not rows:
        return {}
    lists = build_entry_lists_dict(
        parts_of(*rows), _money(rows), calendar_for(rows[0].user_id),
        _owners_accounts(rows),
        # The owner is looking, as on the grid (plan step CC-5-4a-5).
        ListViewer(rows[0].user_id),
    )
    return {part.plan: purchases for part, purchases in lists.items()}


def _create_tracked_txn(seed_user, seed_periods_today, period_index=0,
                         estimated=Decimal("500.00")):
    """Create a tracked expense transaction backed by a tracking-enabled template.

    The definition is priced at *estimated* and its row is the engine's
    (:func:`generate_row_of`, plan step balance:X-cf-4): DERIVED, so the
    figure a case expects to see rendered is what the row RESOLVES to.

    Returns:
        tuple of (Transaction, TransactionTemplate).
    """
    template = make_expense_template(
        db.session, seed_user, amount=estimated, name="Groceries",
        category_key="Groceries", is_envelope=True,
    )
    txn = generate_row_of(template, seed_periods_today[period_index])
    return txn, template


def _create_plain_txn(seed_user, seed_periods_today, period_index=0,
                       estimated=Decimal("200.00"), name="Test Expense"):
    """Create a non-tracked one-off expense (its definition's ``is_envelope`` False)."""
    expense_type = db.session.query(TransactionType).filter_by(name="Expense").one()

    txn = one_off_row_of(
        seed_periods_today[period_index],
        name=name,
        amount=estimated,
        user_id=seed_periods_today[period_index].user_id,
        account_id=seed_user["account"].id,
        scenario_id=seed_user["scenario"].id,
        transaction_type_id=expense_type.id,
        category_id=seed_user["categories"]["Groceries"].id,
    )
    db.session.flush()
    return txn


def _add_entry(
    txn, amount, description="Purchase", purchased_on=None, account=None, bank_day=None,
):
    """Record a purchase on a transaction.

    Args:
        txn: The parent transaction.
        amount: The purchase amount.
        description: The store name / note.
        purchased_on: The day the purchase was made.  **Pass one wherever the
            test asserts anything about the OUT-OF-PERIOD warning**, and pass
            it relative to the row's own payday rather than as a literal: the
            default below is a fixed 2026-04-12 while ``seed_periods_today``
            builds its periods around the CLOCK, so whether that date falls
            inside the row's paycheck is a property of the day the suite runs
            (the weekly clock sweep moves it, ``docs/test-suite-clocks.md``).
            A test that leaves it defaulted may assert the sums but must not
            assert the warning.
        account: The account the purchase's money moved on, the row's
            when ``None``; a card puts it ON the card.
        bank_day: The day the bank took it; ``None`` where that is not known yet.

    Returns:
        The purchase, as an :class:`~tests._events.Event`.
    """
    return bought(
        txn, amount, purchased_on or date(2026, 4, 12),
        account=account, bank_day=bank_day, description=description,
    )
