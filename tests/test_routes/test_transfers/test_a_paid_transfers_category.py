"""
Shekel Budget App -- A paid transfer's category is changed on its page (task#6501)

The transfer's half of ``test_one_off_row_doors/test_a_paid_items_category.py``:
no balance reads a category, so it is open on a paid transfer and moves no
figure of money.  A one-time transfer is a one-off, so its category is its
item's: the change files the item and every transfer of it (step#6229).
A cancelled transfer's stays locked.

**The example**: a $200.00 one-time transfer to Savings under Groceries, moved
to Rent.
"""

import pytest
from werkzeug.datastructures import MultiDict

from app import ref_cache
from app.enums import StatusEnum
from app.extensions import db
from app.models.category import Category
from app.models.transfer import Transfer
from app.models.transfer_template import TransferTemplate
from app.services import transfer_service
from tests._every_balance import every_balance
from tests._test_helpers import field_is_disabled, undo_payment

from tests.test_routes._statement_forms import form_fields

from ._helpers import _create_savings_account

# The paycheck ``seed_periods_today`` puts today in.
_NOW = 4
_RENAMED = "Savings again"


def _rent(seed_user):
    """The id of the category every case moves the transfer to."""
    return seed_user["categories"]["Rent"].id


def _fresh(xfer):
    """*xfer* read again from the database."""
    xfer_id = xfer.id
    db.session.expire_all()
    return db.session.get(Transfer, xfer_id)


def _filed(xfer):
    """The transfer's category, and its item's, read again from the database."""
    return _fresh(xfer).category_id, _fresh(xfer).template.category_id


def _one_time(auth_client, seed_user, savings, period):
    """The $200.00 one-time transfer to *savings* under Groceries, by its own form."""
    response = auth_client.post("/transfers", data={
        "name": "To Savings", "amount": "200.00",
        "from_account_id": str(seed_user["account"].id),
        "to_account_id": str(savings.id), "recurrence_unit": "",
        "start_period_id": str(period.id),
        "category_id": str(seed_user["categories"]["Groceries"].id),
    })
    assert response.status_code == 302
    template = db.session.query(TransferTemplate).filter_by(
        user_id=seed_user["user"].id,
    ).one()
    return db.session.query(Transfer).filter_by(transfer_template_id=template.id).one()


def _set_status(xfer, member):
    """Give *xfer* the status *member* through its service, committed."""
    transfer_service.update_transfer(xfer.id, xfer.user_id, status_id=ref_cache.status_id(member))
    db.session.commit()


def _saved(auth_client, page, action, *, attribute, typed):
    """Post what the form of *page* submitting to *action* renders, *typed* over it."""
    html = auth_client.get(page).get_data(as_text=True)
    kept = [pair for pair in form_fields(html, action, attribute=attribute)
            if pair[0] not in typed]
    send = auth_client.patch if attribute == "hx-patch" else auth_client.post
    return send(action, data=MultiDict([*kept, *typed.items()]))


def _saved_on_its_form(auth_client, xfer, **typed):
    """Save *xfer*'s item on its own edit form as a browser does."""
    action = f"/transfers/{xfer.transfer_template_id}"
    response = _saved(auth_client, f"{action}/edit", action, attribute="action", typed=typed)
    assert response.status_code == 302
    assert not response.headers["Location"].endswith("/edit"), "saved, not sent back"


def _saved_on_its_page(auth_client, xfer, **typed):
    """Save *xfer*'s own page as a browser does, and return the answer."""
    response = _saved(
        auth_client, f"/transfers/{xfer.id}/full-edit",
        f"/transfers/instance/{xfer.id}", attribute="hx-patch", typed=typed,
    )
    assert response.status_code == 200
    return response


class TestAPaidTransfer:
    """The same, on a transfer: its one-time item is filed with it."""

    def test_it_is_changed_in_place_and_no_balance_moves(
        self, auth_client, seed_user, seed_periods_today,
    ):
        """Paid, moved to Rent: still paid, its item under Rent, every balance as it was."""
        savings = _create_savings_account(seed_user)
        xfer = _one_time(auth_client, seed_user, savings, seed_periods_today[_NOW])
        _set_status(xfer, StatusEnum.DONE)
        balances = every_balance(seed_user, seed_periods_today)
        page = auth_client.get(f"/transfers/{xfer.id}/full-edit").get_data(as_text=True)
        assert not field_is_disabled(page, "category_id")
        assert field_is_disabled(page, "amount"), "CONTROL: its plan stays locked"

        response = auth_client.patch(f"/transfers/instance/{xfer.id}", data={
            "version_id": str(xfer.version_id), "category_id": str(_rent(seed_user)),
        })

        assert response.status_code == 200
        assert response.headers["HX-Trigger"] == "gridRefresh", "it moves to another line"
        assert _filed(xfer) == (_rent(seed_user), _rent(seed_user))
        assert _fresh(xfer).status_id == ref_cache.status_id(StatusEnum.DONE)
        assert every_balance(seed_user, seed_periods_today) == balances

    def test_the_next_save_of_the_item_does_not_put_the_old_one_back(
        self, auth_client, seed_user, seed_periods_today,
    ):
        """Moved to Rent while paid, undone, then its item renamed: still Rent.

        Written on the transfer alone, the item kept Groceries, and this rename
        put the unpaid transfer back under it with nothing said.
        """
        savings = _create_savings_account(seed_user)
        xfer = _one_time(auth_client, seed_user, savings, seed_periods_today[_NOW])
        _set_status(xfer, StatusEnum.DONE)
        assert auth_client.patch(f"/transfers/instance/{xfer.id}", data={
            "category_id": str(_rent(seed_user)),
        }).status_code == 200
        undo_payment(_fresh(xfer))
        db.session.commit()

        _saved_on_its_form(auth_client, xfer, name=_RENAMED)

        assert _fresh(xfer).name == _RENAMED
        assert _filed(xfer) == (_rent(seed_user), _rent(seed_user))

    @pytest.mark.parametrize("on_the_form", [False, True])
    def test_an_archived_category_stays_through_a_save_about_something_else(
        self, auth_client, seed_user, seed_periods_today, on_the_form,
    ):
        """Groceries archived since: a note, or a new name, leaves the transfer under it.

        Neither page listed it.  The transfer's own showed "None" and cleared
        it, and the form posted the first category that is not archived.
        """
        xfer = _one_time(
            auth_client, seed_user, _create_savings_account(seed_user),
            seed_periods_today[_NOW],
        )
        _set_status(xfer, StatusEnum.DONE)
        groceries = xfer.category_id
        db.session.get(Category, groceries).is_active = False
        db.session.commit()

        if on_the_form:
            _saved_on_its_form(auth_client, xfer, name=_RENAMED)
            assert _fresh(xfer).template.name == _RENAMED
        else:
            response = _saved_on_its_page(auth_client, xfer, notes="for the trip")
            assert response.headers["HX-Trigger"] == "balanceChanged", "it stays on its line"
            assert _fresh(xfer).notes == "for the trip"

        assert _filed(xfer) == (groceries, groceries)

    def test_renaming_a_transfer_with_no_category_files_nothing(
        self, auth_client, seed_user, seed_periods_today,
    ):
        """One made from a bank line has none; its form says so and posts none."""
        xfer = _one_time(
            auth_client, seed_user, _create_savings_account(seed_user),
            seed_periods_today[_NOW],
        )
        _set_status(xfer, StatusEnum.DONE)
        xfer = _fresh(xfer)
        xfer.template.category_id = None
        xfer.category_id = None
        db.session.commit()

        _saved_on_its_form(auth_client, xfer, name=_RENAMED)

        assert _fresh(xfer).template.name == _RENAMED
        assert _filed(xfer) == (None, None)

    def test_a_cancelled_transfers_is_locked(
        self, auth_client, seed_user, seed_periods_today,
    ):
        """The box is off, and a save naming it is refused with what opens it."""
        savings = _create_savings_account(seed_user)
        xfer = _one_time(auth_client, seed_user, savings, seed_periods_today[_NOW])
        groceries = xfer.category_id
        _set_status(xfer, StatusEnum.CANCELLED)
        page = auth_client.get(f"/transfers/{xfer.id}/full-edit").get_data(as_text=True)
        assert field_is_disabled(page, "category_id")

        response = auth_client.patch(f"/transfers/instance/{xfer.id}", data={
            "category_id": str(_rent(seed_user)),
        })

        assert response.status_code == 400
        assert (
            "To Savings is cancelled, so its category is locked. To change it, set it "
            "back to Projected first."
        ) in response.get_data(as_text=True)
        assert _filed(xfer) == (groceries, groceries)
