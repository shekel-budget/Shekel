"""
Shekel Budget App -- A name typed on one purchase moves that purchase alone (step#6532)

One name is one row in each account and category (ruling#6571), so a name or category typed on
one purchase says which row it is in.  It used to rename the item, and so every purchase of it.

**The example**: an Amazon row of three, $20.00 paid and then $16.00 and $12.00 still to pay,
one a paycheck, filed under Groceries on checking.
"""

from decimal import Decimal

import pytest

from app import ref_cache
from app.enums import LeftoverAnswerEnum
from app.extensions import db
from app.models.merchant_rule import MerchantRule
from app.models.transaction import Transaction
from app.models.transaction_template import TransactionTemplate
from app.services import transaction_service
from app.services.one_off import PlacedDates, place_row_of, state_dates
from app.utils.dates import display_today
from tests._carried_envelopes import press_carry_forward, spend_on_payday
from tests._definition_edits import save_edit
from tests._events import event_of
from tests._every_balance import every_balance
from tests._recurring_items import moved_to
from tests._statement_rows import a_rule
from tests._test_helpers import (
    create_account_of_type,
    derived_span,
    generate_row_of,
    is_an_envelope,
    make_expense_template,
    resolved_amount,
    row_to_place,
)
from tests.test_routes._row_cards import placed_one_off, row_card, submit_row_card

# The paychecks of ``seed_periods_today``: the one holding today, and the two after it.
_NOW, _NEXT, _AFTER = 4, 5, 6


def _another(seed_user, row, period, amount):
    """Another purchase of *row*'s item in *period*, at *amount*, committed."""
    placed = place_row_of(
        row.template, derived_span(period), row_to_place(amount),
        scenario_id=seed_user["scenario"].id,
    )
    db.session.commit()
    return placed


def _amazon(seed_user, periods):
    """The three Amazon purchases, oldest first."""
    paid = placed_one_off(seed_user, periods[_NOW], name="Amazon", amount="20.00")
    transaction_service.settle_transaction(paid)
    return [
        paid,
        _another(seed_user, paid, periods[_NEXT], "16.00"),
        _another(seed_user, paid, periods[_AFTER], "12.00"),
    ]


def _items(name):
    """The items called *name*, oldest first."""
    return (
        db.session.query(TransactionTemplate)
        .filter_by(name=name).order_by(TransactionTemplate.id).all()
    )


def _rows_of(item):
    """The ids of *item*'s purchases."""
    return {
        row_id for (row_id,) in
        db.session.query(Transaction.id).filter_by(template_id=item.id)
    }


def _saved(auth_client, row, **typed):
    """Save *typed* on *row*'s window, which takes it and draws the grid again."""
    response = submit_row_card(auth_client, row, **typed)
    assert response.status_code == 200, response.get_data(as_text=True)
    assert response.headers["HX-Trigger"] == "gridRefresh"
    db.session.expire_all()


def _refused(auth_client, row, **typed):
    """What *row*'s window says to *typed*, which changes nothing."""
    db.session.expire_all()
    before = (row.version_id, row.name, row.category_id, row.template_id)
    items = db.session.query(TransactionTemplate).count()

    response = submit_row_card(auth_client, row, **typed)

    assert response.status_code == 400
    db.session.expire_all()
    assert (row.version_id, row.name, row.category_id, row.template_id) == before
    assert db.session.query(TransactionTemplate).count() == items
    return response.get_data(as_text=True)


class TestANameNoRowHas:
    """A new row, with that purchase alone in it."""

    def test_the_others_keep_their_row(self, auth_client, seed_user, seed_periods_today):
        """The $16.00 is renamed Books: $20.00 and $12.00 are Amazon still."""
        paid, here, later = _amazon(seed_user, seed_periods_today)
        amazon = paid.template
        balances = every_balance(seed_user, seed_periods_today)

        _saved(auth_client, here, name="Books")

        (books,) = _items("Books")
        assert (_rows_of(books), _rows_of(amazon)) == ({here.id}, {paid.id, later.id})
        assert (here.name, paid.name, later.name) == ("Books", "Amazon", "Amazon")
        assert resolved_amount(here) == Decimal("16.00")
        assert here.due_date == derived_span(seed_periods_today[_NEXT]).start_date
        assert every_balance(seed_user, seed_periods_today) == balances

    def test_a_paid_one_keeps_what_was_paid_and_when(
        self, auth_client, seed_user, seed_periods_today,
    ):
        """The $20.00 already paid is renamed: the same payment, in another row."""
        paid, here, later = _amazon(seed_user, seed_periods_today)
        payment = event_of(paid)
        balances = every_balance(seed_user, seed_periods_today)

        _saved(auth_client, paid, name="Books")

        (books,) = _items("Books")
        assert (_rows_of(books), _rows_of(here.template)) == ({paid.id}, {here.id, later.id})
        assert event_of(paid) == payment
        assert every_balance(seed_user, seed_periods_today) == balances

    def test_a_category_alone_moves_it_too(self, auth_client, seed_user, seed_periods_today):
        """Filed under Rent, it is a row of the same name there, the other two where they were."""
        paid, here, later = _amazon(seed_user, seed_periods_today)
        rent, groceries = (
            seed_user["categories"][name].id for name in ("Rent", "Groceries")
        )

        _saved(auth_client, here, category_id=str(rent))

        kept, made = _items("Amazon")
        assert (kept.category_id, _rows_of(kept)) == (groceries, {paid.id, later.id})
        assert (made.category_id, _rows_of(made)) == (rent, {here.id})
        assert [row.category_id for row in (paid, here, later)] == [groceries, rent, groceries]

    def test_it_takes_the_settings_of_the_save(
        self, auth_client, seed_user, seed_periods_today,
    ):
        """"Carries over" and the companion's tick, set beside the name, are the new row's."""
        paid, here, _later = _amazon(seed_user, seed_periods_today)
        carries_over = ref_cache.leftover_answer_id(LeftoverAnswerEnum.CARRIES_OVER)

        _saved(
            auth_client, here, name="Beach", companion_visible="true",
            leftover_answer_id=str(carries_over),
        )

        (beach,) = _items("Beach")
        assert (beach.companion_visible, is_an_envelope(beach)) == (True, True)
        assert (paid.template.companion_visible, is_an_envelope(paid.template)) == (False, False)

    def test_else_it_takes_those_of_the_row_it_leaves(
        self, auth_client, seed_user, seed_periods_today,
    ):
        """An Amazon row his wife sees: Books is one she sees."""
        paid, here, _later = _amazon(seed_user, seed_periods_today)
        paid.template.companion_visible = True
        db.session.commit()

        _saved(auth_client, here, name="Books")

        (books,) = _items("Books")
        assert (books.companion_visible, is_an_envelope(books)) == (True, False)

    def test_an_items_only_purchase_keeps_its_item(
        self, auth_client, seed_user, seed_periods_today,
    ):
        """Nothing is left behind, so the item is renamed and its history stays with it."""
        row = placed_one_off(seed_user, seed_periods_today[_NOW], name="Amazon")
        item_id = row.template_id

        _saved(auth_client, row, name="Books")

        assert [item.id for item in _items("Books")] == [item_id] == [row.template_id]
        assert not _items("Amazon")

    def test_another_owners_row_of_that_name_is_not_found(
        self, auth_client, seed_user, seed_periods_today, seed_second_user,
    ):
        """Theirs is called Books in a category of their own: his is made."""
        theirs = make_expense_template(
            db.session, seed_second_user, name="Books", amount="5.00", category_key="Groceries",
        )
        db.session.commit()
        _paid, here, _later = _amazon(seed_user, seed_periods_today)

        _saved(auth_client, here, name="Books")

        assert here.template_id != theirs.id
        assert here.template.user_id == seed_user["user"].id


class TestANameARowHasAlready:
    """It goes in that row, and takes what the row says."""

    @pytest.mark.parametrize("typed", ["Books", "books", "  BOOKS "])
    def test_it_goes_in_that_row(self, auth_client, seed_user, seed_periods_today, typed):
        """Letter case and outer spaces make no second Books, and the row is written as it was."""
        books = placed_one_off(seed_user, seed_periods_today[_NOW], name="Books", amount="9.00")
        paid, here, later = _amazon(seed_user, seed_periods_today)
        balances = every_balance(seed_user, seed_periods_today)

        _saved(auth_client, here, name=typed)

        assert _rows_of(books.template) == {books.id, here.id}
        assert _rows_of(paid.template) == {paid.id, later.id}
        assert (here.name, here.template.name) == ("Books", "Books")
        assert every_balance(seed_user, seed_periods_today) == balances

    def test_two_of_one_name_share_a_paycheck(
        self, auth_client, seed_user, seed_periods_today,
    ):
        """$16.00 beside the $9.00 there already: each keeps its own amount."""
        books = placed_one_off(seed_user, seed_periods_today[_NEXT], name="Books", amount="9.00")
        _paid, here, _later = _amazon(seed_user, seed_periods_today)

        _saved(auth_client, here, name="Books")

        assert here.pay_period_id == books.pay_period_id
        assert [resolved_amount(row) for row in (books, here)] == [
            Decimal("9.00"), Decimal("16.00"),
        ]

    def test_an_archived_row_takes_it_and_stays_archived(
        self, auth_client, seed_user, seed_periods_today,
    ):
        """What is added under an archived name is that row's."""
        books = placed_one_off(seed_user, seed_periods_today[_NOW], name="Books").template
        transaction_service.settle_transaction(
            db.session.query(Transaction).filter_by(template_id=books.id).one(),
        )
        db.session.commit()
        assert auth_client.post(f"/templates/{books.id}/archive").status_code == 302
        _paid, here, _later = _amazon(seed_user, seed_periods_today)

        _saved(auth_client, here, name="Books")

        assert here.template_id == books.id
        assert (books.is_active, here.is_deleted) == (False, False)

    def test_a_repeating_row_takes_it_beside_its_bills(
        self, auth_client, seed_user, seed_periods_today,
    ):
        """Water repeats at $60.00; the $16.00 is in its row, and no bill of its schedule's."""
        water = make_expense_template(
            db.session, seed_user, name="Water", amount="60.00", category_key="Groceries",
        )
        bill = generate_row_of(water, seed_periods_today[_NEXT])
        db.session.commit()
        _paid, here, _later = _amazon(seed_user, seed_periods_today)

        _saved(auth_client, here, name="Water")

        assert _rows_of(water) == {bill.id, here.id}
        assert (here.recurs, bill.recurs) == (False, True)
        assert [resolved_amount(row) for row in (bill, here)] == [
            Decimal("60.00"), Decimal("16.00"),
        ]
        assert here.is_override is False

    def test_a_paid_one_filed_apart_from_its_repeating_row_takes_that_rows_category(
        self, auth_client, seed_user, seed_periods_today,
    ):
        """Water went from Groceries to Rent after the $16.00 was paid: Rent typed on it holds.

        A paid one keeps the category it was paid under when its row is filed elsewhere, so
        its own is the only thing the save changes.
        """
        groceries, rent = (
            seed_user["categories"][name].id for name in ("Groceries", "Rent")
        )
        water = make_expense_template(
            db.session, seed_user, name="Water", amount="60.00", category_key="Groceries",
        )
        bill = generate_row_of(water, seed_periods_today[_NEXT])
        added = place_row_of(
            water, derived_span(seed_periods_today[_NEXT]), row_to_place("16.00"),
            scenario_id=seed_user["scenario"].id,
        )
        transaction_service.settle_transaction(added)
        db.session.commit()
        save_edit(auth_client, water, category_id=str(rent))
        db.session.expire_all()
        assert (water.category_id, bill.category_id, added.category_id) == (
            rent, rent, groceries,
        )
        balances = every_balance(seed_user, seed_periods_today)

        _saved(auth_client, added, category_id=str(rent))

        assert (added.category_id, added.template_id) == (rent, water.id)
        assert (water.category_id, bill.category_id) == (rent, rent)
        assert every_balance(seed_user, seed_periods_today) == balances

    def test_letter_case_alone_writes_the_whole_row_so(
        self, auth_client, seed_user, seed_periods_today,
    ):
        """AMAZON typed on one is the same row, so all three read AMAZON."""
        rows = _amazon(seed_user, seed_periods_today)
        item_id = rows[0].template_id

        _saved(auth_client, rows[1], name="AMAZON")

        assert [(row.name, row.template_id) for row in rows] == [("AMAZON", item_id)] * 3
        assert [item.id for item in _items("AMAZON")] == [item_id]

    def test_a_setting_changed_in_the_same_save_is_refused(
        self, auth_client, seed_user, seed_periods_today,
    ):
        """Books' settings are the Books row's: the name is saved first."""
        books = placed_one_off(seed_user, seed_periods_today[_NOW], name="Books")
        _paid, here, _later = _amazon(seed_user, seed_periods_today)
        carries_over = ref_cache.leftover_answer_id(LeftoverAnswerEnum.CARRIES_OVER)

        for setting in (
            {"leftover_answer_id": str(carries_over)}, {"companion_visible": "true"},
        ):
            said = _refused(auth_client, here, name="Books", **setting)
            assert "You already have a Books row" in said
            assert "Save the name by itself first" in said

        assert books.template.companion_visible is False
        assert is_an_envelope(books.template) is False


class TestARowLeftEmpty:
    """Its only purchase goes in another row, and it goes with it."""

    def test_the_empty_item_is_gone(self, auth_client, seed_user, seed_periods_today):
        """One Amazon purchase, renamed Books where there is a Books: one row is left."""
        books = placed_one_off(seed_user, seed_periods_today[_NEXT], name="Books")
        row = placed_one_off(seed_user, seed_periods_today[_NOW], name="Amazon")

        _saved(auth_client, row, name="Books")

        assert not _items("Amazon")
        assert _rows_of(books.template) == {books.id, row.id}

    def test_a_merchant_that_filed_there_starts_a_new_one_of_the_old_name(
        self, auth_client, seed_user, seed_periods_today,
    ):
        """"Amazon goes in Amazon" is again "a new envelope called Amazon, in Groceries"."""
        placed_one_off(seed_user, seed_periods_today[_NEXT], name="Books", is_envelope=True)
        row = placed_one_off(
            seed_user, seed_periods_today[_NOW], name="Amazon", is_envelope=True,
        )
        rule_id = a_rule(seed_user, "Amazon.com", template_id=row.template_id).id
        db.session.commit()

        _saved(auth_client, row, name="Books")

        rule = db.session.get(MerchantRule, rule_id)
        assert (rule.template_id, rule.envelope_name, rule.category_id) == (
            None, "Amazon", seed_user["categories"]["Groceries"].id,
        )

    def test_a_repeating_item_is_never_taken_with_it(
        self, auth_client, seed_user, seed_periods_today,
    ):
        """The one purchase in a repeating row leaves it, and the item stands with no row."""
        water = make_expense_template(
            db.session, seed_user, name="Water", amount="60.00", category_key="Groceries",
        )
        fee = place_row_of(
            water, derived_span(seed_periods_today[_NEXT]), row_to_place("25.00"),
            scenario_id=seed_user["scenario"].id,
        )
        db.session.commit()

        _saved(auth_client, fee, name="Water fee")

        assert _rows_of(water) == set()
        assert _rows_of(*_items("Water fee")) == {fee.id}


class TestWhatCannotLeave:
    """Money left over that was carried holds a purchase where it is."""

    @staticmethod
    def _trip(seed_user, periods):
        """Trip, $80.00 with $52.10 spent, whose $27.90 went on to the next paycheck's Trip."""
        first = placed_one_off(
            seed_user, periods[0], name="Trip", amount="80.00", is_envelope=True,
        )
        spend_on_payday(first, "52.10")
        assert press_carry_forward(seed_user, periods[0], periods[_NOW]) == 1
        return first, first.rolled_into

    @pytest.mark.parametrize("which", [0, 1])
    def test_neither_end_of_a_carry_is_moved_by_its_name(
        self, auth_client, seed_user, seed_periods_today, which,
    ):
        """It says why, and that the whole row can be renamed."""
        row = self._trip(seed_user, seed_periods_today)[which]

        response = auth_client.patch(f"/transactions/{row.id}", data={
            "version_id": str(row.version_id), "name": "Beach",
        })

        assert response.status_code == 400
        said = response.get_data(as_text=True)
        assert "Money left over was carried between this and another paycheck" in said
        assert "You can rename the whole row." in said
        db.session.expire_all()
        assert row.template_id == _items("Trip")[0].id
        assert not _items("Beach")

    def test_its_window_shows_no_box_and_says_why(
        self, auth_client, seed_user, seed_periods_today,
    ):
        """No box that would do nothing, and the way to rename them both."""
        first, holds = self._trip(seed_user, seed_periods_today)

        for row in (first, holds):
            card = row_card(auth_client, row)
            assert 'name="name"' not in card and 'name="category_id"' not in card
            assert "so it keeps its name and category." in card
            assert f'href="/templates/{row.template_id}/rename"' in card
            assert "Rename all 2 in this row" in card


def test_a_row_on_another_account_then_takes_nothing(
    auth_client, seed_user, seed_periods_today,
):
    """A $16.00 on Credit union, renamed Water, which is on Checking until next payday.

    A purchase is on the account its item was on that day, so Checking would pay it.
    """
    water = make_expense_template(
        db.session, seed_user, name="Water", amount="60.00", category_key="Groceries",
    )
    union = create_account_of_type(
        seed_user, db.session, "Savings", "Credit union",
        observed_on=seed_periods_today[0].start_date,
    )
    moved_to(water, union, since=seed_periods_today[_NEXT].start_date)
    db.session.commit()
    here, later = (
        placed_one_off(
            seed_user, seed_periods_today[period], name=name, amount="16.00",
            account_id=union.id,
        )
        for period, name in ((_NOW, "Books"), (_NEXT, "Pens"))
    )

    said = _refused(auth_client, here, name="Water")
    _saved(auth_client, later, name="Water")

    assert (
        "In that paycheck Water is on Checking, so nothing can be added to it on "
        "Credit union. Use another name."
    ) in said
    assert (later.template_id, later.account_id) == (water.id, union.id)


class TestSpendingMoney:
    """One open amount set aside a paycheck, whatever is renamed into it."""

    @staticmethod
    def _groceries(seed_user, period):
        """$600.00 set aside for Groceries in *period*, still open."""
        item = make_expense_template(
            db.session, seed_user, name="Weekly shop", amount="600.00",
            category_key="Groceries", is_envelope=True,
        )
        row = generate_row_of(item, period)
        db.session.commit()
        return row

    def test_an_unpaid_one_is_refused_beside_an_open_amount(
        self, auth_client, seed_user, seed_periods_today,
    ):
        """A $16.00 still to pay would hold back $16.00 more than is left."""
        self._groceries(seed_user, seed_periods_today[_NEXT])
        _paid, here, _later = _amazon(seed_user, seed_periods_today)

        said = _refused(auth_client, here, name="Weekly shop")

        assert "That paycheck already has money set aside for Weekly shop." in said
        assert "use another name" in said

    def test_a_paid_one_sits_beside_it(self, auth_client, seed_user, seed_periods_today):
        """The $20.00 paid is in the same paycheck as the $600.00, and no balance moves."""
        shop = self._groceries(seed_user, seed_periods_today[_NOW])
        paid, _here, _later = _amazon(seed_user, seed_periods_today)
        balances = every_balance(seed_user, seed_periods_today)

        _saved(auth_client, paid, name="Weekly shop")

        assert _rows_of(shop.template) == {shop.id, paid.id}
        assert every_balance(seed_user, seed_periods_today) == balances

    def test_one_holding_purchases_is_refused_by_a_bills_row(
        self, auth_client, seed_user, seed_periods_today,
    ):
        """A bill is one payment, so money spent from an amount set aside has no place in it."""
        placed_one_off(seed_user, seed_periods_today[_NEXT], name="Books")
        row = placed_one_off(
            seed_user, seed_periods_today[_NOW], name="Trip", amount="80.00", is_envelope=True,
        )
        spend_on_payday(row, "12.00")

        said = _refused(auth_client, row, name="Books")

        assert "and Books is a bill there, which holds none. Use another name." in said


class TestOnACard:
    """A card counts a bill from its date and money set aside never (step#6530)."""

    @pytest.fixture(name="card")
    def _card(self, seed_user, seed_periods_today):
        """A credit card whose books opened on the first paycheck."""
        card = create_account_of_type(
            seed_user, db.session, "Credit Card", "Visa",
            observed_on=seed_periods_today[0].start_date,
        )
        db.session.commit()
        return card

    def test_money_set_aside_that_becomes_a_bill_is_bought_today(
        self, auth_client, seed_user, seed_periods_today, card,
    ):
        """Trip, $80.00 dated this payday, renamed into Books' row of bills.

        No card counted it until now, so a day already passed is today (ruling#2965):
        left on its day, a true-up made since would hold it and nobody would pay it.
        """
        now = seed_periods_today[_NOW]
        placed_one_off(seed_user, seed_periods_today[_NEXT], name="Books", account_id=card.id)
        trip = placed_one_off(
            seed_user, now, name="Trip", amount="80.00", is_envelope=True,
            account_id=card.id, due_date=now.start_date,
        )
        assert trip.on_card_from is None

        _saved(auth_client, trip, name="Books")

        assert (trip.due_date, trip.on_card_from) == (display_today(), display_today())
        assert resolved_amount(trip) == Decimal("80.00")

    def test_a_bill_that_becomes_money_set_aside_is_on_no_card_from_a_day(
        self, auth_client, seed_user, seed_periods_today, card,
    ):
        """And it keeps the day it was given."""
        now, day = seed_periods_today[_NOW], derived_span(seed_periods_today[_NOW]).end_date
        placed_one_off(
            seed_user, seed_periods_today[_NEXT], name="Trip", is_envelope=True,
            account_id=card.id,
        )
        books = placed_one_off(
            seed_user, now, name="Books", account_id=card.id, due_date=day,
        )
        state_dates(books, PlacedDates(day, display_today()))
        db.session.commit()

        _saved(auth_client, books, name="Trip")

        assert (books.due_date, books.on_card_from) == (day, None)
        assert books.tracks_purchases is True


class TestAPurchaseInARepeatingRow:
    """Its window has the two boxes, as a one-time item's has (a Decision on step#6532)."""

    def test_it_can_be_taken_out(self, auth_client, seed_user, seed_periods_today):
        """A $25.00 fee put in Water's row by mistake is renamed, and Water keeps its bill."""
        water = make_expense_template(
            db.session, seed_user, name="Water", amount="60.00", category_key="Groceries",
        )
        bill = generate_row_of(water, seed_periods_today[_NEXT])
        fee = _another(seed_user, bill, seed_periods_today[_NEXT], "25.00")
        assert 'name="name"' in row_card(auth_client, fee)
        assert 'name="name"' not in row_card(auth_client, bill)

        _saved(auth_client, fee, name="Water fee")

        assert _rows_of(water) == {bill.id}
        assert _rows_of(*_items("Water fee")) == {fee.id}
        assert (fee.name, bill.name) == ("Water fee", "Water")

    def test_its_window_offers_no_page_for_the_whole_row(
        self, auth_client, seed_user, seed_periods_today,
    ):
        """An item that repeats is renamed on its own page."""
        water = make_expense_template(
            db.session, seed_user, name="Water", amount="60.00", category_key="Groceries",
        )
        bill = generate_row_of(water, seed_periods_today[_NEXT])
        fee = _another(seed_user, bill, seed_periods_today[_NEXT], "25.00")

        assert "/rename" not in row_card(auth_client, fee)


class TestWhatTheWindowSays:
    """That a name typed changes one purchase, where there is more than one."""

    def test_it_says_so_and_links_to_the_whole_row(
        self, auth_client, seed_user, seed_periods_today,
    ):
        """Three in the row: this one alone, or all three on a page of their own."""
        rows = _amazon(seed_user, seed_periods_today)

        card = row_card(auth_client, rows[1])

        assert "This changes this one alone." in card
        assert f'href="/templates/{rows[1].template_id}/rename">Rename all 3 in this row' in card

    def test_an_only_purchase_says_nothing(self, auth_client, seed_user, seed_periods_today):
        """There is no other for it to leave alone."""
        row = placed_one_off(seed_user, seed_periods_today[_NOW])

        card = row_card(auth_client, row)

        assert "This changes this one alone." not in card
        assert "/rename" not in card
