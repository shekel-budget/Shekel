"""The line that could be money he already has: what it asks about, and what his answer does.

ruling#5151, ruling#6153, step#5197 and the card's Decision on asking first.  The items it could
be are named before his envelopes are offered, and *None of these* is about exactly the ones
named: what the books hold by the press that it did not name is asked about then.
"""

from decimal import Decimal

import pytest

from app.extensions import db
from app.models.transaction import Transaction
from tests._cards import add_card
from tests._empty import EMPTY_LIST
from tests._events import all_events
from tests._filed_lines import an_envelope
from tests._ledger_rows import a_purchase, a_transaction
from tests._statement_rows import a_rule
from tests._bank_page import BankPage
from tests.test_routes.test_the_reconcile_page._lines import a_line

_STORE = "Food Lion"


@pytest.fixture(name="groceries")
def _groceries(seed_user):
    """His Groceries envelope of this paycheck."""
    return an_envelope(seed_user)


def _amounts():
    """Return every purchase and payment on his books, by amount."""
    db.session.expire_all()
    return sorted(one.amount for one in all_events())


def _asked_about(page, line_id):
    """Return the items one line names under its question."""
    return [
        item.text() for held in page.line(line_id).inside("bank-held-items")
        for item in held.children
    ]


class TestWhatItNames:
    """Before anything is pressed."""

    def test_two_purchases_named_for_the_store(self, auth_client, seed_user, groceries):
        """One question about both, with nothing answered for him."""
        for amount in ("50.00", "12.00"):
            a_purchase(seed_user, groceries, amount=amount, description=_STORE)
        line = a_line(seed_user, _STORE, "-54.12")

        page = BankPage.opened(auth_client, seed_user["account"])

        assert sorted(_asked_about(page, line.id)) == [
            "Groceries: Food Lion $12.00", "Groceries: Food Lion $50.00",
        ]
        assert "Could it be one of these?" in page.says(line.id)
        assert page.ticked(line.id, f"held-{line.id}") == EMPTY_LIST

    @pytest.mark.usefixtures("groceries")
    def test_nothing_where_there_is_nothing(self, auth_client, seed_user):
        """An envelope with no purchase in it."""
        line = a_line(seed_user, _STORE, "-54.12")

        page = BankPage.opened(auth_client, seed_user["account"])

        assert "Could it be" not in page.says(line.id)
        assert _asked_about(page, line.id) == EMPTY_LIST

    def test_money_back_and_money_in(self, auth_client, seed_user):
        """$20.00 back from Amazon for the bank's $28.29, and a salary for a deposit."""
        improvement = an_envelope(seed_user, name="Home Improvement")
        a_purchase(seed_user, improvement, amount="-20.00", description="Amazon")
        a_transaction(seed_user, name="Salary", amount="2473.38", income=True)
        a_rule(seed_user, "Amazon", template_id=improvement.template_id)
        refund = a_line(seed_user, "Amazon", "28.29")
        deposit = a_line(seed_user, "Some Employer", "2600.00")

        page = BankPage.opened(auth_client, seed_user["account"])

        assert "Home Improvement: Amazon $20.00" in _asked_about(page, refund.id)
        # No rule says what the deposit is, so it could be anything that arrives.
        assert sorted(_asked_about(page, deposit.id)) == [
            "Home Improvement: Amazon $20.00",
            "Salary $2,473.38, planned in the 01/05 - 01/18 paycheck",
        ]

    def test_one_the_page_suggests_for_another_line(self, auth_client, seed_user, groceries):
        """$50.00 for Food Lion is suggested for Shell's $50.00, on the amount and day alone."""
        a_purchase(seed_user, groceries, amount="50.00", description=_STORE)
        shell = a_line(seed_user, "Shell", "-50.00")
        line = a_line(seed_user, _STORE, "-54.12", posted_on=shell.posted_on)

        page = BankPage.opened(auth_client, seed_user["account"])

        assert page.ids("together") == [shell.id]
        assert _asked_about(page, line.id) == [
            "Groceries: Food Lion $50.00, suggested for Shell on Jan 7, 2024",
        ]


@pytest.mark.parametrize("holds_one", [True, False])
def test_a_rules_yes_waits_for_his_answer(auth_client, seed_user, groceries, holds_one):
    """The store's rule names Groceries, which may hold this purchase already.

    With nothing in it that the line could be, the rule's Yes is there.
    """
    if holds_one:
        a_purchase(seed_user, groceries, amount="50.00", description=_STORE)
    a_rule(seed_user, _STORE, template_id=groceries.template_id)
    line = a_line(seed_user, _STORE, "-54.12")

    page = BankPage.opened(auth_client, seed_user["account"])

    assert ("Yes" in page.buttons(line.id)) is not holds_one


class TestAPurchaseTypedWhileThePageWasOpen:
    """The page named nothing; by the press Groceries holds a $50.00 shop."""

    @pytest.fixture(name="line")
    def _line(self, seed_user):
        """The bank's $54.12."""
        return a_line(seed_user, _STORE, "-54.12")

    @staticmethod
    def _shops(seed_user, envelope, description="weekly shop"):
        """Type $50.00 into *envelope*, as his wife does on her phone."""
        a_purchase(seed_user, envelope, amount="50.00", description=description)
        db.session.commit()

    def test_is_asked_about_and_his_envelope_is_marked(
        self, auth_client, seed_user, groceries, line,
    ):
        """Nothing is added until he answers; pressed again from the line, it is, once."""
        page = BankPage.opened(auth_client, seed_user["account"])
        self._shops(seed_user, groceries)

        asked = page.press("Groceries", line.id)

        assert len(asked.refusals(line.id)) == 1
        assert _asked_about(asked, line.id) == ["Groceries: weekly shop $50.00"]
        (marked,) = asked.line(line.id).inside("bank-picked")
        assert "Groceries" in marked.text()
        assert _amounts() == [Decimal("50.00")]
        assert asked.press("Groceries", line.id).ids("done") == [line.id]
        assert _amounts() == [Decimal("50.00"), Decimal("54.12")]

    def test_the_envelope_he_pressed_stands_over_his_rules(
        self, auth_client, seed_user, groceries, line,
    ):
        """The rule names Groceries, and he pressed Pets."""
        pets = an_envelope(seed_user, name="Pets")
        a_rule(seed_user, _STORE, template_id=groceries.template_id)
        db.session.commit()
        page = BankPage.opened(auth_client, seed_user["account"])
        self._shops(seed_user, pets, "Target")

        asked = page.press("Pets", line.id)

        (marked,) = asked.line(line.id).inside("bank-picked")
        assert "Pets" in marked.text()

    def test_what_he_typed_for_a_new_envelope_is_kept(
        self, auth_client, seed_user, groceries, line,
    ):
        """Neither its name nor its category is what the page starts them on."""
        rent = str(seed_user["categories"]["Rent"].id)
        page = BankPage.opened(auth_client, seed_user["account"])
        self._shops(seed_user, groceries, _STORE)

        asked = page.press("Make it", line.id, typed={
            f"envelope_name-{line.id}": "Shop", f"category_id-{line.id}": rent,
        })

        assert len(asked.refusals(line.id)) == 1
        fields = dict(asked.sent("Make it", line.id)[1])
        assert (fields[f"envelope_name-{line.id}"], fields[f"category_id-{line.id}"]) == (
            "Shop", rent,
        )
        assert db.session.query(Transaction).filter_by(name="Shop").count() == 0


def test_a_salary_typed_while_the_page_was_open_is_asked_about(auth_client, seed_user):
    """$2,473.38 written down, $2,400.00 paid in; both stand once he says they are two."""
    line = a_line(seed_user, "Some Employer", "2400.00")
    page = BankPage.opened(auth_client, seed_user["account"])
    a_transaction(seed_user, name="Salary", amount="2473.38", income=True)
    db.session.commit()

    asked = page.press("Money in", line.id)

    assert _asked_about(asked, line.id) == [
        "Salary $2,473.38, planned in the 01/05 - 01/18 paycheck",
    ]
    assert _amounts() == EMPTY_LIST
    assert asked.press("Money in", line.id).ids("done") == [line.id]
    assert _amounts() == [Decimal("2400.00")]


class TestAnItemOnAnotherAccount:
    """On the card's page, a purchase he wrote down as paid from Checking."""

    @pytest.fixture(name="card")
    def _card(self, seed_user):
        """His card, whose statement the line is on."""
        return add_card(seed_user, "Everyday Card")

    def test_he_is_told_what_to_do_about_it(self, auth_client, seed_user, groceries, card):
        """$50.00 on Checking for the card's $54.12, which the rule would put in Groceries.

        A bank line is matched on its own account alone, so *It's this one* is not there; said
        to be another purchase, it is added beside the first.
        """
        a_purchase(seed_user, groceries, amount="50.00", description=_STORE)
        a_rule(seed_user, _STORE, template_id=groceries.template_id, account=card)
        line = a_line(seed_user, _STORE, "-54.12", account=card)
        page = BankPage.opened(auth_client, card)

        said = page.says(line.id)
        assert "Groceries: Food Lion ($50.00) is on Checking." in said
        assert "Change that item on the grid so it is on Everyday Card" in said
        assert "It's this one" not in said and "Yes" not in page.buttons(line.id)

        assert page.press("Groceries", line.id).ids("done") == [line.id]
        assert _amounts() == [Decimal("50.00"), Decimal("54.12")]

    @pytest.mark.parametrize("there, named", [("Target", False), (_STORE, True)])
    def test_is_asked_about_for_its_name_alone(
        self, auth_client, seed_user, card, there, named,
    ):
        """$50.00 on the card and $60.00 on Checking, both in Household (ruling#6153).

        Pressing Household asks about the card's own whatever it is called, and about the one
        on Checking where it is called for the store.
        """
        household = an_envelope(seed_user, name="Household")
        line = a_line(seed_user, _STORE, "-54.12", account=card)
        page = BankPage.opened(auth_client, card)
        a_purchase(seed_user, household, amount="50.00", description="Target", account=card)
        a_purchase(seed_user, household, amount="60.00", description=there)
        db.session.commit()

        asked = page.press("Household", line.id)

        assert len(asked.refusals(line.id)) == 1
        assert "Household: Target" in asked.says(line.id)
        assert ("($60.00) is on Checking" in asked.says(line.id)) is named
