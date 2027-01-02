"""What a plan has in each paycheck (step#6533), the one value every screen draws.

The plans here are paid and bought from in the paycheck they were planned for, and wait there
while unpaid, so each is one part.  A case about two parts moves one of those rules a paycheck on
(:mod:`tests._another_paycheck`), or says where each purchase counts, and leaves the other.
"""

from datetime import timedelta
from decimal import Decimal

import pytest

from app import ref_cache
from app.enums import StatusEnum
from app.extensions import db
from app.models.transaction import Transaction
from app.services import transaction_service
from app.services.balance_at import BalanceContext
from app.services.money_moved import Share, recorded_load
from app.services.plan_parts import PartKey, plan_parts, planned_by_part
from app.services.planned_and_spent import PlannedAndSpent
from app.services.transfer_legs import preload_side_records, side_legs
from app.utils.dates import display_today
from tests._another_paycheck import (
    recorded_money_counts_one_paycheck_on,
    unpaid_items_wait_one_paycheck,
)
from tests._cards import add_savings
from tests._empty import EMPTY_LIST, EMPTY_TUPLE
from tests._events import bought, paid, paid_in_part, purchases_of
from tests._test_helpers import (
    capture_sql_statements,
    create_settled_transfer,
    create_transfer,
    generate_row_of,
    make_expense_template,
    money_of,
    parts_of,
)

#: ``seed_periods_today``'s paycheck holding today; its tenth and last is five after it.
_NOW = 4


def _bill(seed_user, period, *, name="Rent", amount="1200.00", is_envelope=False):
    """Return *period*'s row of a new repeating bill or envelope on checking."""
    return generate_row_of(
        make_expense_template(
            db.session, seed_user, amount=amount, name=name, is_envelope=is_envelope,
        ), period,
    )


@pytest.fixture(name="now")
def _now(seed_periods_today):
    """The paycheck holding today."""
    return seed_periods_today[_NOW]


@pytest.fixture(name="after")
def _after(seed_periods_today):
    """The one after it."""
    return seed_periods_today[_NOW + 1]


@pytest.fixture(name="groceries")
def _groceries(seed_user, now):
    """Today's paycheck's open $100.00 groceries, with $40.00 bought today."""
    envelope = _bill(seed_user, now, name="Groceries", amount="100.00", is_envelope=True)
    bought(envelope, Decimal("40.00"), display_today())
    db.session.commit()
    return envelope


def _where(parts):
    """Return each part as ``(period id, unpaid there, what was recorded there)``."""
    return [(part.paycheck.period_id, part.unpaid_here, part.spent) for part in parts]


class TestOnePart:
    """Every plan as it is today: one paycheck, whatever has become of it."""

    def test_an_open_envelope_is_there_with_what_was_bought(self, groceries, now):
        """$40.00 of $100.00 spent leaves $60.00, and nothing is said to be paid."""
        [part] = parts_of(groceries)

        assert _where([part]) == [(now.id, True, Decimal("40.00"))]
        assert part.key == PartKey(groceries.id, now.id)
        assert [purchase.amount for purchase in part.purchases] == [Decimal("-40.00")]
        assert part.settled is None
        assert part.against(money_of(groceries)) == PlannedAndSpent(
            planned=Decimal("100.00"), spent=Decimal("40.00"), taken=Decimal("0"),
        )
        assert part.against(money_of(groceries)).left == Decimal("60.00")

    def test_its_purchases_are_listed_by_the_day_each_was_made(
        self, seed_user, seed_periods_today,
    ):
        """The last paycheck's, entered out of order: the list has the oldest first."""
        before = seed_periods_today[_NOW - 1]
        envelope = _bill(seed_user, before, name="Groceries", is_envelope=True)
        for days_in, words in ((8, "Third"), (2, "First"), (5, "Second")):
            bought(
                envelope, Decimal("10.00"), before.start_date + timedelta(days=days_in),
                description=words,
            )
        db.session.commit()

        [part] = parts_of(envelope)

        assert [purchase.name for purchase in part.purchases] == ["First", "Second", "Third"]

    def test_a_bill_nobody_has_paid_holds_nothing(self, seed_user, now):
        """It is in its paycheck, with nothing recorded and no paid figure."""
        [part] = parts_of(_bill(seed_user, now))

        assert _where([part]) == [(now.id, True, Decimal("0"))]
        assert part.recorded == EMPTY_TUPLE
        assert part.settled is None

    def test_a_paid_bill_says_what_was_paid_and_lists_no_purchase(self, seed_user, now):
        """Rent of $1,200.00 paid at $1,250.00: that is its figure, and no purchase of it."""
        rent = _bill(seed_user, now)
        paid(rent, amount=Decimal("1250.00"))
        db.session.commit()

        [part] = parts_of(rent)

        assert _where([part]) == [(now.id, False, Decimal("1250.00"))]
        assert part.settled == Decimal("1250.00")
        assert part.purchases == EMPTY_LIST

    def test_one_closed_at_nothing_is_drawn_where_it_was_planned(self, seed_user, now):
        """An envelope closed with nothing bought is paid, at $0.00, and holds no record."""
        envelope = _bill(seed_user, now, name="Groceries", is_envelope=True)
        paid(envelope, amount=Decimal("0.00"))
        db.session.commit()

        [part] = parts_of(envelope)

        assert _where([part]) == [(now.id, False, Decimal("0"))]
        assert part.settled == Decimal("0")

    def test_a_cancelled_one_keeps_its_place_and_has_no_paid_figure(self, seed_user, now):
        """Its cell is where its owner undoes the cancel (ruling#6683)."""
        rent = _bill(seed_user, now)
        transaction_service.apply_requested_status(
            rent, ref_cache.status_id(StatusEnum.CANCELLED),
        )
        db.session.commit()

        [part] = parts_of(rent)

        assert _where([part]) == [(now.id, False, Decimal("0"))]
        assert part.settled is None

    def test_each_side_of_a_transfer_holds_its_own_payment(self, seed_user, now):
        """$250.00 to savings, paid: $250.00 on each side, a part each, never $500.00."""
        moved = create_settled_transfer(
            seed_user, seed_user["account"], add_savings(seed_user), now,
            amount=Decimal("250.00"),
        )
        db.session.commit()
        sides = side_legs(moved)

        parts = parts_of(*sides)

        assert [part.key for part in parts] == [
            PartKey(side.cell_key, now.id) for side in sides
        ]
        assert [(part.settled, len(part.recorded)) for part in parts] == [
            (Decimal("250.00"), 1), (Decimal("250.00"), 1),
        ]


def _counts_in(monkeypatch, where):
    """Have each purchase or payment of *where*, ``{its id: paycheck}``, count in that one."""
    def counted_in(share, calendar):
        return calendar.period_by_id(where[share.side.id].id)

    monkeypatch.setattr(Share, "counted_in", counted_in)


def _divided(plan):
    """Return ``{paycheck id: (planned, paid, left)}`` of *plan*, ``None`` paid where it waits."""
    parts, money = parts_of(plan), money_of(plan)
    planned = planned_by_part(parts, {plan.id: money})
    return {
        part.paycheck.period_id: (
            planned[part.key], part.settled, part.against(money).left,
        )
        for part in parts
    }


def _amounts(*said):
    """Return each of *said* as money, ``None`` as it is."""
    return tuple(None if one is None else Decimal(one) for one in said)


class TestTwoParts:
    """One rule moved a paycheck on, and the other left: a plan can be in two at once."""

    def test_what_was_bought_counts_elsewhere_than_the_envelope_waits(
        self, monkeypatch, seed_user, groceries, now, after,
    ):
        """The $40.00 counts in the next paycheck; the envelope is still in this one, and first."""
        recorded_money_counts_one_paycheck_on(monkeypatch, seed_user["user"].id)

        assert _where(parts_of(groceries)) == [
            (now.id, True, Decimal("0")), (after.id, False, Decimal("40.00")),
        ]

    def test_an_envelope_waits_and_what_was_bought_stays(
        self, monkeypatch, seed_user, groceries, now, after,
    ):
        """It waits in the next paycheck, and that part is first; its $40.00 is in this one."""
        unpaid_items_wait_one_paycheck(monkeypatch, seed_user["user"].id)

        assert _where(parts_of(groceries)) == [
            (after.id, True, Decimal("0")), (now.id, False, Decimal("40.00")),
        ]

    def test_a_paid_plan_says_in_each_what_was_paid_there(
        self, monkeypatch, groceries, now, after,
    ):
        """Closed at $65.00 bought: the $25.00 that counts in the next paycheck is that part's.

        The $35.00 left of the $100.00 stays where it was planned: 100 - 25 = $75.00 there.
        """
        [first] = purchases_of(groceries)
        second = bought(groceries, Decimal("25.00"), display_today())
        paid(groceries)
        db.session.commit()
        _counts_in(monkeypatch, {first.ref: now, second.ref: after})

        assert _divided(groceries) == {
            now.id: _amounts("75.00", "40.00", "35.00"),
            after.id: _amounts("25.00", "25.00", "0"),
        }

    def test_an_open_envelope_waits_with_what_is_left_of_it(
        self, monkeypatch, seed_periods_today, groceries, now, after,
    ):
        """$40.00 bought the paycheck before: paid there, and $60.00 to spend in this one.

        With $70.00 more bought in the one after, only that $60.00 was left to plan there.
        """
        before = seed_periods_today[_NOW - 1]
        [first] = purchases_of(groceries)
        where = {first.ref: before}
        _counts_in(monkeypatch, where)

        assert _where(parts_of(groceries)) == [
            (now.id, True, Decimal("0")), (before.id, False, Decimal("40.00")),
        ]
        assert _divided(groceries) == {
            before.id: _amounts("40.00", "40.00", "0"),
            now.id: _amounts("60.00", None, "60.00"),
        }

        where[bought(groceries, Decimal("70.00"), display_today()).ref] = after
        db.session.commit()

        assert _divided(groceries) == {
            before.id: _amounts("40.00", "40.00", "0"),
            now.id: _amounts("0", None, "0"),
            after.id: _amounts("60.00", "70.00", "0"),
        }

    def test_a_bill_paid_in_full_elsewhere_is_there_alone(
        self, monkeypatch, seed_user, seed_periods_today, now,
    ):
        """Rent of $1,200.00 paid at $1,195.00 the paycheck before leaves its own (ruling#8017).

        Undone, the whole of it waits where it was planned.
        """
        before = seed_periods_today[_NOW - 1]
        rent = _bill(seed_user, now)
        where = {paid(rent, amount=Decimal("1195.00")).ref: before}
        db.session.commit()
        _counts_in(monkeypatch, where)

        assert _divided(rent) == {before.id: _amounts("1200.00", "1195.00", "5.00")}

        transaction_service.undo_payment(rent)
        db.session.commit()

        assert _divided(rent) == {now.id: _amounts("1200.00", None, "1200.00")}

    def test_a_paid_plan_all_of_it_elsewhere_keeps_the_rest_by_its_last_money(
        self, monkeypatch, seed_periods_today, groceries, now, after,
    ):
        """Closed with $40.00 bought a paycheck early and $25.00 a paycheck late.

        Nothing counts where it was planned, so its $35.00 left is in the last: 100 - 40 = $60.00.
        """
        before = seed_periods_today[_NOW - 1]
        [first] = purchases_of(groceries)
        second = bought(groceries, Decimal("25.00"), display_today())
        paid(groceries)
        db.session.commit()
        _counts_in(monkeypatch, {first.ref: before, second.ref: after})

        assert now.id not in _divided(groceries)
        assert _divided(groceries) == {
            before.id: _amounts("40.00", "40.00", "0"),
            after.id: _amounts("60.00", "25.00", "35.00"),
        }

    def test_part_of_a_bill_is_paid_and_the_rest_waits(
        self, monkeypatch, seed_user, seed_periods_today, now,
    ):
        """$70.00 of $120.00 Electric paid the paycheck before: $50.00 waits in its own."""
        before = seed_periods_today[_NOW - 1]
        electric = _bill(seed_user, now, name="Electric", amount="120.00")
        part = paid_in_part(electric, Decimal("70.00"), on=before.start_date)
        db.session.commit()
        _counts_in(monkeypatch, {part.ref: before})

        assert _divided(electric) == {
            before.id: _amounts("70.00", "70.00", "0"),
            now.id: _amounts("50.00", None, "50.00"),
        }

    def test_each_part_is_known_by_its_own_paycheck(
        self, monkeypatch, seed_user, groceries, now, after,
    ):
        """Two parts of one plan share the plan's key, and no more."""
        recorded_money_counts_one_paycheck_on(monkeypatch, seed_user["user"].id)

        assert [part.key for part in parts_of(groceries)] == [
            PartKey(groceries.id, now.id), PartKey(groceries.id, after.id),
        ]


def test_the_parts_come_plan_by_plan_in_the_order_given(seed_user, after, groceries):
    """A later paycheck's bill given first is first."""
    later = _bill(seed_user, after)
    db.session.commit()

    assert [part.item for part in parts_of(later, groceries)] == [later, groceries]


def test_nothing_asked_is_nothing_answered(seed_user):
    """A page with no plan on it draws no part."""
    ctx = BalanceContext.build(seed_user["user"].id)

    assert plan_parts([], ctx) == EMPTY_LIST


def test_a_longer_list_asks_the_database_no_more(seed_user, seed_periods_today):
    """Paid bills, bought-from envelopes and transfers, one of each or four: the same statements.

    Everything is let go of before each reading, and the plans fetched again by their ids alone,
    so what is counted is what the parts ask for.
    """
    savings = add_savings(seed_user)
    rows, transfers = [], []
    for period in seed_periods_today[_NOW - 3:_NOW + 1]:
        rent = _bill(seed_user, period, name=f"Rent {period.id}")
        paid(rent, on=period.start_date)
        envelope = _bill(
            seed_user, period, name=f"Groceries {period.id}", is_envelope=True,
        )
        bought(envelope, Decimal("10.00"), period.start_date)
        rows.append((rent, envelope))
        transfers.append((
            create_settled_transfer(
                seed_user, seed_user["account"], savings, period, amount=Decimal("5.00"),
                settled_on=period.start_date,
            ),
            create_transfer(seed_user, seed_user["account"], savings, period),
        ))
    db.session.commit()

    def statements(paychecks):
        """Return how many statements the parts of the first *paychecks* paychecks' plans take.

        What was recorded for each comes with it, as every page that lists plans loads it.
        """
        db.session.expire_all()
        ids = [row.id for pair in rows for row in pair]
        db.session.query(Transaction).options(recorded_load()).filter(
            Transaction.id.in_(ids),
        ).populate_existing().all()
        preload_side_records([moved for pair in transfers for moved in pair])
        plans = [row for pair in rows[:paychecks] for row in pair] + [
            side for pair in transfers[:paychecks] for moved in pair for side in side_legs(moved)
        ]
        for plan in plans:
            assert plan.name
        parts, asked = capture_sql_statements(lambda: parts_of(*plans))
        assert len(parts) == len(plans) == 6 * paychecks
        return len(asked)

    assert statements(4) == statements(1)
