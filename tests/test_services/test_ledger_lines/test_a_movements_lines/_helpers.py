"""The helpers every part of this package shares: the settled lines by paycheck, and a purchase."""

from __future__ import annotations

from decimal import Decimal

from app.extensions import db as _db
from app.models.transaction_entry import TransactionEntry
from tests._test_helpers import figure_source_columns


def _scenario_id(seed_user):
    """Return the seed user's baseline scenario id."""
    return seed_user["scenario"].id


def _add_txn_entry(seed_user, txn, amount, *, account_id=None):
    """Attach one purchase entry to *txn* and flush.

    *account_id* is the account the purchase's money moved on, the row's
    when ``None``; a card's puts it on the card.  The purchase is un-dated:
    it books nothing until a case records its day.
    """
    entry = TransactionEntry(
        **figure_source_columns(),
        transaction_id=txn.id,
        account_id=txn.account_id if account_id is None else account_id,
        owner_id=txn.user_id,
        user_id=seed_user["user"].id,
        amount=Decimal(amount),
        description="purchase",
        purchased_on=txn.pay_period.start_date,
    )
    _db.session.add(entry)
    _db.session.flush()
    return entry
