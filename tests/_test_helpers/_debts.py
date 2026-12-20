"""A debt stated by hand, as the payoff strategies take one.

:class:`~app.services.debt_strategy_service.DebtAccount` carries a loan's
contract line, which the page reads off a stored loan.  A test that works a
strategy out by hand states the loan instead: what it lent, its rate, what it
bills a month and on which day, and what its record holds.  The line itself is
the app's own (:func:`app.services.loan_ledger.contract_line`), so what is
graded is the strategy over it.
"""

from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal

from app.enums import InterestAccrualConventionEnum
from app.services.debt_strategy_service import DebtAccount
from app.services.loan_ledger import (
    LoanCalendar,
    LoanCashEvent,
    LoanEventStream,
    LoanResetEvent,
    contract_line,
    with_contract_charges,
)
from app.services.rate_period_engine import RatePeriod


@dataclass(frozen=True)
class BilledTerms:
    """What a hand-stated debt's lender bills, and what its record holds.

    Attributes:
        originated: The day the loan was made; its first bill falls the month
            after.
        as_of: The day of the read.
        term: How many bills the contract has; the last closes the loan.
        payment_day: The day of the month it bills on, *originated*'s own when
            ``None``.
        reprices: ``(day, annual rate, level payment)`` for each recorded
            change after the first, ascending.
        escrow_lines: The loan's escrow lines, as its calendar holds them.
        paid: ``(due date, cash)`` per recorded payment.
        asserted_on: A day the record states that the whole amount lent is
            still owed, if any.
    """

    originated: date
    as_of: date
    term: int = 360
    payment_day: int | None = None
    reprices: tuple[tuple[date, Decimal, Decimal], ...] = ()
    escrow_lines: tuple = ()
    paid: tuple[tuple[date, Decimal], ...] = ()
    asserted_on: date | None = None
    #: How it accrues: the one convention the app has.
    convention: InterestAccrualConventionEnum = field(
        default=InterestAccrualConventionEnum.MONTHLY_1_12,
    )

    def calendar(
        self, principal: Decimal, rate: Decimal, level: Decimal,
    ) -> LoanCalendar:
        """The loan's contract terms, lending *principal* at *rate* for *level* a month."""
        stated = [(self.originated, rate, level), *self.reprices]
        return LoanCalendar(
            origination_date=self.originated,
            payment_day=self.payment_day or self.originated.day,
            term_months=self.term,
            original_principal=principal,
            periods=[
                RatePeriod(
                    index=index, start_date=start, annual_rate=annual_rate,
                    period_pi=period_pi, start_month_index=0,
                    term_months_at_start=self.term, convention=self.convention,
                )
                for index, (start, annual_rate, period_pi) in enumerate(stated)
            ],
            escrow_lines=self.escrow_lines,
        )


def _assertion(on_date: date, balance: Decimal, *, is_opening: bool) -> LoanResetEvent:
    """The record stating that *balance* is owed on *on_date*."""
    return LoanResetEvent(
        on_date=on_date, balance=balance, source=None,
        is_opening=is_opening, is_tracking_start=False,
    )


def billed_debt(
    account_id: int, name: str, principal: Decimal, rate: Decimal,
    level: Decimal, **terms,
) -> DebtAccount:
    """Return a debt that lent *principal* at *rate* and bills *level* a month.

    Args:
        account_id: The debt's id.
        name: Its display name.
        principal: What it lent.
        rate: Its annual rate as a decimal fraction, the one it opened at.
        level: Its level monthly payment, principal and interest.
        **terms: :class:`BilledTerms`' fields; ``originated`` and ``as_of``
            are required.

    Returns:
        The :class:`~app.services.debt_strategy_service.DebtAccount`, owing
        what its recorded payments leave and priced at the rate of its first
        terms.
    """
    stated = BilledTerms(**terms)
    calendar = stated.calendar(principal, rate, level)
    resets = [_assertion(stated.originated, principal, is_opening=True)]
    if stated.asserted_on is not None:
        resets.append(
            _assertion(stated.asserted_on, principal, is_opening=False),
        )
    contract = contract_line(
        with_contract_charges(
            LoanEventStream(
                charges=(),
                payments=[
                    LoanCashEvent(
                        on_date=due, cash=cash, source=None, visible_on=due,
                    )
                    for due, cash in stated.paid
                ],
                resets=resets,
            ),
            calendar,
        ),
        stated.as_of,
    )
    settled = contract.settled_splits
    return DebtAccount(
        account_id=account_id, name=name,
        current_principal=settled[-1].balance_after if settled else principal,
        interest_rate=rate, contract=contract,
    )
