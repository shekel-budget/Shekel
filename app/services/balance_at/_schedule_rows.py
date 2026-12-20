"""Balance-at-T seam -- the rows of a loan's schedule, read off the walk.

The loan page's schedule table lists what a loan's record holds and then what
its plan will pay.  Both halves are :class:`~app.services.loan_ledger
.PaymentOutcome` values the one replay produced -- the facts walk's recorded
payments (:meth:`~app.services.balance_at.BalanceContext.loan_walk`) and the
timeline's projected ones (:func:`~._positions.loan_installments`) -- so ONE
builder (:func:`_schedule_row`) makes a row of either, and every figure on it
is the outcome's own: its principal, its interest, its escrow and the balance
left after it.

**Nothing here re-derives what the walk decided** (plan step recurrence:R16-f,
ruling plan#3988).  Until that step the confirmed rows ran a balance of their
own over the walk's splits and corrections, with their own rule for a payment
and an assertion sharing a day; the schedule page looked each confirmed row's
escrow up by the row's date; and the planned rows were a second builder in the
route, grouped by the charge a payment met and numbered by the day it landed.
The last two were wrong where a loan's payments are not one a month: a second
payment inside one installment's interval showed a month's escrow it never
paid (finding **REC-551**), and the payments catching up on skipped months
were one row under the installment a later payment had cleared (finding
**REC-543**).

**A row is named by the installment its payment PAYS**, in both halves (ruling
**R-R109**, which left the planned rows to this step): the installment its own
due date falls in (:func:`~app.services.installment_calendar
.installment_paid_by`), never the day the money moved or is expected to.  A
payment due Mar 10 on a loan due the 22nd is the Feb 22 row, and an
installment due Mar 1 that nothing has paid by Mar 20 is the Mar 1 row, though
the plan counts its money from Mar 21.

**The rows stand in the walk's order**, the recorded half first, because each
row's balance is the one before it less its own principal.  So a month skipped
behind a later recorded payment is a planned row dated BEFORE the recorded row
above it: the replay pays it after everything recorded
(:func:`~app.services.loan_ledger.projection_boundary`), and sorting it back
by date would break the running balance.

*The module was ``_confirmed_view`` until that step, and answered a
``ConfirmedLedgerView`` holding the rows alone, which the loan page read
through a composer (``loan_resolver.compute_payoff_scenarios``) that only
mapped the view to its rows; the view, the composer and the one-field record
it returned (``PayoffScenarios``) are deleted.  The view was built off the
posted ledger until plan step E1d-b, and off the walk since: the fold answers
for a loan whose posting cache is cold (finding B-12).*

Boundary discipline (``CLAUDE.md``): no Flask symbol, no writes; all money is
:class:`~decimal.Decimal`.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from itertools import groupby
from typing import TYPE_CHECKING

from app.models.account import Account
from app.services.amortization_engine import AmortizationRow
from app.services.installment_calendar import (
    final_installment_date,
    installment_of,
    installment_paid_by,
)
from app.services.loan_ledger import LoanCalendar, PaymentOutcome
from app.services.rate_period_engine import payment_number

from ._positions import loan_installments

if TYPE_CHECKING:
    # Type-only: the read pass imports the seam, never the reverse
    # (``_context``'s docstring, plan task plan#4520).
    from ._context import BalanceContext

_ZERO_MONEY = Decimal("0.00")


@dataclass(frozen=True)
class LoanPaymentPeriod:
    """The payments made toward one installment of a loan, under its name.

    What one row of the schedule is built from and what the loan page's "this
    month" bar allocates: one recorded payment, or every payment the plan makes
    toward the installment.

    Attributes:
        installment: The day that NAMES the payments: the installment they pay
            (:func:`~app.services.installment_calendar.installment_paid_by`),
            or the first one's own due date for payments before the loan's
            first installment, which pay none (ruling R-C's early extra).
        number: The installment's number from origination, the first being 1
            (:func:`~app.services.rate_period_engine.payment_number`); ``0``
            for payments before the loan's first installment.
        is_final: Whether the installment is the term's last
            (:func:`~app.services.installment_calendar.final_installment_date`),
            which bills whatever closes the loan and not the level payment.
        payments: The payments' walk outcomes, at least one, in walk order.
    """

    installment: date
    number: int
    is_final: bool
    payments: Sequence[PaymentOutcome]

    @property
    def cash(self) -> Decimal:
        """The cash the payments moved."""
        return sum((paid.cash for paid in self.payments), _ZERO_MONEY)

    @property
    def principal(self) -> Decimal:
        """The debt they paid down; negative where they fell short (plan D5)."""
        return sum((paid.principal for paid in self.payments), _ZERO_MONEY)

    @property
    def interest(self) -> Decimal:
        """The interest they cleared."""
        return sum((paid.interest for paid in self.payments), _ZERO_MONEY)

    @property
    def escrow(self) -> Decimal:
        """The escrow they cleared."""
        return sum((paid.escrow for paid in self.payments), _ZERO_MONEY)


def _payment_period(
    payments: Sequence[PaymentOutcome], calendar: LoanCalendar,
) -> LoanPaymentPeriod:
    """Return *payments* under the installment the first of them pays.

    Args:
        payments: The outcomes, at least one, all due inside one installment's
            interval, or all before the loan's first installment.
        calendar: The calendar the walk was charged on (ruling **R-R100**), so
            a row is placed on the installments its payment was charged by.

    Returns:
        The :class:`LoanPaymentPeriod`.
    """
    terms = calendar.origination_date, calendar.payment_day
    due = payments[0].due_date
    installment = installment_of(*terms, due)
    return LoanPaymentPeriod(
        installment=installment_paid_by(*terms, due),
        is_final=installment == final_installment_date(
            *terms, calendar.term_months,
        ),
        # Counted only once there is an installment to count: the number counts
        # calendar months, and a loan from Jan 5 due the 22nd may be paid on
        # Feb 10, in the month of installment 1 and before it.
        number=(
            0 if installment is None
            else payment_number(calendar.origination_date, installment)
        ),
        payments=payments,
    )


def _schedule_row(period: LoanPaymentPeriod) -> AmortizationRow:
    """Return *period* as one row of the schedule table, recorded or planned.

    The ONE row builder.  The P&I the payments made is split against the
    contractual P&I of the rate period they were charged under, under the
    table's invariant ``principal + interest == payment + extra_payment``: what
    exceeds it is ``extra_payment``, the rest ``payment``.  The term's LAST
    installment holds no extra: the contract bills whatever closes the loan
    there, so no P&I paid on it can exceed the bill.  Read against the level,
    a lender's last bill a few cents above it, or the balloon of a loan that
    is behind, showed as extra nobody paid.  Cash past the
    payoff (the allocation's ``excess``, a lender's refund) is in neither.
    With the escrow beside them a row's parts add up to the cash that moved,
    less any such refund.

    Args:
        period: The payments of the row (:class:`LoanPaymentPeriod`).

    Returns:
        The row, named and numbered by the period's installment, holding the
        balance left after its last payment.
    """
    principal, interest = period.principal, period.interest
    terms = period.payments[0].period
    extra = (
        _ZERO_MONEY if period.is_final
        else max(principal + interest - terms.period_pi, _ZERO_MONEY)
    )
    return AmortizationRow(
        month=period.number,
        payment_date=period.installment,
        payment=principal + interest - extra,
        principal=principal,
        interest=interest,
        escrow=period.escrow,
        extra_payment=extra,
        remaining_balance=period.payments[-1].balance_after,
        is_confirmed=not period.payments[0].is_projected,
        interest_rate=terms.annual_rate,
    )


def loan_confirmed_rows(
    account: Account, ctx: BalanceContext,
) -> list[AmortizationRow]:
    """Return the schedule rows of *account*'s recorded payments, one row each.

    The schedule's recorded half, and what ends the band chart's axis for a
    loan whose contract bills nothing more
    (:func:`app.routes.loan._helpers.band_chart_dates`).  The pass's walk holds
    a payment from its visible day (:func:`~app.services.loan_ledger
    .load_loan_record_as_of`), so the rows are the payments the balance at
    ``ctx.as_of`` folds.  A payment keeps a row of its own, whatever others pay
    its installment: it is a record.

    Not memoized: the walk is the pass's memo, so a second call costs no
    query, and a balance-bearing value stays off the publicly re-exported
    context.

    Args:
        account: The loan account (the caller owns the ownership check).
        ctx: The read pass: its scenario scopes the payments and its ``as_of``
            bounds them.

    Returns:
        The rows in walk order.  EMPTY with no baseline scenario to scope the
        walk by (one of the seam's two readers of the nullable, ruling R-BX),
        and wherever the walk holds no payment, which needs no arm here: an
        account that is not a configured loan walks to nothing, and a read
        before the loan's origination has seen no payment, since money dated
        by then is refused at the settle door and by the database
        (:func:`app.services.cash_ledger.reject_movement_before_books_open`).
    """
    if ctx.scenario_id_or_none is None:
        return []
    walk = ctx.loan_walk(account)
    return [
        _schedule_row(_payment_period([outcome], walk.stream.calendar))
        for outcome in walk.settled_splits
    ]


def loan_planned_periods(
    account: Account, ctx: BalanceContext,
) -> list[LoanPaymentPeriod]:
    """Return what *account*'s plan pays, grouped by the installment it pays.

    The ONE grouping of a loan's plan: the schedule's planned rows and the
    loan page's "this month" bar (:mod:`app.routes.loan.dashboard`) both read
    it.  A tracking payment and a fixed sweep due inside one interval are one
    period; payments before the loan's first installment share that one
    interval.

    **The key is the payment's own due date, never the charge it met** (plan
    step recurrence:R16-f, finding **REC-543**).  The two are one answer until
    a recorded payment stands behind an unpaid month: February and March
    skipped and April paid leaves both catch-ups meeting April's charge, which
    April's payment cleared, and grouped by it they were one row numbered as
    April.

    Args:
        account: The loan account (the caller owns the ownership check).
        ctx: The read pass.

    Returns:
        The periods in walk order, through the one that pays the loan off or
        to the plan's end (:func:`~._positions.loan_installments`); empty for a
        loan already retired.

    Raises:
        BaselineMissingError: When ``scenario`` is None (ruling R-BW).
        ValueError: When *account* is not a configured loan.
    """
    installments = loan_installments(account, ctx)
    calendar = ctx.loan_walk(account).stream.calendar
    return [
        _payment_period(list(payments), calendar)
        for _installment, payments in groupby(
            installments,
            key=lambda paid: installment_of(
                calendar.origination_date, calendar.payment_day, paid.due_date,
            ),
        )
    ]


def loan_schedule_rows(
    account: Account, ctx: BalanceContext,
) -> list[AmortizationRow]:
    """Return *account*'s schedule: its recorded payments, then its plan.

    Args:
        account: The loan account (the caller owns the ownership check).
        ctx: The read pass.

    Returns:
        :func:`loan_confirmed_rows`' rows, then one per installment the plan
        pays (:func:`loan_planned_periods`), ``is_confirmed`` telling them
        apart; empty for a retired loan with no recorded payment.

    Raises:
        BaselineMissingError: When ``scenario`` is None (ruling R-BW).
        ValueError: When *account* is not a configured loan.
    """
    return loan_confirmed_rows(account, ctx) + [
        _schedule_row(period) for period in loan_planned_periods(account, ctx)
    ]
