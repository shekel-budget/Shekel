"""
Shekel Budget App -- "I pay this myself", on the two forms under Recurring (step#7066)

The tick stands on the item's form under Recurring and nowhere else (ruling#7700): the
expense's and the transfer's, a card's worked-out payment included.  Each case posts what the
page draws, as a browser posts it, with the box ticked or unticked.
"""

from datetime import date
from decimal import Decimal

import pytest

from app import ref_cache
from app.enums import TxnTypeEnum
from app.extensions import db
from app.models.transaction_template import TransactionTemplate
from app.models.transfer import Transfer
from app.models.transfer_template import TransferTemplate
from tests._card_payments import payday_payoff
from tests._card_terms import a_visa
from tests._form_controls import enabled_form_controls
from tests._held_clock import signed_in_on
from tests._test_helpers import (
    cadence_payload,
    create_savings_account,
    leftover_answer_for,
    make_expense_template,
    make_income_template,
    make_transfer_template,
)
from tests._unplanned import set_aside

_LABEL = "I pay this myself"


def _page(client, path):
    """A page's HTML."""
    response = client.get(path)
    assert response.status_code == 200
    return response.data.decode()


def _sent(client, page, action, *, ticked, **typed):
    """Send the form on *page* to *action*, its box as said and *typed* over what it drew.

    Asked of the page first: the box is there to be ticked.
    """
    html = _page(client, page)
    assert _LABEL in html
    posted = {**enabled_form_controls(html, action), **typed}
    posted.pop("paid_by_hand", None)
    if ticked:
        posted["paid_by_hand"] = "on"
    response = client.post(action, data=posted)
    assert response.status_code == 302
    db.session.expire_all()
    return response


def _is_ticked(client, page, action):
    """Whether the form on *page* draws the box ticked, as it would be posted."""
    return "paid_by_hand" in enabled_form_controls(_page(client, page), action)


class TestABillThatRepeats:
    """The expense form."""

    @pytest.mark.usefixtures("seed_periods_today")
    def test_a_new_one_is_not_ticked_and_is_saved_as_it_was_sent(self, auth_client, seed_user):
        """Unticked is no, and ticked is yes: two bills, one of each."""
        assert not _is_ticked(auth_client, "/templates/new", "/templates")
        for name, ticked in (("Electricity", True), ("Geico", False)):
            _sent(
                auth_client, "/templates/new", "/templates", ticked=ticked,
                name=name, amount="120.00", category_id=seed_user["categories"]["Rent"].id,
                leftover_answer_id=leftover_answer_for(), **cadence_payload(),
            )
        assert {
            item.name: item.paid_by_hand for item in db.session.query(TransactionTemplate)
        } == {"Electricity": True, "Geico": False}

    @pytest.mark.usefixtures("seed_periods_today")
    def test_an_edit_ticks_it_draws_it_ticked_and_takes_it_off(self, auth_client, seed_user):
        """What the form draws is what is stored, both ways."""
        bill = make_expense_template(db.session, seed_user, name="Electricity")
        db.session.commit()
        door = f"/templates/{bill.id}"
        for ticked in (True, False):
            _sent(auth_client, f"{door}/edit", door, ticked=ticked)
            assert bill.paid_by_hand is ticked
            assert _is_ticked(auth_client, f"{door}/edit", door) is ticked

    @pytest.mark.usefixtures("seed_periods_today")
    def test_income_is_drawn_without_it(self, auth_client, seed_user):
        """Hidden on an item that is income, and shown on one that is a bill."""
        income = make_income_template(db.session, seed_user)
        bill = make_expense_template(db.session, seed_user)
        db.session.commit()
        hidden = 'class="form-section d-none" id="paid-by-hand-setting"'
        assert hidden in _page(auth_client, f"/templates/{income.id}/edit")
        assert hidden not in _page(auth_client, f"/templates/{bill.id}/edit")

    @pytest.mark.usefixtures("seed_periods_today")
    def test_a_bill_changed_to_income_is_not_one_he_pays(self, auth_client, seed_user):
        """The script turns the box off with the Type, so it is sent with none."""
        bill = make_expense_template(db.session, seed_user, name="Refund")
        bill.paid_by_hand = True
        db.session.commit()
        door = f"/templates/{bill.id}"
        html = _page(auth_client, f"{door}/edit")
        posted = enabled_form_controls(html, door)
        for off_for_income in ("paid_by_hand", "leftover_answer_id", "leftover_start_period_id"):
            posted.pop(off_for_income, None)
        posted["transaction_type_id"] = ref_cache.txn_type_id(TxnTypeEnum.INCOME)
        assert auth_client.post(door, data=posted).status_code == 302
        db.session.expire_all()
        assert bill.transaction_type_id == ref_cache.txn_type_id(TxnTypeEnum.INCOME)
        assert bill.paid_by_hand is False

    def test_money_set_aside_for_one_time_expenses_has_none(
        self, auth_client, seed_user, seed_periods_today,
    ):
        """It is no bill, and nothing pays it (step#6129)."""
        item, _ = set_aside(seed_user, seed_periods_today[4])
        assert _LABEL not in _page(auth_client, f"/templates/{item.id}/edit")


class TestATransfer:
    """The transfer form."""

    @pytest.fixture(name="savings")
    def _savings(self, seed_user, seed_periods_today):
        """An account for the money to enter."""
        assert seed_periods_today
        account = create_savings_account(
            seed_user, db.session, "Savings", Decimal("0.00"),
        )
        db.session.commit()
        return account

    @pytest.mark.parametrize("repeats", [True, False])
    def test_a_new_one_is_saved_as_it_was_sent(
        self, auth_client, seed_user, seed_periods_today, savings, repeats,
    ):
        """One that repeats and one that does not, whose form this is too."""
        assert not _is_ticked(auth_client, "/transfers/new", "/transfers")
        how_often = cadence_payload() if repeats else {
            "recurrence_unit": "", "start_period_id": seed_periods_today[5].id,
        }
        for name, ticked in (("By hand", True), ("On its own", False)):
            _sent(
                auth_client, "/transfers/new", "/transfers", ticked=ticked,
                name=name, amount="50.00", to_account_id=savings.id,
                category_id=seed_user["categories"]["Rent"].id, **how_often,
            )
        made = {item.name: item for item in db.session.query(TransferTemplate)}
        assert {name: item.paid_by_hand for name, item in made.items()} == {
            "By hand": True, "On its own": False,
        }
        assert {item.recurs for item in made.values()} == {repeats}
        assert db.session.query(Transfer).count() >= 2

    def test_an_edit_ticks_it_draws_it_ticked_and_takes_it_off(
        self, auth_client, seed_user, savings,
    ):
        """What the form draws is what is stored, both ways."""
        item = make_transfer_template(db.session, seed_user, savings)
        db.session.commit()
        door = f"/transfers/{item.id}"
        for ticked in (True, False):
            _sent(auth_client, f"{door}/edit", door, ticked=ticked)
            assert item.paid_by_hand is ticked
            assert _is_ticked(auth_client, f"{door}/edit", door) is ticked

    @pytest.mark.usefixtures("seed_periods")
    def test_a_cards_worked_out_payment_has_it_too(self, auth_client, seed_user):
        """Its amount and its repeat are the card page's to set; who sends it is said here."""
        with signed_in_on(auth_client, date(2026, 1, 22)):
            payoff = payday_payoff(seed_user, a_visa(seed_user))
            db.session.commit()
            door = f"/transfers/{payoff.id}"
            _sent(auth_client, f"{door}/edit", door, ticked=True)
        assert payoff.paid_by_hand is True
        assert payoff.card_payment_settings is not None
        assert payoff.recurs
