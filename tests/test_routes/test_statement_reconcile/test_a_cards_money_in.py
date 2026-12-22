"""What the page says and does with money coming in on a credit card.

task#5052 of ``bank_import:X-hf`` (card step#1242), ruling#5048.
The service's half is ``test_statement_match/test_money_in_on_a_card.py``; what
only a render and a browser's own submission can grade is here: which pane each
kind of line gets, that this page calls none of it income, and that the bytes
the page emits do what the pane says.
"""

from datetime import timedelta
from decimal import Decimal

import pytest
from werkzeug.datastructures import MultiDict

from app.enums import StatementSourceEnum
from app.models.transaction import Transaction
from app.services.card_cash_back import held_cash_back_item
from app.models.transaction_entry import TransactionEntry
from tests._test_helpers import create_account_of_type
from tests.test_routes._statement_forms import reconcile_form_fields
from tests.test_services.test_statement_match._builders import (
    a_bank_line,
    a_rule,
    a_transaction,
    an_import,
    the_merchant_id,
)

from ._helpers import _choosing, _url

_PAYMENT = "CAPITAL ONE MOBILE PYMT"

#: The words of the ADD pane that offers a deposit as income.
_INCOME_WORDS = "Add records this as income"

#: The words of the ADD pane that records cash back as a redemption, with its
#: white space closed up as :func:`_said` closes it.
_REDEMPTION_WORDS = (
    "Add records this as cash back redeemed under this card's "
    "<strong>Cash back</strong> item, lowering what you owe on it,"
)


@pytest.fixture(name="card")
def _card(app, db, seed_user):  # pylint: disable=unused-argument
    """The owner's one credit card, owing $800.00."""
    card = create_account_of_type(
        seed_user, db.session, "Credit Card", "Everyday Card",
        anchor_balance=Decimal("-800.00"),
    )
    db.session.commit()
    return card


def _money_in(
    db, seed_user, card, merchant, amount,
    *, source=StatementSourceEnum.CAPITAL_ONE_CARD_OFX,
):
    """Commit one line of money coming in on the card's statement."""
    line = a_bank_line(
        seed_user,
        an_import(seed_user, card, source=source),
        amount=amount, merchant=merchant, description=merchant,
        posted_on=seed_user["bootstrap_period"].start_date + timedelta(days=5),
    )
    db.session.commit()
    return line


def _rendered(auth_client, url):
    """Return a page's text with its line breaks closed up."""
    response = auth_client.get(url)
    assert response.status_code == 200
    return response.get_data(as_text=True)


def _said(page):
    """Return *page* with every run of white space as one space."""
    return " ".join(page.split())


class TestWhatEachKindOfLineIsOffered:
    """One pane each, and none of them is income."""

    def test_a_PAYMENT_says_to_add_the_transfer_and_offers_no_ADD(
        self, auth_client, db, seed_user, card,
    ):
        """No control in the page could record it."""
        line = _money_in(db, seed_user, card, _PAYMENT, "800.00")

        page = _rendered(auth_client, _url(card.id))

        assert "add it first, then match this line to it" in _said(page)
        assert "That line is a payment to this card" in _said(page)
        assert _INCOME_WORDS not in page
        assert f'name="destination-{line.id}"' not in page

    def test_CASH_BACK_is_a_redemption_the_pages_own_bytes_record(
        self, auth_client, db, seed_user, card,
    ):
        """The page is read and posted back as a browser would.

        A redemption under the card's Cash back item since step#1038
        (ruling#5568, the owner's word that it changed).
        """
        line = _money_in(db, seed_user, card, "CASH BACK", "15.00")
        page = _rendered(auth_client, _url(card.id))
        assert _REDEMPTION_WORDS in _said(page)
        assert _INCOME_WORDS not in page

        answered = auth_client.post(
            _url(card.id),
            data=MultiDict(
                reconcile_form_fields(page) + [("ok", str(line.id))],
            ),
        )

        assert answered.status_code == 200
        (row,) = db.session.query(Transaction).all()
        assert row.account_id == card.id
        assert row.template_id == held_cash_back_item(card.id).id
        assert row.status.is_settled
        assert row.category_id is None

    def test_a_TICKED_redemption_s_receipt_line_names_the_item(
        self, auth_client, db, seed_user, card,
    ):
        """What the press did says cash back, under the item, and never "no category yet".

        step#1038, task#5697: the deposit line's captions (money "your records
        did not hold"; "They have no category yet") are false of a row of the
        card's Cash back item, so a redemption is a line of its own.
        """
        line = _money_in(db, seed_user, card, "CASH BACK", "15.00")
        page = _rendered(auth_client, _url(card.id))

        answered = auth_client.post(
            _url(card.id),
            data=MultiDict(
                reconcile_form_fields(page) + [("ok", str(line.id))],
            ),
        )

        said = _said(answered.get_data(as_text=True))
        assert answered.status_code == 200
        assert (
            "<li>1 bank line(s) recorded as the card's cash back, under its "
            "Cash back item.</li>"
        ) in said
        assert "recorded as money that arrived" not in said

    def test_a_REDEMPTION_pane_says_the_items_category_and_never_a_rules(
        self, auth_client, db, seed_user, card,
    ):
        """A rule naming a category for cash back changes neither the pane nor the row.

        step#1038: the row is filed under the Cash back item's own category
        (none, until the owner gives it one), whatever was answered.
        """
        line = _money_in(db, seed_user, card, "CASH BACK", "15.00")
        no_category = "with <strong>no category</strong> until you give it one."
        a_rule(
            seed_user, "CASH BACK", account=card,
            income_category_id=seed_user["categories"]["Salary"].id,
        )
        db.session.commit()

        page = _rendered(auth_client, _url(card.id))
        said = _said(page)
        assert (
            f'{_REDEMPTION_WORDS} dated <span class="font-mono">'
            f"{line.posted_on}</span>, {no_category}"
        ) in said

        answered = auth_client.post(
            _url(card.id),
            data=MultiDict(
                reconcile_form_fields(page) + [("ok", str(line.id))],
            ),
        )

        assert answered.status_code == 200
        (row,) = db.session.query(Transaction).all()
        assert row.template_id == held_cash_back_item(card.id).id
        assert row.category_id is None

    def test_the_pane_says_which_CATEGORY_the_press_files_it_under(
        self, auth_client, db, seed_user,
        card,  # pylint: disable=unused-argument
    ):
        """None until the owner's rule names one, and then that one.

        Interest on Checking.  The income pane said *no category* over a rule
        that names one.  Cash back on the card was this case's other arm until
        step#1038 made it a redemption, filed under its item's category and
        never a rule's (the case above).
        """
        account = seed_user["account"]
        name = "Dividend Paid"
        line = _money_in(
            db, seed_user, account, name, "15.00",
            source=StatementSourceEnum.SECU_CHECKING_CSV,
        )
        no_category = "with <strong>no category</strong> until you give it one."
        assert no_category in _said(_rendered(auth_client, _url(account.id)))

        category = seed_user["categories"]["Salary"]
        a_rule(
            seed_user, name, account=account, income_category_id=category.id,
        )
        db.session.commit()
        page = _rendered(auth_client, _url(account.id))
        said = _said(page)
        assert no_category not in said
        assert f"under <strong>{category.display_name}</strong>." in said

        answered = auth_client.post(
            _url(account.id),
            data=MultiDict(
                reconcile_form_fields(page) + [("ok", str(line.id))],
            ),
        )

        assert answered.status_code == 200
        (row,) = db.session.query(Transaction).all()
        assert row.category_id == category.id

    def test_a_REFUND_goes_into_the_envelope_the_owner_picks(
        self, auth_client, db, seed_user, card,
    ):
        """Checking's envelope, offered and taken with no rule stated."""
        envelope = a_transaction(
            seed_user, name="Groceries", amount="200.00", is_envelope=True,
        )
        line = _money_in(db, seed_user, card, "Corner Market", "35.00")
        page = _rendered(auth_client, _url(card.id))
        assert "Add records this as a refund back into a budget line" in _said(
            page,
        )
        assert _INCOME_WORDS not in page

        answered = auth_client.post(
            _url(card.id),
            data=MultiDict(_choosing(
                reconcile_form_fields(page) + [("ok", str(line.id))],
                f"destination-{line.id}", str(envelope.id),
            )),
        )

        assert answered.status_code == 200
        (entry,) = db.session.query(TransactionEntry).all()
        assert entry.transaction_id == envelope.id
        assert entry.account_id == card.id
        assert entry.amount == Decimal("-35.00")


class TestTheMerchantsListSaysWhy:
    """The one control that could have answered for a payment."""

    def test_a_card_payment_takes_only_never_and_the_row_says_so(
        self, auth_client, db, seed_user, card,
    ):
        """No income option is rendered; a store's row beside it has them."""
        _money_in(db, seed_user, card, _PAYMENT, "800.00")
        _money_in(db, seed_user, card, "Corner Market", "35.00")
        income = 'label="Money coming IN from this merchant"'

        def row(merchant):
            merchant_id = the_merchant_id(seed_user, merchant, account=card)
            return _said(_rendered(
                auth_client,
                f"/accounts/{card.id}/statements/merchants?edit={merchant_id}",
            ))

        payment, store = row(_PAYMENT), row("Corner Market")

        assert "matched to the transfer that paid it" in payment
        assert income not in payment
        assert "matched to the transfer that paid it" not in store
        assert income in store


class TestTheMerchantsPageSaysCashBackTakesOnlyNever:
    """step#1038: the row says why, and offers no income answer."""

    def test_the_row_says_why_and_offers_no_income_category(
        self, auth_client, db, seed_user, card,
    ):
        """Every other answer would be refused, so none is offered as a choice."""
        _money_in(db, seed_user, card, "CASH BACK", "15.00")
        merchant_id = the_merchant_id(seed_user, "CASH BACK", account=card)
        url = f"/accounts/{card.id}/statements/merchants?edit={merchant_id}"

        page = _rendered(auth_client, url)

        assert (
            "This card's statement calls this cash back, so each one is "
            "recorded under the card's Cash back item by itself."
        ) in _said(page)
        assert "Money coming IN from this merchant" not in page

