"""What one row of the grid holds in one paycheck, and what it comes to (step#6532).

Purchases of one name are one row, and the ones in one paycheck are one box with their total
(ruling#7985).  Every total is worked by hand, and stands for what the paycheck's own balance
has taken out.
"""

from datetime import date
from decimal import Decimal

import pytest

from app.enums import StatusEnum
from app.extensions import db
from app.services import transaction_service
from app.services.balance_at import BalanceContext
from app.services.cash_ledger import money_by_key
from app.services.grid_box import BoxKey, boxes_by_cell, grid_boxes, sums_by_box, sums_of
from app.services.grid_view_service import GridRow, row_of
from app.services.hand_paid_bills import HandPaid, HandPaidMark
from app.services.transfer_legs import leg_of
from tests._cards import add_card, add_savings
from tests._empty import EMPTY_DICT, EMPTY_LIST
from tests._events import bought, paid
from tests._test_helpers import add_txn, create_transfer, parts_of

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


@pytest.fixture(name="now")
def _now(seed_periods_today):
    """The paycheck holding today."""
    return seed_periods_today[_NOW]


def _money(plans):
    """What each of *plans* was to cost and what was used of it, off a fresh basis."""
    return money_by_key(plans, BalanceContext.build(plans[0].user_id).amounts())


def _the_box(*plans):
    """The one box *plans* fill."""
    (box,) = grid_boxes(parts_of(*plans))
    return box


def _sums(*plans, marks=None):
    """What the one box of *plans* comes to."""
    return sums_of(_the_box(*plans), _money(plans), marks or {})


def _came_back(row, amount, day):
    """Record *amount* back on *row*, which was planned at nothing, and close it."""
    bought(row, -Decimal(amount), day)
    paid(row)
    return row


def _held(*plans):
    """The ids in each box *plans* fill, in order."""
    return [[part.item.id for part in box.parts] for box in grid_boxes(parts_of(*plans))]


class TestWhatIsInABox:
    """One row, one paycheck."""

    def test_purchases_of_one_name_in_one_paycheck_share_it(self, plan):
        """Two pairs of boots now and one a paycheck on: a box of two, and a box of one."""
        first, second = plan("Snow Boots", "30.00"), plan("Snow Boots", "12.50")
        later = plan("Snow Boots", "45.00", ahead=1)

        assert _held(first, later, second) == [[first.id, second.id], [later.id]]

    def test_the_row_is_its_item_under_the_category_it_was_filed_in(self, plan, seed_user):
        """One paid under an old category stays in that heading's row, whatever its item says."""
        kept, moved = plan("Phone", "30.00"), plan("Phone", "12.50", ahead=1)
        rent, groceries = (seed_user["categories"][key].id for key in ("Rent", "Groceries"))
        kept.category_id = rent

        assert kept.template_id == moved.template_id
        assert [row_of(one) for one in (kept, moved)] == [
            GridRow(False, rent, kept.template_id, None),
            GridRow(False, groceries, kept.template_id, None),
        ]
        assert _held(kept, moved) == [[kept.id], [moved.id]]

    def test_a_deleted_one_is_in_none(self, plan):
        """Nothing is drawn of it, even where it was all its row held."""
        assert _held(plan("Snow Boots", "30.00", is_deleted=True)) == EMPTY_LIST

    def test_a_cancelled_one_comes_after_those_that_count(self, plan):
        """It adds no count and no total, and a press lists it, where its cancel is undone."""
        cancelled = plan("Snow Boots", "30.00", status_enum=StatusEnum.CANCELLED)
        live = plan("Snow Boots", "12.50")

        box = _the_box(cancelled, live)

        assert [part.item.id for part in box.parts] == [live.id, cancelled.id]
        assert box.lead.item is live
        assert (box.has_a_total, box.lists_what_is_in_it) == (False, True)

    def test_one_alone_is_drawn_as_itself(self, plan):
        """No total and no list: the cell it always had."""
        box = _the_box(plan("Snow Boots", "30.00"))

        assert (box.has_a_total, box.lists_what_is_in_it) == (False, False)

    def test_two_transfers_of_one_name_are_a_box_each(self, seed_user, now):
        """$25.00 and $40.00 to Savings: each is pressed by itself, in the one cell."""
        checking = seed_user["account"]
        savings = add_savings(seed_user)
        sides = [
            leg_of(
                create_transfer(seed_user, checking, savings, now, Decimal(amount)), checking.id,
            )
            for amount in ("25.00", "40.00")
        ]

        boxes = grid_boxes(parts_of(*sides))

        assert [[part.item for part in box.parts] for box in boxes] == [[side] for side in sides]
        assert boxes[0].key == boxes[1].key
        assert boxes_by_cell(boxes, {now.id}) == {boxes[0].key: boxes}

    def test_a_window_draws_only_its_own_paychecks(self, plan, now):
        """One a paycheck on is in no cell of a page that shows this one alone."""
        here, later = plan("Snow Boots", "30.00"), plan("Snow Boots", "45.00", ahead=1)

        drawn = boxes_by_cell(grid_boxes(parts_of(here, later)), {now.id})

        assert list(drawn) == [BoxKey(row_of(here), now.id)]


class TestWhatItComesTo:
    """What was paid or spent, and what is still to be."""

    def test_two_bills_as_each_is_paid(self, plan):
        """$30.00 and $12.50: $42.50 whatever is paid, and finished with the second."""
        first, second = plan("Snow Boots", "30.00"), plan("Snow Boots", "12.50")
        said = []
        for press in (None, first, second):
            if press is not None:
                paid(press)
            sums = _sums(first, second)
            assert (sums.total, sums.count) == (Decimal("42.50"), 2)
            said.append((sums.paid, sums.left, sums.finished, sums.is_part_paid, sums.is_finished))

        assert said == [
            (Decimal("0.00"), Decimal("42.50"), 0, False, False),
            (Decimal("30.00"), Decimal("12.50"), 1, True, False),
            (Decimal("42.50"), Decimal("0.00"), 2, False, True),
        ]

    def test_open_spending_money_counts_as_what_was_set_aside(self, plan, now):
        """$600.00 with $200.00 spent, and a finished $40.00: 200 + 400 + 40 = $640.00.

        The $400.00 is money the paycheck still holds back.  It waits for nobody to mark it
        paid, so the box is two things and not one of two.
        """
        open_one = plan("Spending Money", "600.00", is_envelope=True)
        bought(open_one, Decimal("200.00"), now.start_date)
        sums = _sums(open_one, plan("Spending Money", "40.00", status_enum=StatusEnum.DONE))

        assert (sums.paid, sums.left, sums.total) == (
            Decimal("240.00"), Decimal("400.00"), Decimal("640.00"),
        )
        assert (sums.finished, sums.count, sums.is_part_paid) == (1, 2, False)

    def test_spending_money_gone_past_holds_nothing_back(self, plan, now):
        """$50.00 set aside and $65.00 spent, beside $10.00: 65 + 10 = $75.00."""
        open_one = plan("Spending Money", "50.00", is_envelope=True)
        bought(open_one, Decimal("65.00"), now.start_date)

        sums = _sums(open_one, plan("Spending Money", "10.00"))

        assert (sums.paid, sums.left, sums.total) == (
            Decimal("65.00"), Decimal("10.00"), Decimal("75.00"),
        )

    def test_a_refund_lowers_it(self, plan, now):
        """$40.00 and $12.35 bought, $10.00 back: $42.35, of three things."""
        sums = _sums(
            plan("Camping Gear", "40.00", status_enum=StatusEnum.DONE, is_envelope=True),
            plan("Camping Gear", "12.35", status_enum=StatusEnum.DONE, is_envelope=True),
            _came_back(
                plan("Camping Gear", "0.00", is_envelope=True), "10.00", now.start_date,
            ),
        )

        assert (sums.total, sums.count, sums.is_finished) == (Decimal("42.35"), 3, True)

    def test_a_cancelled_one_counts_for_nothing(self, plan):
        """$30.00 and $12.50 beside a cancelled $99.00: $42.50, of two."""
        sums = _sums(
            plan("Snow Boots", "99.00", status_enum=StatusEnum.CANCELLED),
            plan("Snow Boots", "30.00"), plan("Snow Boots", "12.50"),
        )

        assert (sums.total, sums.count) == (Decimal("42.50"), 2)

    def test_with_every_one_cancelled(self, plan):
        """Nothing, of none, and never finished: nobody paid it."""
        sums = _sums(*(
            plan("Snow Boots", amount, status_enum=StatusEnum.CANCELLED)
            for amount in ("30.00", "12.50")
        ))

        assert (sums.total, sums.count, sums.is_finished, sums.on_card) == (
            Decimal("0.00"), 0, False, False,
        )

    def test_it_is_on_a_card_when_all_of_it_is(self, plan, seed_user):
        """One of two bills put on the Visa is not the box's; both are."""
        card = add_card(seed_user)
        first, second = plan("Snow Boots", "30.00"), plan("Snow Boots", "12.50")
        drawn = []
        for bill in (first, second):
            transaction_service.mark_as_credit(bill, card_account_id=card.id)
            drawn.append(_sums(first, second).on_card)

        assert drawn == [False, True]


def test_a_plan_in_two_paychecks_is_in_a_box_of_each(plan, now):
    """$40.00 of the next paycheck's $100.00 groceries is bought in this one, beside its $600.00.

    This one: 40 bought and 600 still set aside = $640.00, two things, one of them finished, each
    as it was planned here ($40.00 of $40.00).  The next: 100 - 40 = $60.00, alone.
    """
    mine = plan("Groceries", "600.00", is_envelope=True)
    nexts = plan("Groceries", "100.00", ahead=1, is_envelope=True)
    bought(nexts, Decimal("40.00"), now.start_date)

    boxes = {box.paycheck.period_id: box for box in grid_boxes(parts_of(mine, nexts))}
    money = _money([mine, nexts])
    this_one, the_next = (
        sums_of(boxes[period_id], money, {}) for period_id in (now.id, nexts.pay_period_id)
    )

    assert (this_one.paid, this_one.left, this_one.total) == (
        Decimal("40.00"), Decimal("600.00"), Decimal("640.00"),
    )
    assert (this_one.count, this_one.finished, this_one.planned) == (2, 1, None)
    assert (the_next.count, the_next.total) == (1, Decimal("60.00"))
    assert [boxes[sums.box.paycheck.period_id].is_divided for sums in (this_one, the_next)] == [
        True, True,
    ]
    assert not _the_box(mine).is_divided


class TestWhatWasPlanned:
    """Said only where something its owner planned came to another amount."""

    @pytest.mark.parametrize("plans, planned", [
        # Planned $50.00 and paid $30.00, and a $20.00 charge nobody planned: 50 + 0 = $50.00.
        ((("50.00", "30.00"), ("0.00", "20.00")), "50.00"),
        # Planned $50.00 and paid $45.00, and $10.00 as planned: 50 + 10 = $60.00.
        ((("50.00", "45.00"), ("10.00", None)), "60.00"),
        ((("50.00", None), ("10.00", None)), None),
        ((("0.00", "20.00"), ("0.00", "5.00")), None),
    ])
    def test_of_what_was_paid(self, plan, plans, planned):
        """Each of *plans* is what it was planned at and what was paid, ``None`` for just that."""
        bills = []
        for amount, moved in plans:
            bills.append(plan("Streaming", amount))
            paid(bills[-1], amount=None if moved is None else Decimal(moved))

        assert _sums(*bills).planned == (None if planned is None else Decimal(planned))

    def test_of_a_refund_nobody_planned(self, plan, now):
        """$40.00 as planned and $10.00 back: no plan missed, and none is spoken of."""
        sums = _sums(
            plan("Camping Gear", "40.00", status_enum=StatusEnum.DONE, is_envelope=True),
            _came_back(plan("Camping Gear", "0.00", is_envelope=True), "10.00", now.start_date),
        )

        assert (sums.total, sums.planned) == (Decimal("30.00"), None)

    def test_of_what_is_still_to_pay(self, plan):
        """An unpaid bill comes to what it is planned at, so nothing more is said."""
        assert _sums(plan("Snow Boots", "30.00"), plan("Snow Boots", "12.50")).planned is None

    def test_of_spending_money_gone_past(self, plan, now):
        """$50.00 set aside and $65.00 spent, beside $10.00: 50 + 10 = $60.00 was planned."""
        open_one = plan("Spending Money", "50.00", is_envelope=True)
        bought(open_one, Decimal("65.00"), now.start_date)

        assert _sums(open_one, plan("Spending Money", "10.00")).planned == Decimal("60.00")


class TestWhatLightsIt:
    """The most pressing of the bills in it that its owner pays by hand."""

    _LATE = HandPaidMark(HandPaid.LATE, date(2026, 1, 9), 5)
    _LATER = HandPaidMark(HandPaid.LATE, date(2026, 1, 12), 2)
    _TO_PAY = HandPaidMark(HandPaid.TO_PAY, date(2026, 1, 2))
    _SENT = HandPaidMark(HandPaid.SENT, date(2026, 1, 13), 1)
    _AHEAD = HandPaidMark(HandPaid.AHEAD, date(2026, 2, 1))

    @pytest.mark.parametrize("first, second, lit", [
        (_TO_PAY, _LATE, _LATE),
        (_LATER, _LATE, _LATE),
        (_SENT, _TO_PAY, _TO_PAY),
        (_AHEAD, _SENT, _SENT),
        (None, _AHEAD, _AHEAD),
        (None, None, None),
    ])
    def test_of_two(self, plan, first, second, lit):
        """Late before to pay, to pay before sent, sent before ahead, and the longest late."""
        bills = plan("Phone", "30.00"), plan("Phone", "12.50")
        marks = {
            part.key: mark for part, mark in zip(parts_of(*bills), (first, second), strict=True)
            if mark is not None
        }

        assert _sums(*bills, marks=marks).mark == lit

    def test_a_cancelled_ones_mark_lights_nothing(self, plan):
        """What nobody will pay is not to pay."""
        live = plan("Phone", "30.00")
        cancelled = plan("Phone", "12.50", status_enum=StatusEnum.CANCELLED)
        (_, gone) = parts_of(live, cancelled)

        assert _sums(live, cancelled, marks={gone.key: self._LATE}).mark is None


def test_only_a_box_with_a_total_has_sums_on_a_page(plan):
    """One live plan is drawn as itself, a cancelled one beside it or not."""
    bills = [
        plan("Snow Boots", "30.00"), plan("Snow Boots", "12.50"), plan("Phone", "50.00"),
        plan("Phone", "20.00", status_enum=StatusEnum.CANCELLED), plan("Water", "61.00"),
    ]
    boxes = grid_boxes(parts_of(*bills))

    sums = sums_by_box(boxes, _money(bills), {})

    assert {key.row: said.total for key, said in sums.items()} == {
        row_of(bills[0]): Decimal("42.50"),
    }
    assert sums_by_box([box for box in boxes if not box.has_a_total], {}, {}) == EMPTY_DICT
