"""step#4992: in the purchase list, a purchase's store has its line to itself but for the amount.

A purchase was one line that never wrapped, holding up to nine things, and the store was the only
one allowed to shrink: with a card's badge and name beside it, "Trader Joe's" read "Tra...", and
with every flag a purchase can carry and a four-digit amount the store had no width at all.  A
fixed width cut a long store besides, on any account and at any screen size.

**Two lines since ruling#6691**: the store and the amount, then everything else.  What is graded is
the structure that keeps the store whole: what stands on its line, and that no class on it, its
line or its purchase cuts or caps it.  A route test sees no widths; those were measured in a
browser (task#6694, and again at task#6705).
"""

from datetime import timedelta
from decimal import Decimal

import pytest

from app.extensions import db
from tests._cards import add_card, add_savings
from tests._events import bought, matched
from tests._test_helpers import generate_row_of, make_expense_template
from tests.figures.page import parsed

# Pylint: ``shekel-private-module-import`` -- the statement-match builders are the one way a test
# stages a bank line, as ``test_cc5_4a5b_purchase_and_credit_doors`` says.
# pylint: disable=shekel-private-module-import
from tests.test_services.test_statement_match._builders import a_bank_line, an_import

#: A store as long as the longest on record, 33 letters.
_LONG_STORE = "Farmers market stand by the river"

#: The classes that would cut a store's name short, or hold it to a width.
_CUTS = ("text-truncate", "text-nowrap", "overflow-hidden", "mw-", "w-")


@pytest.fixture(name="groceries")
def _groceries(app, seed_user):  # pylint: disable=unused-argument
    """A Projected $300.00 Groceries envelope on checking, which the companion sees too.

    Pylint: ``unused-argument`` -- *app* is asked for its database, not read.
    """
    row = generate_row_of(
        make_expense_template(
            db.session, seed_user, amount="300.00", name="Groceries",
            category_key="Groceries", is_envelope=True, companion_visible=True,
        ),
        seed_user["bootstrap_period"],
    )
    db.session.commit()
    return row


@pytest.fixture(name="payday")
def _payday(seed_user):
    """The first day of the paycheck the envelope is in."""
    return seed_user["bootstrap_period"].start_date


def _page(client, url):
    """The purchase list at *url*, as a tree of elements."""
    db.session.commit()
    response = client.get(url)
    assert response.status_code == 200
    return parsed(response.get_data(as_text=True))


def _list(client, row):
    """The purchase list of *row*, as its card draws it."""
    return _page(client, f"/transactions/{row.id}/entries")


def _purchases(page):
    """Each purchase's element in the list, by its store: the ``.text-break`` it opens with."""
    rows = [row for row in page.inside("border-bottom") if "small" in row.classes]
    return {next(row.inside("text-break")).text(): row for row in rows}


def _edit_form(client, row, store):
    """The form *store*'s pencil opens, from the address the pencil asks for."""
    purchase = _purchases(_list(client, row))[store]
    pencil = next(
        button for button in purchase.inside("btn")
        if button.attributes["aria-label"] == "Edit entry"
    )
    page = _page(client, pencil.attributes["hx-get"])
    opened = next(line for line in page.inside("border-bottom") if "small" not in line.classes)
    return next(form for form in opened.children if "hx-patch" in form.attributes)


def _names(element):
    """The name of each control inside *element*, at any depth, in page order."""
    return [
        name for child in element.children
        for name in filter(None, [child.attributes.get("name"), *_names(child)])
    ]


def _marks(purchase):
    """What names the account a purchase was paid from: each mark's kind, title and words."""
    return [
        (kind, mark.attributes["title"], mark.text())
        for kind in ("badge-credit", "flag-chip")
        for mark in purchase.inside(kind)
    ]


class TestTheStoreHasTheFirstLine:
    """The store and the amount stand alone on the first line, whatever the purchase carries."""

    def test_every_flag_at_once_leaves_the_store_and_the_amount_their_line(
        self, auth_client, seed_user, payday, groceries,
    ):
        """A long store, on a card, bought before the paycheck: line one says it whole."""
        bought(
            groceries, Decimal("1204.50"), payday - timedelta(days=1),
            account=add_card(seed_user), description=_LONG_STORE,
        )

        purchase = _purchases(_list(auth_client, groceries))[_LONG_STORE]

        first, second = purchase.children
        assert [part.text() for part in first.children] == [_LONG_STORE, "$1,204.50"]
        assert list(second.inside("bi-exclamation-circle")), "bought outside the paycheck"
        assert _marks(second) == [("badge-credit", "On Visa", "Visa")]
        told, _buttons = second.children
        assert told.text() == f"{payday - timedelta(days=1):%m/%d} Visa", "the card is said once"

    def test_nothing_cuts_a_store_or_holds_it_to_a_width(
        self, auth_client, payday, groceries,
    ):
        """On checking too, where the fixed width cut every store past about 14 letters."""
        bought(
            groceries, Decimal("8.00"), payday, description=_LONG_STORE,
        )

        purchase = _purchases(_list(auth_client, groceries))[_LONG_STORE]

        line = purchase.children[0]
        store = next(line.inside("text-break"))
        assert not [
            name for element in (purchase, line, store) for name in element.classes
            if name.startswith(_CUTS)
        ]


class TestOneMarkNamesTheAccount:
    """A purchase names the account it was paid from once, and only when it is not the row's."""

    def test_a_card_a_savings_account_and_the_rows_own(
        self, auth_client, seed_user, payday, groceries,
    ):
        """The card's mark is the credit one with a card's icon; savings' is the plain one."""
        for store, account in (
            ("Kroger", add_card(seed_user)), ("Publix", add_savings(seed_user)), ("Aldi", None),
        ):
            bought(
                groceries, Decimal("8.00"), payday,
                account=account, description=store,
            )

        purchases = _purchases(_list(auth_client, groceries))

        assert {store: _marks(row) for store, row in purchases.items()} == {
            "Kroger": [("badge-credit", "On Visa", "Visa")],
            "Publix": [("flag-chip", "On Savings", "Savings")],
            "Aldi": [],
        }
        assert {
            store: [icon.attributes["aria-label"] for icon in row.inside("bi-credit-card")]
            for store, row in purchases.items()
        } == {"Kroger": ["Credit card"], "Publix": [], "Aldi": []}


class TestTheCompanionsLockIsItsPurchases:
    """A purchase only the owner can delete holds a lock, and what a lock means is said once.

    It was said under each such purchase until step#7082 (ruling#7345, answer 6A).
    """

    def test_a_lock_on_each_matched_purchase_and_one_note_for_the_list(
        self, companion_client, seed_user, payday, groceries,
    ):
        """Kroger and Aldi, matched to the bank, each hold a lock; Publix, between, its X."""
        kroger = bought(
            groceries, Decimal("12.34"), payday, description="Kroger",
        )
        bought(groceries, Decimal("8.00"), payday, description="Publix")
        aldi = bought(groceries, Decimal("5.00"), payday, description="Aldi")
        statement = an_import(seed_user)
        for purchase, amount in ((kroger, "-12.34"), (aldi, "-5.00")):
            matched(
                a_bank_line(
                    seed_user, statement, amount=amount, posted_on=payday,
                    description=f"POS {amount}",
                ),
                purchase,
            )

        page = _list(companion_client, groceries)

        assert {
            store: (len(list(row.inside("bi-lock"))), len(list(row.inside("bi-x-circle"))))
            for store, row in _purchases(page).items()
        } == {"Kroger": (1, 0), "Publix": (0, 1), "Aldi": (1, 0)}
        assert page.text().count(
            "A lock means the bank has it, so only the account owner can delete it.",
        ) == 1

    def test_a_list_with_no_lock_says_nothing_about_one(
        self, companion_client, payday, groceries,
    ):
        """Publix alone, matched to nothing: there is no lock to explain."""
        bought(groceries, Decimal("8.00"), payday, description="Publix")

        assert "A lock means" not in _list(companion_client, groceries).text()


class TestTheEditFormsStoreHasItsOwnLine:
    """The pencil's form gives the store a line, and posts what it did before."""

    def test_the_store_stands_apart_from_the_amount_and_the_direction(
        self, auth_client, payday, groceries,
    ):
        """The store box is the form's own child; the amount shares its line with the direction."""
        bought(groceries, Decimal("12.34"), payday, description=_LONG_STORE)

        form = _edit_form(auth_client, groceries, _LONG_STORE)

        assert [
            box.attributes["value"] for box in form.children
            if box.attributes.get("name") == "description"
        ] == [_LONG_STORE]
        assert [
            names for line in form.children if "amount" in (names := _names(line))
        ] == [["amount", "direction"]]

    def test_the_form_posts_the_fields_it_did(self, auth_client, payday, groceries):
        """With no card to tick: its version, the lines it named, and the five a person sets."""
        bought(groceries, Decimal("12.34"), payday, description="Kroger")

        form = _edit_form(auth_client, groceries, "Kroger")

        assert sorted(_names(form)) == [
            "amount", "description", "direction", "purchased_on", "settled_on",
            "shown_lines", "version_id",
        ]
