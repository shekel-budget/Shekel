"""*Always put La Cocina there?*, asked under the line just answered.

step#7759.  Which answers a rule could give is the service's own cases
(``tests/test_services/test_statement_match/test_offered_rules.py``).  These hold what the page
asks, and what each answer to it leaves behind.
"""

import pytest

from app.extensions import db
from app.models.merchant_rule import MerchantRule
from tests._empty import EMPTY_LIST
from tests._filed_lines import an_envelope
from tests._ledger_rows import a_purchase
from tests._made_transfers import a_card
from tests._statement_rows import a_rule, the_merchant_id
from tests._bank_page import BankPage
from tests.test_routes.test_the_reconcile_page._lines import a_line

_ASKED = "Always put La Cocina there?"


def _rules():
    """Every rule stored: its store, and the envelope or the name it gives."""
    return [
        (one.merchant_id, one.template_id, one.envelope_name)
        for one in db.session.query(MerchantRule).order_by(MerchantRule.id)
    ]


@pytest.fixture(name="put_in_dining")
def _put_in_dining(auth_client, seed_user):
    """La Cocina's line just put in Dining: the envelope, the line, and what the press said."""
    dining = an_envelope(seed_user, name="Dining")
    line = a_line(seed_user, "La Cocina", "-31.34")
    page = BankPage.opened(auth_client, seed_user["account"])
    return dining, line, page.press("Dining", line.id)


def test_yes_records_the_rule_and_the_line_says_so(seed_user, put_in_dining):
    """The next import puts La Cocina in Dining with no press."""
    dining, line, answer = put_in_dining
    assert _ASKED in answer.says(line.id)
    assert _rules() == EMPTY_LIST, "asking records nothing"

    told = answer.press("Yes, always", line.id)

    assert told.status == 200
    assert _rules() == [(the_merchant_id(seed_user, "La Cocina"), dining.template_id, None)]
    assert told.ids("done") == [line.id]
    assert _ASKED not in told.says(line.id)
    (said,) = told.line(line.id).inside("bank-note")
    assert "La Cocina" in said.text() and "Dining" in said.text()


def test_a_new_envelope_is_made_by_name_each_time(auth_client, seed_user):
    """He made Date night for this one; the rule makes it in a paycheck that has none."""
    line = a_line(seed_user, "La Cocina", "-31.34")
    page = BankPage.opened(auth_client, seed_user["account"])

    page.press("Make it", line.id, typed={
        f"envelope_name-{line.id}": "Date night",
        f"category_id-{line.id}": seed_user["categories"]["Groceries"].id,
    }).press("Yes, always", line.id)

    assert _rules() == [(the_merchant_id(seed_user, "La Cocina"), None, "Date night")]


def test_a_cards_fee_is_asked_about_too(auth_client, seed_user):
    """The next one goes under the card's own item by itself."""
    card = a_card(seed_user)
    line = a_line(seed_user, "Past Due Fee", "-29.00", account=card)

    told = BankPage.opened(auth_client, card).press("Fee", line.id).press("Yes, always", line.id)

    assert told.status == 200
    (rule,) = db.session.query(MerchantRule)
    assert (rule.account_id, rule.card_item_kind_id is None) == (card.id, False)


def test_a_store_with_a_rule_is_not_asked_about(auth_client, seed_user):
    """He put it somewhere else this once, and the rule stands."""
    groceries, _dining = an_envelope(seed_user), an_envelope(seed_user, name="Dining")
    a_rule(seed_user, "La Cocina", template_id=groceries.template_id)
    line = a_line(seed_user, "La Cocina", "-31.34")
    page = BankPage.opened(auth_client, seed_user["account"])

    answer = page.press("Dining", line.id)

    assert "Dining" in answer.row(line.id)
    assert "Always put" not in answer.says(line.id)


def test_a_yes_on_a_page_left_open_says_it_is_the_rule_already(put_in_dining):
    """He pressed it, went back, and pressed it again."""
    _dining, line, answer = put_in_dining
    answer.press("Yes, always", line.id)

    again = answer.press("Yes, always", line.id)

    assert "That was already your rule for this store." in again.says(line.id)
    assert len(_rules()) == 1


def test_it_is_asked_and_answered_with_no_script(auth_client, seed_user):
    """Each press is answered with the page, and No leads back to it."""
    dining = an_envelope(seed_user, name="Dining")
    line = a_line(seed_user, "La Cocina", "-31.34")

    page = BankPage.opened(auth_client, seed_user["account"]).press(
        "Dining", line.id, script=False,
    )
    told = page.press("Yes, always", line.id, script=False)

    assert _ASKED in page.says(line.id)
    assert "What was this?" in told.html, "the whole page"
    assert _rules() == [(the_merchant_id(seed_user, "La Cocina"), dining.template_id, None)]


def test_a_line_that_was_refused_is_not_asked_about(auth_client, seed_user):
    """His wife typed a $30.00 lunch in Dining after the page was drawn: nothing is in Dining for
    this line yet, so there is nothing to always do."""
    dining = an_envelope(seed_user, name="Dining")
    line = a_line(seed_user, "La Cocina", "-31.34")
    page = BankPage.opened(auth_client, seed_user["account"])
    a_purchase(seed_user, dining, amount="30.00", description="lunch")
    db.session.commit()

    refused = page.press("Dining", line.id)

    assert len(refused.refusals(line.id)) == 1
    assert "Always put" not in refused.html
    assert _ASKED in refused.press("Dining", line.id).says(line.id)
