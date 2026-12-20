"""
Shekel Budget App -- the Savings page's average monthly expenses counts what left checking

Ruling plan#4939 (task plan#4940): the average adds what each expense MOVED on
checking over the last six paychecks, whichever account its row is on, from the
producer the grid's and the calendar's totals read.  It added the whole figure
of every paid row filed on checking, so a purchase put on the card counted there
and again in the card's payment.

**The setting** is :mod:`tests._money_moved`'s, whose shapes these are, every act
made through its door on Jan 16, the second payday.  So two paychecks are
counted, at 26 a year: $75.00 out is ``75 / 2 * 26 / 12 = $81.25`` a month.

**What is read** is ``avg_monthly_expenses``, the higher of that average and the
committed floor (ruling plan#3896).  Each definition is archived before the
read, so the floor is $0.00 and the figure is the average.
"""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

import pytest

from app.extensions import db
from app.models.transaction import Transaction
from app.models.transaction_template import TransactionTemplate
from app.models.transfer import Transfer
from app.services import savings_dashboard_service
from app.services.balance_at import BalanceContext
from app.utils.money import round_money
from tests import _money_moved as money_moved
from tests._test_helpers import create_account_of_type

_TODAY = date(2026, 1, 16)


@pytest.fixture(name="world")
def _world(auth_client, seed_user, seed_periods, monkeypatch):
    """Checking, Savings and the Visa with its payment, the day held at Jan 16."""
    return money_moved.make_world(
        auth_client, seed_user, seed_periods[0], monkeypatch, today=_TODAY,
    )


def _pay_the_card(world) -> None:
    """Press Paid on the Visa's Jan 16 payment, at what it works out."""
    [payment] = [
        row for row in db.session.query(Transfer).filter_by(to_account_id=world.card.id)
        if row.pay_period.start_date == _TODAY
    ]
    world.post(f"/transfers/instance/{payment.id}/mark-done")


def _pay_the_payback(world) -> None:
    """Press Paid on the old CC line's payback, the one row made for another."""
    payback = db.session.query(Transaction).filter(
        Transaction.credit_payback_for_id.isnot(None),
    ).one()
    world.paid(payback)


def _nothing(_world) -> None:
    """The shape has no payment to follow it."""


def _average(world) -> Decimal:
    """``avg_monthly_expenses`` on Jan 16 to the cent, every definition archived."""
    owner = world.seed_user["user"].id
    for template in db.session.query(TransactionTemplate).filter_by(user_id=owner):
        template.is_active = False
    db.session.commit()
    db.session.expire_all()
    data = savings_dashboard_service.compute_dashboard_data(
        BalanceContext.build(owner, as_of=_TODAY),
    )
    return round_money(data["avg_monthly_expenses"])


@dataclass(frozen=True)
class _Case:
    """One shape: its acts, the payment that follows it, and the average.

    Attributes:
        make: The acts that make it.
        then: The payment the purchase leads to, made after it.
        average: The monthly average, worked by hand.
    """

    make: Callable[[money_moved.World], None]
    then: Callable[[money_moved.World], None]
    average: str


_CASES = [
    # The 75 payment.  It read 162.50: 75 for the bill and 75 for the payment.
    _Case(money_moved.put_on_the_card, _pay_the_card, "81.25"),
    # The 165 payment: 165 / 2 * 26 / 12.  It read the same, the row not paid.
    _Case(money_moved.swiped_in_an_open_envelope, _pay_the_card, "178.75"),
    # 100 from checking and the 165 payment.  It read 465.83: 265 + 165.
    _Case(money_moved.swiped_in_a_closed_envelope, _pay_the_card, "287.08"),
    # The 165 payback of an old CC line.  It read the same, the row not paid.
    _Case(money_moved.flagged, _pay_the_payback, "178.75"),
    # The same 165 payback.  It read 357.50: 165 + 165.
    _Case(money_moved.flagged_in_a_closed_envelope, _pay_the_payback, "178.75"),
    # Savings paid it.  It read 130.00.
    _Case(money_moved.checking_bill_paid_from_savings, _nothing, "0.00"),
    # Checking paid the 120.  It read 0.00.
    _Case(money_moved.card_bill_paid_from_checking, _nothing, "130.00"),
    # Checking paid the 120.  It read 0.00.
    _Case(money_moved.savings_bill_paid_from_checking, _nothing, "130.00"),
    # The 40: the other 160 is budgeted on the Visa and not bought, so nothing
    # is owed and nothing is paid.  It read 0.00.
    _Case(money_moved.card_envelope_bought_from_checking, _nothing, "43.33"),
    # The 40 the bank has not been seen to take.  It read 0.00.
    _Case(money_moved.savings_envelope_bought_from_checking, _nothing, "43.33"),
    # The 130 bought, the envelope still open.  It read 0.00.
    _Case(money_moved.bought_past_the_budget, _nothing, "140.83"),
    # 130 - 40 = 90, and not the 10 of the budget still held back.  It read 0.00.
    _Case(money_moved.bought_past_the_budget_and_refunded, _nothing, "97.50"),
    # Income is no expense, whichever account took it.
    _Case(money_moved.income_received_into_savings, _nothing, "0.00"),
    _Case(money_moved.savings_income_received_into_checking, _nothing, "0.00"),
]


@pytest.mark.parametrize("case", _CASES, ids=lambda case: case.make.__name__)
def test_the_average_counts_what_left_checking(world, case):
    """The average is what left checking in the two paychecks, worked by hand in _CASES."""
    case.make(world)
    case.then(world)

    assert _average(world) == Decimal(case.average)


def test_a_bill_paid_from_checking_reads_as_one_put_on_the_card_does(world):
    """The ruling's example, its other half: $75.00 paid from checking is $81.25 a month.

    The same bill put on the card and paid off is the first case above.
    """
    world.paid(world.bill("Dining", "75.00"))

    assert _average(world) == Decimal("81.25")


def test_a_bill_not_paid_is_not_counted(world):
    """A $75.00 checking bill still Projected has not left checking: $0.00."""
    world.bill("Dining", "75.00")

    assert _average(world) == Decimal("0.00")


def test_each_checking_account_is_counted(world):
    """$75.00 paid from one checking account and $120.00 from another: $211.25.

    (75 + 120) / 2 * 26 / 12.  The first alone is $81.25, the second $130.00.
    """
    joint = create_account_of_type(
        world.seed_user, db.session, "Checking", "Joint Checking",
        anchor_balance=Decimal("400.00"),
    )
    world.paid(world.bill("Dining", "75.00"))
    world.paid(world.bill("Vet", "120.00", account=joint))

    assert _average(world) == Decimal("211.25")


def test_money_back_alone_is_no_spending(world):
    """A $40.00 refund and nothing bought: the average is below the $0.00 floor, so $0.00."""
    world.buy(world.envelope("100.00"), "40.00", direction="refund")

    assert _average(world) == Decimal("0.00")


def test_a_payment_undone_is_not_counted(world):
    """A Savings bill paid from checking, then set back to Projected: $130.00, then $0.00.

    The undone payment is kept as a record, with no day, still naming checking
    (ruling R-BAL61).  It moved nothing.
    """
    row = world.bill("Vet", "120.00", account=world.savings)
    world.paid(row, world.checking)
    assert _average(world) == Decimal("130.00")

    world.undo(row)
    assert [entry.account_id for entry in row.entries] == [world.checking.id]

    assert _average(world) == Decimal("0.00")


def test_the_page_states_the_average(world):
    """``/savings`` reads "$81/mo avg expenses" for the $75.00 put on the card and paid off."""
    money_moved.put_on_the_card(world)
    _pay_the_card(world)

    response = world.client.get("/savings")

    assert response.status_code == 200
    assert "$81/mo avg expenses" in response.get_data(as_text=True)
