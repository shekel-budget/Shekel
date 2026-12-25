"""The helpers every part of this package shares: the settled lines by paycheck, and a purchase."""

from __future__ import annotations

from decimal import Decimal

from tests._test_helpers import purchase_row


def _scenario_id(seed_user):
    """Return the seed user's baseline scenario id."""
    return seed_user["scenario"].id


def _add_txn_entry(txn, amount, *, account=None, bank_day=None):
    """Record one purchase on *txn* and return its stored row.

    *account* is the account the purchase's money moved on, the row's
    when ``None``; a card puts it on the card.  With no *bank_day* the
    purchase is un-dated: it books nothing until a case records its day.
    """
    return purchase_row(
        txn, Decimal(amount), txn.pay_period.start_date, account=account,
        bank_day=bank_day, description="purchase",
    )
