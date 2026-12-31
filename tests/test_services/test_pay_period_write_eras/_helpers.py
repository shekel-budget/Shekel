"""The helpers and constants every part of this package shares: the module-level helpers of
``tests/test_services/test_pay_period_write_eras.py``, moved verbatim by ``tools/split``.
"""

from __future__ import annotations

from sqlalchemy import text

from app.services.pay_period_change import owner_period_ids


def _eras(session, user_id):
    """Return ``[(effective_from, cadence_days)]`` for *user_id*, ascending."""
    return [
        (row[0], row[1]) for row in session.execute(text(
            "SELECT effective_from, cadence_days FROM budget.pay_eras "
            " WHERE user_id = :uid ORDER BY effective_from"
        ), {"uid": user_id})
    ]


def _paydays(session, user_id):
    """Return the owner's recorded paydays, ascending."""
    return [
        row[0] for row in session.execute(text(
            "SELECT start_date FROM budget.pay_periods "
            " WHERE user_id = :uid ORDER BY start_date"
        ), {"uid": user_id})
    ]


def _all_period_ids(user_id):
    """Every period id the owner holds, for a whole-schedule replacement."""
    return owner_period_ids(user_id)
