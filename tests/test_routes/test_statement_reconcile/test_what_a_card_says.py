"""What a card says once its owner has edited it (step#1928, task#7668, ruling#7666).

The page carries, hidden, the sentence of every pick it offers, and each pane that no pick names
carries its own; the page's script shows the one a card's control names. The drive
``tests/manual/verify_reconcile_card_acts.py`` grades the showing. What is graded here is what the
page carries, since a pick with no sentence is one the script has nothing to show for.
"""

import re
from dataclasses import dataclass
from datetime import timedelta
from decimal import Decimal

import pytest

from app import ref_cache
from app.enums import CardItemKindEnum, StatementSourceEnum
from app.extensions import db
from tests._empty import EMPTY_LIST
from tests._filed_lines import a_one_off_envelope, an_envelope
from tests._ledger_rows import a_transaction
from tests._made_transfers import a_savings
from tests._statement_forms import card_markup
from tests._statement_rows import a_bank_line, a_rule, an_import
from tests._test_helpers import a_later_period, create_account_of_type
from tests.test_routes._reconcile_page import (
    a_payroll_deposit,
    priced_pane,
    reconcile_url,
    row_tokens,
    words_of,
)


@dataclass(frozen=True)
class Says:
    """The sentences a page carries, and what its cards can ask for.

    Attributes:
        picks: Each pick's sentence, by what names it.
        panes: Each pane's own sentence, by its card's line and its verb.
        asked: What names each pick a card offers.
    """

    picks: dict[str, str]
    panes: dict[tuple[int, str], str]
    asked: list[str]


def _words(markup):
    """Return what *markup* says, its tags dropped, one cut short at its end among them."""
    return words_of(re.sub(r"<[^>]*(>|$)", " ", markup))


def _own(pane):
    """Return each sentence *pane* carries for itself: one, or none."""
    return [
        _words(said)
        for said in re.findall(r"<template data-rec-says>(.*?)</template>", pane, re.DOTALL)
    ]


def _asked_by(verb, pane):
    """Return what names each pick *verb*'s pane offers; a pane with no pick is its verb alone."""
    pick = re.search(r'<select[^>]*data-rec-pick="([^"]+)".*?</select>', pane, re.DOTALL)
    if pick is None:
        return [f"{verb}:"]
    options = re.findall(r'<option value="([^"]*)"', pick.group(0))
    return [
        *(f"{pick.group(1)}:{one}" for one in options),
        *(f"add:new-no-{part}" for part in re.findall(r'data-rec-part="([^"]+)"', pane)),
    ]


def _read(auth_client, account):
    """Return what *account*'s page carries, every pick its cards offer having its sentence."""
    db.session.commit()
    response = auth_client.get(reconcile_url(account.id))
    assert response.status_code == 200
    page = response.get_data(as_text=True)
    [store] = re.findall(r"<template data-rec-picks-said>.*?</template>", page, re.DOTALL)
    says = Says(
        picks={
            name: _words(said) for name, said in (
                one.split('">', 1) for one in store.split('data-rec-pick-said="')[1:]
            )
        },
        panes={}, asked=[],
    )
    for line_id in map(int, re.findall(r'id="rec-card-(\d+)"', page)):
        for verb, pane in re.findall(
            r'<section class="rec-pane" data-verb="(\w+)"(.*?)</section>',
            card_markup(page, line_id), re.DOTALL,
        ):
            if "rec-waits" in pane:
                continue
            for said in _own(pane):
                says.panes[line_id, verb] = said
            if not _own(pane):
                says.asked.extend(_asked_by(verb, pane))
    assert [one for one in says.asked if one not in says.picks] == EMPTY_LIST
    return says


def _paycheck(start):
    """Return the 14 days from *start* as a card prints a paycheck, both ends in."""
    return f"({start} - {start + timedelta(days=13)})"


class TestOnChecking:
    """Money out into an envelope, money in, and a transfer either way."""

    @staticmethod
    def _line(seed_user, merchant, amount, posted_on=None):
        """Record one line of Checking's statement."""
        return a_bank_line(
            seed_user, an_import(seed_user), amount=amount, merchant=merchant,
            description=merchant.upper(),
            posted_on=posted_on or seed_user["bootstrap_period"].start_date,
        )

    def test_an_envelope_by_its_paycheck_and_a_new_one_by_its_box(self, auth_client, seed_user):
        """The typed name's place is empty, for the script to fill."""
        household = an_envelope(seed_user, name="Kids' Clothes")
        self._line(seed_user, "Corner Shop", "-9.99")

        says = _read(auth_client, seed_user["account"])

        start = seed_user["bootstrap_period"].start_date
        assert {name: words for name, words in says.picks.items() if name.startswith("add:")} == {
            "add:": "Add with no envelope picked yet",
            f"add:{household.id}": f"Add to Kids' Clothes {_paycheck(start)}",
            "add:new": "Add to a new envelope",
            "add:new-no-name": "Add to a new envelope with no name yet",
            "add:new-no-category": "Add to a new envelope with no category yet",
        }
        assert set(says.asked) >= {f"add:{household.id}", "add:new-no-category", "skip:", "match:"}
        assert [says.picks[pick] for pick in ("skip:", "match:", "match:ticked")] == [
            "Skip this line", "Match with no row ticked yet", "Match the rows you ticked",
        ]

    def test_a_one_off_envelope_placed_in_a_later_paycheck(self, auth_client, seed_user):
        """Offered only to the line whose paycheck holds no row of it."""
        made = a_one_off_envelope(seed_user)
        self._line(
            seed_user, "Lowe's", "-35.72", posted_on=a_later_period(seed_user).start_date,
        )
        a_rule(seed_user, "Lowe's", template_id=made.template_id)

        says = _read(auth_client, seed_user["account"])

        assert f"add:place:{made.template_id}" in says.asked
        assert says.picks[f"add:place:{made.template_id}"] == (
            "Add to Home Improvement placed in this paycheck"
        )

    def test_a_transfer_says_which_way_the_money_went(self, auth_client, seed_user):
        """One account, paid from one line and paying into another."""
        savings = a_savings(seed_user)
        self._line(seed_user, "Online Transfer", "-25.00")
        self._line(seed_user, "Mobile Transfer", "40.00")

        says = _read(auth_client, seed_user["account"])

        assert {
            name: words for name, words in says.picks.items() if name.startswith("transfer")
        } == {
            "transfer-to:": "Transfer with no account picked yet",
            f"transfer-to:{savings.id}": "Transfer to Rainy Day",
            "transfer-from:": "Transfer with no account picked yet",
            f"transfer-from:{savings.id}": "Transfer from Rainy Day",
        }

    def test_money_in_says_its_category_or_that_it_has_none(self, auth_client, seed_user):
        """It takes no pick, so its pane carries what it says."""
        salary = seed_user["categories"]["Salary"]
        named = self._line(seed_user, "Dividend Paid", "15.00")
        unnamed = self._line(seed_user, "Mobile Deposit", "20.00")
        a_rule(seed_user, "Dividend Paid", income_category_id=salary.id)

        says = _read(auth_client, seed_user["account"])

        assert says.panes == {
            (named.id, "add"): f"Add as {salary.display_name}",
            (unnamed.id, "add"): "Add as income with no category yet",
        }

    def test_a_match_says_its_proposal_before_its_rows_are_drawn(self, auth_client, seed_user):
        """The card can be told to Match with its pane never opened."""
        line = self._line(seed_user, "Water Co", "-80.00")
        a_transaction(seed_user, name="Water bill", amount="80.00")

        says = _read(auth_client, seed_user["account"])

        assert says.panes == {(line.id, "match"): "Match Water bill"}

    def test_a_match_says_the_rows_ticked_and_nothing_with_none(self, auth_client, seed_user):
        """`$2,573.43` came in, and the two rows come to `$2,573.38`: `$0.05` off."""
        line, _salary, _allowance = a_payroll_deposit(seed_user)
        drawn = priced_pane(auth_client, seed_user, line)
        assert _own(drawn) == EMPTY_LIST

        ticked = priced_pane(auth_client, seed_user, line, row_tokens(drawn, line.id))
        assert _own(ticked) == [
            "Match 2 rows Data Manager + Health Insurance Allowance off by $0.05",
        ]


class TestOnACreditCard:
    """The card's own charges, its cash back, and a payment made to it."""

    @pytest.fixture(name="card")
    def _card(self, seed_user):
        """The owner's one credit card, owing $800.00."""
        return create_account_of_type(
            seed_user, db.session, "Credit Card", "Everyday Card",
            anchor_balance=Decimal("-800.00"),
        )

    @staticmethod
    def _line(seed_user, card, merchant, amount):
        """Record one line of the card's statement."""
        return a_bank_line(
            seed_user,
            an_import(seed_user, card, source=StatementSourceEnum.CAPITAL_ONE_CARD_OFX),
            amount=amount, merchant=merchant, description=merchant,
            posted_on=seed_user["bootstrap_period"].start_date + timedelta(days=5),
        )

    def test_its_own_charges_are_what_the_money_is(self, auth_client, seed_user, card):
        """*As*, where an envelope takes *to*."""
        self._line(seed_user, card, "Interest Charge Purchases", "-19.94")

        says = _read(auth_client, card)

        for kind, word in ((CardItemKindEnum.INTEREST, "Interest"), (CardItemKindEnum.FEE, "Fee")):
            pick = f"add:item:{ref_cache.card_item_kind_id(kind)}"
            assert pick in says.asked
            assert says.picks[pick] == f"Add as {word}"

    def test_cash_back_and_cash_back_taken_back(self, auth_client, seed_user, card):
        """Both under the card's one item, and the words say which way it went."""
        given = self._line(seed_user, card, "CASH BACK", "15.00")
        taken = self._line(seed_user, card, "CASH BACK", "-4.00")

        assert _read(auth_client, card).panes == {
            (given.id, "add"): "Add as Cash back",
            (taken.id, "add"): "Add as Cash back taken back by the card",
        }

    def test_a_credit_a_rule_names_and_a_payment_from_checking(self, auth_client, seed_user, card):
        """The credit takes no pick; the payment picks the account it came from."""
        salary = seed_user["categories"]["Salary"]
        credit = self._line(seed_user, card, "Statement Credit", "25.00")
        self._line(seed_user, card, "CAPITAL ONE MOBILE PYMT", "800.00")
        a_rule(seed_user, "Statement Credit", account=card, income_category_id=salary.id)

        says = _read(auth_client, card)

        assert says.panes == {(credit.id, "add"): f"Add as {salary.display_name}"}
        assert says.picks[f"transfer-from:{seed_user['account'].id}"] == "Transfer from Checking"
