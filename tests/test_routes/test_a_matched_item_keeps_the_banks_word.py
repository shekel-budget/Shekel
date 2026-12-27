"""A matched item's amount and bank day are the bank's until the match is undone (step#7250).

**ruling#563**: a match says these records ARE this bank line, so every door that would change
how much moved or the day the bank took it refuses, saying *"undo the match first"*, and so does
every door that would take one item out of a line it shares.  The refusal lives in the one writer
of money that moved, so what is graded here is that each door reaches it, that nothing is saved,
and that what the bank says nothing of stays open: the name, the notes, the other side's day of a
transfer, and the day a purchase was made.

Each press posts what its page drew, with what a person typed over it.  The page has turned the
amount and day off since task#7262 (**ruling#7314**; what it draws is
``test_a_matched_items_boxes_are_locked``'s), so a press that changes one is no browser's: it
grades the rule the page keeps, which every door keeps for itself.

**The examples**: a $120.00 Hotel bill paid on Checking and matched to its line; $500.00 from
Checking to Savings, one side matched; a $12.34 Kroger purchase in Groceries matched to its line;
and one -$120.00 line that paid a $70.00 Hotel and a $50.00 Parking.
"""

from __future__ import annotations

import html as html_lib
from datetime import timedelta
from decimal import Decimal

import pytest
from werkzeug.datastructures import MultiDict

from app.extensions import db
from app.models.transaction import Transaction
from app.models.transfer import Transfer
from tests._events import (
    event,
    event_of,
    events_of,
    match_on,
    matched,
    matches,
    payment_of,
    side_on,
    unmatched,
)
from tests.test_routes._paid_items import save_page
from tests.test_routes._statement_forms import with_the_banks_boxes_open
from tests.test_routes.test_cc5_4a3_captions import (
    _day,
    _hotel,
    _matched_transfer,
    _popover,
    _settle,
)
from tests.test_routes.test_cc5_4a5_popover_presses import _committed, _delete_vals
from tests.test_routes.test_cc5_4a5b_purchase_and_credit_doors import (
    _KROGER_LINE,
    _edit_form,
    _groceries,
    _list,
    _matched_kroger,
    _purchase,
    _x_press,
)
# Pylint: ``shekel-private-module-import`` -- the statement-match builders are
# the one way a test stages a bank line, a scope and an accepted act as the
# app does; the convention ``test_statement_reconcile`` keeps.
# pylint: disable=shekel-private-module-import
from tests.test_services.test_statement_match._builders import (
    a_bank_line,
    a_transaction,
    an_import,
)

_ITS_AMOUNT = "its amount comes from the bank. To change it, undo the match first."
_ITS_DAY = "the day the money moved comes from the bank. To change it, undo the match first."
_SHARED = "with 1 other item. To take it out, undo the match first."


def _refused(response, sentence):
    """Assert *response* refused the press with *sentence*, then forget every loaded row.

    The whole answer is read, tags too: a grid cell says why in its title.
    """
    answer = " ".join(html_lib.unescape(response.get_data(as_text=True)).split())
    assert response.status_code == 400, answer[:400]
    assert sentence in answer
    _committed()


def _later(day):
    """The day after *day*, as a date box posts it."""
    return (day + timedelta(days=1)).isoformat()


class TestABillsPage:
    """Hotel, $120.00 on Checking, matched to its -$120.00 line."""

    @pytest.mark.parametrize("box,typed,sentence", [
        ("settled_amount", "119.00", _ITS_AMOUNT),
        ("settled_on", None, _ITS_DAY),
    ], ids=["amount", "day"])
    def test_another_amount_or_day_is_refused(
        self, app, auth_client, seed_user, box, typed, sentence,
    ):
        """What the bank said still stands, and so does the match."""
        with app.app_context():
            hotel, _line = _hotel(seed_user)
            before = payment_of(hotel), matches()

            _refused(
                save_page(auth_client, hotel, **{box: typed or _later(_day(seed_user))}),
                sentence,
            )

            assert (payment_of(hotel), matches()) == before

    def test_a_name_typed_beside_it_is_not_saved_either(self, app, auth_client, seed_user):
        """One press is one save: refused, the notes typed with the amount are not kept."""
        with app.app_context():
            hotel, _line = _hotel(seed_user)

            _refused(
                save_page(auth_client, hotel, settled_amount="119.00", notes="two nights"),
                _ITS_AMOUNT,
            )

            assert db.session.get(Transaction, hotel.id).notes is None

    def test_what_the_bank_says_nothing_of_is_saved(self, app, auth_client, seed_user):
        """The page's own Save, which sends no amount and no day: the notes are kept."""
        with app.app_context():
            hotel, _line = _hotel(seed_user)
            before = payment_of(hotel), matches()

            response = save_page(auth_client, hotel, notes="two nights")

            assert response.status_code == 200
            _committed()
            assert db.session.get(Transaction, hotel.id).notes == "two nights"
            assert (payment_of(hotel), matches()) == before

    def test_once_the_match_is_undone_it_is_saved(self, app, auth_client, seed_user):
        """What the refusal says to do works: the amount is the owner's to change again."""
        with app.app_context():
            hotel, line = _hotel(seed_user)
            unmatched(match_on(line.id))
            db.session.commit()

            response = save_page(auth_client, hotel, settled_amount="119.00")

            assert response.status_code == 200
            _committed()
            assert payment_of(hotel).amount == Decimal("119.00")


class TestATransfersPage:
    """$500.00 from Checking to Savings, marked Paid, one side matched to its bank's line."""

    @pytest.mark.parametrize("leg", ["checking", "savings"])
    def test_its_one_amount_is_refused_from_either_side(
        self, app, auth_client, seed_user, leg,
    ):
        """It moved one amount, so either bank's line gives it."""
        with app.app_context():
            xfer, _lines = _matched_transfer(seed_user, legs=(leg,))
            before = event_of(xfer), matches()

            _refused(save_page(auth_client, xfer, settled_amount="499.00"), _ITS_AMOUNT)

            assert (event_of(xfer), matches()) == before

    def test_the_matched_sides_day_is_refused_and_the_other_sides_is_saved(
        self, app, auth_client, seed_user,
    ):
        """Checking's bank showed its day; no line shows when it reached Savings."""
        with app.app_context():
            xfer, _lines = _matched_transfer(seed_user)
            checking = seed_user["account"]
            left_on = side_on(event_of(xfer), checking).bank_day
            day_before = left_on.day - timedelta(days=1)

            _refused(
                save_page(auth_client, xfer, settled_on_from=day_before.isoformat()), _ITS_DAY,
            )
            assert side_on(event_of(xfer), checking).bank_day == left_on

            response = save_page(auth_client, xfer, settled_on_to=day_before.isoformat())

            assert response.status_code == 200
            _committed()
            moved = event_of(db.session.get(Transfer, xfer.id))
            assert side_on(moved, checking).bank_day == left_on
            assert side_on(moved, xfer.to_account_id).bank_day.day == day_before


class TestAPurchasesEditForm:
    """Kroger, $12.34 in Groceries, matched to the bank's -$12.34 line on the day it was bought."""

    @staticmethod
    def _save(client, envelope, purchase, **typed):
        """Save the edit form, its locked boxes turned on, with *typed* over what it drew."""
        fields, url = _edit_form(
            with_the_banks_boxes_open(_list(client, envelope.id, editing=purchase.ref)),
        )
        assert typed.keys() <= {name for name, _value in fields}, "a box the form does not draw"
        return client.patch(url, data=MultiDict([
            *(pair for pair in fields if pair[0] not in typed), *typed.items(),
        ]))

    @pytest.mark.parametrize("box,sentence", [
        ("amount", _ITS_AMOUNT), ("settled_on", _ITS_DAY),
    ])
    def test_another_amount_or_posted_day_is_refused(
        self, app, auth_client, seed_user, box, sentence,
    ):
        """The amount and the day it posted are the line's."""
        with app.app_context():
            envelope, kroger, _line = _matched_kroger(seed_user)
            before = event(kroger.ref), matches()
            typed = {"amount": "12.35", "settled_on": _later(_day(seed_user))}[box]

            _refused(self._save(auth_client, envelope, kroger, **{box: typed}), sentence)

            assert (event(kroger.ref), matches()) == before

    def test_clearing_the_posted_day_is_refused(self, app, auth_client, seed_user):
        """An emptied box says the bank has not taken it, and its line says it has."""
        with app.app_context():
            envelope, kroger, _line = _matched_kroger(seed_user)

            _refused(self._save(auth_client, envelope, kroger, settled_on=""), _ITS_DAY)

            assert event(kroger.ref).side.bank_day.day == _day(seed_user)

    def test_its_name_and_the_day_it_was_bought_are_saved(
        self, app, auth_client, seed_user,
    ):
        """Bought the day before it posted: his to say, and the bank's day stands."""
        with app.app_context():
            envelope, kroger, _line = _matched_kroger(seed_user)
            bought_on = _day(seed_user) - timedelta(days=1)

            response = self._save(
                auth_client, envelope, kroger,
                description="Kroger fuel", purchased_on=bought_on.isoformat(),
            )

            assert response.status_code == 200
            _committed()
            saved = event(kroger.ref)
            assert (saved.description, saved.happened_on) == ("Kroger fuel", bought_on)
            assert saved.side.bank_day.day == _day(seed_user)
            assert matches()

    def test_a_companion_is_refused_and_shown_no_line(
        self, app, companion_client, seed_user,
    ):
        """She may edit the purchase, and the owner's bank line is not hers to see (R-CC130)."""
        with app.app_context():
            envelope, kroger, _line = _matched_kroger(seed_user, companion_visible=True)
            response = self._save(companion_client, envelope, kroger, amount="12.35")

            assert _KROGER_LINE not in response.get_data(as_text=True)
            _refused(response, _ITS_AMOUNT)

            assert event(kroger.ref).amount == Decimal("12.34")


class TestOneOfTwoOnALine:
    """One -$120.00 line that paid Hotel $70.00 and Parking $50.00: neither leaves the other.

    Undo, $0.00 and another account are ``test_a_payment_that_shares_its_bank_line``'s.
    """

    @staticmethod
    def _two_bills(auth_client, seed_user):
        """Hotel, and its page; then it is matched with Parking to the one line."""
        bills = [
            a_transaction(seed_user, name=name, amount=amount, template=False)
            for name, amount in (("Hotel", "70.00"), ("Parking", "50.00"))
        ]
        db.session.commit()
        for bill in bills:
            _settle(seed_user, bill)
        line = a_bank_line(
            seed_user, an_import(seed_user), amount="-120.00", posted_on=_day(seed_user),
            description="HOTEL AND PARKING",
        )
        db.session.commit()
        page = _popover(auth_client, bills[0].id)
        matched(line, *bills)
        db.session.commit()
        return bills[0], page

    def test_a_bills_delete_does_not_take_it_out(self, app, auth_client, seed_user):
        """The Delete of a page drawn before the match, sending what its question named."""
        with app.app_context():
            hotel, page = self._two_bills(auth_client, seed_user)
            before = payment_of(hotel), matches()

            _refused(auth_client.delete(
                f"/transactions/{hotel.id}",
                query_string=_delete_vals(page, hotel.id),
            ), _SHARED)

            assert (payment_of(db.session.get(Transaction, hotel.id)), matches()) == before

    @staticmethod
    def _two_purchases(auth_client, seed_user):
        """Groceries, its purchase list, and Kroger; then one -$20.00 line is both purchases."""
        envelope = _groceries(seed_user)
        purchases = [
            _purchase(seed_user, envelope, amount, name)
            for amount, name in (("12.34", "Kroger"), ("7.66", "Kroger fuel"))
        ]
        line = a_bank_line(
            seed_user, an_import(seed_user), amount="-20.00", posted_on=_day(seed_user),
            description=_KROGER_LINE,
        )
        db.session.commit()
        page = _list(auth_client, envelope.id)
        matched(line, *purchases)
        db.session.commit()
        return envelope, page, purchases[0]

    def test_a_purchases_x_does_not_take_it_out(self, app, auth_client, seed_user):
        """The X on the first of the two, in a list drawn before the match."""
        with app.app_context():
            envelope, page, kroger = self._two_purchases(auth_client, seed_user)
            before = events_of(envelope), matches()
            path, query, _vals = _x_press(page, envelope.id, kroger.ref)

            _refused(auth_client.delete(path, query_string=query), _SHARED)

            assert (events_of(db.session.get(Transaction, envelope.id)), matches()) == before
