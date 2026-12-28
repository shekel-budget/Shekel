"""A matched item's amount and bank day are the bank's until the match is undone (step#7250).

**ruling#563**: a match says these records ARE this bank line, so every door that would change
how much moved or the day the bank took it refuses, saying *"undo the match first"*, and so does
every door that would take one item out of a line it shares.  The refusal lives in the one writer
of money that moved, so what is graded here is that each door reaches it, that nothing is saved,
and that what the bank says nothing of stays open: the name, the notes, the other side's day of a
transfer, and the day a purchase was made.

**And a save that posts back what the page shows stores nothing of the bank's** (step#7252): the
page draws the line's amount and days, and what was put down stands under them until an undo.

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
from tests._ledger_rows import a_transaction
from tests._statement_rows import a_bank_line, an_import
from tests._test_helpers import create_account_of_type, create_settled_transfer
from tests.test_routes._paid_items import doors_of, page_of, save_page
from tests.test_routes._statement_forms import form_fields, with_the_banks_boxes_open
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

    @pytest.mark.parametrize("box,sentence", [
        ("settled_amount", _ITS_AMOUNT), ("settled_on", _ITS_DAY),
    ], ids=["amount", "day"])
    def test_another_amount_or_day_is_refused(
        self, app, auth_client, seed_user, box, sentence,
    ):
        """$119.00, or the day after.  What the bank said still stands, and so does the match."""
        with app.app_context():
            hotel, _line = _hotel(seed_user)
            before = payment_of(hotel), matches()
            another = {"settled_amount": "119.00", "settled_on": _later(_day(seed_user))}[box]

            _refused(save_page(auth_client, hotel, **{box: another}), sentence)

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
    def save(client, envelope, purchase, **typed):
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

            _refused(self.save(auth_client, envelope, kroger, **{box: typed}), sentence)

            assert (event(kroger.ref), matches()) == before

    def test_clearing_the_posted_day_is_refused(self, app, auth_client, seed_user):
        """An emptied box says the bank has not taken it, and its line says it has."""
        with app.app_context():
            envelope, kroger, _line = _matched_kroger(seed_user)

            _refused(self.save(auth_client, envelope, kroger, settled_on=""), _ITS_DAY)

            assert event(kroger.ref).side.bank_day.day == _day(seed_user)

    def test_its_name_and_the_day_it_was_bought_are_saved(
        self, app, auth_client, seed_user,
    ):
        """Bought the day before it posted: his to say, and the bank's day stands."""
        with app.app_context():
            envelope, kroger, _line = _matched_kroger(seed_user)
            bought_on = _day(seed_user) - timedelta(days=1)

            response = self.save(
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
            response = self.save(companion_client, envelope, kroger, amount="12.35")

            assert _KROGER_LINE not in response.get_data(as_text=True)
            _refused(response, _ITS_AMOUNT)

            assert event(kroger.ref).amount == Decimal("12.34")


class TestASaveOfWhatThePageShows:
    """Each matched to a line that says another amount and other days than were given.

    The page draws the line's.  Saved with a note or a name beside them, every box posted back
    as drawn and the locked ones too, the page draws them still, and once the match is undone it
    draws what was put down.
    """

    @staticmethod
    def _boxes(client, item, *names):
        """What the boxes *names* of a paid item's page hold."""
        drawn = dict(form_fields(
            with_the_banks_boxes_open(page_of(client, item)), doors_of(item)[1],
            attribute="hx-patch",
        ))
        return [drawn[name] for name in names]

    @staticmethod
    def _purchase_boxes(client, envelope, purchase):
        """What a purchase's edit form holds: its amount, the day bought and the day posted."""
        fields, _url = _edit_form(
            with_the_banks_boxes_open(_list(client, envelope.id, editing=purchase.ref)),
        )
        drawn = dict(fields)
        return [drawn[name] for name in ("amount", "purchased_on", "settled_on")]

    @staticmethod
    def _matched_then_undone(line, item, draws, save):
        """Match *line* to *item*, save its page, undo; return what it drew matched and after."""
        matched(line, item, difference=Decimal("-1.50"))
        db.session.commit()
        shown = draws()

        response = save()

        assert response.status_code == 200, response.get_data(as_text=True)[:400]
        _committed()
        assert draws() == shown
        unmatched(match_on(line.id))
        db.session.commit()
        return shown, draws()

    @staticmethod
    def _a_line(seed_user, amount, posted_on, made_on=None):
        """Checking's line of *amount*, posted on *posted_on*, committed."""
        line = a_bank_line(
            seed_user, an_import(seed_user), amount=amount, posted_on=posted_on,
            transaction_on=made_on,
        )
        db.session.commit()
        return line

    def test_a_bill(self, app, auth_client, seed_user):
        """$120.00 paid on the day after payday; the bank's line is $121.50, two days later."""
        with app.app_context():
            hotel = a_transaction(seed_user, name="Hotel", amount="120.00")
            db.session.commit()
            _settle(seed_user, hotel)
            posted_on = _day(seed_user) + timedelta(days=2)

            def draws():
                return self._boxes(
                    auth_client, db.session.get(Transaction, hotel.id),
                    "settled_amount", "settled_on",
                )
            assert draws() == ["120.00", _day(seed_user).isoformat()]

            shown, after = self._matched_then_undone(
                self._a_line(seed_user, "-121.50", posted_on), hotel, draws,
                lambda: save_page(
                    auth_client, hotel, notes="two nights",
                    settled_amount="121.50", settled_on=posted_on.isoformat(),
                ),
            )

            assert shown == ["121.50", posted_on.isoformat()]
            assert after == ["120.00", _day(seed_user).isoformat()]
            assert db.session.get(Transaction, hotel.id).notes == "two nights"

    @pytest.mark.parametrize("given", [True, False], ids=["a day typed", "no day given"])
    def test_a_transfer(self, app, auth_client, seed_user, given):
        """$500.00 to Savings; checking's line is $501.50, two days later.

        Paid with no day given for checking's side, that box is empty again after the undo.
        """
        with app.app_context():
            savings = create_account_of_type(seed_user, db.session, "Savings", "Savings")
            transfer = create_settled_transfer(
                seed_user, seed_user["account"], savings, seed_user["bootstrap_period"],
                amount=Decimal("500.00"), settled_on=_day(seed_user),
            )
            db.session.commit()
            posted_on = _day(seed_user) + timedelta(days=2)

            def draws():
                return self._boxes(
                    auth_client, db.session.get(Transfer, transfer.id),
                    "settled_amount", "settled_on_from",
                )
            put_down = ["500.00", _day(seed_user).isoformat() if given else ""]
            if given:
                assert save_page(
                    auth_client, transfer, settled_on_from=put_down[1],
                ).status_code == 200
                _committed()
            assert draws() == put_down

            shown, after = self._matched_then_undone(
                self._a_line(seed_user, "-501.50", posted_on), transfer, draws,
                lambda: save_page(
                    auth_client, transfer, notes="for June",
                    settled_amount="501.50", settled_on_from=posted_on.isoformat(),
                ),
            )

            assert shown == ["501.50", posted_on.isoformat()]
            assert after == put_down
            assert db.session.get(Transfer, transfer.id).notes == "for June"

    def test_a_purchase(self, app, auth_client, seed_user):
        """$12.34 with no posting day; the line is $13.84, posted a day before it was bought.

        The bank says it was made the day before that.  The day bought is no locked box, so
        every browser posts the line's back.
        """
        with app.app_context():
            envelope = _groceries(seed_user)
            kroger = _purchase(seed_user, envelope, "12.34", "Kroger")
            posted_on = _day(seed_user) - timedelta(days=1)
            made_on = posted_on - timedelta(days=1)

            def draws():
                return self._purchase_boxes(auth_client, envelope, kroger)
            put_down = ["12.34", _day(seed_user).isoformat(), ""]
            assert draws() == put_down

            shown, after = self._matched_then_undone(
                self._a_line(seed_user, "-13.84", posted_on, made_on), kroger, draws,
                lambda: TestAPurchasesEditForm.save(
                    auth_client, envelope, kroger, description="Kroger fuel",
                ),
            )

            assert shown == ["13.84", made_on.isoformat(), posted_on.isoformat()]
            assert after == put_down
            assert event(kroger.ref).description == "Kroger fuel"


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
