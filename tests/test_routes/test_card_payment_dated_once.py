"""
Shekel Budget App -- a payment into the card is dated once, planned or marked

Plan step **credit_card:CC-6**, its task#4588 (**ruling#4823**, option A).  Any
payment into the card that is moved takes the new paycheck's first day, or today once that
paycheck has started, and a date typed stands; every screen reads that one date, planned or
marked.  The payment a card sends each payday is never moved since **ruling#4909**: Carry
Forward cancels it and the next paycheck's own row asks (``test_card_payoff_put_off.py``).

**The money unless a case says otherwise** (the ruling's example).  The card's statement
closes Jan 20 and falls due Feb 15.  Paydays are Jan 2, Jan 16, Jan 30, Feb 13 and Feb 27, and
the payoff row repeats on each, paying the card's whole balance.  Checking opens at
$1,000.00; $800 goes on the card Jan 10, and on Jan 20 the owner states that it owes $800.
Jan 16's payoff row is not paid, and on Feb 1 he presses Carry Forward on Jan 16's paycheck,
which puts it off to Jan 30's.  **A case's clock is its fixture's**, asked for ahead of
``auth_client``, because a login followed by a travel back answers 302.
"""

from datetime import date
from decimal import Decimal

import pytest

from app import ref_cache
from app.enums import CardPaymentModeEnum, StatusEnum
from app.extensions import db
from app.models.transfer import Transfer
from app.services import transfer_service
from app.services.balance_at import BalanceContext, statements_to_fall_due
from app.services.cash_ledger import amounts_by_key
from app.services.payoff_row import is_payoff_row
from tests._card_charges import plan_charge
from tests._card_payments import (
    checking_and_card,
    due_date_payment,
    one_off_payment,
    payday_payoff,
    settle_payment,
    type_over_payment,
)
from tests._card_terms import a_visa
from tests._test_helpers import priced_alone
from tests._typed_balances import true_up_card
from tests.test_routes.test_a_pay_rebuild_keeps_each_bill import _rebuild
from tests.test_routes.test_card_repeating_row_moved import _save
from tests.test_routes.test_card_row_with_no_date import _held_at

_ZERO = Decimal("0.00")
_EIGHT_HUNDRED = Decimal("800.00")
_JAN_10 = date(2026, 1, 10)
_JAN_15 = date(2026, 1, 15)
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


@pytest.fixture(name="on_jan_8")
def _on_jan_8():
    """Today is Jan 8, inside Jan 2's paycheck, so every later one can be rebuilt."""
    with _held_at(date(2026, 1, 8)):
        yield


def _row_of(template, occurs_on):
    """The live row of *template* answering *occurs_on*."""
    return db.session.query(Transfer).filter_by(
        transfer_template_id=template.id, occurs_on=occurs_on, is_deleted=False,
    ).one()


def _the_card(seed_user, seed_periods):
    """The module's card, due the 15th, 26 days: closing Jan 20, due Feb 15; $800 Jan 10."""
    card = a_visa(seed_user, due_day=15, days=26)
    plan_charge(seed_user, card, seed_periods[0], "800.00", _JAN_10)
    return card


def _carry(client, period):
    """Press Carry Forward on *period* and read every row back."""
    response = client.post(f"/pay-periods/{period.id}/carry-forward", data={})
    assert response.status_code == 200, response.data[:400]
    db.session.expire_all()


def _read(seed_user, card, *rows):
    """What a pass held on Feb 1 reads.

    Returns:
        Checking at the end of Feb 2, the Jan 20 statement's balance, and each of *rows*'
        figures.
    """
    db.session.expire_all()
    ctx = BalanceContext.build(seed_user["user"].id, as_of=_FEB_1)
    statement = next(
        due for due in statements_to_fall_due(card, ctx) if due.closes == _JAN_20
    )
    return (
        checking_and_card(seed_user, card, _FEB_1, _FEB_2)[0],
        statement.balance,
        *(priced_alone(amounts_by_key, row, ctx.amounts()) for row in rows),
    )


class TestACarriedPaymentIsDatedOnce:
    """Carried on Feb 1, a payment into the card pays the $800 once, typed over or not.

    **The failing control.**  Before ruling#4823 a carried row kept its old date.  With
    $800 typed over Jan 16's payoff row, it counted from Jan 16, inside the Jan 20 true-up,
    so Jan 30's own row asked $800.00 too, checking read -$600.00 on Feb 2, and the Jan 20
    statement read $0.00 until the row was marked (measured on card/1033 at d1b87c76e).
    """

    @pytest.mark.usefixtures("on_feb_1")
    @pytest.mark.parametrize("typed", [None, "800.00"], ids=["worked-out", "typed-over"])
    def test_the_payoff_row_is_put_off_and_jan_30_pays_the_card(
        self, auth_client, seed_user, seed_periods, typed,
    ):
        """The ruling's example, its row now cancelled by the press (ruling#4909).

        Jan 30's own row pays what the card owes: checking 1,000 - 800 = $200.00, the
        statement still $800.00.
        """
        card = _the_card(seed_user, seed_periods)
        payoff = payday_payoff(seed_user, card, CardPaymentModeEnum.CARD_BALANCE)
        true_up_card(card, "800.00", _JAN_20)
        carried = _row_of(payoff, _JAN_16)
        if typed is not None:
            type_over_payment(carried, typed)

        _carry(auth_client, seed_periods[1])

        assert carried.status_id == ref_cache.status_id(StatusEnum.CANCELLED)
        assert _read(seed_user, card, _row_of(payoff, _JAN_30)) == (
            Decimal("200.00"), _EIGHT_HUNDRED, _EIGHT_HUNDRED,
        )

    @pytest.mark.usefixtures("on_feb_1")
    def test_a_scheduled_payment_typed_over_and_then_marked_pays_the_card_once(
        self, auth_client, seed_user, seed_periods,
    ):
        """The statement payment due Jan 15, carried, typed $800, marked Feb 1: $800 leaves once.

        It is the payment that still moves.  Carried out of Jan 2's paycheck it is dated Feb
        1, after the Jan 20 true-up, which therefore cannot hold it: it pays the Jan 20
        statement's $800, and Feb 15's row, paying that same statement, asks 800 - 800 =
        $0.00.  Checking is 1,000 - 800 = $200.00 and the statement $800.00 at each step.
        """
        card = _the_card(seed_user, seed_periods)
        scheduled = due_date_payment(seed_user, card, CardPaymentModeEnum.STATEMENT_BALANCE)
        true_up_card(card, "800.00", _JAN_20)
        carried = _row_of(scheduled, _JAN_15)
        _carry(auth_client, seed_periods[0])
        assert (carried.due_date, carried.occurs_on) == (_FEB_1, _JAN_15)
        assert carried.pay_period_id == seed_periods[2].id
        rows = (carried, _row_of(scheduled, date(2026, 2, 15)))

        worked_out = _read(seed_user, card, *rows)
        type_over_payment(carried, "800.00")
        typed = _read(seed_user, card, *rows)
        settle_payment(carried, _FEB_1)
        marked = _read(seed_user, card, *rows)

        once = (Decimal("200.00"), _EIGHT_HUNDRED, _EIGHT_HUNDRED, _ZERO)
        assert (worked_out, typed, marked) == (once, once, once)


_JAN_3 = date(2026, 1, 3)
_JAN_5 = date(2026, 1, 5)
_JAN_6 = date(2026, 1, 6)
_JAN_7 = date(2026, 1, 7)
_JAN_21 = date(2026, 1, 21)
_JAN_27 = date(2026, 1, 27)
_JAN_29 = date(2026, 1, 29)
_FEB_3 = date(2026, 2, 3)
_FEB_5 = date(2026, 2, 5)
_FEB_6 = date(2026, 2, 6)
_FEB_7 = date(2026, 2, 7)
_FEB_8 = date(2026, 2, 8)
_FEB_10 = date(2026, 2, 10)
_FEB_13 = date(2026, 2, 13)
_FEB_27 = date(2026, 2, 27)

#: Each payment mode's definition, as the card's page makes it (``card_payoff.PAYMENT_CHOICES``).
_MODES = {
    "minimum": lambda seed_user, card: due_date_payment(
        seed_user, card, CardPaymentModeEnum.MINIMUM_PAYMENT,
    ),
    "statement": lambda seed_user, card: due_date_payment(
        seed_user, card, CardPaymentModeEnum.STATEMENT_BALANCE,
    ),
    "payoff": lambda seed_user, card: payday_payoff(
        seed_user, card, CardPaymentModeEnum.CARD_BALANCE,
    ),
}

#: The task's example and its mirror: when the $800 is bought and in which paycheck, the
#: $200's date in the Jan 16 to Jan 29 paycheck, the day it is marked as moved, across the
#: close from its date, the day the pass is read, and the statement each case reads.
_EXAMPLE = {
    "bought": (_JAN_3, 0), "paid": _JAN_3, "moved": _JAN_6, "as_of": _JAN_7,
    "closes": _JAN_5,
}
_MIRROR = {
    "bought": (date(2026, 1, 20), 1), "paid": _FEB_6, "moved": _FEB_7, "as_of": _FEB_8,
    "closes": _FEB_5,
}

def _case(base, mode, row_on, figures):
    """*base* paid in *mode*: its payment row dated *row_on* reads the *figures* given."""
    return {**base, "mode": mode, "row_on": row_on, "figures": figures}


_CASES = [
    # Example: $800 owed from Jan 3 and the $200 dated Jan 3, both before the Jan 5 close:
    # the statement is 800 - 200 = $600.00.  Minimum: the $200 is no payment after the
    # close, so Jan 27 asks the $25.00 floor.  Statement: Jan 27 asks the $600.00.  Payoff:
    # Jan 16's row reads the balance at the end of Jan 15, 800 - 200 = $600.00.
    pytest.param(
        _case(_EXAMPLE, "minimum", _JAN_27, ("600.00", "25.00")), id="example-minimum",
    ),
    pytest.param(
        _case(_EXAMPLE, "statement", _JAN_27, ("600.00", "600.00")), id="example-statement",
    ),
    pytest.param(
        _case(_EXAMPLE, "payoff", _JAN_16, ("600.00", "600.00")), id="example-payoff",
    ),
    # Mirror: $800 owed from Jan 20 and the $200 dated Feb 6, after the Feb 5 close: the
    # statement is $800.00.  Minimum: the $200 is a payment after the close, so Feb 27 asks
    # 25 - 200, floored at $0.00.  Statement: Feb 27 asks 800 - 200 = $600.00.  Payoff:
    # Jan 30's row reads $800 owed at the end of Jan 29 less the $200 dated Feb 6, inside
    # its Jan 30 to Feb 12 paycheck: $600.00, paid before the close, so the statement is
    # 800 - 600 = $200.00.
    pytest.param(
        _case(_MIRROR, "minimum", _FEB_27, ("800.00", "0.00")), id="mirror-minimum",
    ),
    pytest.param(
        _case(_MIRROR, "statement", _FEB_27, ("800.00", "600.00")), id="mirror-statement",
    ),
    pytest.param(
        _case(_MIRROR, "payoff", _JAN_30, ("200.00", "600.00")), id="mirror-payoff",
    ),
]


def _dated_outside(seed_user, seed_periods, case):
    """The $800 on the card, the case's payment, and $200 into the card dated outside its paycheck.

    Returns:
        The card, the payment's definition and the $200 transfer.
    """
    card = a_visa(seed_user)
    bought_on, bought_in = case["bought"]
    plan_charge(seed_user, card, seed_periods[bought_in], "800.00", bought_on)
    payment = _MODES[case["mode"]](seed_user, card)
    extra = one_off_payment(seed_user, card, seed_periods[1], "200.00", case["paid"])
    return card, payment, extra


def _statement_and_row(seed_user, card, payment, case):
    """The statement closing on the case's close and its payment row, read at its as_of.

    Returns:
        The statement's balance and the figure of *payment*'s row dated the case's
        ``row_on``.
    """
    db.session.expire_all()
    ctx = BalanceContext.build(seed_user["user"].id, as_of=case["as_of"])
    statement = next(
        due for due in statements_to_fall_due(card, ctx) if due.closes == case["closes"]
    )
    row = db.session.query(Transfer).filter_by(
        transfer_template_id=payment.id, due_date=case["row_on"], is_deleted=False,
    ).one()
    return statement.balance, priced_alone(amounts_by_key, row, ctx.amounts())


class TestAPaymentDatedOutsideItsPaycheckIsDatedOnce:
    """$200 into the card dated outside the Jan 16 to Jan 29 paycheck it is filed in.

    The card closes on the 5th and falls due on the 27th (the module's terms aside), and its
    payment is each mode the card's page offers.  Unmarked, marked as moved after the close
    its date falls before or after (the example Jan 6, the mirror Feb 7), or marked on its
    date as a tick on the card's panel records it (ruling#3046),
    the payment counts from its date, and every figure reads the same.

    **The failing control** (measured on card/1033 at d1b87c76e, the task's probe).  Marked,
    the payment counted from the earlier of its paycheck's clamp of its date and the day it
    moved: the example's from Jan 6, after the close, so the statement read $800.00 and the
    minimum row $0.00; the mirror's from Jan 29, before the close, so the statement read
    $600.00 and the minimum row $25.00, and a tick on its own date moved it the same way.
    """

    @pytest.mark.parametrize(
        "marked_on", [None, "moved", "paid"], ids=["unmarked", "moved", "on-its-date"],
    )
    @pytest.mark.parametrize("case", _CASES)
    def test_unmarked_and_marked_it_reads_one_figure(
        self, seed_user, seed_periods, case, marked_on,
    ):
        """Each mode's statement and payment row: unmarked, marked as moved, or on its date."""
        with _held_at(case["as_of"]):
            card, payment, extra = _dated_outside(seed_user, seed_periods, case)
            if marked_on is not None:
                settle_payment(extra, case[marked_on])
            read = _statement_and_row(seed_user, card, payment, case)

        assert read == tuple(Decimal(figure) for figure in case["figures"])

    def test_read_before_its_paycheck_ends_it_counts_from_its_date(
        self, seed_user, seed_periods,
    ):
        """The mirror read on Jan 21, inside the paycheck: still after the Feb 5 close.

        The card takes the $200 in on Feb 6, its date, and checking pays it on Jan 29, its
        paycheck's last day, checking's rule for every row
        (``balance_at._cash_plan.own_day_on_a_card``).  So the Feb 5 statement is $800.00 and the
        minimum row on Feb 27 asks 25 - 200, floored at $0.00, as on Feb 8.  Checking reads
        1,000 - 200 = $800.00 from Jan 29; the card owes $800.00 on Jan 29 and 800 - 200 =
        $600.00 on Feb 6.  Before task#4588 the card took it in at that paycheck's last
        day too, Jan 29, inside the Feb 5 statement: $600.00, and a $25.00 row, read Jan 21.
        """
        with _held_at(_JAN_21):
            read_early = {**_case(_MIRROR, "minimum", _FEB_27, None), "as_of": _JAN_21}
            card, payment, _extra = _dated_outside(seed_user, seed_periods, read_early)
            figures = _statement_and_row(seed_user, card, payment, read_early)
            jan_29 = checking_and_card(seed_user, card, _JAN_21, _JAN_29)
            feb_6 = checking_and_card(seed_user, card, _JAN_21, _FEB_6)

        assert figures == (_EIGHT_HUNDRED, _ZERO)
        assert jan_29 == (_EIGHT_HUNDRED, -_EIGHT_HUNDRED)
        assert feb_6 == (_EIGHT_HUNDRED, Decimal("-600.00"))


class TestAPayoffRowDatedAfterItsPaycheck:
    """A payoff row dated after its paycheck's last day counts money dated by its own day.

    (``_card_payment_rule._payment_of``.)  No payoff row is moved there (ruling#4910); one
    cancelled, whose paychecks are then rebuilt shorter, keeps its date in the paycheck its
    place now falls in, and set back to unpaid it asks again until the next save dates it
    (finding#7074).
    """

    @pytest.mark.usefixtures("on_jan_8")
    def test_it_counts_money_dated_by_its_own_day(
        self, auth_client, seed_user, seed_periods,
    ):
        """Feb 13's, cancelled, is filed in Jan 30 to Feb 5 by a weekly rebuild: $700.00.

        $800 bought Jan 3 and every other payment cancelled, $100 is to be sent to the card
        on Feb 13 too.  Set back, the row pays the $800 owed at the end of Feb 12 less the
        $100 dated its own day, and the card ends at 800 - 100 - 700 = $0.00.  Its paycheck's
        last day alone as the last day it counts money from left the $100 out: it asked
        $800.00 and the card ended $100.00 in credit (measured with the rule changed).
        """
        card = a_visa(seed_user)
        plan_charge(seed_user, card, seed_periods[0], "800.00", _JAN_3)
        payment = payday_payoff(seed_user, card)
        row = _row_of(payment, _FEB_13)
        assert auth_client.post(
            f"/transfers/instance/{row.id}/cancel",
        ).status_code == 200
        _rebuild(auth_client, _JAN_16, cadence_days="7")
        for other in db.session.query(Transfer).filter_by(
            transfer_template_id=payment.id,
            status_id=ref_cache.status_id(StatusEnum.PROJECTED),
        ):
            transfer_service.update_transfer(
                other.id, other.user_id,
                status_id=ref_cache.status_id(StatusEnum.CANCELLED),
            )
        one_off_payment(
            seed_user, card, _row_of(payment, date(2026, 2, 20)).pay_period,
            "100.00", _FEB_13,
        )
        db.session.refresh(row)
        assert _save(
            auth_client, row, status_id=str(ref_cache.status_id(StatusEnum.PROJECTED)),
        ).status_code == 200
        db.session.refresh(row)
        assert is_payoff_row(row)
        assert (row.due_date, row.payday) == (_FEB_13, _JAN_30)

        ctx = BalanceContext.build(seed_user["user"].id, as_of=date(2026, 1, 8))
        assert priced_alone(amounts_by_key, row, ctx.amounts()) == Decimal("700.00")
        assert checking_and_card(seed_user, card, date(2026, 1, 8), _FEB_27)[1] == _ZERO
