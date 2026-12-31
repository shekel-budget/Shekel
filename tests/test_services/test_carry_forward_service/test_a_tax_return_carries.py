"""Carry Forward and a tax return's two rows (a Decision on step#7648, task#7778).

One of the two is ``$0.00`` every year and holds no money to move, so it stays where it is, while
one Shekel cannot work out yet moves like any late row.  Both rows are put in the paycheck of
2027-03-12, the refund on the 15th and the tax owed on the 16th, so one press meets both.

``tests/_tax_returns.py``'s filer: 2026's federal return gives $130.06 back.
"""

from datetime import date
from decimal import Decimal

import pytest

from app.enums import TxnTypeEnum
from app.extensions import db
from app.models.pay_period import PayPeriod
from app.services import carry_forward_service
from app.services.amount_ownership import state_own_amount
from app.services.balance_at import BalanceContext
from tests._empty import EMPTY_LIST
from tests._tax_returns import (
    FEDERAL,
    FEDERAL_2026,
    row_of,
    tax_return_item,
    year_end_stub,
    years_of_pay,
)
from tests._test_helpers import freeze_today

_TODAY = date(2027, 3, 26)
_LATE, _NOW = date(2027, 3, 12), date(2027, 3, 26)


@pytest.fixture(name="job")
def _job(monkeypatch, seed_user):
    """The filer's job, today held first, on the payday after the return's days."""
    freeze_today(monkeypatch, _TODAY)
    return years_of_pay(seed_user, saved=40)


@pytest.fixture(name="pair")
def _pair(job, seed_user):
    """``(the refund's row, the tax owed's)``, both in the late paycheck."""
    assert job.is_active
    return tuple(
        row_of(tax_return_item(seed_user, FEDERAL, day, half))
        for day, half in (
            (date(2027, 3, 15), TxnTypeEnum.INCOME), (date(2027, 3, 16), TxnTypeEnum.EXPENSE),
        )
    )


def _paycheck(day):
    """The saved paycheck beginning on *day*."""
    return db.session.query(PayPeriod).filter_by(start_date=day).one()


def _between(owner):
    """The two paychecks, the scenario and a fresh pass, as either half of the act takes them."""
    return (
        (_paycheck(_LATE).id, _paycheck(_NOW).id, owner["scenario"].id),
        {"balance_ctx": BalanceContext.build(owner["user"].id)},
    )


def _listed(owner):
    """``[(name, amount)]`` of what the confirmation lists."""
    where, asked = _between(owner)
    preview = carry_forward_service.preview_carry_forward(*where, **asked)
    return [(plan.item.name, plan.budget) for plan in preview.plans]


def _carry(owner):
    """Press Carry Forward, committed; the number of rows it moved."""
    where, asked = _between(owner)
    count = carry_forward_service.carry_forward_unpaid(*where, **asked)
    db.session.commit()
    db.session.expire_all()
    return count


def _starts(pair):
    """The first day of the paycheck each row of *pair* is in."""
    return tuple(row.pay_period.start_date for row in pair)


def test_the_empty_one_is_not_listed_and_stays(seed_user, pair):
    """$130.06 is late and moves; the tax owed is $0.00 and is left."""
    assert _listed(seed_user) == [("Federal refund", FEDERAL_2026)]

    assert _carry(seed_user) == 1
    assert _starts(pair) == (_NOW, _LATE)


def test_with_nothing_else_late_there_is_nothing_to_carry(seed_user, pair):
    """The refund carried already, a second press finds no row and moves none."""
    _carry(seed_user)

    assert _listed(seed_user) == EMPTY_LIST
    assert _carry(seed_user) == 0
    assert _starts(pair) == (_NOW, _LATE)


def test_left_behind_it_moves_once_the_year_is_owed(seed_user, pair, job):
    """The stub makes 2026 $20.00 owed: the row that stayed is a late $20.00 bill, and moves."""
    _carry(seed_user)
    year_end_stub(job, "8100.00")

    assert _listed(seed_user) == [("Federal tax owed", Decimal("20.00"))]
    assert _carry(seed_user) == 1
    assert _starts(pair) == (_NOW, _NOW)


def test_a_year_not_worked_out_moves_both(seed_user, pair, job):
    """The job off, either may still be money, so neither is left behind."""
    job.is_active = False
    db.session.commit()

    assert _listed(seed_user) == [
        ("Federal refund", Decimal("0.00")), ("Federal tax owed", Decimal("0.00")),
    ]
    assert _carry(seed_user) == 2
    assert _starts(pair) == (_NOW, _NOW)


def test_one_he_typed_an_amount_on_moves(seed_user, pair):
    """$0.00 typed is his figure, as on any bill, and any bill of $0.00 is carried."""
    state_own_amount(pair[1], Decimal("0.00"))
    db.session.commit()

    assert _carry(seed_user) == 2
    assert _starts(pair) == (_NOW, _NOW)
