"""What a line of the page says: what it is matched to, and what a Yes would change.

The drawing's words (ruling#7757), and the Decision that his own name for a purchase is said
where it has not the store in it.
"""

from decimal import Decimal

import pytest

from app.extensions import db
from app.services.statement_match import NewEnvelope, Placement, PlacementKind
from app.services.statement_match._placement import InflowPlacement
from app.services.statement_match._words import (
    Part,
    by_your_rule,
    named,
    text_of,
)
from tests._events import paid
from tests._filed_lines import an_envelope
from tests._ledger_rows import a_purchase
from tests._made_transfers import a_card, a_transfer_line
from tests._plans import a_plan, day_of
from tests._statement_rows import a_bank_line, an_import
from tests._test_helpers import create_transfer
from tests.test_services.test_statement_match.test_page._the_page import only_line


def _said_of_one_line(seed_user):
    """What the page says its one line is matched to."""
    db.session.commit()
    return text_of(only_line(seed_user).suggested.says)


def _at(seed_user, merchant, amount):
    """One bank line at *merchant*."""
    return a_bank_line(
        seed_user, an_import(seed_user), amount=amount, merchant=merchant,
        description=f"POINT OF SALE DEBIT ({merchant})",
    )


class TestAPurchase:
    """The bank's own name for the store is on the line already."""

    def test_named_for_the_store_says_only_where_he_put_it(self, seed_user):
        """*the one you put in Groceries*, the envelope's name bold."""
        a_purchase(seed_user, an_envelope(seed_user), amount="50.00", description="Kroger")
        _at(seed_user, "Kroger", "-50.00")
        db.session.commit()

        assert only_line(seed_user).suggested.says == (
            Part("the one you put in "), Part("Groceries", strong=True),
        )

    def test_he_called_something_else_says_his_name_for_it(self, seed_user):
        """Under *Johnston County Ab*, which is not what he calls it."""
        a_purchase(seed_user, an_envelope(seed_user), amount="50.00", description="ABC Store")
        _at(seed_user, "Johnston County Ab", "-50.00")

        assert _said_of_one_line(seed_user) == "the ABC Store you put in Groceries"


def test_several_items_say_how_many_and_which_are_not_paid(seed_user):
    """One bank line that is several of his items.

    $30.00 paid and $20.00 not are the bank's $50.00 of that day.
    """
    paid(a_plan(seed_user, "Water", "30.00"), on=day_of(seed_user))
    a_plan(seed_user, "Trash", "20.00")
    _at(seed_user, "Town of Garner", "-50.00")

    assert _said_of_one_line(seed_user) in (
        "2 of yours together: Water and Trash, 1 not marked paid yet",
        "2 of yours together: Trash and Water, 1 not marked paid yet",
    )


def test_a_transfer_says_paid_whichever_way_it_goes(seed_user):
    """A payment between two accounts of his is paid whichever way it goes.

    His planned $500.00 to the card, on Checking's statement.
    """
    card = a_card(seed_user)
    create_transfer(
        seed_user, seed_user["account"], card, seed_user["bootstrap_period"],
        Decimal("500.00"),
    )
    a_transfer_line(seed_user)

    assert _said_of_one_line(seed_user) == (
        f"your Transfer to {card.name}, not marked paid yet"
    )


@pytest.mark.parametrize("names, said", [
    (("Water",), "Water"),
    (("Water", "Trash"), "Water and Trash"),
    (("Water", "Trash", "Sewer"), "Water, Trash and Sewer"),
    (("Water", "Trash", "Sewer", "Gas", "Phone"), "Water, Trash, Sewer and 2 more"),
])
def test_several_names_read_as_a_sentence_does(names, said):
    """A line names three and counts the rest.

    However many there are.
    """
    assert text_of(named(names)) == said


@pytest.mark.parametrize("placement, said", [
    (
        Placement(
            merchant="Lowe's", kind=PlacementKind.CREATE_NEW,
            new_envelope=NewEnvelope(name="Lowe's", category_id=1),
        ),
        "add it to a new envelope, Lowe's, your rule for this store",
    ),
    (
        InflowPlacement(merchant="Interest", category_id=1, category="Income: Interest"),
        "record it as Income: Interest, your rule for this store",
    ),
])
def test_a_stores_rule_says_where_the_line_goes(placement, said):
    """What its own Yes says, for each thing a rule can say of a store.

    A new envelope says it is new, and a deposit says what it is recorded as.
    """
    assert text_of(by_your_rule(placement)) == said
