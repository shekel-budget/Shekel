"""step#6537: an item moved to another paycheck leaves behind what was paid on it.

His words: "When I move something that's already partly paid I expect what has been paid to stay
with the paycheck it was paid from and the unpaid portion to move" (ruling#7991).  He moves one
by its own window, or with Carry Forward, and each is pressed here as he presses it.

**The example.**  The paycheck before today's has ended.  Electric, a $120.00 bill, and
Groceries, a $200.00 envelope, were planned in it, and on its last day $70.00 of Electric was
paid and $60.00 of groceries bought.  What is left of each goes on to today's paycheck.

**No balance changes, on any day.**  What was paid left the account on its day.  What is unpaid
from a paycheck that has ended is forecast to leave tomorrow, and still is once it is in this one.
"""

from datetime import date, timedelta
from decimal import Decimal
from typing import NamedTuple

import pytest

from app.extensions import db
from app.models.pay_period import PayPeriod
from app.services import balance_at
from tests._cards import add_savings
from tests._events import bought, paid_in_part
from tests._form_controls import press
from tests._grid_reads import by_id, grid_page
from tests._test_helpers import generate_row_of, make_expense_template
from tests.figures.page import parsed

#: ``seed_periods_today``'s paycheck holding today.
_NOW = 4


class _Paychecks(NamedTuple):
    """The one that has ended and the one holding today."""

    ended: PayPeriod
    now: PayPeriod

    @property
    def last_day(self) -> date:
        """The last day of the one that has ended."""
        return self.now.start_date - timedelta(days=1)

    def due(self) -> str:
        """How a cell says that an item is due on the ended one's payday."""
        return f"due {self.ended.start_date.month}/{self.ended.start_date.day}"


@pytest.fixture(name="paychecks")
def _paychecks(seed_periods_today):
    """The two."""
    return _Paychecks(*seed_periods_today[_NOW - 1:_NOW + 1])


@pytest.fixture(name="savings")
def _savings(seed_user):
    """A second account a bill can be paid from, so each window draws its "From" box."""
    return add_savings(seed_user)


@pytest.fixture(name="electric")
def _electric(seed_user, paychecks):
    """The $120.00 bill, $70.00 of it paid on the ended paycheck's last day."""
    row = generate_row_of(make_expense_template(
        db.session, seed_user, amount="120.00", name="Electric",
    ), paychecks.ended)
    paid_in_part(row, Decimal("70.00"), on=paychecks.last_day)
    db.session.commit()
    return row


@pytest.fixture(name="groceries")
def _groceries(seed_user, paychecks):
    """The $200.00 envelope, $60.00 of it bought on the ended paycheck's last day."""
    row = generate_row_of(make_expense_template(
        db.session, seed_user, amount="200.00", name="Groceries", is_envelope=True,
    ), paychecks.ended)
    bought(row, Decimal("60.00"), paychecks.last_day)
    db.session.commit()
    return row


def _cells(client, paychecks):
    """What the grid says in the ended paycheck's one cell, and in today's: two labels."""
    said = {}
    for _name, cell in by_id(parsed(grid_page(client, "?offset=-1&periods=2"))):
        if "data-shown-in" in cell.attributes:
            for opener in cell.inside("txn-open"):
                said.setdefault(int(cell.attributes["data-shown-in"]), []).append(
                    opener.attributes["aria-label"],
                )
    assert set(said) == {paychecks.ended.id, paychecks.now.id}
    (left_behind,), (moved_on,) = said[paychecks.ended.id], said[paychecks.now.id]
    return left_behind, moved_on


def _balances(account):
    """What *account* holds at each day's close, from before the first paycheck to the last."""
    db.session.expire_all()
    ctx = balance_at.BalanceContext.build(account.user_id)
    saved = ctx.calendar().saved()
    day, held = saved[0].start_date - timedelta(days=1), {}
    while day <= saved[-1].end_date:
        held[day] = balance_at.balance_at(account, ctx, day)
        day += timedelta(days=1)
    return held


def _moved_by_hand(client, item, paychecks):
    """Open *item*'s window from the ended paycheck's cell and press the payday of today's."""
    window = client.get(
        f"/transactions/{item.id}/full-edit",
        query_string={"shown_in": paychecks.ended.id},
    )
    assert window.status_code == 200
    payday = paychecks.now.start_date
    answer = press(
        window.get_data(as_text=True), f"{payday:%b} {payday.day}",
    ).send(client)
    assert answer.status_code == 200, answer.get_data(as_text=True)[:300]


def _carried_forward(client, _item, paychecks):
    """Press Carry Forward on the ended paycheck."""
    answer = client.post(f"/pay-periods/{paychecks.ended.id}/carry-forward", data={})
    assert answer.status_code == 200, answer.get_data(as_text=True)[:300]


@pytest.mark.parametrize("move", [_moved_by_hand, _carried_forward])
def test_of_a_bill(auth_client, seed_user, paychecks, electric, move):
    """$70.00 stays paid where it was paid, and the other $50.00 of the $120.00 waits here."""
    before = _balances(seed_user["account"])

    move(auth_client, electric, paychecks)

    assert _cells(auth_client, paychecks) == (
        "Electric: $70.00 -- Paid", f"Electric: $50.00 -- Projected -- {paychecks.due()}",
    )
    assert _balances(seed_user["account"]) == before


@pytest.mark.usefixtures("savings")
def test_of_a_bill_that_could_be_paid_from_savings(auth_client, paychecks, electric):
    """The window posts its "From" box too, and the $70.00 is no less paid."""
    _moved_by_hand(auth_client, electric, paychecks)

    assert _cells(auth_client, paychecks) == (
        "Electric: $70.00 -- Paid", f"Electric: $50.00 -- Projected -- {paychecks.due()}",
    )


def test_of_an_envelope_by_hand(auth_client, seed_user, paychecks, groceries):
    """$60.00 stays where it was bought, and the other $140.00 of the $200.00 is here."""
    before = _balances(seed_user["account"])

    _moved_by_hand(auth_client, groceries, paychecks)

    assert _cells(auth_client, paychecks) == (
        "Groceries: $60.00 -- Paid", f"Groceries: $140.00 -- Projected -- {paychecks.due()}",
    )
    assert _balances(seed_user["account"]) == before


def test_of_an_envelope_by_carry_forward(auth_client, seed_user, paychecks, groceries):
    """It closes at the $60.00 bought, and $140.00 joins the $200.00 of this paycheck's."""
    generate_row_of(groceries.template, paychecks.now)
    db.session.commit()
    before = _balances(seed_user["account"])

    _carried_forward(auth_client, groceries, paychecks)

    assert _cells(auth_client, paychecks) == (
        "Groceries: $60.00 (est: $200.00) -- Paid", "Groceries: $340.00 -- Projected",
    )
    assert _balances(seed_user["account"]) == before
