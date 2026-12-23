"""The import's receipt over the lines a standing rule did not file (task#6030).

The receipt is one paragraph, printed once after an import.  Each line held back
says why, and what to do about a row on another account is said once after them
all, because a card's first file can hold back many.

The figures and the names are made up.
"""

from datetime import date

from app.routes.accounts._statement_receipt import filing_sentence
from app.services.statement_match import file_new_swipes
from tests._cards import add_card
from tests.test_services.test_statement_match._builders import (
    a_bank_line,
    a_purchase,
    a_rule,
    a_scope,
    a_transaction,
    an_envelope,
    an_import,
)

_DAY = date(2024, 1, 10)


def _receipt(seed_user, account, *lines):
    """Import *lines*, ``(merchant, amount)`` each, and return the rules' receipt."""
    statement = an_import(seed_user, account)
    for merchant, amount in lines:
        a_bank_line(
            seed_user, statement, amount=amount, merchant=merchant,
            posted_on=_DAY, description=f"POINT OF SALE ({merchant})",
        )
    return filing_sentence(
        file_new_swipes(a_scope(seed_user, account), statement.id),
    )


def test_what_to_do_about_another_account_is_said_once(
    app, db, seed_user,  # pylint: disable=unused-argument
):
    """Two charges held back by two shops on Checking: two reasons, one piece of advice."""
    card = add_card(seed_user, "Everyday Card")
    for merchant, name, amount in (
        ("Food Lion", "Groceries", "50.00"), ("Shell", "Gas", "30.00"),
    ):
        envelope = an_envelope(seed_user, name=name)
        a_purchase(
            seed_user, envelope, amount=amount, description=merchant,
            purchased_on=_DAY,
        )
        a_rule(
            seed_user, merchant, template_id=envelope.template_id, account=card,
        )

    said = _receipt(
        seed_user, card, ("Food Lion", "-54.12"), ("Shell", "-31.00"),
    )

    assert said == (
        "  2 line(s) this import would have filed were left for you to review "
        "instead: your records already hold $50.00 leaving that you have "
        "matched to no bank line, on Checking, so recording it automatically "
        "could count the same money twice; your records already hold $30.00 "
        "leaving that you have matched to no bank line, on Checking, so "
        "recording it automatically could count the same money twice.  If a "
        "line is money on another account, do not add it too.  Change that row "
        "on the grid so it is on Everyday Card, and you can match it here.  If "
        "the row gives you no way to change its account, delete it and record "
        "it once on Everyday Card.  If a line is separate, say so when you add "
        "it."
    )


def test_a_reason_that_is_a_whole_sentence_ends_in_ONE_full_stop(
    app, db, seed_user,  # pylint: disable=unused-argument
):
    """A $312.00 deposit beside $300.00 received, both on Checking: no advice after it."""
    a_transaction(seed_user, name="Acme refund", amount="300.00", income=True)
    a_rule(
        seed_user, "Acme",
        income_category_id=seed_user["categories"]["Salary"].id,
    )

    said = _receipt(seed_user, seed_user["account"], ("Acme", "312.00"))

    assert said == (
        "  1 line(s) this import would have filed were left for you to review "
        "instead: Your rule says this is income, and your records already hold "
        "$300.00 arriving that no bank line explains, named for Acme or dated "
        "near it, so recording it automatically could count the same money "
        "twice.  Match it against those rows before recording it as something "
        "new."
    )
