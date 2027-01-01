"""
Shekel Budget App -- which way an item goes when its bank is closed, at its two forms (step#1253)

A bill or a transfer whose due day the bank is closed is taken the business day before or the
business day after, by its own answer (ruling#7743), which every door that makes or edits one
carries.  Each case posts what the page draws, as a browser posts it, with the answer added.

**An edit that says nothing of it leaves it**, since the form does not ask it of money set aside
or of anything on a card (ruling#7744): one moved to the card and back still goes the day before.
"""

from decimal import Decimal

import pytest

from app.extensions import db
from app.models.transaction_template import TransactionTemplate
from app.models.transfer_template import TransferTemplate
from tests._form_controls import enabled_form_controls
from tests._test_helpers import (
    cadence_payload,
    create_savings_account,
    leftover_answer_for,
    make_expense_template,
    make_transfer_template,
)

pytestmark = pytest.mark.usefixtures("seed_periods_today")

_FIELD = "business_day_before"


def _sent(client, page, action, **typed):
    """Send the form on *page* to *action*, *typed* over what it drew and its answer as given."""
    html = client.get(page).data.decode()
    posted = enabled_form_controls(html, action)
    posted.pop(_FIELD, None)
    assert client.post(action, data={**posted, **typed}).status_code == 302
    db.session.expire_all()


@pytest.fixture(name="savings")
def _savings(seed_user):
    """An account for a transfer's money to enter."""
    account = create_savings_account(seed_user, db.session, "Savings", Decimal("0.00"))
    db.session.commit()
    return account


def test_a_new_bill_goes_the_way_its_form_says(auth_client, seed_user):
    """The day before where it says so, and after where it says after or says nothing."""
    for name, says in (
        ("Mortgage", {_FIELD: "true"}), ("Phone", {_FIELD: "false"}), ("Water", {}),
    ):
        _sent(
            auth_client, "/templates/new", "/templates",
            name=name, amount="120.00", category_id=seed_user["categories"]["Rent"].id,
            leftover_answer_id=leftover_answer_for(), **cadence_payload(), **says,
        )
    assert {
        item.name: item.business_day_before for item in db.session.query(TransactionTemplate)
    } == {"Mortgage": True, "Phone": False, "Water": False}


def _new_transfers(client, seed_user, savings, **how_often):
    """Make three on the Transfers form, one for each thing it can say, and return them by name."""
    for name, says in (
        ("Loan", {_FIELD: "true"}), ("Rent share", {_FIELD: "false"}), ("Saving", {}),
    ):
        _sent(
            client, "/transfers/new", "/transfers",
            name=name, amount="50.00", to_account_id=savings.id,
            category_id=seed_user["categories"]["Rent"].id, **how_often, **says,
        )
    return {item.name: item for item in db.session.query(TransferTemplate)}


def test_a_new_transfer_goes_the_way_its_form_says(auth_client, seed_user, savings):
    """The day before where it says so, and after where it says after or says nothing."""
    made = _new_transfers(auth_client, seed_user, savings, **cadence_payload())
    assert {name: item.business_day_before for name, item in made.items()} == {
        "Loan": True, "Rent share": False, "Saving": False,
    }


def test_a_transfer_that_does_not_repeat_keeps_no_answer(
    auth_client, seed_user, seed_periods_today, savings,
):
    """It has no day of its own, so no closed bank moves it and its form never asks.

    An answer sent all the same is not stored: made to repeat later, it starts at "after", as
    a new one does (ruling#7743).
    """
    made = _new_transfers(
        auth_client, seed_user, savings,
        recurrence_unit="", start_period_id=seed_periods_today[5].id,
    )
    assert {name: (item.recurs, item.business_day_before) for name, item in made.items()} == {
        "Loan": (False, False), "Rent share": (False, False), "Saving": (False, False),
    }


@pytest.mark.parametrize("kind", ["templates", "transfers"])
def test_an_edit_changes_it_both_ways_and_one_that_says_nothing_leaves_it(
    auth_client, seed_user, savings, kind,
):
    """Said before, left at that by an edit with no answer, and then said after."""
    item = (
        make_expense_template(db.session, seed_user) if kind == "templates"
        else make_transfer_template(db.session, seed_user, savings)
    )
    db.session.commit()
    door = f"/{kind}/{item.id}"
    for says, stored in (({_FIELD: "true"}, True), ({}, True), ({_FIELD: "false"}, False)):
        _sent(auth_client, f"{door}/edit", door, name="Renamed", **says)
        assert (item.name, item.business_day_before) == ("Renamed", stored)
