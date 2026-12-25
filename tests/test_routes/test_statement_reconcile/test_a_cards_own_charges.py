"""A card's interest or a fee, picked on the Reconcile page and recorded from it.

step#1247, task#6725, ruling#6720.  The service's half is
``test_statement_match/test_a_cards_own_charges.py``; what only a render and a
browser's own submission can grade is here: the two choices stand first in ADD's
"Where does it go?" on a card and on no other account, picking one and pressing
Apply records it, a refused press comes back with it still picked, the receipt
offers the rule, and the merchants list takes and shows it.
"""

import re
from datetime import timedelta
from decimal import Decimal

import pytest
from werkzeug.datastructures import MultiDict

from app.enums import CardItemKindEnum, StatementSourceEnum
from app.extensions import db as app_db
from app.models.merchant_rule import MerchantRule
from app.models.transaction import Transaction
from app.services.card_item import held_item
from app.services.statement_match import RuleAnswer
from app.services.statement_match._item_lines import item_token
from tests._card_items import charged_under
from tests._events import purchases_of
from tests._test_helpers import create_account_of_type
from tests.test_routes._statement_forms import (
    form_fields,
    reconcile_form_fields,
    reconcile_offerable,
    rule_form_controls,
)
from tests.test_services.test_statement_match._builders import (
    a_bank_line,
    a_rule,
    a_transaction,
    an_import,
    the_merchant_id,
)

from ._helpers import _choosing, _post, _url

_INTEREST = CardItemKindEnum.INTEREST
_FEE = CardItemKindEnum.FEE

_CHARGED = "Interest Charge Purchases"


@pytest.fixture(name="card")
def _card(app, db, seed_user):  # pylint: disable=unused-argument
    """The owner's one credit card, owing $800.00."""
    card = create_account_of_type(
        seed_user, db.session, "Credit Card", "Everyday Card",
        anchor_balance=Decimal("-800.00"),
    )
    db.session.commit()
    return card


def _line(seed_user, account, amount="-19.94", merchant=_CHARGED, *, offset=5):
    """Commit one line of *account*'s statement."""
    line = a_bank_line(
        seed_user,
        an_import(
            seed_user, account, source=StatementSourceEnum.CAPITAL_ONE_CARD_OFX,
        ),
        amount=amount, merchant=merchant, description=merchant,
        posted_on=seed_user["bootstrap_period"].start_date + timedelta(days=offset),
    )
    app_db.session.commit()
    return line


def _rendered(auth_client, url):
    """Return a page's text."""
    response = auth_client.get(url)
    assert response.status_code == 200
    return response.get_data(as_text=True)


def _said(page):
    """Return *page* with every run of white space as one space."""
    return " ".join(page.split())


def _list_named(page, name):
    """Return one ``<select>``'s own markup, white space closed up."""
    found = re.search(rf'<select[^>]*?name="{name}".*?</select>', page, re.DOTALL)
    assert found is not None, f"the page draws no list named {name}"
    return _said(found.group(0))


def _added_as(page, line, kind):
    """Return the whole form with *line* OK'd to be added as *kind*."""
    fields = _choosing(
        reconcile_form_fields(page), f"destination-{line.id}", item_token(kind),
    )
    return _choosing(fields, f"verb-{line.id}", "add") + [("ok", str(line.id))]


def _pressed(auth_client, seed_user, card, page, fields):
    """Press Apply on *card*'s page and return the page that answers."""
    response = _post(auth_client, seed_user, fields, page, account=card)
    assert response.status_code == 200
    return response.get_data(as_text=True)


class TestTheTwoChoices:
    """ruling#6720: at the top of "Where does it go?", on a card alone."""

    @pytest.mark.parametrize("amount", ("-19.94", "19.94"), ids=("charged", "given_back"))
    def test_a_card_line_offers_both_before_any_envelope(
        self, auth_client, db, seed_user, card, amount,
    ):
        """After "choose where this goes", the two, and only then Groceries; none is picked."""
        a_transaction(
            seed_user, name="Groceries", amount="200.00", is_envelope=True,
        )
        line = _line(seed_user, card, amount)
        db.session.commit()

        drawn = _list_named(
            _rendered(auth_client, _url(card.id)), f"destination-{line.id}",
        )

        assert re.findall(r">([^<>]*?)</option>", drawn)[:3] == [
            "-- choose where this goes --", "Fee", "Interest",
        ]
        assert drawn.index(">Interest<") < drawn.index("Groceries")
        assert re.findall(r'<option value="([^"]*)" selected', drawn) == [""]

    def test_a_checking_line_offers_neither(self, auth_client, seed_user, card):  # pylint: disable=unused-argument
        """Only a card charges interest and fees of its own."""
        checking = seed_user["account"]
        line = _line(seed_user, checking)

        drawn = _list_named(
            _rendered(auth_client, _url(checking.id)), f"destination-{line.id}",
        )

        assert "This card's own charges" not in drawn
        assert "item:" not in drawn

    @pytest.mark.parametrize("kind,name", ((_INTEREST, "Interest"), (_FEE, "Fees")))
    def test_picking_one_and_pressing_Apply_records_it(  # pylint: disable=too-many-arguments,too-many-positional-arguments
        self, auth_client, db, seed_user, card, kind, name,
    ):
        """The page's own bytes: $19.94 under the card's item, said once on the receipt."""
        line = _line(seed_user, card)
        page = _rendered(auth_client, _url(card.id))

        answered = _pressed(
            auth_client, seed_user, card, page, _added_as(page, line, kind),
        )

        db.session.expire_all()
        (row,) = db.session.query(Transaction).all()
        assert row.template_id == held_item(card.id, kind).id
        assert [entry.amount for entry in purchases_of(row)] == [Decimal("19.94")]
        said = _said(answered)
        assert (
            f"<li>1 bank line(s) recorded under this card's {name} item.</li>"
        ) in said
        assert "as a purchase your records did not have" not in said
        assert "Nothing moved" not in said

    def test_picking_one_asks_what_is_already_under_it(
        self, auth_client, seed_user, card,
    ):
        """The list below the control is drawn again for the item, and for no other.

        $19.94 the owner recorded by hand is under Interest, so picking
        Interest for a $20.10 line names it and picking Fee does not.
        """
        line = _line(seed_user, card, "-20.10")
        charged_under(
            seed_user, [seed_user["bootstrap_period"]], card, _INTEREST,
            ("19.94", line.posted_on, None),
        )
        page = _rendered(auth_client, _url(card.id))

        def drawn(kind):
            """What the page is handed below the list once *kind* is picked."""
            response = auth_client.post(
                f"/accounts/{card.id}/statements/reconcile/line/{line.id}/held",
                data=MultiDict(
                    [("csrf_token", "x")] + _added_as(page, line, kind)
                ),
            )
            assert response.status_code == 200
            return response.get_data(as_text=True)

        assert "19.94" in drawn(_INTEREST)
        assert "19.94" not in drawn(_FEE)

    def test_a_rule_s_line_opens_on_it_and_has_a_button_of_its_own(
        self, auth_client, db, seed_user, card,
    ):
        """Picked already, worded as what OK does, and swept apart from the envelopes."""
        a_rule(seed_user, _CHARGED, card_item=_INTEREST, account=card)
        line = _line(seed_user, card)
        db.session.commit()

        page = _rendered(auth_client, _url(card.id))

        assert (f"destination-{line.id}", item_token(_INTEREST)) in (
            reconcile_form_fields(page)
        )
        words = _said(re.sub(r"<[^>]+>", "", page))
        assert "Add as Interest" in words
        assert "as interest or a fee this card charged" in words


class TestAPressTheAppRefuses:
    """The books came to hold the charge while the page was open."""

    def test_it_comes_back_with_the_choice_still_picked(
        self, auth_client, db, seed_user, card,
    ):
        """Asked about the $19.94 now under Interest, and the list still says Interest."""
        line = _line(seed_user, card, "-20.10")
        page = _rendered(auth_client, _url(card.id))
        by_hand = charged_under(
            seed_user, [seed_user["bootstrap_period"]], card, _INTEREST,
            ("19.94", line.posted_on, None),
        )

        answered = _pressed(
            auth_client, seed_user, card, page, _added_as(page, line, _INTEREST),
        )

        db.session.expire_all()
        assert [entry.amount for entry in purchases_of(by_hand)] == [Decimal("19.94")]
        fields = reconcile_form_fields(answered)
        assert (f"destination-{line.id}", item_token(_INTEREST)) in fields
        assert "19.94" in answered

        # Ticked as a separate charge, the second press records it.
        [separate] = [
            pair for pair in reconcile_offerable(answered)
            if pair[0] == f"separate-{line.id}"
        ]
        _pressed(
            auth_client, seed_user, card, answered,
            _added_as(answered, line, _INTEREST) + [separate],
        )
        db.session.expire_all()
        assert sorted(entry.amount for entry in purchases_of(by_hand)) == [
            Decimal("19.94"), Decimal("20.10"),
        ]


class TestTheReceiptOffersTheRule:
    """*You could also set a rule so later ones file themselves* (ruling#6720)."""

    def test_pressing_the_offer_states_it_and_the_next_import_would_file_it(
        self, auth_client, db, seed_user, card,
    ):
        """Its own words, its own radio, and the rule it writes names the item."""
        line = _line(seed_user, card)
        page = _rendered(auth_client, _url(card.id))
        answered = _pressed(
            auth_client, seed_user, card, page, _added_as(page, line, _INTEREST),
        )
        said = _said(answered)
        assert (
            f"You recorded 1 <strong>{_CHARGED}</strong> line(s) as "
            "<strong>Interest</strong>."
        ) in said
        assert f"Always record {_CHARGED} as" in said
        merchant_id = the_merchant_id(seed_user, _CHARGED, account=card)
        action = f"/accounts/{card.id}/statements/reconcile/merchants"
        offered = form_fields(answered, action)
        assert f"rule_name-{merchant_id}" not in dict(offered)

        response = auth_client.post(action, data=dict(
            _choosing(offered, f"rule-{merchant_id}", item_token(_INTEREST)),
            csrf_token="x",
        ))

        assert response.status_code == 200
        assert "goes under this card" in response.get_data(as_text=True)
        db.session.expire_all()
        (rule,) = db.session.query(MerchantRule).all()
        assert RuleAnswer.of(rule) is RuleAnswer.CARD_ITEM


class TestTheMerchantsList:
    """Where a rule is stated, read and changed."""

    @staticmethod
    def _open(auth_client, account, merchant_id):
        """Return the list with one merchant's row open."""
        return _rendered(
            auth_client,
            f"/accounts/{account.id}/statements/merchants?edit={merchant_id}",
        )

    def test_a_card_s_merchant_can_be_answered_with_either(
        self, auth_client, db, seed_user, card,
    ):
        """Picked and saved from the page's own form; the row then says where it goes."""
        line = _line(seed_user, card)
        merchant_id = line.merchant_id
        page = self._open(auth_client, card, merchant_id)
        assert ">Interest<" in _list_named(page, f"rule-{merchant_id}")

        response = auth_client.post(
            f"/accounts/{card.id}/statements/merchants",
            data={
                **rule_form_controls(page),
                f"rule-{merchant_id}": item_token(_INTEREST),
                "csrf_token": "x",
            },
        )

        assert response.status_code == 200
        db.session.expire_all()
        (rule,) = db.session.query(MerchantRule).all()
        assert RuleAnswer.of(rule) is RuleAnswer.CARD_ITEM
        said = _said(_rendered(
            auth_client, f"/accounts/{card.id}/statements/merchants",
        ))
        assert "This card&#39;s Interest item" in said

    def test_the_stored_answer_is_the_one_picked(
        self, auth_client, db, seed_user, card,
    ):
        """Opened again, the list stands on Fee, so an unchanged Save changes nothing."""
        rule = a_rule(seed_user, _CHARGED, card_item=_FEE, account=card)
        db.session.commit()

        page = self._open(auth_client, card, rule.merchant_id)

        assert rule_form_controls(page)[f"rule-{rule.merchant_id}"] == item_token(_FEE)

    def test_checking_s_merchants_are_offered_neither(
        self, auth_client, seed_user, card,  # pylint: disable=unused-argument
    ):
        """The door would refuse them, so no list there shows them."""
        line = _line(seed_user, seed_user["account"])

        page = self._open(auth_client, seed_user["account"], line.merchant_id)

        assert "item:" not in _list_named(page, f"rule-{line.merchant_id}")

    def test_an_answer_left_on_an_account_no_longer_a_card_is_still_shown(
        self, auth_client, db, seed_user,
    ):
        """Without a line of its own the list would stand on another answer, and Save it."""
        rule = a_rule(seed_user, _CHARGED, card_item=_FEE)
        db.session.commit()

        page = self._open(auth_client, seed_user["account"], rule.merchant_id)

        assert rule_form_controls(page)[f"rule-{rule.merchant_id}"] == item_token(_FEE)
        assert "Fee -- this account is not a credit card any more" in _said(page)

    def test_a_stored_NEW_envelope_still_fills_its_own_fields(
        self, auth_client, db, seed_user, card,
    ):
        """Its name and category come from the one value the rule carries now."""
        category = seed_user["categories"]["Groceries"]
        rule = a_rule(
            seed_user, "Corner Market", account=card,
            envelope_name="Snacks", category_id=category.id,
        )
        db.session.commit()

        controls = rule_form_controls(
            self._open(auth_client, card, rule.merchant_id),
        )

        assert controls[f"rule_name-{rule.merchant_id}"] == "Snacks"
        assert controls[f"rule_category-{rule.merchant_id}"] == str(category.id)
