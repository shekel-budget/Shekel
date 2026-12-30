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
from app.models.transaction import Transaction
from tests._card_items import charged_under
from tests._cards import add_card
from tests._events import Event, bought, matched, purchases_of
from tests._purchase_list import groceries_envelope, list_html, list_page, list_url
from tests._repo_root import REPO_ROOT
from tests._statement_rows import a_bank_line, an_import
from tests._two_sizes import says_on_a_computer, says_on_a_phone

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
    groceries = groceries_envelope(seed_user)
    return Shopping(
        groceries,
        bought(groceries, Decimal("12.34"), payday, description="Kroger"),
        bought(groceries, Decimal("5.00"), payday, description="Aldi"),
    )


@pytest.fixture(name="on_the_bank")
def _on_the_bank(seed_user, payday):
    """Match purchases to one bank line: ``on_the_bank("-12.34", kroger)``."""
    def match(amount, *purchases):
        line = a_bank_line(
            seed_user, an_import(seed_user), amount=amount, posted_on=payday,
            description=f"POS {amount}",
        )
        matched(
            line,
            *purchases,
        )
        return line
    return match


def _list(client, row, opened=None):
    """The purchase list of *row* as a tree of elements, *opened*'s form in its place."""
    return list_page(client, list_url(row, opened))


def _open(page):
    """The element holding the open purchase's form, and what stands under the form."""
    return next(
        line for line in page.inside("border-bottom")
        if any("hx-patch" in child.attributes for child in line.children)
    )


def _deletes(element):
    """Each button inside *element* that deletes a purchase, in page order."""
    return [button for button in element.inside("btn") if "hx-delete" in button.attributes]


def _locks(element):
    """Each lock inside *element* that says a purchase is matched, in page order."""
    return [
        one for one in (*element.inside("btn"), *element.inside("bi-lock-fill"))
        if "is matched to a bank line" in one.attributes.get("aria-label", "")
    ]


def _is_for(button, purchase):
    """Whether *button* deletes *purchase*."""
    return f"/entries/{purchase.ref}?" in button.attributes["hx-delete"]


def _press(button):
    """What *button* sends and asks."""
    return {name: button.attributes.get(name) for name in _THE_PRESS}


class TestTheDelete:
    """Each purchase's Delete is drawn once: the X of its row, or the last thing in its form."""

    def test_the_form_ends_in_the_press_the_x_would_have_sent(self, auth_client, shopping):
        """Kroger's is one press in both places, and Aldi keeps its X while Kroger is open."""
        closed = _list(auth_client, shopping.groceries)
        page = _list(auth_client, shopping.groceries, opened=shopping.kroger.ref)

        of_kroger, of_aldi = (
            next(x for x in _deletes(closed) if _is_for(x, one))
            for one in (shopping.kroger, shopping.aldi)
        )
        assert of_kroger.attributes["hx-confirm"] == "Delete this entry?"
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
    """The form says why, where a purchase is matched, and its row's X was not drawn either."""

    def test_the_owners_form_says_it_once_and_leads_to_the_match(
        self, auth_client, shopping, on_the_bank,
    ):
        """Kroger and Aldi are one bank line of $17.34, and nothing stands under the form."""
        line = on_the_bank("-17.34", shopping.kroger, shopping.aldi)

        page = _list(auth_client, shopping.groceries, opened=shopping.kroger.ref)

        [form] = _open(page).children
        assert "hx-patch" in form.attributes
        [note] = list(form.inside("form-text"))
        assert note.text() == (
            f"The amount and the day it posted come from the bank's {line.posted_on:%-m/%-d} "
            "-$17.34 line, which this shares with 1 other item. To change them or delete it, "
            "undo the match first."
        )
        assert [child.tag for child in note.children] == ["span", "a"]
        assert not _deletes(page)

    def test_on_a_phone_the_way_to_the_match_is_in_the_form_alone(
        self, auth_client, shopping, on_the_bank,
    ):
        """The whole row opens the purchase there, so its lock leads nowhere: the list says so."""
        on_the_bank("-12.34", shopping.kroger)

        page = _list(auth_client, shopping.groceries)
        closed = list_html(auth_client, list_url(shopping.groceries))

        assert "undo its match first: press its lock." in says_on_a_computer(closed)
        assert "undo its match first: open it for the link." in says_on_a_phone(closed)
        [led, shown] = [
            holder for holder in _locks(page) if "Kroger" in holder.attributes["aria-label"]
        ]
        assert (led.tag, shown.tag) == ("a", "i")
        assert _COMPUTER <= led.classes and _PHONE <= shown.classes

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
    """Every row opens at a tap, the rows beside an open form too (ruling#7433)."""

    def test_the_rows_beside_an_open_form_open_too_and_it_can_say_to_save_first(
        self, auth_client, shopping,
    ):
        """The words are drawn hidden: a script shows them when a changed form would be lost."""
        page = _list(auth_client, shopping.groceries, opened=shopping.kroger.ref)

        [aldi] = list(page.inside("purchase-opens"))
        assert aldi.attributes["hx-get"].startswith(
            f"{list_url(shopping.groceries)}?editing={shopping.aldi.ref}")
        [says] = [
            note for note in _open(page).inside("alert") if "data-changed-says" in note.attributes
        ]
        assert says.text() == "Save or Cancel this one first."
        assert "hidden" in says.attributes


class TestTheFormOnAPhone:
    """The same form with its words whole: a computer's reads as it did (ruling#7416)."""

    def test_its_tick_says_credit_card(self, auth_client, seed_user, shopping):
        """Kroger, on checking, with Visa to move it to: the add form under it says the same."""
        add_card(seed_user)

        page = list_html(auth_client, list_url(shopping.groceries, shopping.kroger.ref))

        phone, computer = says_on_a_phone(page), says_on_a_computer(page)
        assert "Posted Credit card Save Cancel" in phone
        assert phone.count("Credit card") == 2
        assert "CC" not in phone
        assert "Posted CC" in computer
        assert computer.count("CC") == 2
        assert "Credit card" not in computer

    def test_the_add_forms_tick_says_it_too(self, auth_client, seed_user, shopping):
        """The one in the popup, and in the sheet Open Full brings up on a phone.

        Its words were once a name another template set, and a form with a bare box in it was
        shipped when that template stopped setting it.
        """
        add_card(seed_user)

        page = list_html(auth_client, list_url(shopping.groceries))

        assert "Credit card" in says_on_a_phone(page)
        assert "CC" in says_on_a_computer(page)

    @pytest.mark.parametrize("on_the_card, way", [
        (False, "put this on a card"), (True, "take this off Visa"),
    ])
    def test_a_matched_ones_note_says_what_waits_the_same_on_both(
        self, auth_client, seed_user, shopping, on_the_card, way,
    ):
        """Publix, matched on checking or on Visa: no tick is drawn for it to name."""
        visa, payday = add_card(seed_user), shopping.kroger.happened_on
        publix = bought(
            shopping.groceries, Decimal("8.00"), payday, description="Publix",
            **({"account": visa} if on_the_card else {}),
        )
        matched(
            a_bank_line(
                seed_user, an_import(seed_user, *([visa] if on_the_card else [])),
                amount="-8.00", posted_on=payday, description="PUBLIX",
            ),
            publix,
        )

        page = list_html(auth_client, list_url(shopping.groceries, publix.ref))

        for says in (says_on_a_phone(page), says_on_a_computer(page)):
            assert f"To change them, {way} or delete it, undo the match first." in says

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
        "purchase", "purchase-opens",
        "purchase-edit", "purchase-edit-day", "purchase-edit-acts", "purchase-add",
    }
    assert ours <= set(re.findall(r"\.(purchase[\w-]*)", css))
