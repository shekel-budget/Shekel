"""What a dropdown shows on the page, and what an untouched one sends (step#6377).

``tests/test_arch/test_every_dropdown_is_drawn_a_to_z.py`` reads every template's loops.  This
reads the pages: names that mix capitals come out A to Z, and each form opens on the right line.  A
dropdown nobody touches posts the line it opens on, so a form that opens on whichever line is first
saves something else once the order moves.  A new form opens on the line it opened on before its
lines were sorted, except in a list of the owner's own names with nothing to choose one by, which
opens on its first line, A to Z (Decision 5).  The new transfer's two accounts were such lists
until ruling#6729 chose what each opens on.  An edit form opens on what is stored.
"""

import re
from decimal import Decimal

import pytest

from app import ref_cache
from app.enums import FilingStatusEnum
from app.extensions import db
from app.models.category import Category
from app.utils.dates import display_today
from tests._cards import add_card, add_savings
from tests._dropdowns import read_dropdowns
from tests._form_controls import rendered_form_controls
from tests._ledger_rows import a_transaction
from tests._statement_rows import a_bank_line, a_rule, an_import
from tests._test_helpers import (
    create_account_of_type,
    create_transfer,
    derived_span,
    make_investment_account,
    make_salary_profile,
)

#: The owner's accounts as every list of them reads.  By byte, as the database compares, the three
#: that begin with a capital would come first.
_ACCOUNTS = [
    ("alpha fund", "Roth IRA"), ("amex", "Credit Card"), ("Boat", "Property"),
    ("Checking", "Checking"), ("Visa", "Credit Card"), ("zelda savings", "Savings"),
]
_NAMES = [name for name, _type in _ACCOUNTS]
#: What Add Transaction asks of a new row.
_A_NEW_ROW = "/transactions/add/row?is_new=true&name=Lamp"


@pytest.fixture(name="ids")
def _ids(request, seed_user):
    """An owner whose accounts and jobs mix capitals, made in an order no sort gives.

    ``seed_periods_today`` is asked for its rows.

    Returns:
        ``fund`` and ``job``, the ids the pages of one account and of one job are asked for by.
    """
    request.getfixturevalue("seed_periods_today")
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
        """The new transfer's "From Account": the type is drawn after the name, and sorts none.

        The two cards are not in it: no transfer may leave one (ruling#6730).
        """
        assert _dropdown(auth_client, "/transfers/new", "from_account_id").words == [
            f"{name} ({kind})" for name, kind in _ACCOUNTS if kind != "Credit Card"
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


def test_a_merchants_answer_no_longer_offered_stands_among_the_names(auth_client, seed_user):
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
    rows["Groceries"].template.archive(display_today())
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
    ("/transfers/new", {
        "from_account_id": "Checking (Checking)",
        "to_account_id": "Choose an account",
        "recurrence_unit": "Does not repeat",
        "recurrence_placement": "The paycheck that covers the date",
        "recurrence_end_mode": "Never",
    }),
    # Its account opens on the first by name (Decision 5).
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
    (_A_NEW_ROW, {"transaction_type_id": "Expense", "account_id": "Checking"}),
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
def test_what_each_new_form_opens_on(auth_client, ids, url, opens_on):
    """Each dropdown nobody touches opens on, and so posts, the line named here.

    A fixed list opens on the line it opened on before its lines were sorted.  The account of a new
    goal opens on the first by name, which before was the first by byte.
    """
    page = _dropdowns(auth_client, url.format(**ids))
    assert {
        name: {dropdown.opens_on for dropdown in page if dropdown.name == name}
        for name in opens_on
    } == {name: {words} for name, words in opens_on.items()}


def _marked(client, url, name):
    """Return the words of every line marked ``selected`` in the dropdown *name* of *url*."""
    return [
        line.text for line in _dropdown(client, url, name).lines
        if "selected" in line.attributes
    ]


def test_an_edit_form_opens_on_what_is_stored(auth_client, seed_user, seed_periods_today):
    """A stored answer is the one line marked, so an untouched save writes it back.

    Each answer here is neither its list's first line nor the one a new form opens on, so a form
    that lost it would show another: a job filed as married would be saved as single, and an
    employer's match as none.
    """
    job = make_salary_profile(seed_user, db.session, name="Zoo keeper")
    job.filing_status_id = ref_cache.filing_status_id(FilingStatusEnum.MARRIED_JOINTLY)
    fund = make_investment_account(
        seed_user, db.session, seed_periods_today[0], Decimal("1000.00"), employer_type="match",
        match_pct=Decimal("0.5000"), match_cap_pct=Decimal("0.0600"),
    )
    bill = a_transaction(
        seed_user, name="Water", amount="80.00", period=seed_periods_today[5],
    )
    db.session.commit()

    assert _marked(auth_client, f"/salary/{job.id}/edit", "filing_status_id") == [
        "Married Jointly",
    ]
    assert _marked(
        auth_client, f"/accounts/{fund.id}/investment", "employer_contribution_type_id",
    ) == ["Match"]
    assert _marked(auth_client, f"/transactions/{bill.id}/full-edit", "pay_period_id") == [
        derived_span(seed_periods_today[5]).label,
    ]


def test_a_new_category_is_filed_under_the_group_shown(auth_client, seed_user):
    """The dropdown opens on its first group and posts that one."""
    db.session.add_all(
        Category(user_id=seed_user["user"].id, group_name=group, item_name="Anything")
        for group in ("Zoo", "aardvarks", "Boats")
    )
    db.session.commit()

    page = auth_client.get("/settings?section=categories").get_data(as_text=True)
    (box,) = [
        dropdown for dropdown in read_dropdowns(page).dropdowns
        if dropdown.attributes.get("id") == "add-group-select"
    ]

    assert box.opens_on == "aardvarks"
    assert rendered_form_controls(page, "/categories")["group_name"] == ["aardvarks"]


#: Categories an owner added after the seeded ones, as ``(group, item)``.  By byte, "aardvarks"
#: would come after every other group and "gas" after every other item of Home.
_ADDED = (("Home", "gas"), ("Zoo", "Ticket"), ("aardvarks", "Feed"), ("Auto", "bumper"))
#: Those and the seeded five, as every list of categories reads.
_CATEGORIES = [
    "aardvarks: Feed", "Auto: bumper", "Auto: Car Payment", "Credit Card: Payback",
    "Family: Groceries", "Home: gas", "Home: Rent", "Income: Salary", "Zoo: Ticket",
]


@pytest.fixture(name="filed")
def _filed(request, seed_user):
    """An owner whose categories mix capitals, and what each page that lists them needs.

    Returns:
        The seeded categories by item, and the ids the pages below are asked for by: ``account``,
        a one-time ``expense``, a ``transfer``, and a ``line`` of the bank's with its
        ``merchant``.
    """
    period = request.getfixturevalue("seed_periods_today")[0]
    db.session.add_all(
        Category(user_id=seed_user["user"].id, group_name=group, item_name=item)
        for group, item in _ADDED
    )
    line = a_bank_line(
        seed_user, an_import(seed_user), amount="-54.12", merchant="Food Lion",
        posted_on=period.start_date,
    )
    expense = a_transaction(
        seed_user, name="Vet", amount="80.00", template=False, period=period,
    )
    transfer = create_transfer(
        seed_user, seed_user["account"], add_savings(seed_user, "Rainy Day"), period,
    )
    db.session.commit()
    return {
        "account": seed_user["account"].id, "expense": expense.id, "transfer": transfer.id,
        "line": line.id, "merchant": line.merchant_id, **seed_user["categories"],
    }


class TestTheOwnersCategories:
    """Every list of categories reads A to Z by the words it draws (step#1928)."""

    @pytest.mark.parametrize("url, name", [
        ("/templates/new", "category_id"),
        ("/templates/unplanned/new", "category_id"),
        ("/transfers/new", "category_id"),
        (_A_NEW_ROW, "category_id"),
        ("/transactions/{expense}/full-edit", "category_id"),
        ("/transfers/{transfer}/full-edit", "category_id"),
        ("/accounts/{account}/statements/reconcile", "category_id-{line}"),
        ("/accounts/{account}/statements/merchants?edit={merchant}", "rule_category-{merchant}"),
    ])
    def test_a_dropdown_of_them(self, auth_client, filed, url, name):
        """Each form's list, under its "choose one" line where it has one."""
        box = _dropdown(auth_client, url.format(**filed), name.format(**filed))
        placeholders = [line.text for line in box.lines if line.attributes.get("value") == ""]
        assert box.words == placeholders + _CATEGORIES

    def test_what_a_merchants_deposits_are(self, auth_client, filed):
        """The merchant's own list, whose lines each open with the same word."""
        box = _dropdown(
            auth_client,
            f"/accounts/{filed['account']}/statements/merchants?edit={filed['merchant']}",
            f"rule-{filed['merchant']}",
        )
        assert [line.text for line in box.lines if line.group == (
            "Money coming IN from this merchant"
        )] == [f"income: {name}" for name in _CATEGORIES]

    @pytest.mark.parametrize("name, words", [
        ("rule-{merchant}", "income: Family: Groceries -- archived"),
        ("rule_category-{merchant}", "Family: Groceries -- archived"),
    ])
    def test_a_merchants_archived_category_stands_among_them(
        self, auth_client, seed_user, filed, name, words,
    ):
        """Archived since it was answered, it keeps its place and stays the one chosen.

        Unchosen, the box would open on its first line, and a Save would restate the merchant
        (step#6377's Decision 8).
        """
        groceries = filed["Groceries"].id
        a_rule(seed_user, "Food Lion", **(
            {"income_category_id": groceries} if words.startswith("income")
            else {"envelope_name": "Food", "category_id": groceries}
        ))
        db.session.get(Category, groceries).is_active = False
        db.session.commit()

        box = _dropdown(
            auth_client,
            f"/accounts/{filed['account']}/statements/merchants?edit={filed['merchant']}",
            name.format(**filed),
        )
        place = box.words.index(words)
        assert box.words[place - 1].endswith("Credit Card: Payback")
        assert box.words[place + 1].endswith("Home: gas")
        assert box.opens_on == words

    def test_an_items_archived_category_stands_among_them(self, auth_client, filed):
        """The popup of an expense whose category is archived lists it where its name sorts."""
        db.session.get(Category, filed["Groceries"].id).is_active = False
        db.session.commit()

        box = _dropdown(
            auth_client, f"/transactions/{filed['expense']}/full-edit", "category_id",
        )
        assert box.words == _CATEGORIES
        assert box.opens_on == "Family: Groceries"

    @pytest.mark.usefixtures("filed")
    def test_the_settings_page(self, auth_client):
        """Its groups, each group's items and the archived list."""
        for name in ("Rent", "Car Payment", "gas"):
            Category.query.filter_by(item_name=name).one().is_active = False
        db.session.commit()

        page = auth_client.get("/settings?section=categories").get_data(as_text=True)
        assert re.findall(r"category-group-header\">([^<]+)<", page) == [
            "aardvarks", "Auto", "Credit Card", "Family", "Income", "Zoo",
        ]
        assert re.findall(r"<td>([^<]+)</td>\s*<td>([^<]+)</td>", page) == [
            ("Auto", "Car Payment"), ("Home", "gas"), ("Home", "Rent"),
        ]

    @pytest.mark.usefixtures("filed")
    def test_a_groups_items_on_the_settings_page(self, auth_client):
        """Two items of one group, the later one beginning with a small letter."""
        page = auth_client.get("/settings?section=categories").get_data(as_text=True)
        auto = page.split('category-group-header">Auto<')[1].split("category-group-header")[0]
        assert auto.index("bumper") < auto.index("Car Payment")
