"""What the cases stage: a bank line, and the item of his it could be."""

from datetime import date
from decimal import Decimal

from app.extensions import db
from app.models.account import Account
from tests._ledger_rows import a_purchase
from tests._plans import a_plan
from tests._statement_rows import a_bank_line, an_import, seed_import

#: The day every line here is posted unless its case says another: the seeded paycheck's third.
POSTED = date(2024, 1, 7)

#: How the page writes it.
POSTED_SAID = "Jan 7, 2024"

#: What a bank files a payment to a credit card under.
CARD_PAYMENT = "Financial Services/Credit Card Payment"


def a_line(seed_user, merchant, amount, *, account=None, posted_on=POSTED, **more):
    """Record one line of the bank's, as an import would, and commit it.

    Args:
        seed_user: The seeded user bundle.
        merchant: The store, which is what the page calls the line.
        amount: Signed, positive into the account.
        account: Whose statement; the seeded checking one by default.
        posted_on: The bank's day for it.
        **more: What :func:`~tests._statement_rows.a_bank_line` takes by name.
    """
    line = a_bank_line(
        seed_user, an_import(seed_user, account), amount=amount, merchant=merchant,
        description=f"POINT OF SALE DEBIT ({merchant})", posted_on=posted_on, **more,
    )
    db.session.commit()
    return line


def a_bill_and_its_line(seed_user, name="Electricity", merchant="Duke Energy", amount="180.00"):
    """Stage a bill not paid yet and its line at the same amount: a match the shared Yes covers.

    Returns:
        ``(bill, line)``.
    """
    bill = a_plan(seed_user, name, amount)
    return bill, a_line(seed_user, merchant, f"-{amount}")


def a_purchase_the_bank_has_at(seed_user, envelope, bank, *, typed="50.00", store="Kroger"):
    """Stage a purchase he typed and its line at another amount: a match with its own Yes.

    Returns:
        ``(purchase, line)``.
    """
    purchase = a_purchase(seed_user, envelope, amount=typed, description=store)
    return purchase, a_line(seed_user, store, f"-{bank}")


def a_bank_balance(seed_user, stated):
    """Record an import of no lines that says Checking held *stated* on :data:`POSTED`."""
    seed_import(
        db.session.get(Account, seed_user["account"].id),
        stated=str(Decimal(stated)), effective_on=POSTED, period=(POSTED, POSTED),
    )
    db.session.commit()
