"""The helpers and constants every part of this package shares: the module-level helpers of
``tests/test_routes/test_c19_credit_payback_unique.py``, moved verbatim by ``tools/split``.
"""

from __future__ import annotations

import threading
from datetime import timedelta
from decimal import Decimal

from app.extensions import db
from app.models.category import Category
from app.models.ref import AccountType, Status, TransactionType
from app.models.scenario import Scenario
from app.models.transaction import Transaction
from app.models.user import User, UserSettings
from app.services.auth_service import hash_password
from app.services import account_service
from app.utils.dates import display_today
from tests._seed_owner_fixtures import OWNERS_PAGE
from tests._two_factor_sign_in import sign_in_from_a_trusted_browser
from tests._test_helpers import (
    enable_mfa,
    one_off_row_of,
    open_owner_calendar,
    record_paydays_across_a_hole,
    rhythm_of,
)
from app.models.amount_ownership import AmountOwnership


# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------


UNIQUE_INDEX_NAME = "uq_transactions_credit_payback_unique"


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _make_projected_expense(seed_user, seed_periods, amount="100.00", period_index=0):
    """Insert a projected expense in ``seed_periods[period_index]``."""
    expense_type = (
        db.session.query(TransactionType).filter_by(name="Expense").one()
    )
    txn = one_off_row_of(
        seed_periods[period_index],
        name="Test Expense",
        amount=Decimal(amount),
        user_id=seed_periods[period_index].user_id,
        account_id=seed_user["account"].id,
        scenario_id=seed_user["scenario"].id,
        transaction_type_id=expense_type.id,
        category_id=seed_user["categories"]["Groceries"].id,
    )
    db.session.flush()
    return txn


def _insert_payback_directly(
    source_txn, period, account_id, scenario_id, category_id,
    amount="100.00", is_deleted=False,
):
    """Insert a payback row directly, as no service writes one since step#1034.

    Used for tests that exercise the database-level partial unique
    index in isolation -- the service layer is intentionally skipped,
    and a direct insert outside any request takes no owner lock, so the
    index becomes the only safeguard being asserted.
    """
    projected = db.session.query(Status).filter_by(name="Projected").one()
    expense_type = (
        db.session.query(TransactionType).filter_by(name="Expense").one()
    )
    payback = Transaction(
        user_id=period.user_id,
        pay_period_id=period.id,
        scenario_id=scenario_id,
        account_id=account_id,
        status_id=projected.id,
        name=f"CC Payback: {source_txn.name}",
        category_id=category_id,
        transaction_type_id=expense_type.id,
        amount_ownership=AmountOwnership.own(Decimal(amount)),
        credit_payback_for_id=source_txn.id,
        is_deleted=is_deleted,
    )
    db.session.add(payback)
    db.session.flush()
    return payback


def _create_concurrent_user(db_session):
    """Create a self-contained user + account + scenario + categories for
    threaded tests.

    The default ``seed_user`` fixture is application-context-bound
    and tied to the main test session; threaded tests instead create
    a fresh user via the test session and then have each worker
    open its own app context for its own session.  The user is made with
    two-factor (``enable_mfa``), as every account past setup has it: the login
    gate holds one without it at setup (step#3452).
    """
    from datetime import date as _date  # pylint: disable=import-outside-toplevel

    user = User(
        email="c19-concurrent@shekel.local",
        password_hash=hash_password("c19concurrent"),
        display_name="C-19 Concurrent",
    )
    db_session.add(user)
    db_session.flush()

    db_session.add(UserSettings(user_id=user.id))

    # The owner's opening pay period.
    # Through the writer that owns the table (plan step pay_calendar:C4-b-1).
    _bootstrap = open_owner_calendar(user.id, _date(2024, 1, 5))[0]

    checking_type = (
        db_session.query(AccountType).filter_by(name="Checking").one()
    )
    account = account_service.create_account(
        account_service.AccountSpec(
            user_id=user.id,
            account_type_id=checking_type.id,
            name="Checking",
            anchor_balance=Decimal("5000.00"),
        ),
    )

    scenario = Scenario(
        user_id=user.id, name="Baseline", is_baseline=True,
    )
    db_session.add(scenario)
    db_session.flush()

    categories = {}
    for group, item in (
        ("Family", "Groceries"),
        ("Credit Card", "Payback"),
    ):
        cat = Category(user_id=user.id, group_name=group, item_name=item)
        db_session.add(cat)
        categories[item] = cat
    db_session.flush()

    # Three biweekly periods so mark_as_credit always has a "next period".
    # Indices 1, 2, 3 -- offset past the bootstrap period (index 0) so the
    # uq_pay_periods_user_index constraint holds; the account re-anchors to
    # periods[0] (index 1) below, leaving the bootstrap unreferenced.
    # The APP's today, not the process's.  Every period boundary below has to
    # contain the day the containment lookup will look for, and that lookup
    # is on the display clock -- so building the window from ``date.today()``
    # leaves the app's today outside it whenever the two calendars disagree.
    today = display_today()
    base = today - timedelta(days=today.weekday())  # Monday this week
    # Three fortnightly periods from one batch.  They append past the opening
    # 2024 payday, so they take indices 1..3 exactly as the hand-built rows
    # did -- and the opening period's own end becomes the day before this
    # batch rather than a stored value nothing reconciles.  Two years past
    # that opening payday is a hole the writer refuses (plan step
    # pay_calendar:C17-c-2a, ruling R-PC67), so the rows come through the
    # tree's helper for exactly that state.
    periods = record_paydays_across_a_hole(user.id, base, 3, rhythm_of(14))
    db_session.commit()
    enable_mfa(db_session, user.id)

    return {
        "user": user,
        "account": account,
        "scenario": scenario,
        "categories": categories,
        "periods": periods,
    }


def _run_concurrent(app, func_a, func_b, timeout=10):
    """Run two callables concurrently in fresh app contexts."""
    barrier = threading.Barrier(2, timeout=timeout)
    results = [None, None]
    errors = [None, None]

    def _worker(index, func):
        try:
            with app.app_context():
                barrier.wait()
                results[index] = func()
        except Exception as exc:  # pylint: disable=broad-except
            errors[index] = exc

    t_a = threading.Thread(target=_worker, args=(0, func_a))
    t_b = threading.Thread(target=_worker, args=(1, func_b))
    t_a.start()
    t_b.start()
    t_a.join(timeout=timeout)
    t_b.join(timeout=timeout)

    assert not t_a.is_alive(), "Thread A did not complete within timeout"
    assert not t_b.is_alive(), "Thread B did not complete within timeout"

    return results[0], results[1], errors[0], errors[1]


def _make_auth_client(app, email, password):
    """Create and authenticate a Flask test client.

    Used for tests that share a single authenticated client between
    two threads (the only working pattern for concurrent tests in
    this repo -- see ``tests/test_concurrent/test_race_conditions.py``
    ``test_concurrent_true_up`` for the same approach).  Trying to
    log in two distinct test clients as the same user produces a
    second client whose POST /login returns 302 to /dashboard
    without ever having captured a ``_user_id`` in its session,
    rendering it effectively anonymous for subsequent requests.

    It signs in through the shared sign-in (``tests._two_factor_sign_in``), on
    a browser the account trusts: the account has two-factor, as every account
    past setup does (step#3452), so the password signs it in with no code.
    """
    return sign_in_from_a_trusted_browser(
        app.test_client(use_cookies=True), email, password, OWNERS_PAGE,
    )
