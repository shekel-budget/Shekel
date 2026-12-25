"""
Shekel Budget App -- Status seam: what READERS ask of the covering movement.

The read half of :mod:`._covering`, which writes a row's covering movement
(plan step **balance:X-bi-3a**, rulings **R-BAL39** and **R-BAL41**): the
seam's mark asked of a QUERY (:func:`covering_clause`).  What a payment is worth
is the one reader's answer (``money_moved.payment_of``); this priced it a second
way, by everything paid on its row, until step#6233.

Pure: builds a SQL expression.  No session, no mutation, no Flask.
"""

from __future__ import annotations

from app.models.transaction_entry import TransactionEntry


def covering_clause():
    """Return the SQL form of *this purchase is a covering movement*.

    :attr:`~app.models.transaction.Transaction.covering_movements` asks the
    question of ONE loaded row; this asks it of a query over
    ``TransactionEntry``, for a reader that must leave the seam's mirrors OUT
    of a row set: the paid purchases a change of paydays may not strand
    (``pay_period_gates``), which asks a paid row's own day of the row.  The
    matcher and Reconcile read ``money_moved.Share.is_purchase`` (step#6233).

    Returns:
        A SQLAlchemy boolean expression over ``TransactionEntry``.
    """
    return TransactionEntry.covers_settlement.is_(True)
