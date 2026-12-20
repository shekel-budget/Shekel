"""The installment a loan's escrow history is settled through (ruling plan#3990).

``LoanLedgerWalk.last_settled_charge_date`` is the bound the escrow edit guard
stops at (finding REC-544): the latest installment a RECORDED payment faced the
charge of.  It was the latest settled payment's due date until plan step
recurrence:R16-f, which for a payment due off the loan's day is later than any
installment its split read.

Every loan here is $10,000.00 at 6%, opened 2026-01-22 and due the 22nd, so it is
charged on the 22nd of every month from February through its last event.

Pure: no database, no app context.
"""

from datetime import date
from decimal import Decimal

from app.services.loan_ledger import (
    LoanCalendar,
    LoanCashEvent,
    LoanEventStream,
    LoanLedgerWalk,
    LoanResetEvent,
    replay_loan_stream,
    with_contract_charges,
)
from tests.oracles.loan_monthly_composition import rate_period

_OPENED = date(2026, 1, 22)
_FEB, _MAR, _APR = date(2026, 2, 22), date(2026, 3, 22), date(2026, 4, 22)


def _payment(on_date: date) -> LoanCashEvent:
    """A $500.00 payment due and visible on *on_date*."""
    return LoanCashEvent(
        on_date=on_date, cash=Decimal("500.00"), source=None, visible_on=on_date,
    )


def _walk(
    *paid: date, planned: tuple[date, ...] = (),
) -> LoanLedgerWalk:
    """The loan replayed over payments due on *paid*, then those *planned*."""
    return replay_loan_stream(with_contract_charges(
        LoanEventStream(
            charges=(),
            payments=[_payment(on_date) for on_date in paid],
            resets=[LoanResetEvent(
                on_date=_OPENED, balance=Decimal("10000.00"), source=None,
                is_opening=True, is_tracking_start=False,
            )],
            projections=[_payment(on_date) for on_date in planned],
        ),
        LoanCalendar(
            origination_date=_OPENED, payment_day=22, term_months=360,
            original_principal=Decimal("10000.00"),
            periods=[rate_period(Decimal("0.06"), start_date=_OPENED)],
            escrow_lines=[],
        ),
    ))


def test_a_payment_due_on_the_loans_day_bounds_at_that_day():
    """Due Mar 22 on a loan due the 22nd: it faced the Mar 22 charge."""
    assert _walk(_FEB, _MAR).last_settled_charge_date == _MAR


def test_a_payment_due_between_two_installments_bounds_at_the_earlier():
    """Due Mar 10: it faced the Feb 22 charge, so the bound is Feb 22, not Mar 10."""
    assert _walk(date(2026, 3, 10)).last_settled_charge_date == _FEB


def test_the_latest_payment_bounds_not_the_first():
    """Feb 22 and Apr 5 recorded: the second faced Mar 22, the later installment."""
    assert _walk(_FEB, date(2026, 4, 5)).last_settled_charge_date == _MAR


def test_a_second_payment_inside_one_interval_bounds_at_the_same_installment():
    """Feb 22 and Mar 10 both fall in the Feb 22 interval: one installment, one bound."""
    assert _walk(_FEB, date(2026, 3, 10)).last_settled_charge_date == _FEB


def test_a_planned_payment_bounds_nothing():
    """Feb 22 recorded, Mar 22 and Apr 22 planned: only the recorded one is settled.

    The whole timeline walks all three, so the bound must read the recorded
    half of it.
    """
    walk = _walk(_FEB, planned=(_MAR, _APR))

    assert [outcome.charge_date for outcome in walk.payment_splits] == [
        _FEB, _MAR, _APR,
    ]
    assert walk.last_settled_charge_date == _FEB


def test_a_payment_before_the_first_installment_bounds_nothing():
    """Due Feb 10, before the Feb 22 first installment: no charge, so no bound.

    A later payment's installment bounds as ever, with the early one beside it.
    """
    early = date(2026, 2, 10)

    assert _walk(early).last_settled_charge_date is None
    assert _walk(early, date(2026, 3, 10)).last_settled_charge_date == _FEB


def test_a_loan_with_no_recorded_payment_has_no_bound():
    """Nothing recorded: nothing is settled, whatever is planned."""
    assert _walk().last_settled_charge_date is None
    assert _walk(planned=(_FEB,)).last_settled_charge_date is None
