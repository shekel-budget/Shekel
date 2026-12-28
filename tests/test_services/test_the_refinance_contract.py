"""The refinance is the contract of a hypothetical loan (recurrence:R16-f).

The refinance calculator's new loan is the seam's one replay over a stream
holding only its opening: the refinance principal on the pass's as-of, one
fixed-rate period the rate-period engine builds from the new rate and term,
due on the refinanced loan's own day and accruing under its own convention,
escrowing nothing (``balance_at.loan_refinance_installments``, through
``balance_at._loan_stream.new_loan_contract_line`` and the contract from
origination).  Its level payment is the one period's ``period_pi``, and its
last installment is a closing payment the replay resolves.

*Until plan step recurrence:R16-f (ruling R-R53) the new loan was the
amortization engine's own walk (``amortization_engine.project_forward``),
started at the first installment after the first of the process's month,
beside a level payment derived a second time from the same three figures.
Measured 2026-11-14 on a same-day production copy, every row of both walks
agreed for both live loans over eight principal, rate and term cases, a zero
rate among them.*

Every interest figure is the balance x rate / 12, rounded once to the cent
(:func:`~app.utils.money.installment_interest`, the monthly convention).
"""

from datetime import date
from decimal import Decimal

import pytest

from app.services import balance_at
from app.services.balance_at import BalanceContext
from tests._test_helpers import create_loan_account, LoanSpec


def _rows(installments):
    """Each installment as ``(due date, cash, interest, principal, balance after)``."""
    return [
        (
            outcome.due_date, outcome.cash, outcome.interest,
            outcome.principal, outcome.balance_after,
        )
        for outcome in installments
    ]


def _refinanced_loan(seed_user, db, payment_day):
    """A configured $25,000.00 loan due on *payment_day*, the loan being refinanced."""
    return create_loan_account(
        seed_user, db.session,
        LoanSpec(
            name="Refinanced", principal=Decimal("25000.00"), rate=Decimal("0.05500"), term=60,
            origination_date=date(2025, 1, 1), payment_day=payment_day,
        ),
    )


class TestTheRefinanceIsTheOneReplay:
    """The new loan's installments, split by the replay and closed by its last."""

    def test_each_installment_is_split_and_the_last_closes_the_loan(
        self, seed_user, db,
    ):
        """$3,000.00 at 5% over three months, read Jan 15 on a loan due the 15th.

        ruling#4029's loan, as a new note.  The level payment is M =
        3,000 x r(1 + r)^3 / ((1 + r)^3 - 1) at r = 0.05 / 12, $1,008.34.

        * Feb 15: 3,000.00 x 0.05 / 12 = $12.50 of interest, so $995.84 of
          principal, leaving $2,004.16.
        * Mar 15: 2,004.16 x 0.05 / 12 = 8.3507, $8.35, so $999.99 of
          principal, leaving $1,004.17.
        * Apr 15 closes the loan: 1,004.17 x 0.05 / 12 = 4.1840, $4.18, so it
          pays $1,004.17 + $4.18 = $1,008.35, where a third level payment
          would leave $0.01 owing.

        Every installment's period is the new loan's one period, whose P&I
        is the level payment the panel shows.
        """
        account = _refinanced_loan(seed_user, db, payment_day=15)
        ctx = BalanceContext.build(seed_user["user"].id, as_of=date(2026, 1, 15))

        installments = balance_at.loan_refinance_installments(
            account, ctx, Decimal("3000.00"), Decimal("0.05"), 3,
        )

        assert _rows(installments) == [
            (date(2026, 2, 15), Decimal("1008.34"), Decimal("12.50"),
             Decimal("995.84"), Decimal("2004.16")),
            (date(2026, 3, 15), Decimal("1008.34"), Decimal("8.35"),
             Decimal("999.99"), Decimal("1004.17")),
            (date(2026, 4, 15), Decimal("1008.35"), Decimal("4.18"),
             Decimal("1004.17"), Decimal("0.00")),
        ]
        assert [outcome.period.period_pi for outcome in installments] == [
            Decimal("1008.34"),
        ] * 3

    def test_a_zero_rate_bills_the_principal_over_the_term(self, seed_user, db):
        """$1,000.00 at 0% over three months: $333.33 twice, then $333.34 closes it.

        The level payment is 1,000.00 / 3 = 333.333..., $333.33; no
        interest accrues at a zero rate, so the first two leave $666.67 and
        $333.34, and the third pays that.
        """
        account = _refinanced_loan(seed_user, db, payment_day=1)
        ctx = BalanceContext.build(seed_user["user"].id, as_of=date(2026, 1, 15))

        installments = balance_at.loan_refinance_installments(
            account, ctx, Decimal("1000.00"), Decimal("0"), 3,
        )

        assert _rows(installments) == [
            (date(2026, 2, 1), Decimal("333.33"), Decimal("0.00"),
             Decimal("333.33"), Decimal("666.67")),
            (date(2026, 3, 1), Decimal("333.33"), Decimal("0.00"),
             Decimal("333.33"), Decimal("333.34")),
            (date(2026, 4, 1), Decimal("333.34"), Decimal("0.00"),
             Decimal("333.34"), Decimal("0.00")),
        ]
        assert installments[0].period.period_pi == Decimal("333.33")


class TestTheNewLoanIsTheRefinancedLoansOnTheReadsDay:
    """It opens on the pass's as-of, due on the refinanced loan's own day."""

    def test_it_opens_on_the_reads_day_and_keeps_the_loans_due_day(
        self, seed_user, db,
    ):
        """Read Jun 10, 2030 on a loan due the 22nd: due Jul 22 and Aug 22, 2030.

        The read is years from the process's clock, so a new loan opened on
        any day but the pass's would bill other months.  Its first
        installment is the 22nd of the month after the read (a loan's first
        installment, ``installment_calendar.first_installment_date``), and
        it charges a whole month, the installment's own window from Jun 22.
        $1,000.00 at 6% over two months: M = 1,000 x 0.005 x 1.005^2 /
        (1.005^2 - 1) = $503.75.

        * Jul 22: 1,000.00 x 0.06 / 12 = $5.00 of interest, so $498.75 of
          principal, leaving $501.25.
        * Aug 22 closes the loan: 501.25 x 0.06 / 12 = 2.50625, $2.51, so it
          pays $501.25 + $2.51 = $503.76.
        """
        account = _refinanced_loan(seed_user, db, payment_day=22)
        ctx = BalanceContext.build(seed_user["user"].id, as_of=date(2030, 6, 10))

        installments = balance_at.loan_refinance_installments(
            account, ctx, Decimal("1000.00"), Decimal("0.06"), 2,
        )

        assert _rows(installments) == [
            (date(2030, 7, 22), Decimal("503.75"), Decimal("5.00"),
             Decimal("498.75"), Decimal("501.25")),
            (date(2030, 8, 22), Decimal("503.76"), Decimal("2.51"),
             Decimal("501.25"), Decimal("0.00")),
        ]

    def test_an_account_that_is_not_a_configured_loan_is_refused(self, seed_user):
        """A checking account has no note to refinance: the shared guard refuses it."""
        ctx = BalanceContext.build(seed_user["user"].id, as_of=date(2026, 1, 15))

        with pytest.raises(
            ValueError,
            match=r"loan_refinance_installments\(\) requires a configured loan",
        ):
            balance_at.loan_refinance_installments(
                seed_user["account"], ctx, Decimal("1000.00"), Decimal("0.05"), 12,
            )
