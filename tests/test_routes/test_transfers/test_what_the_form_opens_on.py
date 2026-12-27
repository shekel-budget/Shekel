"""What the transfer form's From and To boxes list and open on (step#5006).

Each box listed every account and opened on the first by name, so the form could open on one
account on both sides, and on a credit card or a loan, which no transfer may leave.  Pressing
Create was refused either way.  From leaves out cards and loans now (ruling#6730) and a new form
opens it on the owner's primary account, with To on none (ruling#6729).  The Accounts page's menu
puts a card or a loan in To (ruling#6731).
"""

import re

import pytest

from app.extensions import db
from app.models.transfer_template import TransferTemplate
from app.services.definition_accounts import accounts_of
from app.utils.dates import display_today
from tests._cards import add_card, add_savings
from tests._dropdowns import read_dropdowns
from tests._form_controls import enabled_form_controls
from tests._test_helpers import create_account_of_type, make_transfer_template

#: What an empty box opens on.
_NONE_CHOSEN = "Choose an account"

#: The sentence a form with nothing usable to pick says.
_NEEDS_TWO = "A transfer needs two accounts"


@pytest.fixture(name="accounts")
def _accounts(seed_user, seed_periods_today):  # pylint: disable=unused-argument
    """The owner's Checking, a Savings, a card and a loan, by the name each test calls it.

    The card's name comes first, as Capital One does before Checking on Josh's own list.

    Pylint: ``unused-argument`` -- ``seed_periods_today`` is asked for its rows.
    """
    held = {
        "Checking": seed_user["account"],
        "Savings": add_savings(seed_user, "Savings"),
        "Capital One": add_card(seed_user, "Capital One"),
        "Van Loan": create_account_of_type(seed_user, db.session, "Auto Loan", "Van Loan"),
    }
    db.session.commit()
    return held


def _page(client, url):
    """Return the page at *url*."""
    response = client.get(url)
    assert response.status_code == 200, url
    return response.get_data(as_text=True)


def _boxes(client, url):
    """Return the From box and the To box the form at *url* draws."""
    drawn = {dropdown.name: dropdown for dropdown in read_dropdowns(_page(client, url)).dropdowns}
    return drawn["from_account_id"], drawn["to_account_id"]


def _opens_on(client, url):
    """Return the account each box of the form at *url* opens on, without its type."""
    return tuple(box.opens_on.split(" (")[0] for box in _boxes(client, url))


class TestANewForm:
    """What the form shows before anyone touches it, and what an untouched one sends."""

    @pytest.mark.usefixtures("accounts")
    def test_from_lists_what_a_transfer_may_leave_and_to_lists_every_account(self, auth_client):
        """A card and a loan are paid into, so each is a To and neither a From."""
        source, destination = _boxes(auth_client, "/transfers/new")

        assert source.words == ["Checking (Checking)", "Savings (Savings)"]
        assert destination.words == [
            _NONE_CHOSEN, "Capital One (Credit Card)", "Checking (Checking)",
            "Savings (Savings)", "Van Loan (Auto Loan)",
        ]

    def test_it_opens_from_the_primary_account_to_none(
        self, auth_client, seed_user, accounts,
    ):
        """The account the grid opens on: Checking, until the owner's setting names another."""
        assert _opens_on(auth_client, "/transfers/new") == ("Checking", _NONE_CHOSEN)

        seed_user["user"].settings.default_grid_account_id = accounts["Savings"].id
        db.session.commit()

        assert _opens_on(auth_client, "/transfers/new") == ("Savings", _NONE_CHOSEN)

    def test_a_primary_account_that_is_a_card_opens_from_on_none(
        self, auth_client, seed_user, accounts,
    ):
        """The grid may open on a card, and no transfer may leave one."""
        seed_user["user"].settings.default_grid_account_id = accounts["Capital One"].id
        db.session.commit()

        assert _opens_on(auth_client, "/transfers/new") == (_NONE_CHOSEN, _NONE_CHOSEN)

    def test_a_form_sent_with_no_to_account_writes_nothing(self, auth_client, accounts):
        """The box is required, so a browser stops it; the save refuses it where one does not."""
        sent = enabled_form_controls(_page(auth_client, "/transfers/new"), "/transfers")
        assert sent["from_account_id"] == [str(accounts["Checking"].id)]
        assert sent["to_account_id"] == [""]

        response = auth_client.post(
            "/transfers", data={**sent, "name": "Untouched", "amount": "50.00"},
        )

        assert response.headers["Location"].endswith("/transfers/new")
        assert db.session.query(TransferTemplate).count() == 0


class TestALinkToTheForm:
    """A link names an account, and the form puts it where that account may stand."""

    @pytest.mark.parametrize("named, opens_on", [
        ("Checking", ("Checking", _NONE_CHOSEN)),
        ("Savings", ("Savings", _NONE_CHOSEN)),
        ("Capital One", ("Checking", "Capital One")),
        ("Van Loan", ("Checking", "Van Loan")),
    ])
    def test_the_accounts_pages_menu(self, auth_client, accounts, named, opens_on):
        """Transfer in each account's menu, followed as the page writes it."""
        account = accounts[named]
        (link,) = {
            link for link in re.findall(
                r'href="(/transfers/new\?[^"]*)"', _page(auth_client, "/savings"),
            ) if link.endswith(f"={account.id}")
        }

        assert _opens_on(auth_client, link) == opens_on

    @pytest.mark.parametrize("named, opens_on", [
        ("Savings", ("Checking", "Savings")),
        ("Van Loan", ("Checking", "Van Loan")),
        ("Checking", (_NONE_CHOSEN, "Checking")),
    ])
    def test_a_goals_link_names_the_to_account(self, auth_client, accounts, named, opens_on):
        """A goal on Checking itself leaves From on none, never one account on both sides."""
        assert _opens_on(
            auth_client, f"/transfers/new?to_account={accounts[named].id}",
        ) == opens_on

    @pytest.mark.parametrize("key", ["account", "to_account"])
    def test_an_account_that_is_not_an_active_one_of_the_owners_is_ignored(
        self, auth_client, accounts, seed_second_user, key,
    ):
        """Another owner's, an archived one, no account at all: the form opens as it does bare."""
        accounts["Savings"].is_active = False
        db.session.commit()

        for named in (seed_second_user["account"].id, accounts["Savings"].id, 0, "x"):
            assert _opens_on(
                auth_client, f"/transfers/new?{key}={named}",
            ) == ("Checking", _NONE_CHOSEN)

    def test_a_card_from_its_menu_is_paid_by_the_form_as_it_stands(self, auth_client, accounts):
        """With a name and an amount typed, Create saves Checking to Capital One."""
        card = accounts["Capital One"]
        page = _page(auth_client, f"/transfers/new?account={card.id}")

        response = auth_client.post("/transfers", data={
            **enabled_form_controls(page, "/transfers"),
            "name": "Extra to the card", "amount": "50.00",
        })

        assert response.headers["Location"].endswith("/transfers")
        (made,) = db.session.query(TransferTemplate).filter_by(name="Extra to the card").all()
        assert accounts_of(made).newest.ids == (accounts["Checking"].id, card.id)


class TestAnOwnerWithNothingToTransferBetween:
    """The form says so, where its boxes have no pair that can be saved."""

    @pytest.mark.usefixtures("seed_user", "seed_periods_today")
    def test_one_account(self, auth_client):
        """Every new owner: registration makes Checking and nothing else."""
        assert _NEEDS_TWO in _page(auth_client, "/transfers/new")

    def test_no_account_a_transfer_may_leave(self, auth_client, accounts):
        """A card and a loan are two accounts, and no transfer runs between them."""
        accounts["Checking"].is_active = False
        accounts["Savings"].is_active = False
        db.session.commit()

        assert _NEEDS_TWO in _page(auth_client, "/transfers/new")

    @pytest.mark.usefixtures("accounts")
    def test_an_owner_who_can_make_one_is_told_nothing(self, auth_client):
        """The control."""
        assert _NEEDS_TWO not in _page(auth_client, "/transfers/new")


def _savings_to_checking(seed_user, accounts):
    """A repeating transfer from Savings to Checking, its pair the reverse of the builder's."""
    template = make_transfer_template(db.session, seed_user, to_account=accounts["Savings"])
    template.newest_from_account_id = accounts["Savings"].id
    template.newest_to_account_id = accounts["Checking"].id
    return template


class TestAnEditForm:
    """It opens on what is stored, whatever From would offer a new transfer."""

    def test_from_offers_no_card_or_loan_and_the_form_opens_on_the_stored_pair(
        self, auth_client, seed_user, accounts,
    ):
        """Savings to Checking, neither the first line nor a new form's opening."""
        template = _savings_to_checking(seed_user, accounts)
        db.session.commit()
        url = f"/transfers/{template.id}/edit"

        source, destination = _boxes(auth_client, url)
        assert source.words == ["Checking (Checking)", "Savings (Savings)"]
        assert destination.words == [
            "Capital One (Credit Card)", "Checking (Checking)", "Savings (Savings)",
            "Van Loan (Auto Loan)",
        ]
        assert _opens_on(auth_client, url) == ("Savings", "Checking")

    def test_it_keeps_a_stored_source_no_transfer_may_leave_now(
        self, auth_client, seed_user, accounts,
    ):
        """An account re-typed to a card since stays the one chosen.

        Left out, the box would open on Checking, and a Save that touched nothing would move the
        transfer there.
        """
        template = _savings_to_checking(seed_user, accounts)
        accounts["Savings"].account_type_id = accounts["Capital One"].account_type_id
        db.session.commit()

        source, _destination = _boxes(auth_client, f"/transfers/{template.id}/edit")

        assert source.words == ["Checking (Checking)", "Savings (Credit Card)"]
        assert source.opens_on == "Savings (Credit Card)"

    @pytest.mark.parametrize("archived", [
        ("Savings",), ("Checking",), ("Savings", "Checking"),
    ], ids=["from", "to", "both"])
    def test_an_untouched_save_keeps_an_archived_account(
        self, auth_client, seed_user, accounts, archived,
    ):
        """An archived transfer's own accounts stay in its boxes, marked, and are what it sends.

        Left out of its box, an account's place was taken by the first by name, and the Save moved
        the transfer there.  Only an archived transfer can hold an archived account.
        """
        template = _savings_to_checking(seed_user, accounts)
        template.archive(display_today())
        for name in archived:
            accounts[name].is_active = False
        db.session.commit()
        url, door = f"/transfers/{template.id}/edit", f"/transfers/{template.id}"

        source, destination = _boxes(auth_client, url)
        assert source.opens_on.endswith("(archived)") is ("Savings" in archived)
        assert destination.opens_on.endswith("(archived)") is ("Checking" in archived)
        # Each box keeps its own account alone: the other's archived one is no choice in it.
        assert sum("(archived)" in word for word in source.words) == ("Savings" in archived)
        assert sum("(archived)" in word for word in destination.words) == ("Checking" in archived)

        response = auth_client.post(
            door, data=enabled_form_controls(_page(auth_client, url), door), follow_redirects=True,
        )

        assert "updated." in response.get_data(as_text=True)
        db.session.expire_all()
        stored = db.session.get(TransferTemplate, template.id)
        assert (stored.newest_from_account_id, stored.newest_to_account_id) == (
            accounts["Savings"].id, accounts["Checking"].id,
        )
