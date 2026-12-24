"""Every From box for a transfer leaves out the accounts no transfer may leave (ruling#6730).

A transfer out of a credit card or a loan is refused by the service
(``transfer_service.reject_unmodeled_source``), so a From box that lists one offers a choice that
cannot be saved.  Each screen wrote its own list until step#5006, and each had drifted from the
rule: the loan page's payment prompt kept cards, the investment page's contribution prompt kept
cards and loans.  The transfer form's own boxes are
``test_transfers/test_what_the_form_opens_on.py``'s.
"""

from decimal import Decimal

import pytest

from app.extensions import db
from tests._cards import add_card, add_savings
from tests._dropdowns import read_dropdowns
from tests._test_helpers import (
    create_account_of_type,
    create_loan_account,
    make_investment_account,
)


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

    @pytest.mark.parametrize("case", [(1, "Checking"), (0, "Another checking")])
    def test_it_opens_on_the_owners_first_checking_account(
        self, auth_client, seed_user, url, case,
    ):
        """First by the order the owner's accounts are in, then by name.

        "Another checking" is the first line drawn either way, so a prompt that marked nothing, or
        that lost ``sort_order``, would open on it in the first case.
        """
        order, opens_on = case
        another = create_account_of_type(
            seed_user, db.session, "Checking", "Another checking",
        )
        another.sort_order = order
        db.session.commit()

        box = _from_box(auth_client, url)
        assert box.words[0] == "Another checking"
        assert box.opens_on == opens_on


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
