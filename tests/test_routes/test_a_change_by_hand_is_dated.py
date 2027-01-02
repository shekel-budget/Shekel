"""A person's save of a thing a match made is dated, and nothing the app does by itself is.

step#7253, its Decision on what "changed by him" means.  Undoing a match takes away what the
match made unless somebody has changed it, and one stored date says so.  Each case here saves
through the page itself, every box as the page draws it, or runs one of the app's own writes.

What one match made is one thing: a purchase and the envelope made to hold it are dated together.
"""

from datetime import timedelta
from decimal import Decimal

import pytest

from app import ref_cache
from app.enums import RecurrenceUnitEnum
from app.extensions import db
from app.models.transaction import Transaction
from app.services.balance_at import BalanceContext
from app.services.one_off import place_row_of
from app.services.one_time_answer import NOT_ASKED
from app.services.statement_match import IncomeCreation, NewEnvelope, PurchaseCreation
from tests._events import all_made, event
from tests._filed_lines import a_purchase_in_a_minted_envelope, add_income, add_purchase
from tests._form_controls import enabled_form_controls, press
from tests._made_transfers import a_savings, a_transfer_line, make_transfer, transfers_of
from tests._popups import bills_popup
from tests._statement_rows import a_bank_line, an_import
from tests._test_helpers import row_to_place
from tests.test_routes._paid_items import paid_on_box


def _dated():
    """Whether each record of what a match made says somebody changed it, oldest first."""
    db.session.expire_all()
    return [made.by_hand_at is not None for made in all_made()]


def _pressed(client, html, says, **typed):
    """Press *says* on the popup *html*, with *typed* typed over what it drew."""
    press(html, says, **typed).send(client)


@pytest.fixture(name="envelope")
def _envelope(seed_user):
    """A $25.00 purchase the match made, in the envelope it made to hold it: two records."""
    _, created = a_purchase_in_a_minted_envelope(seed_user)
    db.session.commit()
    assert _dated() == [False, False]
    return db.session.get(Transaction, created.transaction_id)


@pytest.fixture(name="deposit")
def _deposit(seed_user, seed_periods):
    """A $25.00 deposit the match recorded: one record, of its row."""
    line = a_bank_line(
        seed_user, an_import(seed_user), amount="25.00",
        posted_on=seed_periods[0].start_date + timedelta(days=1), description="MOBILE DEPOSIT",
    )
    db.session.commit()
    recorded = add_income(seed_user, IncomeCreation(line_id=line.id))
    db.session.commit()
    assert _dated() == [False]
    return db.session.get(Transaction, recorded.transaction_id)


@pytest.fixture(name="transfer")
def _transfer(seed_user):
    """The $500.00 transfer to savings the Transfer button made: one record."""
    make_transfer(seed_user, a_transfer_line(seed_user), a_savings(seed_user))
    db.session.commit()
    assert _dated() == [False]
    (made,) = transfers_of(seed_user)
    return made


@pytest.fixture(name="shared")
def _shared(seed_user, seed_periods, deposit):
    """That deposit, its item holding a second row in the next paycheck."""
    calendar = BalanceContext.build(seed_user["user"].id).calendar()
    place_row_of(
        deposit.template, calendar.period_by_id(seed_periods[1].id),
        row_to_place(terms=NOT_ASKED),
        scenario_id=seed_user["scenario"].id,
    )
    db.session.commit()
    return deposit


class TestTheBillsPopup:
    """Any box of it, and no button that pays, closes or reopens."""

    @pytest.mark.parametrize("box, typed", [
        ("name", "Library fines"),
        ("notes", "for the late books"),
        ("companion_visible", ["true", "false"]),
        ("category_id", None),
    ])
    def test_a_box_changed(self, auth_client, seed_user, envelope, box, typed):
        """The purchase is dated with the envelope."""
        if typed is None:
            typed = str(seed_user["categories"]["Rent"].id)

        _pressed(auth_client, bills_popup(auth_client, envelope), "Save", **{box: typed})

        assert _dated() == [True, True]

    def test_saved_as_it_was_drawn(self, auth_client, envelope):
        """Nothing was changed."""
        _pressed(auth_client, bills_popup(auth_client, envelope), "Save")

        assert _dated() == [False, False]

    def test_reopened_and_closed_again(self, auth_client, envelope):
        """That says nothing of what is in it."""
        _pressed(auth_client, bills_popup(auth_client, envelope), "Reopen")
        assert _dated() == [False, False]

        _pressed(auth_client, bills_popup(auth_client, envelope), "Close it now")

        assert _dated() == [False, False]

    def test_a_note_typed_as_it_is_reopened(self, auth_client, envelope):
        """The one press does both, and the note is his."""
        _pressed(
            auth_client, bills_popup(auth_client, envelope), "Reopen", notes="more to come",
        )

        assert _dated() == [True, True]

    def test_a_save_that_is_refused(self, auth_client, envelope):
        """Closed on a day that has not come: the note beside it is not saved either."""
        sent = press(bills_popup(auth_client, envelope), "Save", notes="for the late books")
        sent.posted["settled_on"] = ["2099-01-05"]

        assert sent.send(auth_client).status_code == 400

        db.session.expire_all()
        assert db.session.get(Transaction, envelope.id).notes is None
        assert _dated() == [False, False]

    def test_the_day_a_deposit_came(self, auth_client, seed_periods, deposit):
        """Its line gives the day it posted, and the day it was received is his to say."""
        page = bills_popup(auth_client, deposit)

        _pressed(
            auth_client, page, "Save",
            **{paid_on_box(page): seed_periods[0].start_date.isoformat()},
        )

        assert _dated() == [True]

    def test_the_first_change_keeps_its_date(self, auth_client, envelope):
        """A second leaves it."""
        _pressed(auth_client, bills_popup(auth_client, envelope), "Save", notes="one")
        first = {made.by_hand_at for made in all_made()}

        _pressed(auth_client, bills_popup(auth_client, envelope), "Save", notes="two")

        db.session.expire_all()
        assert {made.by_hand_at for made in all_made()} == first
        assert len(first) == 1


@pytest.mark.parametrize("box, dated", [("category_id", False), ("name", False), ("notes", True)])
def test_a_box_of_one_row_of_several(auth_client, seed_user, shared, box, dated):
    """The item's name and category stay on it whichever row goes, so they change no row."""
    typed = str(seed_user["categories"]["Salary"].id) if box == "category_id" else "Refunds"

    _pressed(auth_client, bills_popup(auth_client, shared), "Save", **{box: typed})

    db.session.expire_all()
    assert str(getattr(db.session.get(Transaction, shared.id), box)) == typed
    assert _dated() == [dated]


class TestAPurchase:
    """The list in the popup."""

    def _patched(self, client, envelope, **typed):
        """Save the one purchase's row of the list with *typed*."""
        made = next(record.what for record in all_made() if isinstance(record.what, int))
        response = client.patch(
            f"/transactions/{envelope.id}/entries/{made}",
            data={"version_id": event(made).record.version, **typed},
        )
        assert response.status_code == 200
        return made

    def test_its_name(self, auth_client, envelope):
        """The envelope that was made to hold it is dated with it."""
        made = self._patched(auth_client, envelope, description="Late books")

        assert event(made).description == "Late books"
        assert _dated() == [True, True]

    def test_another_put_beside_it(self, auth_client, envelope):
        """That one is his own record, and changes neither."""
        response = auth_client.post(f"/transactions/{envelope.id}/entries", data={
            "amount": "4.00", "description": "Copies", "purchased_on": "2024-01-05",
            "account_id": str(envelope.account_id),
        })

        assert response.status_code == 200
        assert _dated() == [False, False]


class TestTheTransfersPopup:
    """Any box of it."""

    def _popup(self, client, transfer):
        """The popup, opened from the side the money leaves."""
        return client.get(
            f"/transfers/{transfer.id}/full-edit?leg_account_id={transfer.from_account_id}",
        ).get_data(as_text=True)

    def test_a_note(self, auth_client, transfer):
        """His."""
        _pressed(auth_client, self._popup(auth_client, transfer), "Save", notes="rainy day")

        assert _dated() == [True]

    def test_the_day_typed_for_the_other_side(self, auth_client, transfer):
        """No line shows that side, so its day is what he says it is."""
        _pressed(
            auth_client, self._popup(auth_client, transfer), "Save",
            settled_on_to="2024-01-11",
        )

        assert _dated() == [True]

    def test_the_day_it_was_paid(self, auth_client, transfer):
        """Checking's line says when it took the money, and when he sent it is his to say."""
        _pressed(
            auth_client, self._popup(auth_client, transfer), "Save", paid_on="2024-01-06",
        )

        assert _dated() == [True]

    def test_saved_as_it_was_drawn(self, auth_client, transfer):
        """Nothing was changed."""
        _pressed(auth_client, self._popup(auth_client, transfer), "Save")

        assert _dated() == [False]


class TestAnItemsOwnPage:
    """The page an item is edited on, for a bill and for a transfer."""

    def _saved(self, client, action, **typed):
        """Save the page at *action* with *typed* over what it draws.

        Its repeat goes only where typed: a one-time item's page asks for one.
        """
        page = client.get(f"{action}/edit").get_data(as_text=True)
        posted = enabled_form_controls(page, action)
        posted.pop("recurrence_unit")
        posted.update({name: [value] for name, value in typed.items()})
        response = client.post(action, data=posted)
        assert response.status_code == 302
        assert not response.headers["Location"].endswith("/edit"), "saved, not sent back"

    def test_a_deposit_told_to_repeat(self, auth_client, seed_user, deposit):
        """It is one of a series of his now."""
        self._saved(
            auth_client, f"/templates/{deposit.template_id}",
            category_id=str(seed_user["categories"]["Salary"].id),
            recurrence_unit=str(ref_cache.recurrence_unit_id(RecurrenceUnitEnum.MONTH)),
        )

        assert _dated() == [True]

    def test_a_transfer_told_to_repeat(self, auth_client, transfer):
        """So is this."""
        self._saved(
            auth_client, f"/transfers/{transfer.transfer_template_id}",
            recurrence_unit=str(ref_cache.recurrence_unit_id(RecurrenceUnitEnum.MONTH)),
        )

        assert _dated() == [True]

    def test_an_item_with_two_rows_renamed(self, auth_client, seed_user, shared):
        """The name is the item's, and the item outlives either row."""
        self._saved(
            auth_client, f"/templates/{shared.template_id}", name="Refunds",
            category_id=str(seed_user["categories"]["Salary"].id),
        )

        assert [shared.template.name] == ["Refunds"]
        assert _dated() == [False]


def test_a_second_line_filed_into_the_envelope(seed_user):
    """The app closes the envelope again on the later line's day, and nobody changed it."""
    first, second = (
        a_bank_line(
            seed_user, an_import(seed_user), amount=amount, merchant="Library",
            posted_on=seed_user["bootstrap_period"].start_date, sequence_in_group=order,
        )
        for order, amount in enumerate(("-25.00", "-4.00"))
    )
    db.session.commit()
    created = add_purchase(seed_user, PurchaseCreation(
        line_id=first.id, new_envelope=NewEnvelope(
            name="Library", category_id=seed_user["categories"]["Groceries"].id,
        ),
    ))
    db.session.commit()

    add_purchase(seed_user, PurchaseCreation(
        line_id=second.id, transaction_id=created.transaction_id,
    ))
    db.session.commit()

    assert _dated() == [False, False, False]
    assert sum(
        event(made.what).amount for made in all_made() if isinstance(made.what, int)
    ) == Decimal("29.00")
