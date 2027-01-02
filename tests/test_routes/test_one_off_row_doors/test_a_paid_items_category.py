"""
Shekel Budget App -- A paid item's category is changed on its page (task#6501)

No balance, loan or card reads a category, so changing one moves no figure of
money, only the reports the item is filed under.  So it is open on a paid
one-off, where it was locked until the payment was undone (step#6229).  **Changed on one
purchase it moves that one alone** (a Decision on step#6532), and changed for the whole row
it files the item and every row of it, whatever each row's state, because the grid
groups those rows by category and name together (ruling **R-BAL34**).  A cancelled item's stays
locked, and a repeating bill's page has no category box in any status.  A
transfer's is ``test_transfers/test_a_paid_transfers_category.py``'s.

**The example**: an $80.00 one-off, "Pharmacy", under Groceries on checking and
moved to Rent.
"""

import pytest

from app import ref_cache
from app.enums import StatusEnum
from app.extensions import db
from app.models.category import Category
from app.models.transaction import Transaction
from app.services import transaction_service
from app.services.one_off import place_row_of
from tests._cards import add_card
from tests._events import event_of
from tests._every_balance import every_balance
from tests._form_controls import enabled_form_controls
from tests._test_helpers import derived_span, field_is_disabled, row_to_place
from tests.test_routes._row_cards import (
    placed_one_off,
    row_card,
    submit_row_card,
    submit_whole_row,
)

from ._helpers import _recurring

# The paychecks of ``seed_periods_today``: the one holding today, and the two after it.
_NOW, _NEXT, _AFTER = 4, 5, 6


def _status(member):
    """The ``ref.statuses.id`` of *member*."""
    return ref_cache.status_id(member)


def _rent(seed_user):
    """The id of the category every case moves the item to."""
    return seed_user["categories"]["Rent"].id


def _pharmacy(seed_user, period, *, paid=True):
    """The $80.00 one-off in *period* under Groceries, *paid* from checking or not, committed."""
    row = placed_one_off(seed_user, period, name="Pharmacy", amount="80.00")
    if paid:
        transaction_service.settle_transaction(row)
        db.session.commit()
    return row


def _another_row_of(row, seed_user, period):
    """A second row of *row*'s item, in *period*, waiting to be paid, committed."""
    placed = place_row_of(
        row.template, derived_span(period),
        row_to_place("80.00"), scenario_id=seed_user["scenario"].id,
    )
    db.session.commit()
    return placed


def _fresh(row):
    """*row* read again from the database."""
    row_id = row.id
    db.session.expire_all()
    return db.session.get(Transaction, row_id)


def _filed(*rows):
    """Each row's category, and its item's, read again from the database."""
    return [_fresh(row).category_id for row in rows], _fresh(rows[0]).template.category_id


def _saved_on_its_form(auth_client, row, **typed):
    """Save *row*'s item on its own edit form, *typed* over what the form renders.

    The repeat is left out, which the door reads as "leave it alone": the form
    itself asks a one-off for one, *Make this repeat* being what it is for.
    """
    action = f"/templates/{row.template_id}"
    page = auth_client.get(f"{action}/edit").get_data(as_text=True)
    posted = enabled_form_controls(page, action)
    posted.pop("recurrence_unit")
    posted.update({name: [value] for name, value in typed.items()})
    response = auth_client.post(action, data=posted)
    assert response.status_code == 302
    assert not response.headers["Location"].endswith("/edit"), "saved, not sent back"


class TestAPaidOneOff:
    """The box is open, and the change files that one; the whole row has a page of its own."""

    @pytest.mark.parametrize("on_card", [False, True])
    def test_it_is_changed_in_place_and_no_balance_moves(
        self, auth_client, seed_user, seed_periods_today, on_card,
    ):
        """Paid from checking, or put on the Visa: Rent, still paid, the same payment.

        The control for the balances: the $80.00 is in them, so they do read
        the payment.
        """
        add_card(seed_user)
        db.session.commit()
        without = every_balance(seed_user, seed_periods_today)
        row = _pharmacy(seed_user, seed_periods_today[_NOW], paid=False)
        if on_card:
            transaction_service.mark_as_credit(row)
        else:
            transaction_service.settle_transaction(row)
        db.session.commit()
        paid = every_balance(seed_user, seed_periods_today)
        assert paid != without, "CONTROL: the balances read the payment"
        before = event_of(row)

        assert not field_is_disabled(row_card(auth_client, row), "category_id")
        response = submit_row_card(auth_client, row, category_id=str(_rent(seed_user)))

        assert response.status_code == 200
        assert response.headers["HX-Trigger"] == "gridRefresh", "it moves to another line"
        assert _filed(row) == ([_rent(seed_user)], _rent(seed_user))
        row = _fresh(row)
        assert row.status_id == _status(StatusEnum.DONE)
        assert event_of(row) == before
        assert every_balance(seed_user, seed_periods_today) == paid

    def test_every_row_of_the_item_follows(
        self, auth_client, seed_user, seed_periods_today,
    ):
        """A paid, a waiting, a cancelled and a deleted row, changed for the whole row."""
        row = _pharmacy(seed_user, seed_periods_today[_NOW])
        waiting = _another_row_of(row, seed_user, seed_periods_today[_NEXT])
        cancelled = _another_row_of(row, seed_user, seed_periods_today[_AFTER])
        transaction_service.apply_requested_status(cancelled, _status(StatusEnum.CANCELLED))
        deleted = _another_row_of(row, seed_user, seed_periods_today[_AFTER + 1])
        deleted.is_deleted = True
        db.session.commit()
        balances = every_balance(seed_user, seed_periods_today)

        response = submit_whole_row(
            auth_client, row.template_id, category_id=str(_rent(seed_user)),
        )

        assert response.status_code == 302
        assert _filed(row, waiting, cancelled, deleted) == (
            [_rent(seed_user)] * 4, _rent(seed_user),
        )
        assert every_balance(seed_user, seed_periods_today) == balances

    def test_a_paid_row_stays_where_it_is_when_another_is_changed(
        self, auth_client, seed_user, seed_periods_today,
    ):
        """Changed on the waiting one's page, it moves alone (step#6532)."""
        row = _pharmacy(seed_user, seed_periods_today[_NOW])
        waiting = _another_row_of(row, seed_user, seed_periods_today[_NEXT])
        groceries = row.category_id

        response = submit_row_card(auth_client, waiting, category_id=str(_rent(seed_user)))

        assert response.status_code == 200
        assert _filed(row, waiting) == ([groceries, _rent(seed_user)], groceries)
        assert _filed(waiting) == ([_rent(seed_user)], _rent(seed_user))

    def test_saving_a_note_files_nothing(
        self, auth_client, seed_user, seed_periods_today,
    ):
        """A paid row still under an old category: its page posts that back beside the note.

        The item is under Rent and this row under Groceries, as rows filed
        before this change are.  Taken as a change, the note would have put the
        whole item back under Groceries.
        """
        row = _pharmacy(seed_user, seed_periods_today[_NOW])
        waiting = _another_row_of(row, seed_user, seed_periods_today[_NEXT])
        groceries = row.category_id
        row.template.category_id = _rent(seed_user)
        waiting.category_id = _rent(seed_user)
        db.session.commit()

        response = submit_row_card(auth_client, row, notes="for the cold")

        assert response.status_code == 200
        assert _fresh(row).notes == "for the cold"
        assert _filed(row, waiting) == ([groceries, _rent(seed_user)], _rent(seed_user))

    def test_another_tabs_page_of_a_row_it_filed_is_out_of_date(
        self, auth_client, seed_user, seed_periods_today,
    ):
        """The waiting row's page, drawn before the change, cannot put the old category back."""
        row = _pharmacy(seed_user, seed_periods_today[_NOW])
        waiting = _another_row_of(row, seed_user, seed_periods_today[_NEXT])
        drawn = waiting.version_id
        assert submit_whole_row(
            auth_client, row.template_id, category_id=str(_rent(seed_user)),
        ).status_code == 302

        response = auth_client.patch(f"/transactions/{waiting.id}", data={
            "version_id": str(drawn),
            "category_id": str(seed_user["categories"]["Groceries"].id),
        })

        assert response.status_code == 409
        assert _filed(row, waiting) == ([_rent(seed_user)] * 2, _rent(seed_user))

    def test_another_owners_category_is_not_found(
        self, auth_client, seed_user, seed_periods_today, second_user,
    ):
        """Opening the box opens no way to name a category that is not the owner's."""
        row = _pharmacy(seed_user, seed_periods_today[_NOW])
        groceries = row.category_id
        theirs = Category(
            user_id=second_user["user"].id, group_name="Theirs", item_name="Private",
        )
        db.session.add(theirs)
        db.session.commit()

        response = submit_row_card(auth_client, row, category_id=str(theirs.id))

        assert response.status_code == 404
        assert _filed(row) == ([groceries], groceries)

    def test_the_edit_form_files_the_paid_row_too(
        self, auth_client, seed_user, seed_periods_today,
    ):
        """The item's own form, its category changed: one rule at both doors."""
        row = _pharmacy(seed_user, seed_periods_today[_NOW])
        waiting = _another_row_of(row, seed_user, seed_periods_today[_NEXT])

        _saved_on_its_form(auth_client, row, category_id=str(_rent(seed_user)))

        assert _filed(row, waiting) == ([_rent(seed_user)] * 2, _rent(seed_user))

    def test_renaming_an_item_with_no_category_files_nothing(
        self, auth_client, seed_user, seed_periods_today,
    ):
        """A paid item made from a bank line has none; its form says so and posts none.

        The form listed real categories alone, so the browser posted the first
        one beside the new name, and the paid row would have gone there.
        """
        row = _pharmacy(seed_user, seed_periods_today[_NOW])
        row.template.category_id = None
        row.category_id = None
        db.session.commit()

        renamed = "Drug store"

        _saved_on_its_form(auth_client, row, name=renamed)

        assert _fresh(row).name == renamed
        assert _filed(row) == ([None], None)


class TestWhereItStaysShut:
    """A cancelled item, and a bill that repeats."""

    def test_a_cancelled_one_offs_is_locked_and_says_the_way_back(
        self, auth_client, seed_user, seed_periods_today,
    ):
        """Its card has no such box (ruling#6686), and a save naming it is told what opens it."""
        row = _pharmacy(seed_user, seed_periods_today[_NOW], paid=False)
        transaction_service.apply_requested_status(row, _status(StatusEnum.CANCELLED))
        db.session.commit()
        groceries = row.category_id
        assert 'name="category_id"' not in row_card(auth_client, row)

        response = submit_row_card(auth_client, row, category_id=str(_rent(seed_user)))

        assert response.status_code == 400
        assert (
            "Pharmacy is cancelled, so its category is locked. To change it, undo "
            "the cancel first."
        ) in response.get_data(as_text=True)
        assert _filed(row) == ([groceries], groceries)

    @pytest.mark.parametrize("status", [
        StatusEnum.PROJECTED, StatusEnum.DONE, StatusEnum.CANCELLED,
    ])
    def test_a_repeating_bills_page_has_no_category_box(
        self, auth_client, seed_user, seed_periods_today, status,
    ):
        """Its category is changed on its own form, in every status."""
        row = _recurring(seed_user, seed_periods_today)
        if status is StatusEnum.DONE:
            transaction_service.settle_transaction(row)
        elif status is StatusEnum.CANCELLED:
            transaction_service.apply_requested_status(row, _status(status))
        db.session.commit()

        assert 'name="category_id"' not in row_card(auth_client, row)
