"""Nothing is projected on a loan that owes nothing (finding REC-539, task#4004).

A plan names its payments without knowing where they clear the loan: a
recurring payment's occurrences run years past its contract, and the
contract's own run to the term's last installment whatever was paid early.
The one replay (:func:`~app.services.loan_ledger.replay_loan_events`) walks
them through the one that pays the loan off and no further, and marks that one
(``PaymentOutcome.is_projected_payoff``, read through
``LoanLedgerWalk.payoff``).  A RECORDED payment is never dropped, whatever the
loan owes when it is walked: its money moved.

*Until that task the replay walked every projection, each one past the payoff
a refund in full into a zero balance, and each reader of the plan stated for
itself where to stop.*

Every loan here is $3,000.00 at 5%, opened 2026-01-01 and charged on the 1st
of February, March, April and May.  A month's interest is the balance x 0.05 /
12, rounded once to the cent (:func:`~app.utils.money.installment_interest`).

Pure: no database, no app context.
"""

from datetime import date
from decimal import Decimal

# Pylint: ``shekel-private-module-import`` -- the seam publishes its what-if over
# a stored loan alone (``balance_at.loan_installments`` with an extra), so the
# tests of an extra over a hand-stated stream reach the seam module that joins
# it, as the contract line's own tests do (``test_the_contract_line``).
# pylint: disable-next=shekel-private-module-import
from app.services.balance_at._loan_stream import replayed_with
from app.services.loan_ledger import (
    LoanCashEvent,
    LoanEventStream,
    LoanLedgerWalk,
    LoanResetEvent,
    replay_loan_stream,
)
from tests._empty import EMPTY_LIST
from tests.oracles.loan_monthly_composition import accrual_charge

_ZERO = Decimal("0.00")
_OPENED = date(2026, 1, 1)
_FEB, _MAR = date(2026, 2, 1), date(2026, 3, 1)
_APR, _MAY = date(2026, 4, 1), date(2026, 5, 1)


def _payment(on_date: date, cash: str) -> LoanCashEvent:
    """A cash event due and visible on *on_date*."""
    return LoanCashEvent(
        on_date=on_date, cash=Decimal(cash), source=None, visible_on=on_date,
    )


def _reset(on_date: date, balance: str, *, is_opening: bool = False) -> LoanResetEvent:
    """An asserted balance: a true-up, or the loan's opening."""
    return LoanResetEvent(
        on_date=on_date, balance=Decimal(balance), source=None,
        is_opening=is_opening, is_tracking_start=False,
    )


def _walk(
    *,
    paid: tuple[LoanCashEvent, ...] = (),
    true_ups: tuple[LoanResetEvent, ...] = (),
    planned: tuple[LoanCashEvent, ...] = (),
    extra: str = "0.00",
) -> LoanLedgerWalk:
    """The $3,000.00 loan replayed over *paid* and *true_ups*, then *planned*.

    *extra* a month is tried out on the plan as read the day the loan opened.
    """
    return replayed_with(
        replay_loan_stream(LoanEventStream(
            charges=[
                accrual_charge(on_date, Decimal("0.05"), _ZERO)
                for on_date in (_FEB, _MAR, _APR, _MAY)
            ],
            payments=list(paid),
            resets=[_reset(_OPENED, "3000.00", is_opening=True), *true_ups],
            projections=list(planned),
        )),
        Decimal(extra), _OPENED,
    )


def _dates_and_balances(outcomes) -> list[tuple[date, Decimal]]:
    """Each payment's due date and the balance it leaves."""
    return [(outcome.due_date, outcome.balance_after) for outcome in outcomes]


class TestThePlanEndsWithThePayoff:
    """The projections walked are the ones that pay the loan, the last paying it off."""

    def test_four_planned_payments_of_1600_are_two(self):
        """$1,600.00 a month from February: March pays it off, April and May have no loan.

        February: 12.50 of interest, 1,587.50 of principal, $1,412.50 left.
        March: 1,412.50 x 0.05 / 12 = $5.89 of interest, and the $1,412.50 is
        repaid with 1,600.00 - 5.89 - 1,412.50 = $181.61 of the payment over.
        """
        walk = _walk(planned=tuple(
            _payment(on_date, "1600.00") for on_date in (_FEB, _MAR, _APR, _MAY)
        ))

        assert _dates_and_balances(walk.projected_splits) == [
            (_FEB, Decimal("1412.50")), (_MAR, _ZERO),
        ]
        payoff = walk.projected_splits[-1]
        assert (payoff.interest, payoff.principal, payoff.excess) == (
            Decimal("5.89"), Decimal("1412.50"), Decimal("181.61"),
        )
        assert walk.payoff is payoff
        assert [
            outcome.is_projected_payoff for outcome in walk.payment_splits
        ] == [False, True]
        # The plan still names all four, for a replay with other cash.
        assert len(walk.stream.projections) == 4

    def test_an_extra_ends_the_plan_on_the_payment_it_clears(self):
        """$1,600.00 a month with $1,500.00 on top: February's payment is the payoff.

        3,000.00 + 12.50 is owed and 3,100.00 paid, so $87.50 comes back and
        nothing follows.
        """
        walk = _walk(
            planned=tuple(
                _payment(on_date, "1600.00") for on_date in (_FEB, _MAR, _APR)
            ),
            extra="1500.00",
        )

        assert _dates_and_balances(walk.projected_splits) == [(_FEB, _ZERO)]
        assert walk.payoff.excess == Decimal("87.50")

    def test_a_plan_that_never_clears_the_loan_runs_to_its_end(self):
        """$100.00 a month: every payment is walked and none is the payoff.

        Interest 12.50, 12.14 (2,912.50 x 0.05 / 12 = 12.1354), 11.77
        (2,824.64: 11.7693) and 11.40 (2,736.41: 11.4017), so $2,647.81 is
        still owed after May.
        """
        walk = _walk(planned=tuple(
            _payment(on_date, "100.00") for on_date in (_FEB, _MAR, _APR, _MAY)
        ))

        assert _dates_and_balances(walk.projected_splits) == [
            (_FEB, Decimal("2912.50")), (_MAR, Decimal("2824.64")),
            (_APR, Decimal("2736.41")), (_MAY, Decimal("2647.81")),
        ]
        assert walk.payoff is None


class TestARecordedPaymentIsNeverDropped:
    """The stop is the plan's: every fact is walked, and its money accounted for."""

    def test_a_payment_settled_after_the_loan_closed_is_refunded_whole(self):
        """February's $3,012.50 closes the loan; March's $1,600.00 comes back, April's is not made.

        March's payment moved real cash into a loan owing nothing, so it is
        walked, all $1,600.00 of it excess.  April's is a plan, and there is
        no loan to pay.  The loan was closed by its record, so nothing
        projected pays it off.
        """
        walk = _walk(
            paid=(_payment(_FEB, "3012.50"), _payment(_MAR, "1600.00")),
            planned=(_payment(_APR, "1600.00"),),
        )

        assert [
            (outcome.due_date, outcome.excess, outcome.balance_after)
            for outcome in walk.payment_splits
        ] == [(_FEB, _ZERO, _ZERO), (_MAR, Decimal("1600.00"), _ZERO)]
        assert walk.projected_splits == EMPTY_LIST
        assert walk.payoff is None
        assert not any(
            outcome.is_projected_payoff for outcome in walk.payment_splits
        )

    def test_a_balance_stated_after_the_close_is_planned_against(self):
        """Closed in February, then found to owe $1,000.00 on Mar 15: April pays that off.

        The statement is a fact, so it walks before any projection and
        reopens the loan; April charges 1,000.00 x 0.05 / 12 = $4.17 on it and
        the planned $1,600.00 clears it.  A walk that ended where the loan
        first reached zero would never read the statement.
        """
        walk = _walk(
            paid=(_payment(_FEB, "3012.50"),),
            true_ups=(_reset(date(2026, 3, 15), "1000.00"),),
            planned=(_payment(_APR, "1600.00"), _payment(_MAY, "1600.00")),
        )

        assert _dates_and_balances(walk.payment_splits) == [
            (_FEB, _ZERO), (_APR, _ZERO),
        ]
        assert walk.payoff.due_date == _APR
        assert walk.payoff.interest == Decimal("4.17")

    def test_a_planned_payment_due_before_the_close_is_not_made(self):
        """March skipped, then April's payment closes the loan: March's plan is not walked.

        An overdue planned payment walks after the last recorded fact,
        whatever its own date (ruling D1).  April faces March's interest too:
        3,000.00 - 1,587.50 = $1,412.50 after February, 5.89 for March and
        5.89 for April, so $1,424.28 closes the loan exactly.
        """
        walk = _walk(
            paid=(_payment(_FEB, "1600.00"), _payment(_APR, "1424.28")),
            planned=(_payment(_MAR, "1600.00"),),
        )

        assert _dates_and_balances(walk.payment_splits) == [
            (_FEB, Decimal("1412.50")), (_APR, _ZERO),
        ]
        assert walk.payoff is None
