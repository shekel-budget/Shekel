"""
Shekel Budget App -- what a recurring form draws of "If the bank is closed that day" (step#1253)

A bill, an income or a transfer whose bank is closed the day it is due moves the business day
after, or the one before, and its form asks which (**ruling#7744**).  ``closed_day_choice.js``
shows the question while a closed bank would move the item, and reads that from marks the page
draws.  This file holds what the page draws: the question, its words, and each mark.  That the
script shows and hides it is a browser's to say (``tests/manual/verify_recurrence_form.py``),
and that a save keeps the answer is ``test_which_way_a_closed_bank_sends_it.py``'s.
"""

import re
from datetime import date
from decimal import Decimal

import pytest

from app import ref_cache
from app.enums import LeftoverAnswerEnum
from app.extensions import db
from app.models.card_payment_settings import CardPaymentSettings
from tests._card_terms import a_visa
from tests._cards import add_card, add_card_with_its_payoff
from tests._definition_edits import edit_door
from tests._dropdowns import read_dropdowns
from tests._recurring_items import empty_savings, monthly_bill, monthly_item, monthly_transfer
from tests._test_helpers import create_loan_account, LoanSpec

pytestmark = pytest.mark.usefixtures("seed_periods")

_FEB_1 = date(2026, 2, 1)
_COMES_OUT = "If the bank is closed that day, it comes out"
_COMES_IN = "If the bank is closed that day, it comes in"

_NEW_BILL = "/templates/new"
_NEW_INCOME = "/templates/new?type=income"
_NEW_TRANSFER = "/transfers/new"


def _page(client, url):
    """The page at *url*."""
    response = client.get(url)
    assert response.status_code == 200
    return response.data.decode()


def _dropdown(html, field):
    """The dropdown that posts *field*, or ``None`` where the form has none."""
    return next((one for one in read_dropdowns(html).dropdowns if one.name == field), None)


def _question(html):
    """The question's dropdown, or ``None`` where the form has none."""
    return _dropdown(html, "business_day_before")


def _label(html):
    """The question's label: its attributes, and the words it opens on."""
    found = re.search(
        r'<label class="form-label" for="business_day_before"\s([^>]*)>([^<]*)<', html,
    )
    return " ".join(found[1].split()), " ".join(found[2].split())


def _marked(html, dropdown, mark):
    """The words of *dropdown*'s lines that carry *mark*."""
    return {
        line.text.split(" (")[0] for line in _dropdown(html, dropdown).lines
        if mark in line.attributes
    }


@pytest.mark.usefixtures("seed_user")
class TestTheQuestion:
    """Its words, and what it opens on."""

    @pytest.mark.parametrize("url, words", [
        (_NEW_BILL, _COMES_OUT), (_NEW_INCOME, _COMES_IN), (_NEW_TRANSFER, _COMES_OUT),
    ])
    def test_a_new_one_opens_on_the_day_after(self, auth_client, url, words):
        """**ruling#7743**: a new bill goes after.  Income "comes in", as money that arrives.

        The label holds both wordings, for ``bill_account_label.js`` to choose between as the
        Type changes.
        """
        html = _page(auth_client, url)
        question = _question(html)

        assert question.words == ["The business day after", "The business day before"]
        assert [line.attributes["value"] for line in question.lines] == ["false", "true"]
        assert question.opens_on == "The business day after"
        assert _label(html) == (
            f'data-from-label="{_COMES_OUT}" data-into-label="{_COMES_IN}"', words,
        )

    @pytest.mark.parametrize("url", [_NEW_BILL, _NEW_TRANSFER])
    def test_it_is_drawn_hidden_and_never_off(self, auth_client, url):
        """The script alone turns it off: the browser's Back fills no control drawn off."""
        html = _page(auth_client, url)

        assert '<div class="mb-3 d-none" id="field-closed-day">' in html
        assert "disabled" not in _question(html).attributes
        assert "js/closed_day_choice.js" in html

    @pytest.mark.parametrize("url", [_NEW_BILL, _NEW_TRANSFER])
    def test_it_stands_between_the_day_it_is_due_and_its_end(self, auth_client, url):
        """After "Starts on" and before "Ends", where the picked mock-up has it."""
        html = _page(auth_client, url)

        at = [html.index(f'id="{field}"') for field in (
            "field-starts-on", "field-closed-day", "field-end-bound",
        )]
        assert at == sorted(at)

    @pytest.mark.parametrize("kind", ["bill", "transfer"])
    def test_an_edit_opens_on_what_is_stored(self, auth_client, seed_user, kind):
        """After as it is made, and before once it is said."""
        item = monthly_item(seed_user, kind, _FEB_1)
        for before, words in (
            (False, "The business day after"), (True, "The business day before"),
        ):
            item.business_day_before = before
            db.session.commit()
            html = _page(auth_client, f"{edit_door(item)}/edit")
            assert _question(html).opens_on == words

    def test_a_loans_own_payment_has_it(self, auth_client, seed_user):
        """A mortgage's dates are its loan's, and which way it goes is still its owner's."""
        loan = create_loan_account(seed_user, db.session, LoanSpec(
            name="Mortgage", principal=Decimal("10000.00"),
            origination_date=date(2026, 1, 2), payment_day=1,
        ))
        html = _page(auth_client, f"{edit_door(monthly_transfer(seed_user, loan, _FEB_1))}/edit")

        assert "disabled" in _dropdown(html, "to_account_id").attributes
        assert _question(html).opens_on == "The business day after"

    def test_a_cards_worked_out_payment_has_none(self, auth_client, seed_user):
        """It repeats as its card's page says, and its form has no control of its repeat."""
        card = add_card_with_its_payoff(seed_user, added_on=date(2026, 1, 5))
        payment = db.session.query(CardPaymentSettings).filter_by(card_account_id=card.id).one()
        db.session.commit()
        html = _page(auth_client, f"/transfers/{payment.transfer_template_id}/edit")

        assert 'id="card-payment-repeat"' in html
        assert _question(html) is None


class TestTheMarksTheScriptReads:
    """Which accounts and answers a closed bank moves nothing for."""

    @pytest.fixture(name="accounts", autouse=True)
    def _accounts(self, seed_user):
        """A card with its terms, one with none, and savings, beside checking."""
        a_visa(seed_user)
        add_card(seed_user, "Amex")
        empty_savings(seed_user)

    def test_every_card_is_marked_and_nothing_else(self, auth_client, seed_user):
        """On a new bill, a bill's edit, a new transfer and a transfer's edit."""
        bill = monthly_bill(seed_user, seed_user["account"], _FEB_1)
        savings = empty_savings(seed_user, "Holiday")
        transfer = monthly_transfer(seed_user, savings, _FEB_1)
        for url, dropdown in (
            (_NEW_BILL, "account_id"), (f"{edit_door(bill)}/edit", "account_id"),
            (_NEW_TRANSFER, "to_account_id"), (f"{edit_door(transfer)}/edit", "to_account_id"),
        ):
            assert _marked(_page(auth_client, url), dropdown, "data-is-a-card") == {
                "Visa", "Amex",
            }

    def test_the_two_answers_an_envelope_has_are_marked(self, auth_client):
        """"Back to checking" and "Carries over", and not a bill's "Unpaid until paid"."""
        html = _page(auth_client, _NEW_BILL)
        marked = {
            int(re.search(r'value="(\d+)"', radio)[1])
            for radio in re.findall(r'<input type="radio"[^>]*>', html)
            if "data-is-an-envelope" in radio and 'name="leftover_answer_id"' in radio
        }

        assert marked == {
            ref_cache.leftover_answer_id(LeftoverAnswerEnum.BACK_TO_CHECKING),
            ref_cache.leftover_answer_id(LeftoverAnswerEnum.CARRIES_OVER),
        }
