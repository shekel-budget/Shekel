"""The balance an owner types for checking or for a card, and the one a payment is not in."""

from datetime import date, datetime, timezone
from decimal import Decimal

from app.extensions import db
from app.models.account import AccountAnchorHistory
from app.services.cash_ledger import governing_anchor
from tests._events import event_of, side_on
from tests._test_helpers import append_balance_assertion


def _typed(account, balance, on):
    """Type *balance* for *account* at 18:00 UTC on *on*, the same day in the owner's zone."""
    append_balance_assertion(
        db.session, account, balance,
        datetime(on.year, on.month, on.day, 18, tzinfo=timezone.utc),
    )
    db.session.commit()


def true_up_card(card, owed, on):
    """Tell the app the card really owes *owed* on *on*."""
    _typed(card, -Decimal(owed), on)


def say_checking_holds(seed_user, holds, on=date(2026, 1, 17)):
    """Type *holds* for checking on *on*, which draws its reconcile list."""
    _typed(seed_user["account"], Decimal(holds), on)


def balance_it_is_not_in(row, card):
    """The last balance typed for *card* that *row*, which is Paid, is said not to be in."""
    return side_on(event_of(row), card).after_balance_id


def last_balance_typed(account):
    """The stored row of the last balance typed for *account*."""
    return db.session.get(AccountAnchorHistory, governing_anchor(account.id).anchor_id)
