"""What the small owner has recorded beside :class:`tests.test_figures._world.World`.

A loan that is paid, an envelope carried forward, a bank file and a card, each on accounts of its
own, so every figure worked from ``World`` alone stands: only its savings pays the loan.
"""

from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal

from app.models.account import Account
from app.services import carry_forward_service
from app.services.balance_at import BalanceContext
from app.utils.dates import add_months
from tests._cards import add_card
from tests._events import bought
from tests._test_helpers import (
    add_escrow_line,
    create_account_via_service,
    create_loan_account,
    create_settled_cash_transaction,
    create_settled_transfer,
    generate_row_of,
    LoanSpec,
    make_expense_template,
)
from tests.test_services.test_statement_import._placement_builder import _seed_import


@dataclass(frozen=True)
class Records:
    """The ids and days the assertions name.

    Attributes:
        car_loan: 12,000.00 at 6% with 480.00 a year of escrow, opened the first of a month.
        installment: Its first installment, a month later, paid twice from savings that day:
            500.00, then 100.00.
        bills: A checking account whose books open at 2,000.00 on the third payday.  30.00 of
            water leaves it the day after.  Its bank file covers the day before it opened to
            three days after, holds that 30.00 and, a day later, 7.00 more nobody recorded,
            and states 1,963.00 on its last day.
        closed: An envelope of 100.00 on it in the fourth paycheck that spent 60.00, and was
            carried into :attr:`open`.
        open: The same envelope in the fifth, today's, with a purchase of 50.00.
        card: A credit card that owes nothing and has no terms.
    """

    car_loan: int
    installment: date
    bills: int
    closed: int
    open: int
    card: int


def add_records(db, seed_user, periods, world) -> Records:
    """Commit what :class:`Records` describes over the world ``build_world`` made."""
    installment = _pay_a_loan(db, seed_user, periods, world)
    bills = create_account_via_service(
        seed_user, db.session, "Checking", "Bills", Decimal("2000.00"),
        observed_on=periods[2].start_date,
    )
    _import_a_bank_file(db, seed_user, periods[2], bills)
    closed, still_open = _carry_an_envelope(db, seed_user, periods, bills)
    card = add_card(seed_user)
    db.session.commit()
    return Records(
        car_loan=installment.car_loan, installment=installment.day, bills=bills.id,
        closed=closed, open=still_open, card=card.id,
    )


@dataclass(frozen=True)
class _PaidLoan:
    """The loan and the installment paid on it."""

    car_loan: int
    day: date


def _pay_a_loan(db, seed_user, periods, world) -> _PaidLoan:
    """Open the car loan and pay its first installment twice, on the day it is due.

    The loan opens on the first of the month the first paycheck starts in, so the installment
    falls one to thirty-one days into the paychecks, all of them before today.
    """
    opened = periods[0].start_date.replace(day=1)
    loan = create_loan_account(
        seed_user, db.session,
        LoanSpec(
            name="Car loan", principal=Decimal("12000.00"), rate=Decimal("0.06000"), term=36,
            origination_date=opened, payment_day=1,
        ),
    )
    add_escrow_line(db.session, loan.id, "Insurance", Decimal("480.00"))
    day = add_months(opened, 1)
    paycheck = max(
        (period for period in periods if period.start_date <= day),
        key=lambda period: period.start_date,
    )
    savings = db.session.get(Account, world.savings)
    for amount in (Decimal("500.00"), Decimal("100.00")):
        create_settled_transfer(
            seed_user, db.session, savings, loan, paycheck,
            amount=amount, settled_on=day, due_date=day,
        )
    return _PaidLoan(car_loan=loan.id, day=day)


def _import_a_bank_file(db, seed_user, period, bills) -> None:
    """Record the water bill and the bank file that holds it and one line more."""
    opened, day = period.start_date, timedelta(days=1)
    create_settled_cash_transaction(
        seed_user, period, Decimal("30.00"), account=bills, name="Water",
        settled_on=opened + day,
    )
    _seed_import(
        db, bills, stated="1963.00", effective_on=opened + 3 * day,
        lines=[(opened + day, "-30.00"), (opened + 2 * day, "-7.00")],
        period=(opened - day, opened + 3 * day),
    )


def _carry_an_envelope(db, seed_user, periods, bills) -> "tuple[int, int]":
    """Carry an envelope's unspent 40.00 into today's paycheck; both rows' ids."""
    definition = make_expense_template(
        db.session, seed_user, amount="100.00", name="Food", category_key="Groceries",
        is_envelope=True, account=bills,
    )
    closed, still_open = (generate_row_of(definition, periods[index]) for index in (3, 4))
    bought(closed, Decimal("60.00"), periods[3].start_date)
    db.session.commit()
    carry_forward_service.carry_forward_unpaid(
        periods[3].id, periods[4].id, seed_user["scenario"].id,
        balance_ctx=BalanceContext.build(seed_user["user"].id),
    )
    bought(still_open, Decimal("50.00"), periods[4].start_date)
    return closed.id, still_open.id
