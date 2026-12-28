"""step#6659: on a phone, a tap on a purchase opens it, and its Delete is in what opens.

The pencil and the X were 14 by 21 pixels, 8 apart, on a phone too, so a thumb aimed at one could
land on the other.  Since ruling#7416 the whole purchase is the pencil's press area there, the X is
a computer's alone, and the form ends in a Delete of its own.  One template draws both sizes and
the stylesheet picks, so what is graded here is what is drawn and what each press sends; the press
areas themselves were measured in a browser (task#7421).
"""

import re
from decimal import Decimal
from typing import NamedTuple

import pytest

from app.enums import CardItemKindEnum
from app.extensions import db
from app.models.transaction import Transaction
from tests._card_items import charged_under
from tests._cards import add_card
from tests._events import Event, bought, matched, purchases_of
from tests._repo_root import REPO_ROOT
from tests._statement_rows import a_bank_line, an_import
from tests._two_sizes import says_on_a_computer, says_on_a_phone
from tests._test_helpers import generate_row_of, make_expense_template
from tests.figures.page import parsed

#: What a press sends and asks, whichever button it is.
_THE_PRESS = ("hx-delete", "hx-target", "hx-swap", "hx-vals", "hx-confirm")

#: What only a computer shows, and only a phone: Bootstrap's own classes.
_COMPUTER, _PHONE = {"d-none", "d-md-block"}, {"d-md-none"}


class Shopping(NamedTuple):
    """An envelope and the two purchases in it."""

    groceries: Transaction
    kroger: Event
    aldi: Event


@pytest.fixture(name="payday")
def _payday(seed_user):
    """The first day of the paycheck the envelope is in."""
    return seed_user["bootstrap_period"].start_date


@pytest.fixture(name="shopping")
def _shopping(seed_user, payday):
    """$12.34 at Kroger and $5.00 at Aldi, in a $300.00 envelope the companion sees too."""
    groceries = generate_row_of(
        make_expense_template(
            db.session, seed_user, amount="300.00", name="Groceries",
            category_key="Groceries", is_envelope=True, companion_visible=True,
        ),
        seed_user["bootstrap_period"],
    )
    db.session.commit()
    return Shopping(
        groceries,
        bought(groceries, Decimal("12.34"), payday, description="Kroger"),
        bought(groceries, Decimal("5.00"), payday, description="Aldi"),
    )


@pytest.fixture(name="on_the_bank")
def _on_the_bank(seed_user, payday):
    """Match purchases to one bank line: ``on_the_bank("-12.34", kroger)``."""
    def match(amount, *purchases):
        matched(
            a_bank_line(
                seed_user, an_import(seed_user), amount=amount, posted_on=payday,
                description=f"POS {amount}",
            ),
            *purchases,
        )
    return match


def _drawn(client, row, opened=None):
    """The purchase list of *row* as the server draws it, *opened*'s form in its place."""
    db.session.commit()
    response = client.get(
        f"/transactions/{row.id}/entries",
        query_string={} if opened is None else {"editing": opened},
    )
    assert response.status_code == 200
    return response.get_data(as_text=True)


def _list(client, row, opened=None):
    """The purchase list of *row* as a tree of elements, *opened*'s form in its place."""
    return parsed(_drawn(client, row, opened))


def _open(page):
    """The element holding the open purchase's form, and what stands under the form."""
    return next(
        line for line in page.inside("border-bottom")
        if any("hx-patch" in child.attributes for child in line.children)
    )


def _deletes(element):
    """Each button inside *element* that deletes a purchase, in page order."""
    return [button for button in element.inside("btn") if "hx-delete" in button.attributes]


def _is_for(button, purchase):
    """Whether *button* deletes *purchase*."""
    return f"/entries/{purchase.ref}?" in button.attributes["hx-delete"]


def _press(button):
    """What *button* sends and asks."""
    return {name: button.attributes.get(name) for name in _THE_PRESS}


class TestTheDelete:
    """Each purchase's Delete is drawn once: the X of its row, or the last thing in its form."""

    def test_the_form_ends_in_the_press_the_x_would_have_sent(
        self, auth_client, shopping, on_the_bank,
    ):
        """Kroger's names its bank line in both, and Aldi keeps its X while Kroger is open."""
        on_the_bank("-12.34", shopping.kroger)

        closed = _list(auth_client, shopping.groceries)
        page = _list(auth_client, shopping.groceries, opened=shopping.kroger.ref)

        of_kroger, of_aldi = (
            next(x for x in _deletes(closed) if _is_for(x, one))
            for one in (shopping.kroger, shopping.aldi)
        )
        assert "Delete Kroger $12.34?" in of_kroger.attributes["hx-confirm"]
        in_the_form, beside_it = _deletes(page)
        assert _press(in_the_form) == _press(of_kroger)
        assert _press(beside_it) == _press(of_aldi)
        assert _COMPUTER <= of_kroger.classes and _COMPUTER <= beside_it.classes
        assert _PHONE <= in_the_form.classes
        assert in_the_form.text() == "Delete this purchase"

    def test_it_stands_outside_the_form(self, auth_client, shopping):
        """Inside, htmx would send the form's boxes with it, and Enter in a box is Save's."""
        opened = _open(_list(auth_client, shopping.groceries, opened=shopping.kroger.ref))

        form, delete = opened.children
        assert not _deletes(form)
        assert _deletes(opened) == [delete]

    def test_a_cards_own_item_calls_its_entry_what_it_is(self, auth_client, seed_user, payday):
        """A charge under a card's Interest is no purchase."""
        interest = charged_under(
            seed_user, [seed_user["bootstrap_period"]], add_card(seed_user),
            CardItemKindEnum.INTEREST, ("20.15", payday, None),
        )
        [charge] = purchases_of(interest)

        page = _list(auth_client, interest, opened=charge.ref)

        assert [button.text() for button in _deletes(page)] == ["Delete this charge"]


class TestWhereNothingMayDeleteIt:
    """The form says why where the Delete would be, and its row's X was not drawn either."""

    def test_the_owner_is_led_to_the_match_it_shares(
        self, auth_client, shopping, on_the_bank,
    ):
        """Kroger and Aldi are one bank line of $17.34: neither leaves it alone (ruling#563)."""
        on_the_bank("-17.34", shopping.kroger, shopping.aldi)

        page = _list(auth_client, shopping.groceries, opened=shopping.kroger.ref)

        form, why = _open(page).children
        assert "hx-patch" in form.attributes
        assert why.text() == "To delete it, undo the match first."
        assert _PHONE <= why.classes
        assert [link.tag for link in why.children] == ["a"]
        assert not _deletes(page)

    def test_a_companion_is_told_whose_it_is_to_do(
        self, companion_client, shopping, on_the_bank,
    ):
        """Kroger is matched, and no line is named to them; Aldi, matched to nothing, is theirs."""
        on_the_bank("-12.34", shopping.kroger)

        page = _list(companion_client, shopping.groceries, opened=shopping.kroger.ref)

        _form, why = _open(page).children
        assert why.text() == "Only the account owner can delete it."
        assert _PHONE <= why.classes
        [left] = _deletes(page)
        assert _is_for(left, shopping.aldi)


class TestTheRowIsTheButton:
    """Every row opens at a tap, but for the rows beside an open form."""

    @staticmethod
    def _pencils(page):
        """How each pencil in the list is drawn: "opens", or "waits" for the open form."""
        return [
            name.removeprefix("purchase-") for button in page.inside("btn")
            for name in button.classes & {"purchase-opens", "purchase-waits"}
        ]

    def test_with_a_form_open_the_others_wait(self, auth_client, shopping):
        """Opening another redraws the list, and what was typed in the first would be lost."""
        groceries, kroger, _aldi = shopping

        assert self._pencils(_list(auth_client, groceries)) == ["opens", "opens"]
        assert self._pencils(_list(auth_client, groceries, opened=kroger.ref)) == ["waits"]

    def test_a_purchase_gone_since_the_tap_leaves_the_others_open_to_one(
        self, auth_client, shopping,
    ):
        """Deleted on another phone: no form is drawn, so nothing would end a wait."""
        page = _list(auth_client, shopping.groceries, opened=shopping.aldi.ref + 1000)

        assert self._pencils(page) == ["opens", "opens"]


class TestTheFormOnAPhone:
    """The same form with its words whole: a computer's reads as it did (ruling#7416)."""

    def test_its_tick_and_the_note_naming_it_say_credit_card(
        self, auth_client, seed_user, shopping, on_the_bank,
    ):
        """Kroger, matched on checking, with Visa to move it to."""
        add_card(seed_user)
        on_the_bank("-12.34", shopping.kroger)

        page = _drawn(auth_client, shopping.groceries, opened=shopping.kroger.ref)

        phone, computer = says_on_a_phone(page), says_on_a_computer(page)
        assert "Posted Credit card Save Cancel" in phone
        assert "Ticking Credit card puts this on Visa, unmatches it from that line" in phone
        assert "CC" not in phone, "the add form under it has one tick of the same name"
        assert "Ticking CC puts this on Visa, unmatches it from that line" in computer
        assert "Credit card" not in computer

    def test_un_ticking_it_is_named_the_same(self, auth_client, seed_user, shopping, payday):
        """Publix, on Visa and matched to its line there."""
        visa = add_card(seed_user)
        publix = bought(
            shopping.groceries, Decimal("8.00"), payday, account=visa, description="Publix",
        )
        matched(
            a_bank_line(
                seed_user, an_import(seed_user, visa), amount="-8.00", posted_on=payday,
                description="PUBLIX",
            ),
            publix,
        )

        page = _drawn(auth_client, shopping.groceries, opened=publix.ref)

        assert "Moving this off Visa, by un-ticking Credit card, unmatches it" in (
            says_on_a_phone(page))
        assert "Moving this off Visa, by un-ticking CC, unmatches it" in says_on_a_computer(page)

    def test_save_and_cancel_have_a_name_where_they_are_icons(self, auth_client, shopping):
        """A screen reader was told nothing of either before."""
        form, _delete = _open(
            _list(auth_client, shopping.groceries, opened=shopping.kroger.ref)).children

        assert [
            (button.attributes["type"], button.attributes["aria-label"], button.text())
            for button in form.inside("btn")
        ] == [("submit", "Save", "Save"), ("button", "Cancel", "Cancel")]


def test_every_class_the_list_draws_for_a_phone_has_its_rule(auth_client, shopping):
    """A class misspelt on either side leaves a phone the 14 pixel pencil and no X."""
    def drawn(element):
        for child in element.children:
            yield from child.classes
            yield from drawn(child)

    ours = {
        name for opened in (None, shopping.kroger.ref)
        for name in drawn(_list(auth_client, shopping.groceries, opened))
        if name.startswith("purchase")
    }
    css = (REPO_ROOT / "app/static/css/components.css").read_text(encoding="utf-8")

    assert ours == {
        "purchase", "purchase-opens", "purchase-waits",
        "purchase-edit", "purchase-edit-day", "purchase-edit-acts", "purchase-add",
    }
    assert ours <= set(re.findall(r"\.(purchase[\w-]*)", css))
