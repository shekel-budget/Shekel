"""
Shekel Budget App -- Paid and Received save the popup's boxes, then settle the row

step#5160.  A full-edit popup is one form, and Paid, or Received, is a submit of it:
what is typed in any box is saved and the row settles, in one press.  The button was
outside the form and posted a hand-picked list to Mark Paid's own door, so an amount
typed over the drawn one was dropped with no word.

**The failing control**, measured at 13b5437f9: ``$64.12`` typed over a ``$50.00`` bill,
then Paid, recorded ``$50.00``.

Every press here is built from the rendered popup by its button's words
(:func:`tests._form_controls.press`), never from a hand-written payload.  The payment
that asks whether a typed balance already holds it is
``test_a_typed_payoff_asks_about_the_balance``'s.
"""

from datetime import timedelta
from decimal import Decimal

import pytest

from app import ref_cache
from app.enums import StatusEnum
from app.extensions import db
from app.models.transaction import Transaction
from app.models.transfer import Transfer
from app.services import status_seam
from app.services.row_valuation import settled_figure
from app.utils.dates import display_today
from tests._cards import add_savings
from tests._form_controls import press
from tests._test_helpers import add_txn, create_envelope_txn, create_transfer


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
