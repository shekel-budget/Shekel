"""A card holding one of each thing its balance counts beside its recorded movements.

The one example two files read: ``test_a_cards_books.py``, what its books hand the ledger
(task#4582), and ``test_what_a_balance_is_made_of.py``, what each step of its balance is of
(step#7101).
"""

from datetime import date

from app.extensions import db
from app.models.transaction import Transaction
from tests._card_charges import groceries_envelope, plan_charge, swipe_card
from tests._card_payments import one_off_payment
from tests._card_terms import a_visa
from tests._typed_balances import true_up_card


def card_with_each_kind(seed_user, period):
    """A Visa whose books open Jan 1, 2026 with $0.00 owed, said on Jan 2; none of it marked paid.

    $800.00 of groceries on it dated Jan 3, a $200.00 payment to it dated Jan 5, $60.00 swiped on
    it Jan 5 under an envelope planned on checking, and $600.00 owed, typed Jan 10.

    Args:
        seed_user: The ``seed_user`` fixture.
        period: The paycheck that holds all of it.

    Returns:
        ``(card, bill, payment, envelope)``.
    """
    card = a_visa(seed_user)
    plan_charge(seed_user, card, period, "800.00", date(2026, 1, 3))
    bill = db.session.query(Transaction).filter_by(account_id=card.id).one()
    payment = one_off_payment(seed_user, card, period, "200.00", date(2026, 1, 5))
    envelope = groceries_envelope(seed_user, period, "60.00")
    swipe_card(seed_user, envelope, card, "60.00", date(2026, 1, 5))
    true_up_card(card, "600.00", date(2026, 1, 10))
    return card, bill, payment, envelope
