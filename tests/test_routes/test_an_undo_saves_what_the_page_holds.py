"""step#6229, task#6625: a paid item's Undo saves what its page holds, but not the payment's boxes.

The page is one form, so its Undo posts every box beside its act (step#5160's
rule for Paid and Credit).  **The item's own boxes are saved**: its name,
category, notes and tick boxes.  **What is typed over the payment goes with
the payment**, whatever it is, so the next Paid starts from the plan.  Until
then the button posted its page's version to a door of its own, and a note typed
before pressing it was lost with no word.

Every press is the page's own (``_undo_button``, off
:func:`tests._form_controls.press`), and each kind of paid item is
``_paid_items``'.  What the button says and asks, and what its door refuses, are
``test_the_paid_page_by_kind``'s; one a bank line is matched to is
``test_undo_payment_on_the_card``'s and ``test_an_undo_waits_for_its_match``'s.
"""

import html
from datetime import timedelta
from decimal import Decimal

import pytest

from app.enums import StatusEnum
from app.extensions import db
from app.models.transaction import Transaction
from app.services import pay_period_service
from app.services.row_valuation import settled_figure
from app.utils.dates import display_today
from app.utils.error_fragments import ROW_NO_LONGER_EXISTS_MSG
from tests._cards import add_card, add_savings
from tests._events import events_of, payment_of
from tests._form_controls import BrowserHoldsThePress, press
from tests._popup_presses import dialog_delete_values
from tests._test_helpers import (
    generate_row_of,
    make_expense_template,
    open_books_before_the_first_assertion,
)
from tests.test_routes._paid_items import (
    KINDS,
    NOW,
    doors_of,
    fresh,
    holds_a_payment,
    mark_paid,
    one_paid,
    page_of,
    payday_of,
    planned_row,
    save_page,
    status_id_of,
)
from tests.test_routes._undo_button import undo_button

#: The kinds whose page draws the item's name, category and companion box: the
#: one-off rows.  A repeating row's are its definition's, on another page.
_ONE_OFFS = ("bill", "card", "deposit")


def _undone(item):
    """Assert *item* waits to be paid again with no payment of its own; return it fresh."""
    after = fresh(item)
    assert after.status_id == status_id_of(StatusEnum.PROJECTED)
    assert not holds_a_payment(after)
    return after


class TestTheItemsBoxesAreSaved:
    """One press: the payment goes and the item's boxes land."""

    @pytest.mark.parametrize("kind", KINDS)
    def test_a_note_typed_is_kept(self, auth_client, seed_user, seed_periods_today, kind):
        """On every kind, and the whole grid is redrawn: other cells changed with this one."""
        item = one_paid(kind, seed_user, seed_periods_today)

        response = undo_button(
            page_of(auth_client, item), notes="paid twice by mistake",
        ).press(auth_client)

        assert response.status_code == 200
        assert response.headers["HX-Trigger"] == "gridRefresh"
        assert _undone(item).notes == "paid twice by mistake"

    @pytest.mark.parametrize("kind", _ONE_OFFS)
    def test_a_one_offs_name_category_and_companion_box(
        self, auth_client, seed_user, seed_periods_today, kind,
    ):
        """They are the item's, on its definition: the row reads all three from there."""
        item = one_paid(kind, seed_user, seed_periods_today)
        category = seed_user["categories"]["Groceries"]
        assert item.category_id != category.id, "CONTROL: it starts on another"
        assert not item.visible_to_companion, "CONTROL: the box starts unticked"

        response = undo_button(
            page_of(auth_client, item), name="Power bill", category_id=str(category.id),
            companion_visible=["true", "false"],
        ).press(auth_client)

        assert response.status_code == 200
        after = _undone(item)
        assert (after.name, after.category_id, after.visible_to_companion) == (
            "Power bill", category.id, True,
        )

    def test_a_transfers_category(self, auth_client, seed_user, seed_periods_today):
        """Its own field, saved beside the note above."""
        xfer = one_paid("transfer", seed_user, seed_periods_today)
        category = seed_user["categories"]["Groceries"]
        assert xfer.category_id != category.id, "CONTROL: it starts on another"

        response = undo_button(
            page_of(auth_client, xfer), category_id=str(category.id),
        ).press(auth_client)

        assert response.status_code == 200
        assert _undone(xfer).category_id == category.id


class TestWhatIsTypedOverThePaymentGoesWithIt:
    """The payment goes whole, so a figure, a day or an account over it says nothing."""

    @pytest.mark.parametrize("kind", ["bill", "card"])
    def test_an_amount_an_account_and_a_day(
        self, auth_client, seed_user, seed_periods_today, kind,
    ):
        """$45.32 from Savings the day before, then Undo: the next Paid books the plan.

        $115.00 from Checking, the row's own account, today: none of the three
        typed boxes is kept for it, nor the $120.00 that was undone.
        """
        item = one_paid(kind, seed_user, seed_periods_today)
        savings = add_savings(
            seed_user, observed_on=payday_of(seed_periods_today) - timedelta(days=30),
        )
        db.session.commit()

        response = undo_button(
            page_of(auth_client, item), settled_amount="45.32",
            tender_account_id=str(savings.id),
            settled_on=(payday_of(seed_periods_today) - timedelta(days=1)).isoformat(),
        ).press(auth_client)

        assert response.status_code == 200
        _undone(item)
        assert auth_client.post(f"{doors_of(item)[1]}/mark-done").status_code == 200
        paid = payment_of(fresh(item))
        assert (paid.amount, paid.side.account_id, paid.happened_on) == (
            Decimal("115.00"), seed_user["account"].id, display_today(),
        )

    def test_a_transfers_amount_and_days(self, auth_client, seed_user, seed_periods_today):
        """$505.00 and two other days, then Undo: the next Paid moves the planned $500.00."""
        xfer = one_paid("transfer", seed_user, seed_periods_today)
        other_day = (payday_of(seed_periods_today) - timedelta(days=1)).isoformat()

        response = undo_button(
            page_of(auth_client, xfer), settled_amount="505.00",
            settled_on_from=other_day, settled_on_to=other_day,
        ).press(auth_client)

        assert response.status_code == 200
        _undone(xfer)
        assert auth_client.post(f"{doors_of(xfer)[1]}/mark-done").status_code == 200
        assert settled_figure(fresh(xfer)) == Decimal("500.00")
        assert {side.happened_on for side in events_of(fresh(xfer))} == {display_today()}

    @pytest.mark.parametrize("kind, typed_over", [
        ("bill", {"settled_amount": "-5.00"}),
        ("bill", {"settled_on": "tomorrow"}),
        ("transfer", {"settled_amount": "-5.00"}),
        ("transfer", {"settled_on_from": "tomorrow"}),
    ])
    def test_a_box_out_of_its_bounds_holds_no_undo(
        self, auth_client, seed_user, seed_periods_today, kind, typed_over,
    ):
        """An amount below nothing, or a day that has not come: Save is held, Undo is not."""
        item = one_paid(kind, seed_user, seed_periods_today)
        tomorrow = (display_today() + timedelta(days=1)).isoformat()
        typed_over = {
            name: tomorrow if value == "tomorrow" else value
            for name, value in typed_over.items()
        }
        page = page_of(auth_client, item)
        with pytest.raises(BrowserHoldsThePress):
            press(page, "Save", **typed_over)

        assert undo_button(page, **typed_over).press(auth_client).status_code == 200
        _undone(item)

    def test_a_day_drawn_out_of_its_bounds_holds_no_undo(
        self, auth_client, seed_user, seed_periods_today,
    ):
        """On a card on its due date, before the first paycheck: out of bounds as drawn."""
        before = pay_period_service.earliest_recordable_day(
            seed_user["user"].id,
        ) - timedelta(days=3)
        row = planned_row(seed_user, seed_periods_today, "Electric", "115.00")
        open_books_before_the_first_assertion(
            db.session, add_card(seed_user), also_before=before,
        )
        db.session.commit()
        press(
            page_of(auth_client, row), "Save", due_date=before.isoformat(),
        ).send(auth_client)
        press(page_of(auth_client, row), "Put on credit card").send(auth_client)
        assert payment_of(fresh(row)).happened_on == before, "CONTROL: it is on the card"
        page = page_of(auth_client, row)
        with pytest.raises(BrowserHoldsThePress, match="settled_on"):
            press(page, "Save")

        assert undo_button(page).press(auth_client).status_code == 200
        _undone(row)

    def test_a_name_emptied_holds_no_undo_and_stands(
        self, auth_client, seed_user, seed_periods_today,
    ):
        """The name box emptied: Save asks for it; Undo goes through under the name it had."""
        row = one_paid("bill", seed_user, seed_periods_today)
        named = row.name
        page = page_of(auth_client, row)
        with pytest.raises(BrowserHoldsThePress, match="name"):
            press(page, "Save", name="")

        assert undo_button(page, name="").press(auth_client).status_code == 200
        assert _undone(row).name == named


class TestARefusedPressSavesNothing:
    """The undo and the boxes are one save: neither lands without the other."""

    @pytest.mark.parametrize("kind", ["bill", "transfer"])
    def test_a_page_out_of_date(self, auth_client, seed_user, seed_periods_today, kind):
        """The note changed in another tab since it was drawn: still paid, the other note kept."""
        item = one_paid(kind, seed_user, seed_periods_today)
        stale = undo_button(page_of(auth_client, item), notes="typed here")
        assert save_page(auth_client, item, notes="typed there").status_code == 200

        assert stale.press(auth_client).status_code == 409

        after = fresh(item)
        assert after.notes == "typed there"
        assert holds_a_payment(after)

    def test_an_items_name_changed_on_another_page(
        self, auth_client, seed_user, seed_periods_today,
    ):
        """The one-off renamed on its own edit page: this one would write the old name back."""
        row = one_paid("bill", seed_user, seed_periods_today)
        stale = undo_button(page_of(auth_client, row))
        renamed = "Power bill"
        row.template.name = renamed
        db.session.commit()

        assert stale.press(auth_client).status_code == 409

        after = fresh(row)
        assert after.template.name == renamed
        assert holds_a_payment(after)

    @pytest.mark.parametrize("kind", ["bill", "transfer"])
    def test_a_box_that_cannot_be_saved(
        self, auth_client, seed_user, second_user, seed_periods_today, kind,
    ):
        """A category that is not the owner's, posted by hand: 404, the payment standing."""
        item = one_paid(kind, seed_user, seed_periods_today)
        button = undo_button(page_of(auth_client, item), notes="typed here")
        button.values["category_id"] = str(second_user["categories"]["Rent"].id)

        assert button.press(auth_client).status_code == 404

        after = fresh(item)
        assert after.notes is None
        assert holds_a_payment(after)

    def test_a_plan_box_posted_by_hand(self, auth_client, seed_user, seed_periods_today):
        """The planned amount is text on a paid page: refused as a paid page's Save is."""
        row = one_paid("bill", seed_user, seed_periods_today)
        button = undo_button(page_of(auth_client, row))
        button.values.update(
            estimated_amount="90.00", estimated_amount_as_rendered="115.00",
        )

        response = button.press(auth_client)

        assert response.status_code == 400
        assert "undo the payment first" in html.unescape(
            response.get_data(as_text=True),
        ).lower()
        assert holds_a_payment(fresh(row))


class TestARowDeletedInAnotherTab:
    """An Undo says what Save says (ruling R-CC105): the bill is not there."""

    def test_the_press_says_it_is_gone(self, auth_client, seed_user, seed_periods_today):
        """A repeating bill's month, deleted, has no row, and a press writes none."""
        row = mark_paid(
            generate_row_of(
                make_expense_template(db.session, seed_user, amount="50.00", name="Phone"),
                seed_periods_today[NOW],
            ),
            payday_of(seed_periods_today),
        )
        button = undo_button(page_of(auth_client, row))
        assert auth_client.delete(
            doors_of(row)[1], query_string=dialog_delete_values(auth_client, row.id),
        ).status_code == 200

        response = button.press(auth_client)

        assert response.status_code == 404
        assert ROW_NO_LONGER_EXISTS_MSG in html.unescape(response.get_data(as_text=True))
        assert not db.session.query(Transaction).filter_by(name="Phone").all()
