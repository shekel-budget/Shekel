"""What an amount added to a row by hand does in one paycheck, and which rows take one.

step#6532, :mod:`app.services.adding_to_a_row`.  "the $40 would fit inside the $600 almost all
the time.  I don't need it to ask" (ruling#8002); the cases are the card's Decisions on it.

The paycheck is ``seed_periods_today``'s one holding today, and every amount is worked by hand.
"""

from datetime import timedelta
from decimal import Decimal

import pytest

from app.enums import StatusEnum
from app.exceptions import ValidationError
from app.extensions import db
from app.services.adding_to_a_row import boxes_that_take_one, rows_he_has, what_adding_does
from app.services.balance_at import BalanceContext
from app.services.grid_box import BoxKey
from app.services.grid_view_service import build_row_keys
from app.services.pay_calendar import calendar_for
from app.services.transfer_legs import leg_of
from app.utils.dates import display_today
from tests._cards import add_savings
from tests._empty import EMPTY_LIST
from tests._events import bought, paid
from tests._recurring_items import moved_to
from tests._salary_profiles import job_and_its_paycheck
from tests._test_helpers import (
    add_txn,
    create_transfer,
    generate_row_of,
    make_expense_template,
)
from tests._unplanned import set_aside

#: ``seed_periods_today``'s paycheck holding today.
_NOW = 4


@pytest.fixture(name="plan")
def _plan(seed_user, seed_periods_today):
    """Return what plans an amount of a name in today's paycheck, or *ahead* paychecks on."""
    def made(name, amount, *, ahead=0, **said):
        return add_txn(
            db.session, seed_user, seed_periods_today[_NOW + ahead], name, amount,
            **{"category_key": "Groceries", **said},
        )
    return made


@pytest.fixture(name="adding")
def _adding(seed_user, seed_periods_today):
    """Return what an amount added to an item does in today's paycheck, or *ahead* on."""
    def asked(item, *, ahead=0):
        ctx = BalanceContext.build(seed_user["user"].id, as_of=display_today())
        return what_adding_does(
            item, ctx.calendar().period_by_id(seed_periods_today[_NOW + ahead].id), ctx,
        )
    return asked


def _payday(row):
    """The first day of the paycheck *row* is in, which has come."""
    return calendar_for(row.user_id).period_by_id(row.pay_period_id).start_date


def _closed_on(row, *amounts):
    """Record *amounts* as *row*'s purchases, and close it."""
    for amount in amounts:
        bought(row, Decimal(amount), _payday(row))
    paid(row)
    return row


class TestMoneySetAside:
    """An amount added to spending money."""

    def test_it_comes_out_of_what_is_set_aside(self, plan, adding, seed_user):
        """$264.00 of $600.00 is spent, so $336.00 is left for it."""
        groceries = plan("Groceries", "600.00", is_envelope=True)
        bought(groceries, Decimal("264.00"), _payday(groceries))

        does = adding(groceries.template)

        assert does.bought_from is groceries
        assert (does.money.planned, does.money.spent, does.money.left) == (
            Decimal("600.00"), Decimal("264.00"), Decimal("336.00"),
        )
        assert (does.is_set_aside, does.is_closed) == (True, False)
        assert does.account is seed_user["account"]

    def test_in_a_paycheck_holding_none_it_is_set_aside(self, plan, adding):
        """Groceries is planned a paycheck on, and nothing of it is in today's."""
        later = plan("Groceries", "600.00", ahead=1, is_envelope=True)

        does = adding(later.template)

        assert (does.bought_from, does.there) == (None, None)
        assert does.is_set_aside
        assert adding(later.template, ahead=1).bought_from is later

    def test_of_two_the_one_with_the_most_left_takes_it(self, plan, adding):
        """$600.00 with $10.00 left, and $50.00 untouched: the $50.00 (a Decision)."""
        nearly_spent = plan("Groceries", "600.00", is_envelope=True)
        untouched = plan("Groceries", "50.00", is_envelope=True)
        bought(nearly_spent, Decimal("590.00"), _payday(nearly_spent))

        assert adding(untouched.template).bought_from is untouched

    def test_of_two_with_as_much_left_the_one_due_first_does(self, plan, adding):
        """Added in the other order, so that neither its id nor its place says it."""
        later, sooner = (
            plan(
                "Groceries", "50.00", is_envelope=True,
                due_date=display_today() + timedelta(days=days),
            )
            for days in (1, 0)
        )

        assert adding(later.template).bought_from is sooner

    def test_an_open_one_takes_it_before_a_closed_one(self, plan, adding):
        """Though the closed one came first, and $0.00 is left of the open one."""
        closed = _closed_on(plan("Groceries", "600.00", is_envelope=True), "500.00")
        still_open = plan("Groceries", "40.00", is_envelope=True)
        bought(still_open, Decimal("45.00"), _payday(still_open))

        does = adding(closed.template)

        assert does.bought_from is still_open
        assert does.money.over == Decimal("5.00")

    def test_a_closed_one_takes_it_and_the_whole_box_is_told(self, plan, adding):
        """Boots closed at $69.27 typed, and $10.82 came back: the box says $58.45.

        The refund's plan takes it, since a purchase in the other would take the $69.27's place,
        and -$10.82 would be false of the paycheck.
        """
        typed = plan("Snow Boots", "69.27", is_envelope=True)
        paid(typed)
        refund = _closed_on(plan("Snow Boots", "0.00", is_envelope=True), "-10.82")

        does = adding(typed.template)

        assert does.bought_from is refund
        assert does.is_closed
        assert does.there == Decimal("58.45")  # 69.27 - 10.82

    def test_a_closed_one_is_told_at_what_was_spent(self, plan, adding):
        """$600.00 set aside and closed at $500.00: the $100.00 left is no part of it."""
        closed = _closed_on(plan("Groceries", "600.00", is_envelope=True), "500.00")

        assert adding(closed.template).there == Decimal("500.00")

    def test_one_closed_under_an_old_category_is_another_row(self, plan, adding, seed_user):
        """It stays in its old heading's row, so nothing is in the one he adds to."""
        closed = _closed_on(plan("Groceries", "600.00", is_envelope=True), "500.00")
        closed.category_id = seed_user["categories"]["Rent"].id

        does = adding(closed.template)

        assert (does.bought_from, does.there) == (None, None)

    def test_one_closed_at_a_typed_amount_keeps_it(self, plan, adding):
        """$69.27 typed as what the boots came to: an amount goes beside it (a Decision)."""
        typed = plan("Snow Boots", "69.27", is_envelope=True)
        paid(typed)

        does = adding(typed.template)

        assert does.bought_from is None
        assert does.is_set_aside
        assert does.there == Decimal("69.27")


class TestAnotherPaychecksMoney:
    """$40.00 of the next paycheck's $600.00 groceries, bought in this one (step#6537)."""

    @pytest.fixture(name="nexts")
    def _nexts(self, plan, seed_periods_today):
        """The next paycheck's groceries."""
        later = plan("Groceries", "600.00", ahead=1, is_envelope=True)
        bought(later, Decimal("40.00"), seed_periods_today[_NOW].start_date)
        return later

    def test_an_amount_comes_out_of_this_ones_own(self, plan, adding, nexts):
        """This one's $100.00 takes it, though the next one's has $560.00 left."""
        mine = plan("Groceries", "100.00", is_envelope=True)

        does = adding(mine.template)

        assert does.bought_from is mine
        assert (does.money.planned, does.money.left) == (Decimal("100.00"), Decimal("100.00"))
        assert does.there == Decimal("140.00")  # 40 bought + 100 set aside
        assert adding(mine.template, ahead=1).bought_from is nexts

    def test_what_is_set_aside_is_what_the_next_ones_cell_says(self, adding, nexts):
        """$600.00 - $40.00 = $560.00 planned there, and all of it left."""
        does = adding(nexts.template, ahead=1)

        assert (does.money.planned, does.money.spent, does.money.left, does.there) == (
            Decimal("560.00"), Decimal("0.00"), Decimal("560.00"), Decimal("560.00"),
        )

    def test_where_this_one_set_nothing_aside_the_amount_is(self, adding, nexts):
        """The $40.00 there is spent, and not closed: nothing was set aside there to close."""
        does = adding(nexts.template)

        assert (does.bought_from, does.is_set_aside, does.is_planned_there) == (None, True, False)
        assert does.there == Decimal("40.00")


class TestABillOrIncome:
    """An amount added to a row that sets nothing aside is one more of it."""

    def test_it_goes_beside_what_is_there(self, plan, adding):
        """$80.00 still to pay and $12.50 paid at $13.00: $93.00."""
        bill = plan("Oil change", "80.00")
        paid(plan("Oil change", "12.50"), amount=Decimal("13.00"))

        does = adding(bill.template)

        assert (does.bought_from, does.money, does.is_set_aside) == (None, None, False)
        assert does.there == Decimal("93.00")

    def test_a_cancelled_or_a_deleted_one_is_not_there(self, plan, adding):
        """Neither counts for anything, so nothing of the row is in the paycheck."""
        gone = plan("Oil change", "80.00", status_enum=StatusEnum.CANCELLED)
        plan("Oil change", "12.50", is_deleted=True)

        assert adding(gone.template).there is None

    def test_income(self, plan, adding):
        """A second sale beside the first."""
        sold = plan("Yard sale", "45.00", is_income=True)

        does = adding(sold.template)

        assert (does.bought_from, does.is_set_aside) == (None, False)
        assert does.there == Decimal("45.00")

    def test_it_is_planned_on_the_account_the_item_is_on_then(
        self, seed_user, seed_periods_today, adding,
    ):
        """On checking now and on savings from the next payday."""
        item = make_expense_template(
            db.session, seed_user, name="Water", category_key="Groceries",
        )
        savings = add_savings(seed_user)
        moved_to(item, savings, since=seed_periods_today[_NOW + 1].start_date)

        assert adding(item).account is seed_user["account"]
        assert adding(item, ahead=1).account is savings


def _one_it_runs(which, seed_user, period):
    """An item whose rows Shekel makes itself."""
    if which == "the paycheck":
        return job_and_its_paycheck(seed_user)[1]
    item, _rows = set_aside(seed_user, period)
    return item


_IT_RUNS = pytest.mark.parametrize(("which", "says"), [
    ("the paycheck", "Paycheck is your paycheck, so nothing else can go in that row."),
    ("Unplanned", (
        "Unplanned is the money set aside for one-time expenses, so nothing else can go in "
        "that row."
    )),
])


class TestWhichRowsTakeOne:
    """The rows a typed name could mean, and the empty boxes a press adds to."""

    @_IT_RUNS
    def test_none_of_shekels_own_does(
        self, seed_user, seed_periods_today, adding, which, says,
    ):
        """Refused where it is asked for, left out of the list, and its empty boxes are blank."""
        item = _one_it_runs(which, seed_user, seed_periods_today[_NOW])
        row = generate_row_of(item, seed_periods_today[_NOW + 1])

        with pytest.raises(ValidationError) as refused:
            adding(item)
        assert str(refused.value).startswith(says)
        assert self._named(seed_user, item.name) == EMPTY_LIST
        assert not self._boxes(seed_user, seed_periods_today, row)

    @staticmethod
    def _named(seed_user, name, *, whole=False, account_ids=None):
        """The names of the rows *name* could mean, in the order they are listed."""
        return [
            item.name for item in rows_he_has(
                seed_user["user"].id, account_ids or {seed_user["account"].id}, name,
                whole=whole,
            )
        ]

    @staticmethod
    def _boxes(seed_user, periods, *rows, account_ids=None):
        """Which boxes of *rows* take an amount, in today's paycheck and the one after."""
        keys = [
            key for is_income in (True, False)
            for key in build_row_keys(rows, list(seed_user["categories"].values()), is_income)
        ]
        calendar = calendar_for(seed_user["user"].id)
        return boxes_that_take_one(
            keys,
            [calendar.period_by_id(period.id) for period in periods[_NOW:_NOW + 2]],
            account_ids or {seed_user["account"].id},
        )

    def test_those_beginning_with_what_is_typed_come_first(self, plan, seed_user):
        """Then those holding it, each in the alphabet's order, in whatever letters it is."""
        for name in ("Knox's Christmas", "Christmas Lights", "Christmas", "Rent"):
            plan(name, "10.00")

        assert self._named(seed_user, " CHRIST ") == [
            "Christmas", "Christmas Lights", "Knox's Christmas",
        ]
        assert self._named(seed_user, "christmas", whole=True) == ["Christmas"]

    @pytest.mark.parametrize("typed", ["", "   ", "%", "_"])
    def test_nothing_typed_or_a_sign_of_the_databases_own_finds_none(
        self, plan, seed_user, typed,
    ):
        """A blank box lists no row, and a percent sign is a letter like any other."""
        plan("Rent", "10.00")

        assert self._named(seed_user, typed) == EMPTY_LIST

    def test_one_in_each_category_is_listed(self, plan, seed_user):
        """Two rows called Amazon: he is asked which."""
        plan("Amazon", "10.00")
        plan("Amazon", "10.00", category_key="Rent")

        assert self._named(seed_user, "amazon", whole=True) == ["Amazon", "Amazon"]

    def test_money_out_is_listed_before_money_in(self, plan, seed_user):
        """A deposit called Yard Sale, and the row of what was bought at one, made after it."""
        came_in = plan("Yard Sale", "5.00", is_income=True).template
        went_out = plan("Yard Sale", "20.00").template

        for whole in (True, False):
            listed = rows_he_has(
                seed_user["user"].id, {seed_user["account"].id}, "yard sale", whole=whole,
            )
            assert listed == [went_out, came_in]

    def test_an_archived_one_is_listed(self, plan, seed_user):
        """What is added under its name goes in its row (ruling#6571)."""
        plan("Camp", "10.00").template.archived_on = display_today()
        db.session.flush()

        assert self._named(seed_user, "camp") == ["Camp"]

    def test_only_those_on_the_pages_accounts_are(self, plan, seed_user, seed_second_user):
        """One on savings is not on checking's page, and another owner's is on none of his."""
        savings = add_savings(seed_user)
        plan("Camp", "10.00", account=savings)

        assert self._named(seed_user, "camp") == EMPTY_LIST
        assert self._named(seed_user, "camp", account_ids={savings.id}) == ["Camp"]
        assert self._named(seed_second_user, "camp", account_ids={savings.id}) == EMPTY_LIST

    def test_a_press_on_a_bills_empty_box_adds_to_it(self, plan, seed_user, seed_periods_today):
        """In each paycheck the page shows."""
        bill = plan("Oil change", "80.00")

        boxes = self._boxes(seed_user, seed_periods_today, bill)

        (row,) = {box.row for box in boxes}
        assert row.item_id == bill.template_id
        assert boxes == {
            BoxKey(row, period.id) for period in seed_periods_today[_NOW:_NOW + 2]
        }

    def test_a_transfers_takes_none(self, seed_user, seed_periods_today):
        """Its money is a transfer's, which no amount typed there would be."""
        checking = seed_user["account"]
        sent = create_transfer(
            seed_user, checking, add_savings(seed_user), seed_periods_today[_NOW],
            Decimal("25.00"),
        )

        assert not self._boxes(seed_user, seed_periods_today, leg_of(sent, checking.id))

    def test_nor_one_under_a_category_its_item_has_left(
        self, plan, seed_user, seed_periods_today,
    ):
        """What is added would show in the row of the category it is under now."""
        kept = plan("Phone", "30.00")
        kept.category_id = seed_user["categories"]["Rent"].id

        assert not self._boxes(seed_user, seed_periods_today, kept)

    def test_nor_one_in_a_paycheck_its_item_is_on_another_account_in(
        self, seed_user, seed_periods_today,
    ):
        """On savings from the next payday: what is added there is not on checking's page."""
        item = make_expense_template(
            db.session, seed_user, name="Water", category_key="Groceries",
        )
        row = generate_row_of(item, seed_periods_today[_NOW])
        moved_to(item, add_savings(seed_user), since=seed_periods_today[_NOW + 1].start_date)

        boxes = self._boxes(seed_user, seed_periods_today, row)

        assert [box.period_id for box in boxes] == [seed_periods_today[_NOW].id]
