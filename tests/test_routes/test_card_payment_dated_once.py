"""
Shekel Budget App -- a payment into the card is dated once, planned or marked

Plan step **credit_card:CC-6**, its task plan#4588 (ruling **plan#4823**, option A).  Any
payment into the card that is moved takes the new paycheck's first day, or today once that
paycheck has started, and a date typed stands; every screen reads that one date, planned or
marked.

**The money unless a case says otherwise** (the ruling's example).  The card closes on the
20th and falls due on the 15th.  Paydays are Jan 2, Jan 16, Jan 30, Feb 13 and Feb 27, and
the payoff row repeats on each, paying the card's whole balance.  Checking opens at
$1,000.00; $800 goes on the card Jan 10, and on Jan 20 the owner states that it owes $800.
Jan 16's payoff row is not paid, and on Feb 1 he presses Carry Forward on Jan 16's paycheck,
which moves the row into Jan 30's.  **A case's clock is its fixture's**, asked for ahead of
``auth_client``, because a login followed by a travel back answers 302.
"""

from datetime import date
from decimal import Decimal

import pytest

from app.enums import CardPaymentModeEnum
from app.extensions import db
from app.models.transfer import Transfer
from app.services.balance_at import BalanceContext, statements_to_fall_due
from app.services.cash_ledger import resolve_transfer_amount
from tests.test_routes.test_card_row_with_no_date import _held_at
from tests.test_services.test_card_payment_follows_what_is_owed import (
    _balances,
    _payoff,
    _true_up,
)
from tests.test_services.test_card_payment_price import (
    _card,
    _settle,
    _spend,
    _type_over,
)

_ZERO = Decimal("0.00")
_EIGHT_HUNDRED = Decimal("800.00")
_JAN_10 = date(2026, 1, 10)
_JAN_16 = date(2026, 1, 16)
_JAN_20 = date(2026, 1, 20)
_JAN_30 = date(2026, 1, 30)
_FEB_1 = date(2026, 2, 1)
_FEB_2 = date(2026, 2, 2)


@pytest.fixture(name="on_feb_1")
def _on_feb_1():
    """Today is Feb 1, inside Jan 30's paycheck, which is what Carry Forward carries to."""
    with _held_at(_FEB_1):
        yield


def _row_of(template, occurs_on):
    """The live payoff row of *template* answering *occurs_on*."""
    return db.session.query(Transfer).filter_by(
        transfer_template_id=template.id, occurs_on=occurs_on, is_deleted=False,
    ).one()


def _carried_example(client, seed_user, seed_periods):
    """The module's example up to the press: the payoff definition and its carried row."""
    card = _card(seed_user, close_day=20, due_day=15)
    _spend(seed_user, card, seed_periods[0], "800.00", _JAN_10)
    payoff = _payoff(seed_user, card, CardPaymentModeEnum.CARD_BALANCE)
    _true_up(card, "800.00", _JAN_20)
    response = client.post(f"/pay-periods/{seed_periods[1].id}/carry-forward", data={})
    assert response.status_code == 200, response.data[:400]
    carried = _row_of(payoff, _JAN_16)
    db.session.refresh(carried)
    assert carried.pay_period_id == seed_periods[2].id
    return card, payoff, carried


def _read(seed_user, card, payoff, carried):
    """What a pass held on Feb 1 reads, as the four figures the ruling names.

    Returns:
        Checking at the end of Feb 2, the Jan 20 statement's balance, the carried row's
        figure and Jan 30's own row's.
    """
    db.session.expire_all()
    ctx = BalanceContext.build(seed_user["user"].id, as_of=_FEB_1)
    statement = next(
        due for due in statements_to_fall_due(card, ctx) if due.closes == _JAN_20
    )
    return (
        _balances(seed_user, card, _FEB_1, _FEB_2)[0],
        statement.balance,
        resolve_transfer_amount(carried, ctx.amounts()),
        resolve_transfer_amount(_row_of(payoff, _JAN_30), ctx.amounts()),
    )


class TestACarriedPaymentIsDatedOnce:
    """The ruling's example: the carried payoff row is dated Feb 1, and pays once.

    **The failing control.**  Before ruling plan#4823 the carried row kept due date Jan 16.
    Untouched, the fold read it at Jan 30's first day, so it asked the $800 and Jan 30's
    own row nothing, checking and the statement reading as here.  With $800 typed over it,
    it counted from Jan 16, inside the Jan 20 true-up, so Jan 30's own row asked $800.00
    too, checking read -$600.00 on Feb 2, and the Jan 20 statement read $0.00 until the row
    was marked (measured on card/1033 at d1b87c76e).
    """

    @pytest.mark.usefixtures("on_feb_1")
    def test_carried_it_is_dated_today_and_jan_30_pays_the_card(
        self, auth_client, seed_user, seed_periods,
    ):
        """Dated Feb 1, the carried row pays nothing and Jan 30's row pays the $800.

        Both are in Jan 30's paycheck, and Jan 30's is dated first, so it pays what the
        card owes and the carried row finds nothing left: checking 1,000 - 800 =
        $200.00, the statement still $800.00.
        """
        card, payoff, carried = _carried_example(auth_client, seed_user, seed_periods)

        assert (carried.due_date, carried.occurs_on) == (_FEB_1, _JAN_16)
        assert _read(seed_user, card, payoff, carried) == (
            Decimal("200.00"), _EIGHT_HUNDRED, _ZERO, _EIGHT_HUNDRED,
        )

    @pytest.mark.usefixtures("on_feb_1")
    def test_typed_over_and_then_marked_it_pays_the_card_once(
        self, auth_client, seed_user, seed_periods,
    ):
        """$800 typed over the carried row, then marked Paid Feb 1: $800 leaves once.

        Dated Feb 1, after the Jan 20 true-up, the true-up cannot hold it, so it is the
        payment, and Jan 30's row counts money dated anywhere in its own paycheck, this
        among it: 800 - 800 = $0.00.
        Checking is 1,000 - 800 = $200.00 and the statement $800.00 at each step.
        """
        card, payoff, carried = _carried_example(auth_client, seed_user, seed_periods)

        _type_over(carried, "800.00")
        typed = _read(seed_user, card, payoff, carried)
        _settle(carried, _FEB_1)
        marked = _read(seed_user, card, payoff, carried)

        once = (Decimal("200.00"), _EIGHT_HUNDRED, _EIGHT_HUNDRED, _ZERO)
        assert typed == once
        assert marked == once
