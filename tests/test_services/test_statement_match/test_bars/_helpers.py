"""The helpers and constants every part of this package shares: the module-level helpers of
``tests/test_services/test_statement_match/test_bars.py``, moved verbatim by ``tools/split``.
"""

from decimal import Decimal

from tests.test_services.test_statement_match._builders import a_bank_line


#: SECU's own category string for a payment to a credit card, verbatim.  22 of
#: the developer's 378 recorded lines carry it.  Written out here rather than
#: imported from the module under test, because a fixture that took the value
#: from the code it grades would still pass if that value were changed to
#: something no statement contains.
CARD_PAYMENT = "Financial Services/Credit Card Payment"


#: What SECU calls the developer's Capital One ACH payments -- and the second
#: spelling it used for the same payee between 2026-01-22 and 2026-02-17, which
#: is why a rule keyed on the merchant string is not by itself a guard.
CARD_MERCHANT = "Capital One Credit Card"


OLD_CARD_MERCHANT = "Capital One Mobile Pmt"


def _a_card_payment(seed_user, statement, *, amount="-793.23", sequence=0,
                    merchant=CARD_MERCHANT):
    """Stage one bank line shaped like a Capital One ACH payment."""
    return a_bank_line(
        seed_user, statement, amount=amount, sequence_in_group=sequence,
        description=f"ACH DEBIT CAPITAL ONE      MOBILE PMT ({merchant})",
        merchant=merchant, source_category=CARD_PAYMENT,
    )


def _a_swipe(seed_user, statement, *, amount="-25.00", sequence=0,
             merchant="Food Lion"):
    """Stage one bank line shaped like an ordinary card swipe."""
    return a_bank_line(
        seed_user, statement, amount=amount, sequence_in_group=sequence,
        description=f"POINT OF SALE DEBIT {merchant}", merchant=merchant,
        source_category="Food & Drink/Groceries",
    )


def the_bar(bars, merchant_id):
    """Return the bar on a merchant whose lines are barred alike both ways.

    :meth:`~app.services.statement_match.CreationBars.bar_for` asks a line's
    direction, for a payment to a card and one returned; every bar this package
    grades is the merchant's alone, so both directions are asked and must agree.
    """
    out, back = (
        bars.bar_for(amount=Decimal(amount), merchant_id=merchant_id)
        for amount in ("-25.00", "25.00")
    )
    assert out is back
    return out
