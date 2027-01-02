"""What the list of a box says of each thing in it (ruling#7985, step#6532).

His three purchases under one name are told apart by their day, their amount, the account and the
store.  A list's lines come to the total above them, by hand in each case.
"""

from datetime import date, timedelta
from decimal import Decimal

import pytest

from app.enums import StatusEnum
from app.extensions import db
from app.services import transaction_service
from app.services.balance_at import BalanceContext
from app.services.box_lines import lines_of
from app.services.cash_ledger import money_by_key
from app.services.grid_box import grid_boxes, sums_of
from app.services.hand_paid_bills import HandPaid, HandPaidMark
from app.services.movement_account import owner_accounts
from tests._cards import add_card, add_savings
from tests._events import bought, matched, paid, paid_in_part
from tests._statement_rows import a_bank_line, an_import
from tests._test_helpers import add_txn, parts_of

#: ``seed_periods_today``'s paycheck holding today.
_NOW = 4


@pytest.fixture(name="payday")
def _payday(seed_periods_today):
    """The first day of the paycheck holding today."""
    return seed_periods_today[_NOW].start_date


@pytest.fixture(name="plan")
def _plan(seed_user, seed_periods_today):
    """Return what plans an amount of a name in today's paycheck."""
    def made(name, amount, **said):
        return add_txn(
            db.session, seed_user, seed_periods_today[_NOW], name, amount,
            **{"category_key": "Groceries", **said},
        )
    return made


def _lines(*plans, marks=None, shows_the_bank=True):
    """What the list of the one box of *plans* draws, its amounts held to the box's total."""
    (box,) = grid_boxes(parts_of(*plans))
    user_id = plans[0].user_id
    money = money_by_key(plans, BalanceContext.build(user_id).amounts())
    lines = lines_of(
        box, money, marks or {}, owner_accounts(user_id), shows_the_bank=shows_the_bank,
    )
    assert sum(line.amount for line in lines) == sums_of(box, money, marks or {}).total
    return lines


def _ids(lines):
    """The plan of each line, in order."""
    return [line.part.item.id for line in lines]


def test_the_earliest_paid_is_first_and_the_cancelled_last(plan, payday):
    """Made in another order: paid on the third day, open, cancelled, paid on the first."""
    third, still_open, cancelled, first, also_open = (
        plan("Snow Boots", amount, **said) for amount, said in (
            ("30.00", {}), ("12.50", {}), ("99.00", {"status_enum": StatusEnum.CANCELLED}),
            ("8.00", {}), ("5.00", {}),
        )
    )
    paid(third, on=payday + timedelta(days=2))
    paid(first, on=payday)

    lines = _lines(third, still_open, cancelled, first, also_open)

    assert _ids(lines) == [one.id for one in (first, third, still_open, also_open, cancelled)]
    assert [line.day for line in lines] == [
        payday, payday + timedelta(days=2), None, None, None,
    ]


class TestWhatEachSays:
    """Its amount, its account, and what the bank or its owner called it."""

    def test_a_bill_part_paid(self, plan, payday):
        """$18.00 of $30.00 paid: the line is the $30.00 the total counts, with $12.00 left."""
        bill = plan("Snow Boots", "30.00")
        paid_in_part(bill, Decimal("18.00"), on=payday)

        (line,) = _lines(bill)

        assert (line.amount, line.part.spent, line.left) == (
            Decimal("30.00"), Decimal("18.00"), Decimal("12.00"),
        )
        assert (line.is_finished, line.day, line.can_be_paid) == (False, None, True)

    def test_a_cancelled_one(self, plan):
        """Nothing, whatever it was planned at, and no Paid."""
        (line,) = _lines(plan("Snow Boots", "99.00", status_enum=StatusEnum.CANCELLED))

        assert (line.amount, line.is_cancelled, line.can_be_paid) == (Decimal("0"), True, False)

    def test_the_account_the_money_moved_through(self, plan, seed_user):
        """One paid from savings, one on the Visa, and one still planned on checking."""
        from_savings, on_the_card, still_open = (
            plan("Snow Boots", amount) for amount in ("30.00", "12.50", "8.00")
        )
        paid(from_savings, account=add_savings(seed_user, "Rainy day"))
        transaction_service.mark_as_credit(
            on_the_card, card_account_id=add_card(seed_user, "Visa").id,
        )

        said = {
            line.part.item.id: line.accounts
            for line in _lines(from_savings, on_the_card, still_open)
        }

        assert said == {
            from_savings.id: ("Rainy day",), on_the_card.id: ("Visa",),
            still_open.id: (seed_user["account"].name,),
        }

    def test_the_store(self, plan, seed_user, payday):
        """The bank's own word where its line is matched, else what its owner typed.

        One with two purchases is two stores, so its line names neither; its window lists them.
        A bill paid by hand has no store at all.  A companion is shown no bank line of the
        owner's (rulings R-CC130, R-CC132), so theirs says what was typed there too.
        """
        by_the_bank, by_its_owner, of_two = (
            plan("Camping Gear", amount, is_envelope=True) for amount in ("40.00", "12.35", "9.00")
        )
        line = a_bank_line(
            seed_user, an_import(seed_user), amount="-40.00", posted_on=payday,
            description="POS DEBIT 0042 TRAIL SHOP", merchant="Trail Shop",
        )
        matched(line, bought(by_the_bank, Decimal("40.00"), payday, description="Tent"))
        bought(by_its_owner, Decimal("12.35"), payday, description="Stove")
        for amount in ("4.00", "5.00"):
            bought(of_two, Decimal(amount), payday, description=f"Rope {amount}")

        said = [
            {
                line.part.item.id: line.store for line in _lines(
                    by_the_bank, by_its_owner, of_two, shows_the_bank=to_its_owner,
                )
            } for to_its_owner in (True, False)
        ]

        assert said == [
            {by_the_bank.id: called, by_its_owner.id: "Stove", of_two.id: None}
            for called in ("Trail Shop", "Tent")
        ]

    def test_a_bill_paid_by_hand_names_no_store(self, plan):
        """What was recorded for it is the bill itself."""
        bill = plan("Snow Boots", "30.00")
        paid(bill)

        assert [line.store for line in _lines(bill)] == [None]

    def test_a_refund(self, plan, payday):
        """$10.00 back is a refund once it is closed, and money in below zero is not one."""
        back = plan("Camping Gear", "0.00", is_envelope=True)
        bought(back, Decimal("-10.00"), payday)
        before = _lines(back)
        paid(back)

        assert [(line.amount, line.is_refund) for line in (*before, *_lines(back))] == [
            # 0 - (-10) = $10.00 is left to spend while it is open, so it takes nothing.
            (Decimal("0.00"), False), (Decimal("-10.00"), True),
        ]


class TestWhatWasPaidInAnotherPaycheck:
    """A plan paid in two paychecks has a line in the list of each (step#6537)."""

    @pytest.fixture(name="lines")
    def _in_each(self, seed_periods_today):
        """Return what says ``(amount, day, finished, closed, can be paid)`` in each paycheck."""
        def told(row):
            money = money_by_key([row], BalanceContext.build(row.user_id).amounts())
            said = {}
            for box in grid_boxes(parts_of(row)):
                (line,) = lines_of(
                    box, money, {}, owner_accounts(row.user_id), shows_the_bank=True,
                )
                said[box.paycheck.period_id] = (
                    line.amount, line.day, line.is_finished, line.is_closed, line.can_be_paid,
                )
            return [said[seed_periods_today[at].id] for at in (_NOW - 1, _NOW)]
        return told

    def test_a_bill_part_paid_in_the_one_before(self, plan, lines, payday):
        """$18.00 of $30.00 the day before payday: paid there, with $12.00 to pay here."""
        bill = plan("Snow Boots", "30.00")
        paid_in_part(bill, Decimal("18.00"), on=payday - timedelta(days=1))

        assert lines(bill) == [
            (Decimal("18.00"), payday - timedelta(days=1), True, False, False),
            (Decimal("12.00"), None, False, False, True),
        ]

    def test_spending_money_says_closed_where_it_was_set_aside(self, plan, lines, payday):
        """$18.00 bought the day before payday and $5.00 on it, then closed two days later.

        What was bought in the paycheck before was spent there and never closed there.
        """
        money = plan("Spending Money", "30.00", is_envelope=True)
        for amount, day in (("18.00", payday - timedelta(days=1)), ("5.00", payday)):
            bought(money, Decimal(amount), day)
        paid(money, on=payday + timedelta(days=2))

        assert lines(money) == [
            (Decimal("18.00"), payday - timedelta(days=1), True, False, False),
            (Decimal("5.00"), payday + timedelta(days=2), True, True, False),
        ]


class TestWhichHaveAPaidButton:
    """A bill or a deposit nobody has marked yet."""

    def test_spending_money_is_closed_in_its_own_window(self, plan):
        """It asks there what becomes of the rest, so the list has no button for it."""
        assert [line.can_be_paid for line in _lines(
            plan("Spending Money", "600.00", is_envelope=True),
        )] == [False]

    def test_each_bill_until_it_is_paid(self, plan):
        """The paid one has none."""
        done, still_open = plan("Snow Boots", "30.00"), plan("Snow Boots", "12.50")
        paid(done)

        assert [(line.part.item.id, line.can_be_paid) for line in _lines(done, still_open)] == [
            (done.id, False), (still_open.id, True),
        ]

    def test_a_deposit_is_received(self, plan):
        """Money in is marked as a bill is."""
        assert [line.can_be_paid for line in _lines(
            plan("Odd jobs", "75.00", is_income=True, category_key="Salary"),
        )] == [True]


def test_a_line_carries_its_own_mark(plan):
    """A bill its owner pays by hand says how it stands on its own line, and no other."""
    late, other = plan("Phone", "30.00"), plan("Phone", "12.50")
    mark = HandPaidMark(HandPaid.LATE, date(2026, 1, 9), 5)

    lines = _lines(late, other, marks={parts_of(late)[0].key: mark})

    assert [line.mark for line in lines] == [mark, None]
