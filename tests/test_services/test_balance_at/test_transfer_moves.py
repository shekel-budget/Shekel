"""What each transfer moves on an account by a day: :func:`app.services.balance_at.transfer_moves`.

step#7072's task#7657.  A goal has a transfer's money from the day its account's balance does, so
each case here is graded against that balance too: the account opened at $0.00 and nothing but
these transfers touches it, so what they moved by a day IS the balance that day.

**The schedule**, ``seed_periods``: ten biweekly paychecks from 2026-01-02, today 2026-03-01 in
the fifth, 02-27 to 03-12, whose last day is the day the account's tile is as of.
"""

from datetime import date
from decimal import Decimal

import pytest

from app import ref_cache
from app.enums import StatusEnum
from app.extensions import db
from app.services import transfer_service
from app.services.balance_at import BalanceContext, cash_balance_at, transfer_moves
from app.services.definition_accounts import accounts_of
from app.services.definition_goals import GoalsChange
from tests._dated_books import a_balance_typed_on
from tests._empty import EMPTY_LIST
from tests._goal_splits import a_named_goal, a_split
from tests._recurring_items import empty_savings
from tests._test_helpers import (
    create_hysa_account,
    create_settled_transfer,
    create_transfer,
    freeze_today,
    make_transfer_template,
)

_TODAY = date(2026, 3, 1)
_TILES_DAY = date(2026, 3, 12)


@pytest.fixture(name="savings")
def _savings(monkeypatch, request, seed_user):
    """A savings account opened at $0.00 on 2026-01-02, read on 2026-03-01."""
    freeze_today(monkeypatch, _TODAY)
    request.getfixturevalue("seed_periods")
    return empty_savings(seed_user)


def _amounts(savings, through=_TILES_DAY, *, as_of=_TODAY):
    """What each transfer moves by *through*, which must come to the balance that day."""
    db.session.commit()
    ctx = BalanceContext.build(savings.user_id, as_of=as_of)
    moved = [move.amount for move in transfer_moves(savings, through, ctx)]
    assert sum(moved, Decimal("0.00")) == cash_balance_at(savings, ctx, through)
    return moved


class TestADaysTransfers:
    """The root-cause check's table: which $200.00 transfers in are in on the tile's day."""

    def test_those_still_planned(self, seed_user, seed_periods, savings):
        """Each counts from the day it lands, and never from today or before.

        $1.00 next month, which has not landed; $20.00 later in this paycheck; and $300.00 overdue
        and unpaid, which lands tomorrow.
        """
        for paycheck, due, amount in (
            (6, date(2026, 3, 27), "1.00"),
            (4, date(2026, 3, 10), "20.00"),
            (3, date(2026, 2, 20), "300.00"),
        ):
            create_transfer(
                seed_user, seed_user["account"], savings, seed_periods[paycheck],
                Decimal(amount), due_date=due,
            )

        assert sorted(_amounts(savings)) == [Decimal("20.00"), Decimal("300.00")]
        assert _amounts(savings, date(2026, 3, 2)) == [Decimal("300.00")]

    def test_one_overdue_on_the_paychecks_last_day(self, seed_user, seed_periods, savings):
        """It lands the day after, which is the next tile's."""
        create_transfer(
            seed_user, seed_user["account"], savings, seed_periods[3], Decimal("200.00"),
            due_date=date(2026, 2, 20),
        )

        assert _amounts(savings, as_of=_TILES_DAY) == EMPTY_LIST

    @pytest.mark.parametrize("paycheck", [
        pytest.param(3, id="last paycheck's"),
        pytest.param(5, id="next paycheck's, paid early"),
    ])
    def test_one_paid(self, seed_user, seed_periods, savings, paycheck):
        """It counts from the bank's day, whichever paycheck it was planned for."""
        create_settled_transfer(
            seed_user, seed_user["account"], savings, seed_periods[paycheck],
            Decimal("200.00"), settled_on=date(2026, 2, 28),
        )

        assert _amounts(savings) == [Decimal("200.00")]
        assert _amounts(savings, date(2026, 2, 27)) == EMPTY_LIST

    @pytest.mark.usefixtures("savings")
    def test_one_paid_before_a_typed_balance(self, seed_user, seed_periods):
        """It is still what it moved: the correction the balance made is no transfer's.

        A typed balance sets an account that earns interest: $200.00 in, then $230.00 typed the
        day after, so $30.00 is interest nobody recorded.
        """
        earns = create_hysa_account(seed_user, db.session, seed_periods[0], Decimal("0.00"))
        create_settled_transfer(
            seed_user, seed_user["account"], earns, seed_periods[3], Decimal("200.00"),
            settled_on=date(2026, 2, 24),
        )
        a_balance_typed_on(seed_user, "230.00", date(2026, 2, 25), account=earns)
        db.session.commit()
        ctx = BalanceContext.build(earns.user_id, as_of=_TODAY)

        assert [move.amount for move in transfer_moves(earns, _TILES_DAY, ctx)] == [
            Decimal("200.00"),
        ]
        assert cash_balance_at(earns, ctx, _TILES_DAY) == Decimal("230.00")

    def test_one_cancelled(self, seed_user, seed_periods, savings):
        """Nothing moves."""
        transfer = create_transfer(
            seed_user, seed_user["account"], savings, seed_periods[4], Decimal("200.00"),
        )
        transfer_service.update_transfer(
            transfer.id, transfer.user_id, status_id=ref_cache.status_id(StatusEnum.CANCELLED),
        )

        assert _amounts(savings) == EMPTY_LIST


class TestWhichSplitASideNames:
    """The one it names for the account asked about, and never the other side's."""

    def test_each_side_has_its_own(self, seed_user, seed_periods, savings):
        """$200.00 paid and $50.00 planned from one savings account to another."""
        other = empty_savings(seed_user, "Other")
        leaves = a_split(savings, (a_named_goal(savings, "Trip"), None))
        arrives = a_split(other, (a_named_goal(other, "Car"), None))
        paid = create_settled_transfer(
            seed_user, savings, other, seed_periods[3], Decimal("200.00"),
            settled_on=date(2026, 2, 24),
        )
        planned = create_transfer(seed_user, savings, other, seed_periods[4], Decimal("50.00"))
        for transfer in (paid, planned):
            transfer.from_goal_split_id, transfer.to_goal_split_id = leaves.id, arrives.id
        db.session.commit()
        ctx = BalanceContext.build(savings.user_id, as_of=_TODAY)

        assert transfer_moves(savings, _TILES_DAY, ctx) == [
            (leaves.id, Decimal("-200.00")), (leaves.id, Decimal("-50.00")),
        ]
        assert transfer_moves(other, _TILES_DAY, ctx) == [
            (arrives.id, Decimal("200.00")), (arrives.id, Decimal("50.00")),
        ]

    def test_one_no_paycheck_is_saved_for_yet_names_its_definitions(self, seed_user, savings):
        """The saved paychecks end 2026-05-21; the repeat's next two are 05-22 and 06-05.

        No row of it was written inside the schedule, so those two are all there is by 06-10.
        """
        template = make_transfer_template(db.session, seed_user, savings, amount="200.00")
        split = a_split(savings, (a_named_goal(savings, "Trip"), None))
        template.to_goal_split_id = split.id
        db.session.commit()
        ctx = BalanceContext.build(savings.user_id, as_of=_TODAY)

        assert transfer_moves(savings, date(2026, 6, 10), ctx) == [
            (split.id, Decimal("200.00")), (split.id, Decimal("200.00")),
        ]
        assert _amounts(savings, date(2026, 5, 21)) == EMPTY_LIST
        assert _amounts(savings, date(2026, 6, 10)) == [Decimal("200.00")] * 2

    def test_one_no_paycheck_is_saved_for_yet_names_what_its_day_does(self, seed_user, savings):
        """The goals change from Jun 1: 05-22's is for the old ones and 06-05's for the new."""
        template = make_transfer_template(db.session, seed_user, savings, amount="200.00")
        old, new = (
            a_split(savings, (a_named_goal(savings, name), None)) for name in ("Trip", "Car")
        )
        for split, since in ((old, None), (new, date(2026, 6, 1))):
            on = accounts_of(template)
            transfer_service.write_definition_sides(
                template, on, {"to_goal_split_id": GoalsChange(split.id, since)}, of=on.newest,
            )
        db.session.commit()
        ctx = BalanceContext.build(savings.user_id, as_of=_TODAY)

        assert transfer_moves(savings, date(2026, 6, 10), ctx) == [
            (old.id, Decimal("200.00")), (new.id, Decimal("200.00")),
        ]
