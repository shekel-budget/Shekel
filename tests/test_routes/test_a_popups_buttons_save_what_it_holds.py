"""
Shekel Budget App -- a popup's buttons save its boxes, then do what they say

step#5160.  A full-edit popup is one form, and Paid, Received and Credit are submits of
it: what is typed in any box is saved, and the row settles or goes on the card, in one
press.  Each button was outside the form and posted a hand-picked list to a door of its
own, so an amount typed over the drawn one was dropped with no word.

**The failing controls**, measured at 13b5437f9: ``$64.12`` typed over a ``$50.00`` bill,
then Paid, recorded ``$50.00``; then Credit, put ``$50.00`` on the card.

Every press here is built from the rendered popup by its button's words
(:func:`tests._form_controls.press`), never from a hand-written payload.  The payment
that asks whether a typed balance already holds it is
``test_a_typed_payoff_asks_about_the_balance``'s, and what Credit's own day and card say
is ``test_the_credit_press_says_its_day_and_card``'s.
"""

from datetime import date, timedelta
from decimal import Decimal

import pytest

from app import ref_cache
from app.enums import StatusEnum
from app.extensions import db
from app.models.transaction import Transaction
from app.models.transfer import Transfer
# Pylint: ``shekel-private-module-import`` -- what each act leaves for the rest of the save
# to read has no other surface: the door answers the same either way.
# pylint: disable-next=shekel-private-module-import
from app.routes.transactions._press import CreditPress, take_credit
from app.schemas.validation import PopupAct
from app.services import pay_period_service, status_seam
from app.services.row_valuation import settled_figure
from app.utils.dates import display_today
from tests._cards import add_card, add_savings
from tests._form_controls import BrowserHoldsThePress, press
from tests._test_helpers import (
    add_txn,
    create_envelope_txn,
    create_transfer,
    open_books_before_the_first_assertion,
)


#: This paycheck in ``seed_periods_today``.  The popups offer it and later ones to move to.
_NOW = 4


def _popup(client, path):
    """The popup at *path*, as the page draws it."""
    response = client.get(path)
    assert response.status_code == 200
    return response.get_data(as_text=True)


def _bills_popup(client, row):
    """*row*'s popup."""
    return _popup(client, f"/transactions/{row.id}/full-edit")


def _sides_popup(client, xfer):
    """*xfer*'s popup, opened from the cell of the side the money leaves."""
    return _popup(
        client, f"/transfers/{xfer.id}/full-edit?leg_account_id={xfer.from_account_id}",
    )


def _stored(model, row_id):
    """The row as the database holds it."""
    db.session.expire_all()
    return db.session.get(model, row_id)


def _recorded(row_id):
    """``(status, figure recorded, account it moved through, day it moved)`` of a bill."""
    row = _stored(Transaction, row_id)
    movement = status_seam.covering_movement_of(row)
    if movement is None:
        return row.status_id, None, None, None
    return row.status_id, settled_figure(row), movement.account_id, movement.settled_on


def _amount_drawn(client, row):
    """The amount *row*'s popup is drawn with, its plan, a locked box's too."""
    return press(_bills_popup(client, row), "Save").posted["estimated_amount_as_rendered"]


def _id(member):
    """The status id of *member*."""
    return ref_cache.status_id(member)


@pytest.fixture(name="savings")
def _savings(seed_user):
    """A second account that holds cash, so "Paid from" is drawn."""
    return add_savings(seed_user)


@pytest.fixture(name="bill")
def _bill(seed_user, seed_periods_today, savings):  # pylint: disable=unused-argument
    """A ``$50.00`` one-time bill on checking this paycheck.

    Pylint: ``unused-argument`` -- *savings* is there so the popup draws "Paid from".
    """
    row = add_txn(db.session, seed_user, seed_periods_today[_NOW], "Water", "50.00")
    db.session.commit()
    return row


@pytest.fixture(name="xfer")
def _xfer(seed_user, seed_periods_today, savings):
    """A ``$50.00`` one-time transfer from checking to savings this paycheck."""
    row = create_transfer(
        seed_user, seed_user["account"], savings, seed_periods_today[_NOW], Decimal("50.00"),
    )
    db.session.commit()
    return row


class TestPaidOnABill:
    """The bill popup's Paid, and Received on money coming in."""

    def test_a_typed_amount_is_what_is_recorded(self, auth_client, seed_user, bill):
        """``$64.12`` typed over ``$50.00``, Paid: ``$64.12`` recorded today from checking."""
        response = press(
            _bills_popup(auth_client, bill), "Paid", estimated_amount="64.12",
        ).send(auth_client)

        assert response.status_code == 200
        assert response.headers["HX-Trigger"] == "balanceChanged"
        assert _recorded(bill.id) == (
            _id(StatusEnum.DONE), Decimal("64.12"), seed_user["account"].id, display_today(),
        )

    def test_received_records_the_amount_typed(self, auth_client, seed_user, seed_periods_today):
        """``$1,100.00`` typed over ``$1,000.00`` coming in, Received: recorded as Received."""
        pay = add_txn(
            db.session, seed_user, seed_periods_today[_NOW], "Bonus", "1000.00", is_income=True,
        )
        db.session.commit()

        response = press(
            _bills_popup(auth_client, pay), "Received", estimated_amount="1100.00",
        ).send(auth_client)

        assert response.status_code == 200
        assert _recorded(pay.id)[:2] == (_id(StatusEnum.RECEIVED), Decimal("1100.00"))

    def test_every_other_box_is_saved_too(self, auth_client, seed_user, bill, savings):
        """The account, note, due date, name, category and both ticks, in the one press."""
        due = bill.due_date + timedelta(days=1)
        rent = seed_user["categories"]["Rent"]
        assert bill.category_id != rent.id and not bill.tracks_purchases

        response = press(
            _bills_popup(auth_client, bill), "Paid",
            tender_account_id=str(savings.id), notes="by phone", due_date=due.isoformat(),
            name="Water and sewer", category_id=str(rent.id),
            is_envelope=["true", "false"], companion_visible=["true", "false"],
        ).send(auth_client)

        assert response.status_code == 200
        assert _recorded(bill.id) == (
            _id(StatusEnum.DONE), Decimal("50.00"), savings.id, display_today(),
        )
        row = _stored(Transaction, bill.id)
        assert (row.notes, row.due_date, row.name, row.category_id) == (
            "by phone", due, "Water and sewer", rent.id,
        )
        assert row.tracks_purchases and row.visible_to_companion

    def test_another_paycheck_picked_is_saved_too(self, auth_client, bill, seed_periods_today):
        """Moved to the next paycheck and paid: the row is there, and the grid reloads."""
        response = press(
            _bills_popup(auth_client, bill), "Paid",
            pay_period_id=str(seed_periods_today[_NOW + 1].id),
        ).send(auth_client)

        assert response.headers["HX-Trigger"] == "gridRefresh"
        assert _recorded(bill.id)[0] == _id(StatusEnum.DONE)
        assert _stored(Transaction, bill.id).pay_period_id == seed_periods_today[_NOW + 1].id

    def test_nothing_typed_records_what_the_cells_one_click_does(
        self, auth_client, seed_user, seed_periods_today, bill,
    ):
        """Untouched, Paid is the grid's own Mark Paid: ``$50.00`` today, at its item's price."""
        twin = add_txn(db.session, seed_user, seed_periods_today[_NOW], "Sewer", "50.00")
        db.session.commit()
        auth_client.post(f"/transactions/{twin.id}/mark-done")

        press(_bills_popup(auth_client, bill), "Paid").send(auth_client)

        assert _recorded(bill.id) == _recorded(twin.id) == (
            _id(StatusEnum.DONE), Decimal("50.00"), seed_user["account"].id, display_today(),
        )
        assert not _stored(Transaction, bill.id).is_override

    def test_paid_outranks_the_status_box(self, auth_client, bill):
        """Status picked as Cancelled, then Paid pressed: Paid is what was pressed."""
        press(
            _bills_popup(auth_client, bill), "Paid",
            status_id=str(_id(StatusEnum.CANCELLED)),
        ).send(auth_client)

        assert _recorded(bill.id)[:2] == (_id(StatusEnum.DONE), Decimal("50.00"))

    def test_a_figure_kept_from_before_a_revert_still_stands(self, auth_client, bill):
        """``$45.32`` corrected, set back, ``$60.00`` typed, Paid: ``$45.32``, as the notice says.

        step#5160's Decision leaves the kept figure's rule as it is: the new amount is saved
        as the plan.
        """
        press(_bills_popup(auth_client, bill), "Paid").send(auth_client)
        press(_bills_popup(auth_client, bill), "Save", settled_amount="45.32").send(auth_client)
        press(
            _bills_popup(auth_client, bill), "Save", status_id=str(_id(StatusEnum.PROJECTED)),
        ).send(auth_client)
        html = _bills_popup(auth_client, bill)
        assert "Marking this paid will record" in html and "$45.32" in html

        press(html, "Paid", estimated_amount="60.00").send(auth_client)

        assert _recorded(bill.id)[:2] == (_id(StatusEnum.DONE), Decimal("45.32"))
        assert _amount_drawn(auth_client, bill) == ["60.00"]

    def test_a_popup_out_of_date_records_nothing(self, auth_client, bill):
        """The note changed in another tab since it was drawn: refused, still Projected."""
        drawn = _bills_popup(auth_client, bill)
        press(_bills_popup(auth_client, bill), "Save", notes="changed").send(auth_client)

        response = press(drawn, "Paid", estimated_amount="64.12").send(auth_client)

        assert response.status_code == 409
        assert _recorded(bill.id) == (_id(StatusEnum.PROJECTED), None, None, None)

    @pytest.mark.parametrize("says, refused", [
        ("Paid", "Water was deleted: a payment cannot be recorded under it."),
        ("Save", "Water was deleted: this change cannot be saved."),
    ])
    def test_a_row_deleted_in_another_tab_is_named_by_the_press(
        self, auth_client, bill, says, refused,
    ):
        """Each button says what it tried to do (ruling R-CC105)."""
        drawn = _bills_popup(auth_client, bill)
        bill.is_deleted = True
        db.session.commit()

        response = press(drawn, says).send(auth_client)

        assert response.status_code == 404
        assert refused in response.get_data(as_text=True)


class TestCreditOnABill:
    """The bill popup's Credit: every box is saved, then the row goes on the card."""

    @pytest.fixture(name="visa")
    def _visa(self, seed_user):
        """The owner's one card."""
        return add_card(seed_user)

    @pytest.fixture(name="bought")
    def _bought(self, seed_user, seed_periods_today, savings, visa):  # pylint: disable=unused-argument
        """A ``$50.00`` one-time bill on checking, dated three days ago.

        Pylint: ``unused-argument`` -- *savings* and *visa* are there so the popup draws
        "Paid from" and Credit.
        """
        row = add_txn(
            db.session, seed_user, seed_periods_today[_NOW], "Water", "50.00",
            due_date=display_today() - timedelta(days=3),
        )
        db.session.commit()
        return row

    def _is_untouched(self, client, row):
        """Assert *row* is as :meth:`_bought` made it: ``$50.00``, Projected, no note."""
        assert _recorded(row.id) == (_id(StatusEnum.PROJECTED), None, None, None)
        assert _amount_drawn(client, row) == ["50.00"]
        assert _stored(Transaction, row.id).notes is None

    def test_a_typed_amount_is_what_goes_on_the_card(self, auth_client, bought, visa):
        """``$64.12`` typed over ``$50.00``, Credit: ``$64.12`` on the Visa from its own day."""
        response = press(
            _bills_popup(auth_client, bought), "Credit", estimated_amount="64.12",
        ).send(auth_client)

        assert response.status_code == 200
        assert response.headers["HX-Trigger"] == "gridRefresh"
        assert _recorded(bought.id) == (
            _id(StatusEnum.DONE), Decimal("64.12"), visa.id,
            display_today() - timedelta(days=3),
        )

    def test_every_other_box_is_saved_too(self, auth_client, seed_user, bought, visa):
        """The note, due date, name, category and companion tick; the card's day is as shown.

        The due date is moved to yesterday and Credit's day left at three days ago, the day
        its box shows.
        """
        due = display_today() - timedelta(days=1)
        rent = seed_user["categories"]["Rent"]
        assert bought.category_id != rent.id and not bought.visible_to_companion

        response = press(
            _bills_popup(auth_client, bought), "Credit", notes="by phone",
            due_date=due.isoformat(), name="Water and sewer", category_id=str(rent.id),
            companion_visible=["true", "false"],
        ).send(auth_client)

        assert response.status_code == 200
        assert _recorded(bought.id) == (
            _id(StatusEnum.DONE), Decimal("50.00"), visa.id,
            display_today() - timedelta(days=3),
        )
        row = _stored(Transaction, bought.id)
        assert (row.notes, row.due_date, row.name, row.category_id) == (
            "by phone", due, "Water and sewer", rent.id,
        )
        assert row.visible_to_companion

    def test_another_paycheck_picked_is_saved_too(
        self, auth_client, bought, visa, seed_periods_today,
    ):
        """Moved to the next paycheck and put on the card: there, on the day shown."""
        after = seed_periods_today[_NOW + 1]

        response = press(
            _bills_popup(auth_client, bought), "Credit", pay_period_id=str(after.id),
        ).send(auth_client)

        assert response.status_code == 200
        assert _recorded(bought.id)[2:] == (visa.id, display_today() - timedelta(days=3))
        assert _stored(Transaction, bought.id).pay_period_id == after.id

    def test_nothing_typed_records_what_the_c_key_does(
        self, auth_client, seed_user, seed_periods_today, bought, visa,
    ):
        """Untouched, Credit is the C key's press: ``$50.00`` on the Visa, at its item's price."""
        twin = add_txn(
            db.session, seed_user, seed_periods_today[_NOW], "Sewer", "50.00",
            due_date=bought.due_date,
        )
        db.session.commit()
        auth_client.post(f"/transactions/{twin.id}/mark-credit")

        press(_bills_popup(auth_client, bought), "Credit").send(auth_client)

        assert _recorded(bought.id) == _recorded(twin.id) == (
            _id(StatusEnum.DONE), Decimal("50.00"), visa.id,
            display_today() - timedelta(days=3),
        )
        assert not _stored(Transaction, bought.id).is_override

    def test_paid_from_is_not_read(self, auth_client, bought, visa, savings):
        """Savings picked in "Paid from", then Credit: Credit names its own account."""
        press(
            _bills_popup(auth_client, bought), "Credit", tender_account_id=str(savings.id),
        ).send(auth_client)

        assert _recorded(bought.id)[:3] == (_id(StatusEnum.DONE), Decimal("50.00"), visa.id)

    def test_credit_outranks_the_status_box(self, auth_client, bought, visa):
        """Status picked as Cancelled, then Credit pressed: Credit is what was pressed."""
        press(
            _bills_popup(auth_client, bought), "Credit",
            status_id=str(_id(StatusEnum.CANCELLED)),
        ).send(auth_client)

        assert _recorded(bought.id)[:3] == (_id(StatusEnum.DONE), Decimal("50.00"), visa.id)

    @pytest.mark.parametrize("says, typed", [
        ("Paid", {}), ("Save", {"status_id": StatusEnum.DONE}),
    ])
    def test_a_payment_from_checking_does_not_take_credits_day(
        self, auth_client, seed_user, bought, says, typed,
    ):
        """Paid, and Save as Paid: from checking today, not the day Credit's box shows.

        The failing control: the box posting ``settled_on``, as it was named while it stood
        outside the form, dated both three days ago.
        """
        html = _bills_popup(auth_client, bought)
        shown = press(html, "Credit").posted["credit_on"]
        assert shown == [(display_today() - timedelta(days=3)).isoformat()]

        press(
            html, says, **{name: str(_id(member)) for name, member in typed.items()},
        ).send(auth_client)

        assert _recorded(bought.id) == (
            _id(StatusEnum.DONE), Decimal("50.00"), seed_user["account"].id, display_today(),
        )

    def test_a_figure_kept_from_before_a_revert_still_stands(self, auth_client, bought, visa):
        """``$45.32`` corrected, set back, ``$60.00`` typed, Credit: ``$45.32``, as it says."""
        press(_bills_popup(auth_client, bought), "Paid").send(auth_client)
        press(_bills_popup(auth_client, bought), "Save", settled_amount="45.32").send(auth_client)
        press(
            _bills_popup(auth_client, bought), "Save", status_id=str(_id(StatusEnum.PROJECTED)),
        ).send(auth_client)
        html = _bills_popup(auth_client, bought)
        assert "Marking this paid will record" in html and "$45.32" in html

        press(html, "Credit", estimated_amount="60.00").send(auth_client)

        assert _recorded(bought.id)[:3] == (_id(StatusEnum.DONE), Decimal("45.32"), visa.id)
        assert _amount_drawn(auth_client, bought) == ["60.00"]

    @pytest.mark.parametrize("typed, refused", [
        ({"estimated_amount": "0.00"}, "Water is $0.00, so there is nothing to put on the card"),
        ({"is_envelope": ["true", "false"]}, "uses individual purchase tracking"),
    ])
    def test_a_box_the_card_cannot_take_is_refused_and_nothing_saved(
        self, auth_client, bought, typed, refused,
    ):
        """``$0.00`` typed, or its purchases tracked, beside a note: said, and none of it kept."""
        response = press(
            _bills_popup(auth_client, bought), "Credit", notes="by phone", **typed,
        ).send(auth_client)

        assert response.status_code == 400
        assert refused in response.get_data(as_text=True)
        self._is_untouched(auth_client, bought)
        assert not _stored(Transaction, bought.id).tracks_purchases

    def test_two_cards_and_none_picked_is_refused_and_nothing_saved(
        self, auth_client, seed_user, bought,
    ):
        """The Visa and the Amex, neither picked, ``$64.12`` typed: it asks which, nothing kept."""
        add_card(seed_user, name="Amex")
        db.session.commit()

        response = press(
            _bills_popup(auth_client, bought), "Credit", estimated_amount="64.12",
        ).send(auth_client)

        assert response.status_code == 400
        assert "You have 2 credit cards: pick the one Water went on." in (
            response.get_data(as_text=True)
        )
        self._is_untouched(auth_client, bought)

    def test_a_popup_out_of_date_records_nothing(self, auth_client, bought):
        """The note changed in another tab since it was drawn: refused, still Projected."""
        drawn = _bills_popup(auth_client, bought)
        press(_bills_popup(auth_client, bought), "Save", notes="changed").send(auth_client)

        response = press(drawn, "Credit", estimated_amount="64.12").send(auth_client)

        assert response.status_code == 409
        assert _recorded(bought.id) == (_id(StatusEnum.PROJECTED), None, None, None)
        assert _amount_drawn(auth_client, bought) == ["50.00"]

    def test_a_row_deleted_in_another_tab_is_named_by_the_press(self, auth_client, bought):
        """Credit records a payment, on the card, so it says what Paid says (ruling R-CC105)."""
        drawn = _bills_popup(auth_client, bought)
        bought.is_deleted = True
        db.session.commit()

        response = press(drawn, "Credit").send(auth_client)

        assert response.status_code == 404
        assert "Water was deleted: a payment cannot be recorded under it." in (
            response.get_data(as_text=True)
        )

    @pytest.mark.parametrize("says", ["Save", "Paid", "Credit"])
    def test_a_day_before_the_schedule_holds_no_button(
        self, auth_client, bought, visa, says,
    ):
        """A bill dated before the first paycheck: its day, untouched, stops none of the three.

        A browser holds every button of a form whose box is outside its bounds, so the box
        that floors Credit's day at the schedule's start would have held Save and Paid.
        """
        before = pay_period_service.earliest_recordable_day(bought.user_id) - timedelta(days=3)
        open_books_before_the_first_assertion(db.session, visa, also_before=before)
        db.session.commit()
        press(
            _bills_popup(auth_client, bought), "Save", due_date=before.isoformat(),
        ).send(auth_client)
        html = _bills_popup(auth_client, bought)
        assert press(html, says).posted["credit_on"] == [before.isoformat()]

        response = press(html, says).send(auth_client)

        assert response.status_code == 200
        assert _recorded(bought.id)[2:] == {
            "Save": (None, None),
            "Paid": (bought.account_id, display_today()),
            "Credit": (visa.id, before),
        }[says]

    def test_a_day_typed_before_the_schedule_is_held_by_the_browser(
        self, auth_client, bought, seed_periods_today,
    ):
        """The day before the first paycheck typed over a day after it: nothing is sent."""
        before = seed_periods_today[0].start_date - timedelta(days=1)

        with pytest.raises(BrowserHoldsThePress, match="credit_on"):
            press(_bills_popup(auth_client, bought), "Credit", credit_on=before.isoformat())


class TestWhoReadsCreditsTwoBoxes:
    """Every press posts Credit's day and card, and what is left for the rest of the save."""

    _POSTED = {
        "notes": "by phone", "status_id": 1, "tender_account_id": 2,
        "credit_on": date(2026, 1, 3), "credit_card_account_id": 3,
    }

    @pytest.mark.parametrize("act", [None, PopupAct.PAID])
    def test_another_button_drops_them(self, act):
        """Save and Paid: neither box is left to be read, and Status and "Paid from" are."""
        data = dict(self._POSTED)

        assert take_credit(data, act) is None
        assert data == {"notes": "by phone", "status_id": 1, "tender_account_id": 2}

    def test_credit_reads_them_and_drops_status_and_paid_from(self):
        """Credit: its card and its day, and the two boxes it outranks are gone."""
        data = dict(self._POSTED)

        assert take_credit(data, PopupAct.CREDIT) == CreditPress(
            card_account_id=3, day=date(2026, 1, 3),
        )
        assert data == {"notes": "by phone"}


class TestAPurchaseAddedInTheOpenPopup:
    """The popup is not redrawn, so it still posts the "Paid from" it was drawn with."""

    @pytest.fixture(name="groceries")
    def _groceries(self, seed_user, seed_periods_today, savings):  # pylint: disable=unused-argument
        """A ``$100.00`` tracked item with nothing bought yet.

        Pylint: ``unused-argument`` -- *savings* is there so the popup draws "Paid from".
        """
        row = create_envelope_txn(
            seed_user, db.session, seed_periods_today[_NOW], "Groceries", Decimal("100.00"),
        )
        db.session.commit()
        return row

    @staticmethod
    def _drawn_then_bought(client, row):
        """The popup as it was before a ``$25.00`` purchase was added in it."""
        drawn = _bills_popup(client, row)
        added = client.post(f"/transactions/{row.id}/entries", data={
            "amount": "25.00", "description": "Store",
            "purchased_on": display_today().isoformat(),
            "entry_date": display_today().isoformat(),
        })
        assert added.status_code == 200
        return drawn

    def test_paid_records_the_purchase(self, auth_client, groceries):
        """Paid with "Paid from" untouched: Paid at the ``$25.00`` bought."""
        drawn = self._drawn_then_bought(auth_client, groceries)

        assert press(drawn, "Paid").send(auth_client).status_code == 200
        row = _stored(Transaction, groceries.id)
        assert (row.status_id, settled_figure(row)) == (_id(StatusEnum.DONE), Decimal("25.00"))

    def test_save_saves(self, auth_client, groceries):
        """A note typed and saved, which was refused for the account nobody picked."""
        drawn = self._drawn_then_bought(auth_client, groceries)

        assert press(drawn, "Save", notes="weekly").send(auth_client).status_code == 200
        row = _stored(Transaction, groceries.id)
        assert (row.status_id, row.notes) == (_id(StatusEnum.PROJECTED), "weekly")

    @pytest.mark.parametrize("says", ["Paid", "Save"])
    def test_another_account_picked_is_still_refused(self, auth_client, groceries, savings, says):
        """Savings picked: each purchase has its own account, so it is said and nothing saved."""
        drawn = self._drawn_then_bought(auth_client, groceries)

        response = press(
            drawn, says, tender_account_id=str(savings.id), notes="weekly",
        ).send(auth_client)

        assert response.status_code == 400
        assert "Pick the account on the purchase instead." in response.get_data(as_text=True)
        row = _stored(Transaction, groceries.id)
        assert (row.status_id, row.notes) == (_id(StatusEnum.PROJECTED), None)


class TestPaidOnATransfer:
    """The transfer popup's Paid."""

    def test_a_typed_amount_is_what_is_recorded(self, auth_client, xfer):
        """``$75.00`` typed over ``$50.00``, Paid: ``$75.00`` moved, and the grid reloads.

        The reload draws the other side's cell, which the answer does not swap.
        """
        response = press(
            _sides_popup(auth_client, xfer), "Paid", amount="75.00",
        ).send(auth_client)

        assert response.status_code == 200
        assert response.headers["HX-Trigger"] == "gridRefresh"
        assert f'data-leg-account-id="{xfer.from_account_id}"' in response.get_data(as_text=True)
        row = _stored(Transfer, xfer.id)
        assert (row.status_id, row.settled_figure) == (_id(StatusEnum.DONE), Decimal("75.00"))

    def test_every_other_box_is_saved_too(self, auth_client, seed_user, seed_periods_today, xfer):
        """The paycheck, category, note and due date, in the one press."""
        after = seed_periods_today[_NOW + 1]
        rent = seed_user["categories"]["Rent"]
        due = after.start_date + timedelta(days=2)
        assert xfer.category_id != rent.id

        response = press(
            _sides_popup(auth_client, xfer), "Paid",
            pay_period_id=str(after.id), category_id=str(rent.id),
            notes="for the trip", due_date=due.isoformat(),
        ).send(auth_client)

        assert response.status_code == 200
        row = _stored(Transfer, xfer.id)
        assert (row.status_id, row.settled_figure) == (_id(StatusEnum.DONE), Decimal("50.00"))
        assert (row.pay_period_id, row.category_id, row.notes, row.due_date) == (
            after.id, rent.id, "for the trip", due,
        )

    def test_nothing_typed_records_the_amount_it_had(self, auth_client, xfer):
        """Untouched: ``$50.00``."""
        press(_sides_popup(auth_client, xfer), "Paid").send(auth_client)

        row = _stored(Transfer, xfer.id)
        assert (row.status_id, row.settled_figure) == (_id(StatusEnum.DONE), Decimal("50.00"))

    def test_a_transfer_takes_no_credit(self, auth_client, xfer):
        """``act=credit`` posted by hand: refused, where it would have passed for a Save."""
        asked = press(_sides_popup(auth_client, xfer), "Paid", amount="75.00")
        asked.posted["act"] = ["credit"]

        assert asked.send(auth_client).status_code == 422
        row = _stored(Transfer, xfer.id)
        assert (row.status_id, row.settled_figure) == (_id(StatusEnum.PROJECTED), None)

    def test_a_status_saved_reloads_the_grid_and_a_note_does_not(self, auth_client, xfer):
        """Save with Status = Paid left the other side's cell reading Projected."""
        note = press(_sides_popup(auth_client, xfer), "Save", notes="soon").send(auth_client)
        paid = press(
            _sides_popup(auth_client, xfer), "Save", status_id=str(_id(StatusEnum.DONE)),
        ).send(auth_client)

        assert note.headers["HX-Trigger"] == "balanceChanged"
        assert paid.headers["HX-Trigger"] == "gridRefresh"
        assert _stored(Transfer, xfer.id).status_id == _id(StatusEnum.DONE)


class TestEnterInABoxSaves:
    """A browser answers Enter by pressing the form's first submit in the page."""

    def test_on_a_bill(self, auth_client, bill):
        """``$64.12`` and Enter: the plan is ``$64.12`` and nothing is paid."""
        entered = press(_bills_popup(auth_client, bill), None, estimated_amount="64.12")
        assert "act" not in entered.posted

        assert entered.send(auth_client).status_code == 200
        assert _recorded(bill.id) == (_id(StatusEnum.PROJECTED), None, None, None)
        assert _amount_drawn(auth_client, bill) == ["64.12"]

    def test_on_a_transfer(self, auth_client, xfer):
        """``$75.00`` and Enter: saved, still Projected."""
        entered = press(_sides_popup(auth_client, xfer), None, amount="75.00")
        assert "act" not in entered.posted

        assert entered.send(auth_client).status_code == 200
        assert _stored(Transfer, xfer.id).status_id == _id(StatusEnum.PROJECTED)
