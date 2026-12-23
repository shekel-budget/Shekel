"""What a dropdown shows on the page, and what an untouched one sends (step#6377).

``tests/test_arch/test_every_dropdown_is_drawn_a_to_z.py`` reads every template's loops.  This
reads the pages: names that mix capitals come out A to Z, and each form still opens on the line it
opened on before its lines were sorted.  A dropdown nobody touches posts the line it opens on, so a
form that opens on whichever line is first saves something else once the order moves.
"""

import pytest

from tests._cards import add_card, add_savings
from tests._dropdowns import read_dropdowns
from tests._test_helpers import create_account_of_type, make_salary_profile
from tests.test_services.test_statement_match._builders import (
    a_bank_line,
    a_rule,
    a_transaction,
    an_import,
)

#: The owner's accounts as every list of them reads.  By byte, as the database compares, the three
#: that begin with a capital would come first.
_ACCOUNTS = [
    ("alpha fund", "Roth IRA"), ("amex", "Credit Card"), ("Boat", "Property"),
    ("Checking", "Checking"), ("Visa", "Credit Card"), ("zelda savings", "Savings"),
]
_NAMES = [name for name, _type in _ACCOUNTS]


@pytest.fixture(name="ids")
def _ids(db, seed_user, seed_periods_today):  # pylint: disable=unused-argument
    """An owner whose accounts and jobs mix capitals, made in an order no sort gives.

    Pylint: ``unused-argument`` -- ``seed_periods_today`` is asked for its rows.

    Returns:
        ``fund`` and ``job``, the ids the pages of one account and of one job are asked for by.
    """
    add_card(seed_user, "Visa")
    add_savings(seed_user, "zelda savings")
    create_account_of_type(seed_user, db.session, "Property", "Boat")
    fund = create_account_of_type(seed_user, db.session, "Roth IRA", "alpha fund")
    add_card(seed_user, "amex")
    job = make_salary_profile(seed_user, db.session, name="Zoo keeper")
    make_salary_profile(seed_user, db.session, name="barista")
    db.session.commit()
    return {"fund": fund.id, "job": job.id}


def _dropdowns(client, url):
    """Return every dropdown of the page at *url*."""
    response = client.get(url)
    assert response.status_code == 200, url
    return read_dropdowns(response.get_data(as_text=True)).dropdowns


def _dropdown(client, url, name):
    """Return the one dropdown the page at *url* calls *name*."""
    (found,) = [dropdown for dropdown in _dropdowns(client, url) if dropdown.name == name]
    return found


@pytest.mark.usefixtures("ids")
class TestNamesThatMixCapitals:
    """A capital changes nothing about where a name stands."""

    def test_a_forms_accounts(self, auth_client):
        """The new bill's "Paid from", drawn by a loop in the form itself."""
        assert _dropdown(auth_client, "/templates/new", "account_id").words == _NAMES

    def test_accounts_drawn_with_their_type(self, auth_client):
        """The new transfer's "From Account": the type is drawn after the name, and sorts none."""
        assert _dropdown(auth_client, "/transfers/new", "from_account_id").words == [
            f"{name} ({kind})" for name, kind in _ACCOUNTS
        ]

    def test_the_shared_macros_accounts(self, auth_client):
        """The settings page's default account, drawn by ``render_select`` under a first line."""
        box = _dropdown(auth_client, "/settings?section=general", "default_grid_account_id")
        assert box.words == ["-- Auto (first checking account) --", *_NAMES]

    def test_the_menu_of_jobs(self, auth_client):
        """The salary page's menu, with the action after the jobs."""
        (menu,) = [
            dropdown for dropdown in _dropdowns(auth_client, "/salary")
            if "Zoo keeper" in dropdown.words
        ]
        assert menu.is_menu
        assert menu.words == ["barista", "Zoo keeper", "New profile"]


def test_a_merchants_answer_no_longer_offered_stands_among_the_names(auth_client, db, seed_user):
    """An answer whose bill is archived is listed where its name sorts, and stays the one chosen.

    Unchosen, the box would open on its first line and a Save would restate the merchant
    (step#6377's Decision 8).  The archived one is the middle name, so neither the first line nor
    the last is it by accident.
    """
    rows = {
        name: a_transaction(seed_user, name=name, amount="80.00", is_envelope=True)
        for name in ("Water", "gas", "Groceries")
    }
    a_bank_line(seed_user, an_import(seed_user), amount="-54.12", merchant="Food Lion")
    rule = a_rule(seed_user, "Food Lion", template_id=rows["Groceries"].template_id)
    rows["Groceries"].template.is_active = False
    db.session.commit()

    (box,) = [
        dropdown for dropdown in _dropdowns(
            auth_client,
            f"/accounts/{seed_user['account'].id}/statements/merchants?edit={rule.merchant_id}",
        ) if "data-rule" in dropdown.attributes
    ]

    assert box.words[:4] == [
        "gas", "Groceries -- no longer offered", "Water", "-- a new envelope --",
    ]
    assert box.opens_on == "Groceries -- no longer offered"


@pytest.mark.parametrize("url, opens_on", [
    ("/templates/new", {
        "transaction_type_id": "Expense",
        "account_id": "Checking",
        "recurrence_unit": "Choose how it repeats",
        "recurrence_placement": "The paycheck that covers the date",
        "recurrence_end_mode": "Never",
    }),
    ("/templates/new?type=income", {"transaction_type_id": "Income", "account_id": "Checking"}),
    ("/templates", {"Sort definitions": "Monthly cost"}),
    # The first account by name: a list of the owner's own names moves as they do (Decision 5).
    ("/transfers/new", {
        "from_account_id": "alpha fund (Roth IRA)",
        "to_account_id": "alpha fund (Roth IRA)",
        "recurrence_unit": "Does not repeat",
        "recurrence_placement": "The paycheck that covers the date",
        "recurrence_end_mode": "Never",
    }),
    ("/savings/goals/new", {
        "account_id": "alpha fund (Roth IRA)",
        "goal_mode_id": "Fixed",
        "income_unit_id": "Select unit...",
    }),
    ("/accounts/new", {"account_type_id": "401(k)"}),
    ("/accounts/{fund}/investment", {
        "employer_contribution_type_id": "None",
        "salary_profile_id": "-- Not set --",
    }),
    ("/grid", {"transaction_type_id": "Expense", "account_id": "Checking"}),
    ("/retirement/pension", {"salary_profile_id": "-- None --"}),
    ("/salary/new", {
        "filing_status_id": "Single",
        "state_code": "Choose your state",
        "stub_gross_includes_after_tax":
            "Base pay, taxable earnings and amounts taxed but not paid to you",
    }),
    ("/salary/{job}/edit", {
        "raise_type_id": "Merit",
        "paycheck_line_kind_id": "Taxable earning",
        "target_account_id": "-- None --",
        "calc_method_id": "Flat",
    }),
    ("/settings?section=account-types", {
        "category_id": "-- Category --", "icon_class": "bi-bank",
    }),
    ("/settings?section=general", {
        "default_grid_account_id": "-- Auto (first checking account) --",
    }),
    ("/settings?section=pay-periods", {"shift": "Pay on that day anyway"}),
])
def test_an_untouched_form_sends_what_it_always_sent(auth_client, ids, url, opens_on):
    """Each dropdown nobody touches opens on, and so posts, the line it did in its old order."""
    page = _dropdowns(auth_client, url.format(**ids))
    assert {
        name: {dropdown.opens_on for dropdown in page if dropdown.name == name}
        for name in opens_on
    } == {name: {words} for name, words in opens_on.items()}
