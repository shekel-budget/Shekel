"""Credit cards on their terms: one that owes nothing, due the 27th and closing the 5th, and the
same card without terms, at an interest rate, opened owing money or earning cash back.

:mod:`tests._cards` has the card a Credit press puts a row on, which needs no terms.
"""

from datetime import date
from decimal import Decimal

from app.extensions import db
from app.services.card_apr import set_apr
from app.services.card_terms import set_terms
from app.services.cash_ledger import account_opening_fact
from app.services.opening_service import BooksOpening, apply_opening_restatement
from tests._test_helpers import create_account_of_type, restate_account_opening

#: The terms a version states beside its two days.
_OTHER_TERMS = {
    "min_payment_percent": Decimal("0.0200"),
    "min_payment_floor": Decimal("25.00"),
    "cashback_rate": Decimal("0.0150"),
    "auto_redeem_threshold": None,
    "credit_limit": None,
}

#: The day a card's first terms govern from, before every close a test reads.
TERMS_FROM = date(2025, 12, 1)


def card_terms(due_day, days):
    """Every term a version states, due on *due_day* and closing *days* before it."""
    return {
        "payment_due_day": due_day, "days_from_close_to_due": days,
        **_OTHER_TERMS,
    }


def terms_in_force(card, effective_date, due_day, days, credit_limit=None):
    """State *card*'s terms in force from *effective_date*, flushed."""
    set_terms(card.id, card.user_id, effective_date, {
        **card_terms(due_day, days), "credit_limit": credit_limit,
    })
    db.session.flush()


def a_visa_with_no_terms(seed_user):
    """A Credit Card owing nothing, its books open before every row here, flushed."""
    card = create_account_of_type(
        seed_user, db.session, "Credit Card", "Visa",
        anchor_balance=Decimal("0.00"), observed_on=date(2026, 1, 2),
    )
    db.session.flush()
    return card


def a_visa(seed_user, *, due_day=27, days=22):
    """:func:`a_visa_with_no_terms`, due on *due_day* and closing *days* before it, flushed.

    Due the 27th, 22 days: it closes on the 5th of every month.
    """
    card = a_visa_with_no_terms(seed_user)
    set_terms(card.id, card.user_id, TERMS_FROM, card_terms(due_day, days))
    db.session.flush()
    return card


def at_29_percent(card):
    """*card*, its APR 29% from before its books open, flushed."""
    set_apr(card.id, date(2025, 1, 1), Decimal("0.29000"))
    db.session.flush()
    return card


def visa_opened_owing(seed_user, amount, opened_on):
    """The card at 29%, its books opened on *opened_on* owing *amount*, flushed."""
    card = create_account_of_type(
        seed_user, db.session, "Credit Card", "Visa",
        anchor_balance=-Decimal(amount), observed_on=opened_on,
    )
    db.session.flush()
    # The factory opens books early, so that any row fits after them.
    restate_account_opening(db.session, card, opened_on)
    set_terms(card.id, card.user_id, TERMS_FROM, card_terms(27, 22))
    return at_29_percent(card)


def _earning(rate, threshold):
    """Every term a version states, earning *rate* and redeemed by itself at *threshold*."""
    return {
        **card_terms(27, 22),
        "cashback_rate": Decimal(rate), "auto_redeem_threshold": threshold,
    }


def visa_earning_cash_back(seed_user, *, opening="3.00", threshold_from_feb=True):
    """A Visa on two versions of its terms, its books open Jan 1 holding *opening* of cash back.

    From Dec 1 2025 it earns 1.50%, redeemed by hand; from Feb 1 2026, 2.00%,
    redeemed by itself at $25.00.  Committed.

    *opening* ``None`` leaves the figure unstated; *threshold_from_feb* ``False``
    keeps the card on its December terms alone.
    """
    card = a_visa_with_no_terms(seed_user)
    set_terms(card.id, card.user_id, TERMS_FROM, _earning("0.0150", None))
    if threshold_from_feb:
        set_terms(card.id, card.user_id, date(2026, 2, 1), _earning("0.0200", Decimal("25.00")))
    db.session.commit()
    standing = account_opening_fact(card.id)
    assert standing.opened_on == date(2026, 1, 1)
    if opening is not None:
        apply_opening_restatement(account=card, opening=BooksOpening(
            standing.opened_on, standing.opening_equity, rewards=Decimal(opening),
        ))
        db.session.commit()
    return card


def named_card_with_no_terms(seed_user, name="Visa"):
    """A Credit Card of *seed_user*'s with no terms version, flushed.

    For a test of its days: it opens holding the figure
    :func:`~tests._test_helpers.create_account_of_type` gives an account none
    is stated for, where :func:`a_visa_with_no_terms` opens owing nothing.
    """
    card = create_account_of_type(seed_user, db.session, "Credit Card", name)
    db.session.flush()
    return card


def named_card(seed_user, name="Visa", *, due_day=27, days=22):
    """:func:`named_card_with_no_terms`, its terms in force from Dec 1 2025, flushed.

    Due the 27th, 22 days: it closes on the 5th of every month.
    """
    card = named_card_with_no_terms(seed_user, name)
    set_terms(card.id, card.user_id, TERMS_FROM, card_terms(due_day, days))
    db.session.flush()
    return card
