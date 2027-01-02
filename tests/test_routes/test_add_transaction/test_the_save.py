"""An amount added to a row its owner has, by Add Transaction and by an empty box of the grid.

step#6532.  "I would like to use the Add Transaction button to add an ad-hoc transaction to an
existing row or create a new row" (ruling#7985); added to spending money it is a purchase from
what is set aside, with no question asked (ruling#8002).  What each amount is worked out to be
is :mod:`tests.test_services.test_adding_to_a_row`'s; here is what the save does with it.

Everything is sent as the window or the small box would send it
(``tests/test_routes/_add_window.py``).
"""

from datetime import timedelta
from decimal import Decimal

import pytest

from app import ref_cache
from app.enums import OneTimeAnswerEnum, StatusEnum
from app.extensions import db
from app.models.transaction import Transaction
from app.services.one_time_answer import OneTimeTerms, terms_of
from app.utils.dates import display_today
from tests._cards import add_card_by_its_door
from tests._empty import EMPTY_LIST, EMPTY_TUPLE
from tests._events import all_events, paid, purchases_of
from tests._form_controls import BrowserHoldsThePress
from tests._salary_profiles import job_and_its_paycheck
from tests._recurring_items import moved_to
from tests._test_helpers import (
    add_txn,
    create_account_of_type,
    generate_row_of,
    leftover_answer_for,
    make_expense_template,
)
from tests._unplanned import set_aside
from tests.figures.page import parsed
from tests.test_routes._add_window import AddWindow, add_in_the_small_box


def _rows_of(item):
    """Every plan of *item*, as stored, in the order they were made."""
    db.session.expire_all()
    return db.session.query(Transaction).filter_by(
        template_id=item.id,
    ).order_by(Transaction.id).all()


def _added_to(row):
    """The plans of *row*'s item but *row*."""
    return [one for one in _rows_of(row.template) if one.id != row.id]


def _stands():
    """How many plans and how many purchases and payments there are."""
    db.session.expire_all()
    return db.session.query(Transaction).count(), len(all_events())


def _said(answer, status):
    """What *answer* says, refusing one of another *status*."""
    html = answer.get_data(as_text=True)
    assert answer.status_code == status, html[:400]
    return parsed(html).text()


class TestToMoneySetAside:
    """A purchase, from what is set aside."""

    def test_it_is_a_purchase_and_raises_nothing(self, auth_client, groceries):
        """$40.00 of the $600.00: $304.00 spent, and no second amount set aside."""
        window = AddWindow(auth_client).go_on_from("groceries")

        assert window.add(estimated_amount="40.00").status_code == 201

        assert _added_to(groceries) == EMPTY_LIST
        assert groceries.estimated_amount == Decimal("600.00")
        first, second = purchases_of(groceries)
        assert (first.amount, second.amount) == (Decimal("264.00"), Decimal("40.00"))
        assert (second.happened_on, second.side.account_id, second.description) == (
            display_today(), groceries.account_id, "Groceries",
        )

    def test_its_day_its_store_and_who_paid_are_his_to_say(
        self, auth_client, seed_user, groceries,
    ):
        """$40.00 at Harris Teeter on the payday, on the card."""
        payday = groceries.pay_period.start_date
        card = add_card_by_its_door(auth_client, seed_user, owed_on=payday)
        window = AddWindow(auth_client).pick(groceries.template)

        assert window.add(
            estimated_amount="40.00", purchased_on=payday.isoformat(),
            description="Harris Teeter", account_id=card.id,
        ).status_code == 201

        (on_the_card,) = [
            one for one in purchases_of(groceries) if one.side.account_id == card.id
        ]
        assert (on_the_card.amount, on_the_card.happened_on, on_the_card.description) == (
            Decimal("40.00"), payday, "Harris Teeter",
        )

    def test_to_a_closed_one_it_adds_to_what_was_spent(self, auth_client, groceries):
        """Closed on $264.00, and still closed at $304.00."""
        paid(groceries)
        db.session.commit()
        window = AddWindow(auth_client).pick(groceries.template)

        assert window.add(estimated_amount="40.00").status_code == 201

        db.session.refresh(groceries)
        assert groceries.status_id == ref_cache.status_id(StatusEnum.DONE)
        assert sum(one.amount for one in purchases_of(groceries)) == Decimal("304.00")

    def test_where_none_is_set_aside_it_is(self, auth_client, groceries, ahead):
        """$75.00 in the next paycheck, which Groceries has nothing in: a plan, unspent."""
        window = AddWindow(auth_client, item_id=groceries.template_id, pay_period_id=ahead.id)

        assert window.add(estimated_amount="75.00").status_code == 201

        (added,) = _added_to(groceries)
        assert (added.pay_period_id, added.estimated_amount, added.tracks_purchases) == (
            ahead.id, Decimal("75.00"), True,
        )
        assert purchases_of(added) == EMPTY_TUPLE

    def test_a_purchase_of_tomorrow_is_held_by_the_browser_and_refused_by_the_door(
        self, auth_client, groceries,
    ):
        """Nothing is bought on a day yet to come.  Sent all the same, the window says why."""
        tomorrow = (display_today() + timedelta(days=1)).isoformat()
        window = AddWindow(auth_client).pick(groceries.template)
        with pytest.raises(BrowserHoldsThePress):
            window.add(estimated_amount="40.00", purchased_on=tomorrow)
        before = _stands()

        refused = auth_client.post("/transactions", data={
            "item_id": groceries.template_id, "pay_period_id": groceries.pay_period_id,
            "takes_from_id": groceries.id, "estimated_amount": "40.00",
            "purchased_on": tomorrow,
        }, headers={"HX-Target": "add-refusal"})

        assert _said(refused, 400)
        assert refused.headers["HX-Reswap"] == "innerHTML"
        assert "HX-Retarget" not in refused.headers
        assert _stands() == before

    def test_in_a_paycheck_that_has_ended_he_says_the_day(
        self, auth_client, plan, before,
    ):
        """$40.00 of it bought on its third day, where it shows; with no day nothing is added."""
        groceries = plan("Groceries", "600.00", period=before, is_envelope=True)
        window = AddWindow(auth_client, pay_period_id=before.id).pick(groceries.template)
        with pytest.raises(BrowserHoldsThePress):
            window.add(estimated_amount="40.00")
        stood = _stands()

        said = _said(auth_client.post("/transactions", data={
            "item_id": groceries.template_id, "pay_period_id": before.id,
            "takes_from_id": groceries.id, "estimated_amount": "40.00",
        }, headers={"HX-Target": "add-refusal"}), 400)

        assert "That paycheck has ended, so say which day you bought it." in said
        assert _stands() == stood

        third_day = before.start_date + timedelta(days=2)
        assert window.add(
            estimated_amount="40.00", purchased_on=third_day.isoformat(),
        ).status_code == 201
        assert [(one.amount, one.happened_on) for one in purchases_of(groceries)] == [
            (Decimal("40.00"), third_day),
        ]


class TestToABill:
    """One more of the row's, beside what is there."""

    def test_it_is_a_plan_of_its_own(self, auth_client, seed_user, now):
        """A $25.00 fee beside Water's $60.00, no part of its schedule and still to pay."""
        water = make_expense_template(
            db.session, seed_user, name="Water", amount="60.00", category_key="Groceries",
        )
        bill = generate_row_of(water, now)
        db.session.commit()
        window = AddWindow(auth_client).go_on_from("Water")

        assert window.add(estimated_amount="25.00").status_code == 201

        (fee,) = _added_to(bill)
        assert (fee.estimated_amount, fee.recurs, fee.is_override, fee.account_id) == (
            Decimal("25.00"), False, False, seed_user["account"].id,
        )
        assert fee.status_id == ref_cache.status_id(StatusEnum.PROJECTED)
        assert (fee.due_date, fee.stated_due_date) == (bill.pay_period.start_date, None)
        assert bill.estimated_amount is None  # Its schedule's price still says its $60.00.

    @pytest.mark.parametrize("answer", [OneTimeAnswerEnum.COMES_OUT, OneTimeAnswerEnum.ON_TOP])
    def test_it_comes_out_of_unplanned_unless_he_says(
        self, auth_client, seed_user, now, plan, answer,
    ):
        """The line says it comes out, and his pick of another is what is saved."""
        set_aside(seed_user, now)
        bill = plan("Oil change", "80.00")
        window = AddWindow(auth_client).pick(bill.template)

        assert window.add(
            estimated_amount="25.00", one_time_answer_id=ref_cache.one_time_answer_id(answer),
        ).status_code == 201

        (added,) = _added_to(bill)
        assert terms_of(added) == OneTimeTerms(answer)

    def test_income_is_received_beside_it(self, auth_client, plan):
        """A second sale of $30.00 beside the first."""
        sold = plan("Yard sale", "45.00", is_income=True)
        window = AddWindow(auth_client).pick(sold.template)

        assert window.add(estimated_amount="30.00").status_code == 201

        (added,) = _added_to(sold)
        assert (added.is_income, added.estimated_amount) == (True, Decimal("30.00"))

    def test_an_archived_row_takes_it_and_stays_archived(self, auth_client, plan):
        """What he adds under its name goes in its row, and nothing of it starts again."""
        camp = plan("Camp", "100.00")
        camp.template.archived_on = display_today()
        db.session.commit()
        window = AddWindow(auth_client).go_on_from("camp")

        assert window.add(estimated_amount="25.00").status_code == 201

        (added,) = _added_to(camp)
        assert (added.is_deleted, added.template.is_active) == (False, False)


class TestInTheSmallBox:
    """A press on an empty box, an amount, and Enter."""

    def test_a_bills_empty_box(self, auth_client, plan, ahead):
        """$25.00 in the next paycheck; its cell is drawn in place, and the page's sums again."""
        bill = plan("Oil change", "80.00")

        answer = add_in_the_small_box(auth_client, bill.template, ahead.id, "25.00")

        assert "$25" in _said(answer, 201)
        assert answer.headers["HX-Trigger"] == "balanceChanged"
        (added,) = _added_to(bill)
        assert (added.pay_period_id, added.estimated_amount) == (ahead.id, Decimal("25.00"))

    def test_an_empty_box_of_spending_money_sets_it_aside(self, auth_client, groceries, ahead):
        """$75.00 in the next paycheck."""
        assert add_in_the_small_box(
            auth_client, groceries.template, ahead.id, "75.00",
        ).status_code == 201

        (added,) = _added_to(groceries)
        assert (added.estimated_amount, added.tracks_purchases) == (Decimal("75.00"), True)

    def test_one_filled_since_it_was_drawn_adds_nothing(self, auth_client, groceries):
        """Groceries was set aside there in another tab: $75.00 typed blind is no purchase."""
        before = _stands()

        said = _said(add_in_the_small_box(
            auth_client, groceries.template, groceries.pay_period_id, "75.00",
        ), 409)

        assert "Groceries changed in that paycheck after this page was drawn" in said
        assert _stands() == before


class TestWhatTheWindowHadNotSaid:
    """Nothing is saved, and the window says what adding does now, or whose row it is."""

    def test_the_money_was_closed_at_a_typed_amount(self, auth_client, plan):
        """Said to come out of $69.27, which has closed since: the next press sets $40.00 aside."""
        boots = plan("Snow Boots", "69.27", is_envelope=True)
        window = AddWindow(auth_client).pick(boots.template)
        paid(boots)
        db.session.commit()
        before = _stands()

        said = _said(window.add(estimated_amount="40.00"), 409)

        assert "That paycheck changed after you opened this, so nothing was added." in said
        assert "It's closed in this paycheck at $69.27." in said
        assert _stands() == before
        assert window.add(estimated_amount="40.00").status_code == 201
        (added,) = _added_to(boots)
        assert added.estimated_amount == Decimal("40.00")

    def test_money_was_set_aside_there(self, auth_client, groceries, plan, ahead):
        """Said to set $75.00 aside in an empty paycheck, where $600.00 is now."""
        window = AddWindow(auth_client, item_id=groceries.template_id, pay_period_id=ahead.id)
        filled = plan("Groceries", "600.00", period=ahead, is_envelope=True)
        before = _stands()

        said = _said(window.add(estimated_amount="75.00"), 409)

        assert "Comes out of the $600.00 set aside for it." in said
        assert _stands() == before
        assert window.add(estimated_amount="75.00").status_code == 201
        assert [one.amount for one in purchases_of(filled)] == [Decimal("75.00")]

    def test_a_new_row_that_is_his_turns_to_it_and_adds_on_the_next_press(
        self, auth_client, plan,
    ):
        """A new "Water" filed where his is, with Add pressed before the window could say so.

        What the form said of his wife and of money left over was for a new row: his own stand.
        """
        water = plan("Water", "60.00")
        window = AddWindow(auth_client).new_row("Water")
        before = _stands()

        said = _said(window.add(
            estimated_amount="25.00", category_id=water.category_id, companion_visible="true",
            leftover_answer_id=leftover_answer_for(is_envelope=True),
        ), 409)

        assert "You have this row already, so this adds to it." in said
        assert "Goes beside the $60.00 already in this paycheck." in said
        assert _stands() == before
        assert window.add(estimated_amount="25.00").status_code == 201
        (added,) = _added_to(water)
        assert (added.estimated_amount, added.visible_to_companion, added.tracks_purchases) == (
            Decimal("25.00"), False, False,
        )

    def test_his_row_is_on_the_account_it_is_on_then(
        self, auth_client, seed_user, plan, now, ahead,
    ):
        """Water is on Checking until the next payday, and on Credit union from then.

        A new "Water" asked for on Credit union is his: the window says where its money is in
        today's paycheck, and adds there.
        """
        water = plan("Water", "60.00")
        union = create_account_of_type(
            seed_user, db.session, "Savings", "Credit union",
            observed_on=now.start_date,
        )
        moved_to(water.template, union, since=ahead.start_date)
        db.session.commit()
        window = AddWindow(auth_client, grid_account_id=union.id).new_row("Water")

        said = _said(window.add(
            estimated_amount="25.00", category_id=water.category_id,
            leftover_answer_id=leftover_answer_for(),
        ), 409)

        assert "Adds to the row you have." in said
        assert f"{water.category.display_name}, Checking" in said
        assert window.add(estimated_amount="25.00").status_code == 201
        (today,) = _added_to(water)
        assert (today.pay_period_id, today.account_id) == (now.id, seed_user["account"].id)
        assert window.pick(water.template).add(
            estimated_amount="25.00", pay_period_id=ahead.id,
        ).status_code == 201
        (_today, later) = _added_to(water)
        assert (later.pay_period_id, later.account_id) == (ahead.id, union.id)


class TestWhatIsRefused:
    """Nothing is added, and who pressed it reads why."""

    def test_a_row_shekel_runs(self, auth_client, seed_user, now):
        """His paycheck's own row, asked for by hand."""
        _job, paycheck = job_and_its_paycheck(seed_user)
        generate_row_of(paycheck, now)
        db.session.commit()
        before = _stands()

        refused = auth_client.post("/transactions", data={
            "item_id": paycheck.id, "pay_period_id": now.id,
            "takes_from_id": "", "estimated_amount": "40.00",
        }, headers={"HX-Target": "add-refusal"})

        assert "Paycheck is your paycheck" in _said(refused, 400)
        assert _stands() == before

    def test_a_new_row_named_as_the_money_for_one_time_expenses(
        self, auth_client, seed_user, now,
    ):
        """Shekel works that row out, so its name is not free and nothing goes in it."""
        unplanned, _rows = set_aside(seed_user, now)
        window = AddWindow(auth_client).new_row(unplanned.name.upper())
        before = _stands()

        said = _said(window.add(
            estimated_amount="25.00", category_id=unplanned.category_id,
            leftover_answer_id=leftover_answer_for(),
        ), 400)

        assert "is the money set aside for one-time expenses" in said
        assert "Use another name, or rename that row first." in said
        assert _stands() == before

    def test_a_form_that_never_said_what_it_takes_from(self, auth_client, groceries):
        """One that leaves it out has not been told what adding does."""
        before = _stands()

        refused = auth_client.post("/transactions", data={
            "item_id": groceries.template_id, "pay_period_id": groceries.pay_period_id,
            "estimated_amount": "40.00",
        })

        assert refused.status_code == 422
        assert "takes_from_id" in refused.get_json()["errors"]
        assert _stands() == before

    @pytest.mark.parametrize("says", ["item_id", "pay_period_id", "account_id"])
    def test_what_is_not_his_is_not_found(
        self, auth_client, groceries, seed_second_user, seed_second_periods, says,
    ):
        """Another owner's row, paycheck or account."""
        theirs = add_txn(
            db.session, seed_second_user, seed_second_periods[0], "Theirs", "9.00",
            account=seed_second_user["account"], scenario=seed_second_user["scenario"],
        )
        db.session.commit()
        before = _stands()

        assert auth_client.post("/transactions", data={
            "item_id": groceries.template_id, "pay_period_id": groceries.pay_period_id,
            "takes_from_id": groceries.id, "estimated_amount": "40.00",
            says: {
                "item_id": theirs.template_id, "pay_period_id": theirs.pay_period_id,
                "account_id": theirs.account_id,
            }[says],
        }).status_code == 404
        assert _stands() == before
