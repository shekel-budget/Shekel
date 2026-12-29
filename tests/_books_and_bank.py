"""A card whose books run ahead of its statement: a charge ticked or put on the card that the bank
has not shown, beside one it has.
"""

from datetime import date
from decimal import Decimal

from app.extensions import db
from app.models.statement_import import BankStatementLine
from app.models.transaction import Transaction
from app.services.card_terms import set_terms
from tests._card_charges import pharmacy_put_on_the_card, plan_charge, swiped_from_checking
from tests._card_terms import TERMS_FROM, card_terms
from tests._statement_rows import seed_import
from tests._test_helpers import create_account_via_service
from tests._typed_balances import true_up_card


def visa_opened_jan_14(seed_user):
    """A card whose books open Jan 14 owing nothing, closing on the 5th, due on the 27th."""
    card = create_account_via_service(
        seed_user, db.session, "Credit Card", "Visa", Decimal("0.00"), date(2026, 1, 14),
    )
    set_terms(card.id, card.user_id, TERMS_FROM, card_terms(27, 22))
    db.session.commit()
    return card


def charge_the_bank_has_not_shown(how, seed_user, seed_periods):
    """A $250.00 bill the bank shows and $55.00 it does not yet, the card's file imported.

    The example of ruling#5371, which
    :mod:`tests.test_services.test_books_vs_bank_names_what_waits` works by hand.
    *how* ``"cc_tick"`` buys the $55.00 on the card; else Credit puts it there.

    Returns:
        ``(card, the $55.00's movement, the bill)``: the movement is the purchase ticked
        CC, or the payment Credit put on the card; the bill is the $250.00 row.
    """
    card = visa_opened_jan_14(seed_user)
    plan_charge(seed_user, card, seed_periods[1], "250.00", date(2026, 1, 17))
    if how == "cc_tick":
        movement = swiped_from_checking(seed_user, seed_periods, card, date(2026, 1, 18))
    else:
        movement = pharmacy_put_on_the_card(seed_user, seed_periods, date(2026, 1, 18))
    true_up_card(card, "250.00", date(2026, 1, 20))
    seed_import(
        card, stated="-250.00", effective_on=date(2026, 1, 21), proved=True,
        lines=[(date(2026, 1, 17), "-250.00")], period=(date(2026, 1, 15), date(2026, 1, 21)),
        file_name="jan.ofx",
    )
    db.session.commit()
    bill = db.session.query(Transaction).filter_by(account_id=card.id).one()
    return card, movement, bill


def bank_line_on(card, day):
    """*card*'s one bank line posted *day*."""
    return (
        db.session.query(BankStatementLine)
        .filter_by(account_id=card.id, posted_on=day)
        .one()
    )
