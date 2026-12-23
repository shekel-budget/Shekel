"""A card's books open holding its cash back: the two forms that state it (step#1038, task#5574).

**What is graded here and what one layer down.**  The service suite
(``tests/test_services/test_opening_restatement/test_the_cash_back.py``) owns
the writer: the compare, the append and the refusal off a card.  This file
owns what a browser reaches (ruling#5567): the create form offers the box for
a credit card type alone, the books-opening card shows and PRE-FILLS the
standing figure so restating the day alone carries it, and each refusal is
rendered rather than swallowed.

**Every POST here is what the rendered form submits** (``rendered_form_controls``),
with only the owner's own typing changed: a hand-picked payload can green-light
a route whose real form emits different names, which this project has paid for
before.  The one case that removes a control is the stale form's, and it says
so.
"""

import re
from datetime import timedelta
from decimal import Decimal

import pytest

from app import ref_cache
from app.enums import AcctTypeEnum
from app.extensions import db
from app.models.account import Account
from app.routes.accounts.opening import STALE_CASH_BACK_REFUSAL
from app.services.cash_ledger import account_opening_fact
from app.services.opening_service import BooksOpening, apply_opening_restatement
from tests._form_controls import rendered_form_controls
from tests._test_helpers import create_account_of_type

_ONE_DAY = timedelta(days=1)

#: The refusal the books-opening writer gives $6.37 of cash back off a card.
_OFF_A_CARD = (
    "Only a credit card holds cash back, and this account is not one: "
    "leave its cash back blank ($6.37 was entered)."
)


def _flat(controls):
    """Return a single-valued payload from ``rendered_form_controls``' lists."""
    return {name: values[0] for name, values in controls.items()}


def _card(seed_user, figure=None):
    """A committed Credit Card owing $1,000.00, its books stating *figure* of cash back."""
    card = create_account_of_type(
        seed_user, db.session, "Credit Card", "Visa",
        anchor_balance=Decimal("-1000.00"),
    )
    if figure is not None:
        standing = account_opening_fact(card.id)
        apply_opening_restatement(account=card, opening=BooksOpening(
            standing.opened_on, standing.opening_equity, rewards=figure,
        ))
    db.session.commit()
    return card


def _openings_of(account):
    """Return how many opening rows *account* carries."""
    return db.session.execute(db.text(
        "SELECT count(*) FROM budget.account_openings WHERE account_id = :a"
    ), {"a": account.id}).scalar_one()


@pytest.mark.usefixtures("seed_user", "seed_periods_today")
class TestTheCreateForm:
    """The new-account form asks a credit card for its cash back, and only a card."""

    def _form(self, auth_client):
        """The rendered create form and what it posts."""
        html = auth_client.get("/accounts/new").get_data(as_text=True)
        return html, _flat(rendered_form_controls(html, "/accounts"))

    def test_the_card_types_are_marked_and_the_box_is_rendered(
        self, app, auth_client,
    ):
        """Credit Card's option alone is ``data-revolving``; the box and its label are there."""
        with app.app_context():
            html, controls = self._form(auth_client)
            marked = {
                int(type_id) for type_id in re.findall(
                    r'<option value="(\d+)"[^>]*\bdata-revolving\b', html,
                )
            }
            assert marked == {ref_cache.acct_type_id(AcctTypeEnum.CREDIT_CARD)}
            assert controls["opening_rewards"] == ""
            assert (
                '<label for="opening_rewards" class="form-label">'
                "Cash back (credit cards only)</label>"
            ) in html

    def test_a_card_created_with_its_cash_back_opens_holding_it(
        self, app, auth_client,
    ):
        """Owing $250.00 with $6.37 of cash back: its books open at -250.00 and $6.37."""
        with app.app_context():
            _, controls = self._form(auth_client)
            controls.update({
                "name": "Rewards Visa",
                "account_type_id": str(ref_cache.acct_type_id(AcctTypeEnum.CREDIT_CARD)),
                "anchor_balance": "250.00",
                "opening_rewards": "6.37",
            })
            resp = auth_client.post("/accounts", data=controls, follow_redirects=True)

            assert "Account &#39;Rewards Visa&#39; created." in resp.get_data(as_text=True)
            card = db.session.query(Account).filter_by(name="Rewards Visa").one()
            opening = account_opening_fact(card.id)
            assert (opening.opening_equity, opening.opening_rewards) == (
                Decimal("-250.00"), Decimal("6.37"),
            )

    def test_a_card_created_with_the_box_blank_opens_unstated(
        self, app, auth_client,
    ):
        """The box left blank: the card is made, its cash back not stated."""
        with app.app_context():
            _, controls = self._form(auth_client)
            controls.update({
                "name": "Blank Visa",
                "account_type_id": str(ref_cache.acct_type_id(AcctTypeEnum.CREDIT_CARD)),
                "anchor_balance": "0.00",
            })
            resp = auth_client.post("/accounts", data=controls, follow_redirects=True)

            assert "Account &#39;Blank Visa&#39; created." in resp.get_data(as_text=True)
            card = db.session.query(Account).filter_by(name="Blank Visa").one()
            assert account_opening_fact(card.id).opening_rewards is None

    def test_checking_typed_with_cash_back_is_refused_and_not_created(
        self, app, auth_client,
    ):
        """The box filled for Checking (a browser without the script): refused, no account made."""
        with app.app_context():
            _, controls = self._form(auth_client)
            controls.update({
                "name": "Rewards Checking",
                "account_type_id": str(ref_cache.acct_type_id(AcctTypeEnum.CHECKING)),
                "anchor_balance": "100.00",
                "opening_rewards": "6.37",
            })
            resp = auth_client.post("/accounts", data=controls, follow_redirects=True)

            assert _OFF_A_CARD in resp.get_data(as_text=True)
            assert db.session.query(Account).filter_by(name="Rewards Checking").count() == 0

    def test_a_negative_figure_is_refused_by_the_schema(
        self, app, auth_client,
    ):
        """-$0.01 of cash back on a card: the form's errors, no account made."""
        with app.app_context():
            _, controls = self._form(auth_client)
            controls.update({
                "name": "Negative Visa",
                "account_type_id": str(ref_cache.acct_type_id(AcctTypeEnum.CREDIT_CARD)),
                "anchor_balance": "0.00",
                "opening_rewards": "-0.01",
            })
            resp = auth_client.post("/accounts", data=controls, follow_redirects=True)

            assert "Please correct the highlighted errors and try again." in (
                resp.get_data(as_text=True)
            )
            assert db.session.query(Account).filter_by(name="Negative Visa").count() == 0


@pytest.mark.usefixtures("seed_periods_today")
class TestTheBooksOpeningCard:
    """A card's books-opening card shows, pre-fills and restates its cash back."""

    def _form(self, auth_client, account):
        """The rendered edit page and what its books-opening form posts."""
        html = auth_client.get(f"/accounts/{account.id}/edit").get_data(as_text=True)
        return html, _flat(rendered_form_controls(html, f"/accounts/{account.id}/opening"))

    def _restate(self, auth_client, account, controls):
        """POST *controls* to *account*'s books-opening door, following the redirect."""
        return auth_client.post(
            f"/accounts/{account.id}/opening", data=controls, follow_redirects=True,
        ).get_data(as_text=True)

    def test_a_stated_figure_is_shown_and_prefilled(
        self, app, auth_client, seed_user,
    ):
        """$6.37 stated: the card says so and its box posts 6.37 untouched."""
        with app.app_context():
            card = _card(seed_user, Decimal("6.37"))
            html, controls = self._form(auth_client, card)
            assert "<strong>$1,000.00</strong>, with <strong>$6.37</strong> of cash back." in html
            assert controls["opening_rewards"] == "6.37"

    def test_an_unstated_figure_reads_so_and_its_box_is_blank(
        self, app, auth_client, seed_user,
    ):
        """Nothing stated: "its cash back not stated", and the box posts blank."""
        with app.app_context():
            card = _card(seed_user)
            html, controls = self._form(auth_client, card)
            assert "<strong>$1,000.00</strong>, its cash back not stated." in html
            assert controls["opening_rewards"] == ""

    def test_checking_has_no_box_and_no_clause(
        self, app, auth_client, seed_user,
    ):
        """Checking's card neither asks nor speaks of cash back."""
        with app.app_context():
            html, controls = self._form(auth_client, seed_user["account"])
            assert "opening_rewards" not in controls
            assert "cash back" not in html

    def test_restating_the_day_alone_carries_the_figure(
        self, app, auth_client, seed_user,
    ):
        """$6.37 stated, the day moved one earlier and nothing else typed: $6.37 on the new day."""
        with app.app_context():
            card = _card(seed_user, Decimal("6.37"))
            standing = account_opening_fact(card.id)
            _, controls = self._form(auth_client, card)
            controls["opened_on"] = (standing.opened_on - _ONE_DAY).isoformat()

            page = self._restate(auth_client, card, controls)

            governing = account_opening_fact(card.id)
            assert (
                governing.opened_on, governing.opening_equity, governing.opening_rewards,
            ) == (standing.opened_on - _ONE_DAY, Decimal("-1000.00"), Decimal("6.37"))
            assert "owing $1000.00, with $6.37 of cash back." in page

    def test_a_new_figure_alone_is_restated(
        self, app, auth_client, seed_user,
    ):
        """Unstated, then $9.50 typed on the standing day and figure: $9.50 governs."""
        with app.app_context():
            card = _card(seed_user)
            rows = _openings_of(card)
            _, controls = self._form(auth_client, card)
            controls["opening_rewards"] = "9.50"

            self._restate(auth_client, card, controls)

            assert account_opening_fact(card.id).opening_rewards == Decimal("9.50")
            assert _openings_of(card) == rows + 1

    def test_clearing_the_box_states_not_stated(
        self, app, auth_client, seed_user,
    ):
        """$6.37 stated, the box cleared: the governing figure is not stated."""
        with app.app_context():
            card = _card(seed_user, Decimal("6.37"))
            _, controls = self._form(auth_client, card)
            controls["opening_rewards"] = ""

            page = self._restate(auth_client, card, controls)

            assert account_opening_fact(card.id).opening_rewards is None
            assert "owing $1000.00, cash back not stated." in page

    def test_a_cards_save_without_the_box_is_refused_as_stale(
        self, app, auth_client, seed_user,
    ):
        """A card's form with no box (rendered for another kind): refused, nothing appended.

        The ONE case here that removes a control the template renders, standing
        for a form rendered while the account was not a card.
        """
        with app.app_context():
            card = _card(seed_user, Decimal("6.37"))
            rows = _openings_of(card)
            _, controls = self._form(auth_client, card)
            del controls["opening_rewards"]

            page = self._restate(auth_client, card, controls)

            assert STALE_CASH_BACK_REFUSAL in page
            assert _openings_of(card) == rows
            assert account_opening_fact(card.id).opening_rewards == Decimal("6.37")

    def test_checking_sent_a_figure_is_refused(
        self, app, auth_client, seed_user,
    ):
        """Checking's form with $6.37 added (a card's stale form): the writer's refusal shown."""
        with app.app_context():
            checking = seed_user["account"]
            rows = _openings_of(checking)
            _, controls = self._form(auth_client, checking)
            controls["opening_rewards"] = "6.37"

            page = self._restate(auth_client, checking, controls)

            assert _OFF_A_CARD in page
            assert _openings_of(checking) == rows

    def test_a_negative_figure_is_refused_by_the_schema(
        self, app, auth_client, seed_user,
    ):
        """-$0.01 typed on a card's box: the schema's refusal, nothing appended."""
        with app.app_context():
            card = _card(seed_user)
            rows = _openings_of(card)
            _, controls = self._form(auth_client, card)
            controls["opening_rewards"] = "-0.01"

            page = self._restate(auth_client, card, controls)

            assert "Must be greater than or equal to 0." in page
            assert _openings_of(card) == rows
