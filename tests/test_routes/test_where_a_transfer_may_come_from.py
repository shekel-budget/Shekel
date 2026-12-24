"""Every From box for a transfer leaves out the accounts no transfer may leave (ruling#6730).

The service refuses a transfer out of a credit card or a loan
(``transfer_service.reject_unmodeled_source``), so a From box that lists one offers a choice the
app has no transfer for.  The two prompts here wrote their own lists until step#5006, and each had
drifted from the rule: the loan page's payment prompt kept cards, the investment page's
contribution prompt kept cards and loans.  Each also opened by a rule of its own, and both open now
where the transfer form does.  The transfer form's own boxes are
``test_transfers/test_what_the_form_opens_on.py``'s.
"""

import re
from decimal import Decimal

import pytest

from app.extensions import db
from app.models.transfer_template import TransferTemplate
from tests._cards import add_card, add_savings
from tests._dropdowns import read_dropdowns
from tests._form_controls import enabled_form_controls
from tests._test_helpers import (
    create_account_of_type,
    create_loan_account,
    make_investment_account,
)

#: What an empty box opens on.
_NONE_CHOSEN = "Choose an account"


@pytest.fixture(name="loan_page")
def _loan_page(seed_user, seed_periods_today):  # pylint: disable=unused-argument
    """The page of a loan no recurring transfer pays, whose payment card asks for one.

    Pylint: ``unused-argument`` -- ``seed_periods_today`` is asked for its rows.
    """
    return f"/accounts/{create_loan_account(seed_user, db.session).id}/loan"


@pytest.fixture(name="fund_page")
def _fund_page(seed_user, seed_periods_today):
    """The page of a Roth IRA nothing funds, whose funding line offers a recurring transfer."""
    fund = make_investment_account(
        seed_user, db.session, seed_periods_today[0], Decimal("5000.00"),
        name="Roth", type_name="Roth IRA",
    )
    return f"/accounts/{fund.id}/investment"


@pytest.fixture(name="url", params=["loan_page", "fund_page"])
def _url(request):
    """Each of the two pages that sets one transfer up."""
    return request.getfixturevalue(request.param)


@pytest.fixture(name="primaries")
def _primaries(seed_user):
    """Add a second checking account, a Savings and a card; return the setter of the grid's."""
    held = {
        "Another checking": create_account_of_type(
            seed_user, db.session, "Checking", "Another checking",
        ),
        "Savings": add_savings(seed_user, "Savings"),
        "Capital One": add_card(seed_user, "Capital One"),
    }

    def opens_on(name):
        """Set the account the grid opens on by *name*, or leave none set."""
        seed_user["user"].settings.default_grid_account_id = held[name].id if name else None
        db.session.commit()

    return opens_on


def _from_box(client, url, control="source_account_id"):
    """Return the From box of the prompt the page at *url* draws, posted as *control*."""
    response = client.get(url)
    assert response.status_code == 200
    (box,) = [
        dropdown for dropdown in read_dropdowns(response.get_data(as_text=True)).dropdowns
        if dropdown.name == control
    ]
    return box


class TestThePromptsFromBox:
    """The loan page's and the investment page's, which each set up one recurring transfer."""

    def test_it_lists_no_card_and_no_loan(self, auth_client, seed_user, url):
        """The owner holds Checking, Savings, a card and a loan besides the page's: two can pay."""
        add_card(seed_user, "Capital One")
        add_savings(seed_user, "Savings")
        create_account_of_type(seed_user, db.session, "Auto Loan", "Van Loan")
        db.session.commit()

        assert _from_box(auth_client, url).words == ["Checking", "Savings"]

    @pytest.mark.parametrize("grid_opens_on, box_opens_on", [
        (None, "Checking"),
        ("Savings", "Savings"),
        ("Capital One", _NONE_CHOSEN),
    ])
    def test_it_opens_where_the_transfer_form_does(
        self, auth_client, grid_opens_on, box_opens_on, primaries, url,
    ):
        """On the account the grid opens on, or on none where that is a card.

        "Another checking" is the first line drawn, made after Checking: a prompt that marked
        nothing, or picked the first checking account by name, would open on it.
        """
        primaries(grid_opens_on)

        box = _from_box(auth_client, url)
        assert [word for word in box.words if word != _NONE_CHOSEN][0] == "Another checking"
        assert box.opens_on == box_opens_on

        form = _from_box(auth_client, "/transfers/new", "from_account_id")
        assert form.opens_on.split(" (")[0] == box_opens_on

    def test_one_that_opens_on_none_writes_nothing_as_it_stands(
        self, auth_client, primaries, url,
    ):
        """The empty line posts no account: a browser stops it, and the save refuses it."""
        primaries("Capital One")
        page = auth_client.get(url).get_data(as_text=True)
        (door,) = set(re.findall(r'action="([^"]*/create-[a-z-]*transfer)"', page))
        sent = enabled_form_controls(page, door)
        assert sent["source_account_id"] == [""]

        auth_client.post(door, data=sent)

        assert db.session.query(TransferTemplate).count() == 0


def test_a_fund_the_grid_opens_on_is_not_its_own_source(auth_client, seed_user, fund_page):
    """The primary account is the fund itself, which cannot pay into itself: none is chosen."""
    seed_user["user"].settings.default_grid_account_id = int(fund_page.split("/")[2])
    db.session.commit()

    box = _from_box(auth_client, fund_page)

    assert box.words == [_NONE_CHOSEN, "Checking"]
    assert box.opens_on == _NONE_CHOSEN


def test_a_loan_page_says_when_no_account_can_pay_it(auth_client, seed_user, loan_page):
    """An owner whose only other account is a card has nothing a payment can come from.

    The prompt offered the card, and Create was refused.
    """
    add_card(seed_user, "Capital One")
    seed_user["account"].is_active = False
    db.session.commit()

    page = auth_client.get(loan_page).get_data(as_text=True)

    assert "Create Recurring Transfer" not in page
    assert "you have no account a payment can come from" in " ".join(page.split())


def test_a_funds_page_says_when_no_account_can_pay_into_it(auth_client, seed_user, fund_page):
    """The same owner's Roth IRA: its link to set a transfer up goes, and the page says why."""
    add_card(seed_user, "Capital One")
    db.session.commit()
    said = "You have no account a contribution can come from."
    assert said not in auth_client.get(fund_page).get_data(as_text=True)

    seed_user["account"].is_active = False
    db.session.commit()

    page = auth_client.get(fund_page).get_data(as_text=True)
    assert "Set up a recurring transfer" not in page
    assert said in page
