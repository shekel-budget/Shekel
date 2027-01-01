"""What the merchants page takes about the stores of a credit card's statement.

ruling#6720 lets one be answered with the card's own Interest or Fee item, step#1038 records its
cash back by itself, and a payment to it is a transfer.  So the list beside each of those holds
only what the door would take, and says why.
"""

import re
from datetime import timedelta

import pytest

from app.enums import CardItemKindEnum, StatementSourceEnum
from app.extensions import db
from app.models.merchant_rule import MerchantRule
from app.services.statement_match import RuleAnswer
from app.services.statement_match._item_lines import item_token
from tests._made_transfers import a_card
from tests._statement_forms import rule_form_controls
from tests._statement_rows import a_bank_line, a_rule, an_import, the_merchant_id
from tests.test_routes.test_statement_merchants._helpers import _page, _url

_CHARGED = "Interest Charge Purchases"

#: The heading over the answers that file money coming in.
_INCOME = "Money coming IN from this merchant"


@pytest.fixture(name="card")
def _card(seed_user):
    """His one credit card."""
    card = a_card(seed_user)
    db.session.commit()
    return card


def _on_the_statement(seed_user, account, store, amount):
    """Record one line of *account*'s card statement, and return its store."""
    line = a_bank_line(
        seed_user,
        an_import(seed_user, account, source=StatementSourceEnum.CAPITAL_ONE_CARD_OFX),
        amount=amount, merchant=store, description=store,
        posted_on=seed_user["bootstrap_period"].start_date + timedelta(days=5),
    )
    db.session.commit()
    return line.merchant_id


def _said(page):
    """Return *page* with every run of white space as one space."""
    return " ".join(page.split())


def _answers(page, merchant_id):
    """Return the markup of the list one store's answer is picked from."""
    return re.search(rf'<select[^>]*?name="rule-{merchant_id}".*?</select>', page, re.S).group(0)


class TestWhatAStoreMayBeAnsweredWith:
    """Only what the door would take."""

    def test_a_payment_takes_only_never(self, auth_client, seed_user, card):
        """The row says it is matched to its transfer; a shop's beside it takes income."""
        payment = _on_the_statement(seed_user, card, "CAPITAL ONE MOBILE PYMT", "800.00")
        shop = _on_the_statement(seed_user, card, "Corner Market", "35.00")

        paid, shopped = (
            _said(_page(auth_client, card.id, edit=store)) for store in (payment, shop)
        )

        assert "matched to the transfer that paid it" in paid and _INCOME not in paid
        assert "matched to the transfer that paid it" not in shopped and _INCOME in shopped

    def test_cash_back_takes_only_never(self, auth_client, seed_user, card):
        """The row says each is recorded by itself."""
        cash_back = _on_the_statement(seed_user, card, "CASH BACK", "15.00")

        page = _page(auth_client, card.id, edit=cash_back)

        assert (
            "This card's statement calls this cash back, so each one is "
            "recorded under the card's Cash back item by itself."
        ) in _said(page)
        assert _INCOME not in page

    @pytest.mark.usefixtures("card")
    def test_a_store_of_checking_is_not_offered_a_cards_item(self, auth_client, seed_user):
        """Only a card charges interest and fees."""
        checking = seed_user["account"]
        store = _on_the_statement(seed_user, checking, _CHARGED, "-19.94")

        page = _page(auth_client, checking.id, edit=store)

        assert "item:" not in _answers(page, store)


class TestACardsOwnItem:
    """Interest or Fee, as the answer about a store."""

    def test_it_is_picked_and_saved(self, auth_client, seed_user, card):
        """From the page's own form, and the row then says where it goes."""
        store = _on_the_statement(seed_user, card, _CHARGED, "-19.94")
        page = _page(auth_client, card.id, edit=store)
        assert ">Interest<" in _said(_answers(page, store))

        saved = auth_client.post(_url(card.id), data={
            **rule_form_controls(page), "csrf_token": "x",
            f"rule-{store}": item_token(CardItemKindEnum.INTEREST),
        })

        assert saved.status_code == 200
        db.session.expire_all()
        (rule,) = db.session.query(MerchantRule).all()
        assert RuleAnswer.of(rule) is RuleAnswer.CARD_ITEM
        assert "This card&#39;s Interest item" in _said(_page(auth_client, card.id))

    def test_opened_again_it_is_the_one_picked(self, auth_client, seed_user, card):
        """So Save pressed on an unchanged row changes nothing."""
        a_rule(seed_user, _CHARGED, card_item=CardItemKindEnum.FEE, account=card)
        db.session.commit()
        store = the_merchant_id(seed_user, _CHARGED, account=card)

        controls = rule_form_controls(_page(auth_client, card.id, edit=store))

        assert controls[f"rule-{store}"] == item_token(CardItemKindEnum.FEE)

    def test_on_an_account_no_longer_a_card_it_is_still_shown(self, auth_client, seed_user):
        """Without a choice of its own the list would stand on another answer, and Save it."""
        store = a_rule(seed_user, _CHARGED, card_item=CardItemKindEnum.FEE).merchant_id
        db.session.commit()

        page = _page(auth_client, seed_user["account"].id, edit=store)

        assert rule_form_controls(page)[f"rule-{store}"] == item_token(CardItemKindEnum.FEE)
        assert "Fee -- this account is not a credit card any more" in _said(page)


def test_an_envelope_he_named_fills_its_own_boxes(auth_client, seed_user, card):
    """Its name and its category come from the one value the rule carries."""
    category = seed_user["categories"]["Groceries"]
    store = a_rule(
        seed_user, "Corner Market", account=card, envelope_name="Snacks", category_id=category.id,
    ).merchant_id
    db.session.commit()

    controls = rule_form_controls(_page(auth_client, card.id, edit=store))

    assert (controls[f"rule_name-{store}"], controls[f"rule_category-{store}"]) == (
        "Snacks", str(category.id),
    )
