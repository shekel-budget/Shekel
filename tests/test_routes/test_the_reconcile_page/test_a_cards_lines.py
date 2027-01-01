"""What only a credit card's statement holds: payments to it, cash back, refunds and its charges.

ruling#5048, ruling#5568, ruling#6720.  Money coming in on a card is never income.  A payment
came from an account of his, cash back is the card's own, and a refund goes back in the envelope
it was spent from; interest and fees are the card's own items.  The service's half is
``test_statement_match``'s ``test_money_in_on_a_card.py`` and ``test_a_cards_own_charges.py``.
"""

from datetime import timedelta
from decimal import Decimal

import pytest

from app.enums import CardItemKindEnum, StatementSourceEnum
from app.extensions import db
from app.models.transaction import Transaction
from app.services.card_item import held_item
from tests._card_items import charged_under, held_cash_back_item, redeemed_by_hand
from tests._empty import EMPTY_LIST
from tests._events import all_events, purchases_of, share_for
from tests._ledger_rows import a_transaction
from tests._made_transfers import a_card
from tests._statement_rows import a_bank_line, a_rule, an_import
from tests._bank_page import BankPage
from tests.test_routes._reconcile_page import ReconcilePage

_PAYMENT = "CAPITAL ONE MOBILE PYMT"
_CASH_BACK = "CASH BACK"
_INTEREST_CHARGED = "INTEREST CHARGE:PURCHASES"


@pytest.fixture(name="card")
def _card(seed_user):
    """His one credit card, $500.00 owed on it."""
    card = a_card(seed_user)
    db.session.commit()
    return card


def _on_the_card(seed_user, card, store, amount):
    """Record one line of the card's statement, five days into the paycheck."""
    line = a_bank_line(
        seed_user, an_import(seed_user, card, source=StatementSourceEnum.CAPITAL_ONE_CARD_OFX),
        amount=amount, merchant=store, description=store,
        posted_on=seed_user["bootstrap_period"].start_date + timedelta(days=5),
    )
    db.session.commit()
    return line


def _the_one_item():
    """Return the one item his books hold."""
    db.session.expire_all()
    (item,) = db.session.query(Transaction).all()
    return item


def test_a_payment_can_only_have_come_from_an_account_of_his(auth_client, seed_user, card):
    """Nothing adds it: it is a transfer from Checking, or one already on his grid."""
    line = _on_the_card(seed_user, card, _PAYMENT, "800.00")

    page = BankPage.opened(auth_client, card)

    assert page.buttons(line.id) == ["Transfer", "Skip"]
    assert page.offers(line.id, f"other_account-{line.id}") == {
        "Checking": str(seed_user["account"].id),
    }
    assert "Which account did it come from?" in page.says(line.id)


class TestCashBack:
    """It goes under the card's own Cash back item, with that item's category."""

    def test_its_button_never_names_a_category_a_rule_does(self, auth_client, seed_user, card):
        """A rule says Salary, and the item has no category, so neither has what is recorded."""
        line = _on_the_card(seed_user, card, _CASH_BACK, "15.00")
        a_rule(
            seed_user, _CASH_BACK, account=card,
            income_category_id=seed_user["categories"]["Salary"].id,
        )
        db.session.commit()
        page = BankPage.opened(auth_client, card)
        assert "Cash backno category" in page.says(line.id)

        assert page.press("Cash back", line.id).ids("done") == [line.id]

        item = _the_one_item()
        assert (item.account_id, item.template_id, item.category_id) == (
            card.id, held_cash_back_item(card.id).id, None,
        )

    def test_taken_back_raises_what_he_owes(self, auth_client, seed_user, card):
        """$15.00 the card took back; an envelope stands by, and is not offered it."""
        a_transaction(seed_user, name="Groceries", amount="200.00", is_envelope=True)
        line = _on_the_card(seed_user, card, _CASH_BACK, "-15.00")
        page = BankPage.opened(auth_client, card)
        assert page.buttons(line.id) == ["Cash back taken back", "Skip"]

        assert page.press("Cash back taken back", line.id).ids("done") == [line.id]

        (taken,) = all_events()
        assert taken.amount == Decimal("15.00")
        assert db.session.get(Transaction, taken.shares[0].plan.id).template_id == (
            held_cash_back_item(card.id).id
        )

    def test_he_is_asked_about_what_he_recorded_himself(self, auth_client, seed_user, card):
        """$14.00 of it written down as income on the card, for the bank's $15.00."""
        a_transaction(seed_user, name="Rewards", amount="14.00", income=True, account=card)
        line = _on_the_card(seed_user, card, _CASH_BACK, "15.00")

        said = BankPage.opened(auth_client, card).says(line.id)

        assert "Could it be this one? Rewards ($14.00) is planned on Everyday Card" in said
        # It is no redemption, so the line cannot be matched to it.
        assert "It's this one" not in said

    def test_it_is_matched_to_cash_back_alone(self, auth_client, seed_user, card):
        """$12.00 he redeemed is listed, and the $14.00 of income beside it is not."""
        line = _on_the_card(seed_user, card, _CASH_BACK, "15.00")
        redeemed_by_hand(seed_user, card, "12.00", on=line.posted_on)
        a_transaction(seed_user, name="Rewards", amount="14.00", income=True, account=card)
        db.session.commit()
        page = ReconcilePage(auth_client, card)

        page.redraws(line)

        assert list(page.page.items(line.id)) == ["Cash back: Redeemed by hand"]
        assert (
            "Your card's statement calls this cash back, so only cash back already recorded for "
            "this card is listed."
        ) in page.says(line)
        page.redraws(line, **{f"q-{line.id}": "Rewards"})
        assert "None of your cash back with no bank line yet matches that." in page.says(line)

    def test_what_two_of_them_leave_over_goes_on_one_of_them(self, auth_client, seed_user, card):
        """$5.00 + $6.00 for $15.00 leaves $4.00, which cannot be an item outside Cash back."""
        line = _on_the_card(seed_user, card, _CASH_BACK, "15.00")
        for amount in ("5.00", "6.00"):
            redeemed_by_hand(seed_user, card, amount, on=line.posted_on)

        page = ReconcilePage(auth_client, card).picks(line, "5.00", "6.00")

        choices = page.page.choices(line.id, f"consent-{line.id}")
        (of_its_own,) = [value for value, said in choices.items() if "item of its own" in said]
        assert "cannot be recorded outside this card's Cash back item" in choices[of_its_own]
        assert len(choices) == 3
        assert set(page.page.boxes(line.id, f"consent-{line.id}")) == (
            choices.keys() - {of_its_own}
        )

    def test_what_he_redeemed_at_that_amount_is_its_yes(self, auth_client, seed_user, card):
        """The $15.00 is suggested, and with no other of it there is no list to look in."""
        line = _on_the_card(seed_user, card, _CASH_BACK, "15.00")
        redeemed_by_hand(seed_user, card, "15.00", on=line.posted_on)

        page = BankPage.opened(auth_client, card, open=line.id)

        assert "On my grid already" not in page.says(line.id)
        assert page.press("Yes", line.id, script=False).ids("done") == [line.id]
        assert [one.amount for one in all_events()] == [Decimal("-15.00")]

    def test_it_came_from_no_account_of_his(self, auth_client, seed_user, card):
        """Checking picked for it by hand is not found; for a store's refund it is answered."""
        cash_back = _on_the_card(seed_user, card, _CASH_BACK, "15.00")
        refund = _on_the_card(seed_user, card, "Hardware Store", "14.00")

        def asks(line):
            return auth_client.post(
                f"/accounts/{card.id}/statements/reconcile/line/{line.id}/transfer",
                data={f"other_account-{line.id}": seed_user["account"].id},
            ).status_code

        assert (asks(cash_back), asks(refund)) == (404, 200)


def test_a_refund_goes_back_in_the_envelope_he_picks(auth_client, seed_user, card):
    """$35.00 back from the market, in Groceries of Checking's paycheck."""
    groceries = a_transaction(seed_user, name="Groceries", amount="200.00", is_envelope=True)
    line = _on_the_card(seed_user, card, "Corner Market", "35.00")
    page = BankPage.opened(auth_client, card)
    assert "Money in" not in page.buttons(line.id)

    assert page.press("Groceries", line.id).ids("done") == [line.id]

    (refunded,) = all_events()
    assert share_for(refunded, groceries).amount == Decimal("-35.00")
    assert refunded.side.account_id == card.id


def test_a_deposit_a_rule_names_a_category_for_is_a_credit_on_the_card(
    auth_client, seed_user, card,
):
    """$35.00 a store's rule files under Salary: his Yes records it on the card, in no envelope."""
    salary = seed_user["categories"]["Salary"]
    a_rule(seed_user, "Town Rebate", account=card, income_category_id=salary.id)
    line = _on_the_card(seed_user, card, "Town Rebate", "35.00")
    page = BankPage.opened(auth_client, card)
    assert "Credit on this card" in page.says(line.id)
    assert "Money in" not in page.says(line.id)

    assert page.press("Yes", line.id).ids("done") == [line.id]

    item = _the_one_item()
    assert (item.category_id, item.account_id) == (salary.id, card.id)
    (credited,) = all_events()
    assert share_for(credited, item).amount == Decimal("35.00")


class TestInterestAndFees:
    """The card's own items, which its lines alone may go under."""

    @pytest.mark.parametrize("amount", ["-19.94", "19.94"], ids=["charged", "given back"])
    def test_a_card_offers_both_beside_his_envelopes(self, auth_client, seed_user, card, amount):
        """Whichever way the money went."""
        a_transaction(seed_user, name="Groceries", amount="200.00", is_envelope=True)
        line = _on_the_card(seed_user, card, _INTEREST_CHARGED, amount)

        page = BankPage.opened(auth_client, card)

        assert page.buttons(line.id)[:3] == ["Groceries", "Fee", "Interest"]

    @pytest.mark.usefixtures("card")
    def test_checking_offers_neither(self, auth_client, seed_user):
        """Only a card charges them."""
        line = _on_the_card(seed_user, seed_user["account"], _INTEREST_CHARGED, "-19.94")

        page = BankPage.opened(auth_client, seed_user["account"])

        assert not {"Fee", "Interest"} & set(page.buttons(line.id))

    def test_a_stores_rule_puts_it_there_with_one_yes(self, auth_client, seed_user, card):
        """The rule says Interest, and the line says so before he presses."""
        a_rule(
            seed_user, _INTEREST_CHARGED, card_item=CardItemKindEnum.INTEREST, account=card,
        )
        line = _on_the_card(seed_user, card, _INTEREST_CHARGED, "-19.94")
        page = BankPage.opened(auth_client, card)
        assert "Interest" in page.row(line.id)

        assert page.press("Yes", line.id).ids("done") == [line.id]

        item = _the_one_item()
        assert item.template_id == held_item(card.id, CardItemKindEnum.INTEREST).id
        assert [one.amount for one in purchases_of(item)] == [Decimal("19.94")]

    def test_he_is_asked_about_what_is_already_there(self, auth_client, seed_user, card):
        """He wrote down $19.94 of interest while the page was open; the bank has $20.10.

        Interest is refused and asks about it, and Fee, which holds nothing, would not have
        been.  Said to be another charge, both stand.
        """
        line = _on_the_card(seed_user, card, _INTEREST_CHARGED, "-20.10")
        page = BankPage.opened(auth_client, card)
        by_hand = charged_under(
            seed_user, [seed_user["bootstrap_period"]], card, CardItemKindEnum.INTEREST,
            ("19.94", line.posted_on, None),
        )

        refused = page.press("Interest", line.id)

        assert len(refused.refusals(line.id)) == 1
        assert "$19.94" in refused.says(line.id)
        db.session.expire_all()
        assert [one.amount for one in purchases_of(by_hand)] == [Decimal("19.94")]
        assert refused.press("Interest", line.id).refusals(line.id) == EMPTY_LIST
        db.session.expire_all()
        assert sorted(one.amount for one in purchases_of(by_hand)) == [
            Decimal("19.94"), Decimal("20.10"),
        ]
