"""
Shekel Budget App -- a card's screens say which purchases count on top of its typed balance

Plan step **credit_card:CC-6**, its task#5064 (**ruling#5060**), and task#5065 for
a row Credit put on the card (ruling **ruling#5061**).  The balance form,
the Outstanding difference card, the list a balance is ticked against and the purchase row in
its envelope each say so of a purchase on a card.  Checking's words are held to what they were:
there an unticked purchase does hold its budget back.

**The money.**  Checking holds a $500.00 groceries envelope in the Jan 16 paycheck; the Visa
has a $250.00 bill dated Jan 17 and $55.00 of the groceries bought on it Jan 18, not ticked.
Today is Jan 22.  Every case sends what the page it is on renders.
"""

import html as html_lib
import re
from datetime import date
from decimal import Decimal

import pytest
from werkzeug.datastructures import MultiDict

from app.extensions import db
from app.services import transaction_service
from app.services.cash_ledger import governing_anchor
from tests._card_charges import (
    groceries_envelope,
    only_purchase_on,
    plan_charge,
    swipe_card,
    swiped_from_checking,
)
from tests._card_payments import one_off_payment
from tests._card_terms import a_visa
from tests._events import bought, event
from tests._held_clock import held_at
from tests._purchase_list import list_html, list_url
from tests._statement_forms import form_fields
from tests._test_helpers import add_txn, create_account_via_service
from tests._typed_balances import true_up_card

_JAN_17 = date(2026, 1, 17)
_JAN_18 = date(2026, 1, 18)
_JAN_20 = date(2026, 1, 20)
_JAN_21 = date(2026, 1, 21)
_JAN_22 = date(2026, 1, 22)

_CHECKING_EMPTY = (
    "has been matched to your bank. Nothing is being held back twice."
)


@pytest.fixture(name="on_jan_22", autouse=True)
def _on_jan_22():
    """Today is Jan 22, inside Jan 16's paycheck, from before the client signs in."""
    with held_at(_JAN_22):
        yield


def _words(response):
    """The response's text as one line, tags dropped and entities decoded."""
    assert response.status_code in (200, 400), response.data[:400]
    text = re.sub(r"<[^>]+>", " ", response.get_data(as_text=True))
    return re.sub(r"\s+([,.:)])", r"\1", " ".join(html_lib.unescape(text).split()))


def _spent_on_the_card(seed_user, seed_periods):
    """The module's Visa: ``(card, the $55.00 purchase)``."""
    card = a_visa(seed_user)
    plan_charge(seed_user, card, seed_periods[1], "250.00", _JAN_17)
    return card, swiped_from_checking(seed_user, seed_periods, card, _JAN_18)


def _opened_jan_20(seed_user, seed_periods, kind, held):
    """A *kind* account whose books open Jan 20 at *held*, with a purchase bought Jan 18."""
    account = create_account_via_service(
        seed_user, db.session, kind, "Second", Decimal(held), _JAN_20,
    )
    db.session.commit()
    if kind == "Credit Card":
        swiped_from_checking(seed_user, seed_periods, account, _JAN_18)
    else:
        row = groceries_envelope(seed_user, seed_periods[1], "500.00", on_card=account)
        bought(row, Decimal("55.00"), _JAN_18)
        db.session.commit()
    return account


def _editor(client, account, day, typed):
    """The balance editor's fields as it renders them, *typed* and *day* over them."""
    page = client.get(f"/accounts/{account.id}/anchor-form").get_data(as_text=True)
    fields = dict(form_fields(
        page, f"/accounts/{account.id}/true-up", attribute="hx-patch",
    ))
    assert {"anchor_balance", "observed_on"} <= set(fields)
    return {**fields, "anchor_balance": typed, "observed_on": day.isoformat()}


def _preview(client, account, day, typed):
    """The difference preview the editor fetches for *typed* on *day*."""
    return client.get(
        f"/accounts/{account.id}/anchor-difference",
        query_string=_editor(client, account, day, typed),
    )


def _list(client, account):
    """The list a balance is ticked against, on *account*'s page."""
    return client.get(f"/accounts/{account.id}/reconcile")


def _tick_all(client, account):
    """Post *account*'s list with every purchase it offers ticked."""
    page = _list(client, account).get_data(as_text=True)
    offered = re.findall(r'name="entry_ids" value="(\d+)"', page)
    assert offered
    door = f"/accounts/{account.id}/reconcile"
    fields = form_fields(page, door, attribute="hx-post")
    return client.post(door, data=MultiDict([
        *fields, *(("entry_ids", entry_id) for entry_id in offered),
    ]))


class TestTheBalanceForm:
    """What was typed beside what the records come to, and what counts on top."""

    def test_the_posted_balance_agrees_and_the_purchase_is_named(
        self, auth_client, seed_user, seed_periods,
    ):
        """$250.00 for Jan 20: records $250.00, difference $0.00, $55.00 on top.

        Before the task it read records $305.00 and difference -$55.00.
        """
        card, _ = _spent_on_the_card(seed_user, seed_periods)
        response = _preview(auth_client, card, _JAN_20, "250.00")

        assert re.findall(
            r'<dd class="font-mono mb-0">([^<]+)</dd>', response.get_data(as_text=True),
        ) == ["$250.00", "$250.00", "$0.00"]
        words = _words(response)
        assert "your records agree with this balance" in words
        assert (
            "Purchases not ticked as posted by this day, $55.00, count on top of this "
            "balance."
        ) in words

    def test_a_posted_purchase_not_ticked_is_explained(
        self, auth_client, seed_user, seed_periods,
    ):
        """$305.00 for Jan 20, the purchase inside: $55.00 apart, and the same line says why."""
        card, _ = _spent_on_the_card(seed_user, seed_periods)
        words = _words(_preview(auth_client, card, _JAN_20, "305.00"))

        assert "Your records $250.00 You entered $305.00 Difference $55.00" in words
        assert "ticked as posted by this day, $55.00, count on top" in words

    def test_checking_names_none(self, auth_client, seed_user, seed_periods):
        """$55.00 bought from checking and not posted: no line about counting on top.

        The available balance typed there has it out already, 1,000 - 55 = $945.00, so
        the records leave it out too (step#1226's Decision).  It checks the records, so
        the form says whether the two match (ruling#7032).
        """
        row = groceries_envelope(seed_user, seed_periods[1], "500.00")
        bought(row, Decimal("55.00"), _JAN_18)
        db.session.commit()
        words = _words(_preview(auth_client, seed_user["account"], _JAN_20, "945.00"))

        assert "Your records $945.00 You typed $945.00 Difference $0.00" in words
        assert "They match." in words
        assert "count on top" not in words


class TestTheOutstandingDifferenceCard:
    """The card a balance leaves behind it."""

    def test_nothing_is_unexplained_and_the_purchase_is_named(
        self, auth_client, seed_user, seed_periods,
    ):
        """$250.00 typed Jan 20: books $250.00 owed, $0.00 apart, $55.00 left out.

        Each figure as the card's page states it, what is owed (ruling#5542); before
        step#1035 the books read -$250.00 and the purchases -$55.00.
        """
        card, _ = _spent_on_the_card(seed_user, seed_periods)
        true_up_card(card, "250.00", _JAN_20)

        words = _words(auth_client.get(f"/accounts/{card.id}/outstanding-difference"))

        assert "Outstanding difference $0.00" in words
        assert (
            "Leaves out $55.00 of purchases not ticked as posted by that day. They count "
            "on top of the balance you recorded."
        ) in words
        assert "Everything you have recorded adds up to the balance you declared." in words

    def test_ticked_the_line_is_gone(self, auth_client, seed_user, seed_periods):
        """$305.00 typed and the purchase ticked: $0.00 apart, nothing left out."""
        card, _ = _spent_on_the_card(seed_user, seed_periods)
        true_up_card(card, "305.00", _JAN_20)
        assert _tick_all(auth_client, card).status_code == 200

        words = _words(auth_client.get(f"/accounts/{card.id}/outstanding-difference"))

        assert "Outstanding difference $0.00" in words
        assert "Leaves out" not in words


class TestTheCardsList:
    """The list after a balance: what is offered, and what is left once it is ticked."""

    def test_an_unticked_purchase_counts_on_top(
        self, auth_client, seed_user, seed_periods,
    ):
        """"1 purchase ($55.00) counting on top of that balance until ticked"."""
        card, _ = _spent_on_the_card(seed_user, seed_periods)
        true_up_card(card, "250.00", _JAN_20)

        words = _words(_list(auth_client, card))

        assert (
            "Tick everything your statement shows as posted: 1 purchase ($55.00) counting "
            "on top of that balance until ticked, 1 charge that would book $250.00."
        ) in words
        assert "held back" not in words
        assert "Mark ticked as settled" in words

    def test_the_window_over_the_form_asks_for_the_same_ticks(
        self, auth_client, seed_user, seed_periods,
    ):
        """The editor's save opens the list before it saves, in ruling#7208's words.

        The form behind it says what counts on top (:class:`TestTheBalanceForm`).
        """
        card, purchase = _spent_on_the_card(seed_user, seed_periods)
        response = auth_client.patch(
            f"/accounts/{card.id}/true-up",
            data=_editor(auth_client, card, _JAN_20, "250.00"),
        )

        assert (
            "You typed $250.00 owed for Jan 20. Nothing is saved yet. First tick everything "
            "your statement shows as posted."
        ) in _words(response)
        assert f'name="entry_ids" value="{purchase.ref}"' in response.get_data(as_text=True)
        assert "held back" not in _words(response)

    def test_ticked_the_list_says_none_is_waiting(
        self, auth_client, seed_user, seed_periods,
    ):
        """The purchase alone on the card, ticked: the empty list's card words."""
        card = a_visa(seed_user)
        purchase = swiped_from_checking(seed_user, seed_periods, card, _JAN_18)
        true_up_card(card, "55.00", _JAN_20)

        words = _words(_tick_all(auth_client, card))

        assert (
            "Everything recorded on this account up to Jan 20 has been matched to your "
            "card's statement. No purchase made by then is waiting to be ticked."
        ) in words
        assert "held back" not in words
        assert event(purchase.ref).side.bank_day.day == _JAN_18

    def test_checking_keeps_its_words(
        self, auth_client, seed_user, seed_periods,
    ):
        """An unposted $55.00 is "still held back"; ticked, nothing is held back twice.

        The envelope's own close is offered too, at the $55.00 it holds.
        """
        checking = seed_user["account"]
        row = groceries_envelope(seed_user, seed_periods[1], "500.00")
        bought(row, Decimal("55.00"), _JAN_18)
        true_up_card(checking, "-1000.00", _JAN_20)

        words = _words(_list(auth_client, checking))
        assert (
            "Tick everything your statement shows: 1 purchase ($55.00) still held back, "
            "1 payment that would book $55.00."
        ) in words
        assert "on top" not in words

        page = _list(auth_client, checking).get_data(as_text=True)
        door = f"/accounts/{checking.id}/reconcile"
        saved = auth_client.post(door, data=MultiDict([
            *form_fields(page, door, attribute="hx-post"),
            ("transaction_ids", str(row.id)),
            *(("entry_ids", entry_id) for entry_id in re.findall(
                r'name="entry_ids" value="(\d+)"', page,
            )),
        ]))
        assert _CHECKING_EMPTY in _words(saved)


class TestWhatTheListCounts:
    """Money out of a card is a charge; money in is a payment or a refund, summed apart.

    **ruling#6568** (step#4572).  The list counted by direction alone, in checking's words: a
    charge read "1 payment", and a payment into the card and a refund "2 deposits" in one total.
    """

    def _planned(self, seed_user, period, account, amount, *, is_income=False):
        """A bill of *amount* on *account*, or shoes returned for it, dated Jan 17."""
        row = add_txn(
            db.session, seed_user, period,
            "Shoes returned" if is_income else "Groceries", Decimal(amount),
            is_income=is_income, due_date=_JAN_17, account=account,
        )
        db.session.commit()
        return row

    def _says(self, client, account):
        """*account*'s list for a balance typed Jan 20, as one line of words."""
        true_up_card(account, "250.00", _JAN_20)
        return _words(_list(client, account))

    def test_two_bills_on_the_card_are_charges(
        self, auth_client, seed_user, seed_periods,
    ):
        """$250.00 and $40.00 on the Visa: 250 + 40 = $290.00 in 2 charges."""
        card = a_visa(seed_user)
        self._planned(seed_user, seed_periods[1], card, "250.00")
        self._planned(seed_user, seed_periods[1], card, "40.00")

        assert (
            "Tick everything your statement shows as posted: 2 charges that would book "
            "$290.00."
        ) in self._says(auth_client, card)

    def test_a_transfer_in_is_a_payment(self, auth_client, seed_user, seed_periods):
        """$100.00 from checking to the Visa: a payment on the Visa's list, never a deposit."""
        card = a_visa(seed_user)
        one_off_payment(seed_user, card, seed_periods[1], "100.00", _JAN_17)

        words = self._says(auth_client, card)

        assert (
            "Tick everything your statement shows as posted: 1 payment that would book "
            "$100.00."
        ) in words
        assert "deposit" not in words

    def test_money_back_planned_on_the_card_is_a_refund(
        self, auth_client, seed_user, seed_periods,
    ):
        """$15.00 coming back to the Visa, under a "Refunds" heading."""
        card = a_visa(seed_user)
        self._planned(seed_user, seed_periods[1], card, "15.00", is_income=True)

        words = self._says(auth_client, card)

        assert (
            "Tick everything your statement shows as posted: 1 refund that would book "
            "$15.00. Refunds 01/17 Shoes returned"
        ) in words
        assert "deposit" not in words.lower()

    def test_a_refund_received_into_the_card_is_under_refunds(
        self, auth_client, seed_user, seed_periods,
    ):
        """$15.00 planned on checking and Received into the Visa, waiting to post.

        It counts on top of the balance as a purchase below zero does (bank_import:R-II);
        the heading above it is the card's.
        """
        card = a_visa(seed_user)
        row = self._planned(seed_user, seed_periods[1], None, "15.00", is_income=True)
        transaction_service.settle_transaction(row, tender_account_id=card.id)
        db.session.commit()

        words = self._says(auth_client, card)

        assert (
            "Tick everything your statement shows as posted: 1 purchase (-$15.00) counting "
            "on top of that balance until ticked. Refunds 01/17 Shoes returned"
        ) in words
        assert "deposit" not in words.lower()

    def test_each_is_summed_apart(self, auth_client, seed_user, seed_periods):
        """$55.00 bought, a $250.00 bill, $100.00 paid in and $15.00 back: four totals."""
        card, _ = _spent_on_the_card(seed_user, seed_periods)
        one_off_payment(seed_user, card, seed_periods[1], "100.00", _JAN_17)
        self._planned(seed_user, seed_periods[1], card, "15.00", is_income=True)

        assert (
            "Tick everything your statement shows as posted: 1 purchase ($55.00) counting "
            "on top of that balance until ticked, 1 charge that would book $250.00, "
            "1 payment that would book $100.00, 1 refund that would book $15.00."
        ) in self._says(auth_client, card)

    def test_checking_counts_payments_and_deposits(
        self, auth_client, seed_user, seed_periods,
    ):
        """The same three on checking: 250 + 100 = $350.00 out in 2 payments, $15.00 in.

        The transfer that pays the Visa is money out of checking, so it is a payment there too.
        The deposit is due Saturday, Jan 17, and Monday is a bank holiday, so it comes in on
        Tuesday the 20th (ruling#7743): the balance typed for that day may hold it.
        """
        checking = seed_user["account"]
        self._planned(seed_user, seed_periods[1], checking, "250.00")
        one_off_payment(seed_user, a_visa(seed_user), seed_periods[1], "100.00", _JAN_17)
        self._planned(seed_user, seed_periods[1], checking, "15.00", is_income=True)

        words = self._says(auth_client, checking)

        assert (
            "Tick everything your statement shows: 2 payments that would book $350.00, "
            "1 deposit that would book $15.00."
        ) in words
        assert "Deposits 01/20 Shoes returned" in words


class TestARowCreditPutOnTheCard:
    """A $55.00 pharmacy bill planned on checking and put on the card, dated Jan 18."""

    def _put_there(self, client, seed_user, seed_periods):
        """Press Credit on it as the grid's C key does, on the one card; return its row."""
        row = add_txn(
            db.session, seed_user, seed_periods[1], "Pharmacy", Decimal("55.00"),
            due_date=_JAN_18,
        )
        db.session.commit()
        pressed = client.post(f"/transactions/{row.id}/mark-credit")
        assert pressed.status_code == 200
        return row

    def test_it_is_listed_by_name_on_one_line_and_its_tick_puts_it_inside(
        self, auth_client, seed_user, seed_periods,
    ):
        """$250.00 typed Jan 20: listed, $55.00 on top; ticked, nothing left out of it.

        One line under Bills, the row's name and paycheck on it, not a heading over a list
        of one.
        """
        card = a_visa(seed_user)
        self._put_there(auth_client, seed_user, seed_periods)
        true_up_card(card, "250.00", _JAN_20)

        response = _list(auth_client, card)
        page, words = response.get_data(as_text=True), _words(response)
        assert "1 purchase ($55.00) counting on top of that balance until ticked." in words
        assert page.count("Pharmacy") == 1
        assert "Bills 01/18 Pharmacy" in words
        assert "Leaves out $55.00 of purchases" in _words(
            auth_client.get(f"/accounts/{card.id}/outstanding-difference"),
        )

        saved = _words(_tick_all(auth_client, card))

        assert "No purchase made by then is waiting to be ticked." in saved
        assert "Leaves out" not in _words(
            auth_client.get(f"/accounts/{card.id}/outstanding-difference"),
        )

    def test_a_press_the_opening_refuses_says_when_to_press(
        self, auth_client, seed_user, seed_periods,
    ):
        """Opened Jan 22, today, and the row dated Jan 18: refused, and told Jan 23.

        In Checking's grid, so it says whose books they are: the card's (finding#5448).

        The cell carries the refusal in its title, so the page is read with its tags.
        """
        create_account_via_service(
            seed_user, db.session, "Credit Card", "Visa", Decimal("-250.00"), _JAN_22,
        )
        row = add_txn(
            db.session, seed_user, seed_periods[1], "Pharmacy", Decimal("55.00"),
            due_date=_JAN_18,
        )
        db.session.commit()

        refused = auth_client.post(f"/transactions/{row.id}/mark-credit")

        assert refused.status_code == 400
        said = html_lib.unescape(refused.get_data(as_text=True))
        assert "Visa's books open on 2026-01-22 with $250.00 owed" in said
        assert (
            "If that balance left this out, date it 2026-01-23 or later, once that day "
            "has come."
        ) in said


class TestTheDayTheCardsBooksOpen:
    """Nothing can be ticked on that day's balance, and the list says what to do."""

    def test_the_list_is_closed_and_says_why(self, auth_client, seed_user, seed_periods):
        """Added Jan 20 owing $250.00: the $55.00 is listed, its box is not live, no button."""
        card = _opened_jan_20(seed_user, seed_periods, "Credit Card", "-250.00")

        response = _list(auth_client, card)
        page, words = response.get_data(as_text=True), _words(response)

        assert "1 purchase ($55.00) counting on top of that balance until ticked." in words
        assert (
            "This card's records start on Jan 21, so nothing can be ticked on a balance "
            "for Jan 20. If that balance already held one of these, type the balance "
            "again for Jan 21 or later and tick it there."
        ) in words
        assert "Tick everything" not in words
        assert 'type="submit"' not in page
        closed = page[page.index("<fieldset disabled"):page.index("</fieldset>")]
        assert page.count("<input") == closed.count("<input") == 1

    def test_the_save_refuses_what_it_closed(self, auth_client, seed_user, seed_periods):
        """Posted anyway, the tick is refused and nothing is recorded."""
        card = _opened_jan_20(seed_user, seed_periods, "Credit Card", "-250.00")

        response = _tick_all(auth_client, card)

        assert response.status_code == 400
        assert "books open on 2026-01-20" in _words(response)
        assert only_purchase_on(card).side.bank_day is None

    def test_doing_what_it_says_works(self, auth_client, seed_user, seed_periods):
        """$250.00 typed again for Jan 21 and the $55.00 ticked there: $250.00 owed that day.

        It is ticked in the window that typing it opens (ruling#7208).
        """
        card = _opened_jan_20(seed_user, seed_periods, "Credit Card", "-250.00")
        door = f"/accounts/{card.id}/true-up"
        window = auth_client.patch(
            door, data=_editor(auth_client, card, _JAN_21, "250.00"),
        ).get_data(as_text=True)
        assert "<fieldset disabled" not in window

        saved = auth_client.patch(door, data=MultiDict([
            *form_fields(window, door, attribute="hx-patch"),
            *(("entry_ids", entry_id) for entry_id in re.findall(
                r'name="entry_ids" value="(\d+)"', window,
            )),
        ]))

        assert saved.status_code == 200

        assert only_purchase_on(card).side.bank_day.day == _JAN_21
        words = _words(_preview(auth_client, card, _JAN_22, "250.00"))
        assert "Your records $250.00 You entered $250.00 Difference $0.00" in words
        assert "count on top" not in words

    def test_the_window_says_so_and_saves(self, auth_client, seed_user, seed_periods):
        """$260.00 typed over the opening day's $250.00: nothing to tick there, and it saves."""
        card = _opened_jan_20(seed_user, seed_periods, "Credit Card", "-250.00")
        door = f"/accounts/{card.id}/true-up"
        window = auth_client.patch(door, data=_editor(auth_client, card, _JAN_20, "260.00"))

        words = _words(window)
        assert "nothing can be ticked on a balance for Jan 20." in words
        assert "First tick" not in words
        fields = form_fields(window.get_data(as_text=True), door, attribute="hx-patch")
        assert auth_client.patch(door, data=MultiDict(fields)).status_code == 200
        assert governing_anchor(card.id).balance == Decimal("-260.00")

    def test_checking_keeps_its_list(self, auth_client, seed_user, seed_periods):
        """Off a card the opening day's list still offers its ticks (step#5081)."""
        account = _opened_jan_20(seed_user, seed_periods, "Checking", "250.00")

        page = _list(auth_client, account).get_data(as_text=True)

        assert "<fieldset" not in page
        assert "Mark ticked as settled" in page


class TestThePurchaseRow:
    """The posted indicator's caption, in the list a companion's page draws of the envelope.

    The owner's window says it where a purchase is opened (``test_an_envelopes_window.py``).
    """

    def _titles(self, client, row):
        """Every indicator caption in *row*'s purchase list, and its screen-reader word."""
        row.template.companion_visible = True
        page = list_html(client, list_url(row))
        return [
            (" ".join(html_lib.unescape(title).split()), " ".join(word.split()))
            for title, word in re.findall(
                r'<span class="text-(?:success|muted)"\s+title="([^"]*)">'
                r'.*?<span class="visually-hidden">(.*?)</span>',
                page, re.DOTALL,
            )
        ]

    @pytest.fixture(name="swiped", params=[False, True], ids=["ticked_cc", "own_row"])
    def _swiped(self, request, seed_user, seed_periods):
        """The Visa, and an envelope with $55.00 bought on it: one on checking, one its own."""
        card = a_visa(seed_user)
        row = groceries_envelope(
            seed_user, seed_periods[1], "500.00", on_card=card if request.param else None,
        )
        swipe_card(seed_user, row, card, "55.00", _JAN_18)
        true_up_card(card, "55.00", _JAN_20)
        return card, row

    def test_on_a_card(self, auth_client, companion_client, swiped):
        """Not ticked, it counts on top; ticked, the next balance typed holds it.

        The owner ticks it on the card's list, and the companion's page reads it.
        """
        card, row = swiped
        assert self._titles(companion_client, row) == [(
            "Not yet seen to post, so it counts on top of the balance you type for the "
            "card. Tick it on the card's list once it posts.",
            "Still outstanding",
        )]

        assert _tick_all(auth_client, card).status_code == 200

        assert self._titles(companion_client, row) == [(
            "Marked as posted, so the next balance you type for the card holds it",
            "Marked as posted",
        )]

    def test_on_checking_the_words_are_what_they_were(
        self, companion_client, seed_user, seed_periods,
    ):
        """One not posted and one posted Jan 18, from checking."""
        row = groceries_envelope(seed_user, seed_periods[1], "500.00")
        bought(row, Decimal("30.00"), _JAN_17)
        bought(row, Decimal("55.00"), _JAN_18, bank_day=_JAN_18)
        db.session.commit()

        assert self._titles(companion_client, row) == [
            (
                "Not yet seen on a statement, so the budget is still held back. Confirm "
                "it at your next balance true-up.",
                "Still outstanding",
            ),
            (
                "Posted Jan 18 -- this money has left your account, so its budget is not "
                "held back again",
                "Already left your account",
            ),
        ]

    def test_the_pages_first_render_says_it_too(
        self, companion_client, seed_user, seed_periods,
    ):
        """The page draws the list from its own context, key by key."""
        card = a_visa(seed_user)
        row = groceries_envelope(seed_user, seed_periods[1], "500.00")
        swipe_card(seed_user, row, card, "55.00", _JAN_18)
        row.template.companion_visible = True
        db.session.commit()

        page = companion_client.get("/companion/")

        assert page.status_code == 200
        assert "so it counts on top of the balance you type for the card" in " ".join(
            page.get_data(as_text=True).split()
        )
