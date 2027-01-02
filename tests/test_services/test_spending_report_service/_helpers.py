"""The helpers and constants every part of this package shares: the module-level helpers of
``tests/test_services/test_spending_report_service.py``, moved verbatim by ``tools/split``.
"""

from app.enums import StatusEnum
from app.extensions import db
from app.services.cash_flow_set import AttributionSpan
from app.services.spending_report_service import SpendingWindow
from tests._test_helpers import add_txn, last_covered_day


# ── Helpers ──────────────────────────────────────────────────────────


def _txn(  # pylint: disable=too-many-arguments
    seed_user, period, name, category_key, estimated, *, actual=None, status_enum=StatusEnum.DONE,
    is_income=False, is_deleted=False, due_date=None, settled_on=None, account=None,
):
    """Create one transaction for report testing (a paid expense by default).

    *account* places the row on another of the owner's accounts (a card, a
    savings account); the seed's checking account by default.  *actual* is a
    figure a HUMAN typed; with none, a settled row's is its own plan.  The
    settle DAY defaults as :func:`add_txn`'s does.

    Pylint: ``too-many-arguments`` (12/5) -- each is one thing a report reads of a row.
    """
    return add_txn(
        db.session, seed_user, period, name, estimated, status_enum=status_enum,
        is_income=is_income, due_date=due_date, category_key=category_key,
        is_deleted=is_deleted, settled_amount=actual, account=account,
        settled_on=settled_on,
    )


def _month_of(period):
    """Return the window of the month *period*'s payday is in, one of ``monthly_periods``'."""
    payday = period.start_date
    return SpendingWindow(window_type="month", year=payday.year, month=payday.month)


def _days_of(period):
    """Return the days of the paycheck *period*, as the report's loader takes a window."""
    return AttributionSpan(period.start_date, last_covered_day(period))


def _group(report, group_name):
    """Return the named breakdown group row, or None."""
    return next(
        (g for g in report.breakdown if g.group_name == group_name), None,
    )
