"""One small owner whose every figure can be worked by hand, for the figure reader's tests."""

from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal

from app import ref_cache
from app.enums import TxnTypeEnum
from app.extensions import db
from app.utils.dates import add_months
from tests._test_helpers import (
    create_loan_account,
    create_savings_account,
    create_settled_cash_transaction,
    create_transfer,
    LoanSpec,
    one_off_row_of,
    restate_account_opening,
)

#: How many months before the first paycheck's the loan opened, and checking's books with it.
#: Counted from the paychecks and never a day of its own: a read covers every month from the
#: first opening on, so one that stood still would make each test here slower every month.
_LOAN_MONTHS_BEFORE = 3


@dataclass(frozen=True)
class World:  # pylint: disable=too-many-instance-attributes
    """The ids and days the assertions name.

    Pylint: ``too-many-instance-attributes`` (12/7) -- a flat record of a seeded world, each
    field one id or day a test names; nesting them would say nothing.

    Attributes:
        user_id: The owner.
        checking: Opened at 1,000.00 the day the loan did.
        savings: Opened at 500.00 the day before the first paycheck.
        archived: An archived savings account, opened at 25.00.
        loan: A 12,000.00 loan.
        loan_opened: Its origination, the first of a month and the first day any account opened.
        paydays: The ten saved paydays, today in the fifth paycheck.
        last_day: The last saved paycheck's last day.
        groceries: 40.00 out of checking, paid two days into the second paycheck.
        rent: 250.00 out of checking, planned for the sixth payday.
        transfer: 100.00 from checking to savings, planned three days into the seventh.
        moves_on: The transfer's day.
    """

    user_id: int
    checking: int
    savings: int
    archived: int
    loan: int
    loan_opened: date
    paydays: "tuple[date, ...]"
    last_day: date
    groceries: int
    rent: int
    transfer: int
    moves_on: date


def family(figures: "dict[str, str]", word: str) -> "dict[str, str]":
    """Return the figures of one family, by the rest of their names."""
    return {
        name.partition("/")[2]: value for name, value in figures.items()
        if name.partition("/")[0] == word
    }


def build_world(seed_user, periods) -> World:
    """Commit the owner :class:`World` describes over ``seed_user`` and ``seed_periods_today``."""
    checking, categories = seed_user["account"], seed_user["categories"]
    first = periods[0].start_date
    savings = create_savings_account(
        seed_user, db.session, "Savings", Decimal("500.00"), observed_on=first,
    )
    archived = create_savings_account(
        seed_user, db.session, "Old Savings", Decimal("25.00"), observed_on=first,
    )
    archived.is_active = False
    loan_opened = add_months(first.replace(day=1), -_LOAN_MONTHS_BEFORE)
    restate_account_opening(db.session, checking, loan_opened)
    loan = create_loan_account(
        seed_user, db.session,
        LoanSpec(principal=Decimal("12000.00"), origination_date=loan_opened),
    )
    groceries = create_settled_cash_transaction(
        seed_user, periods[1], Decimal("40.00"), category=categories["Groceries"],
        name="Weekly shop", settled_on=periods[1].start_date + timedelta(days=2),
    )
    rent = one_off_row_of(
        periods[5], name="December rent", amount="250.00", user_id=seed_user["user"].id,
        account_id=checking.id, scenario_id=seed_user["scenario"].id,
        transaction_type_id=ref_cache.txn_type_id(TxnTypeEnum.EXPENSE),
        category_id=categories["Rent"].id,
    )
    moves_on = periods[6].start_date + timedelta(days=3)
    transfer = create_transfer(
        seed_user, checking, savings, periods[6], Decimal("100.00"), due_date=moves_on,
    )
    db.session.commit()
    return World(
        user_id=seed_user["user"].id, checking=checking.id, savings=savings.id,
        archived=archived.id, loan=loan.id, loan_opened=loan_opened,
        paydays=tuple(period.start_date for period in periods),
        last_day=periods[-1].start_date + timedelta(days=13),
        groceries=groceries.id, rent=rent.id, transfer=transfer.id, moves_on=moves_on,
    )
