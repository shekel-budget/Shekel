"""The helpers and constants every part of this package shares: the module-level helpers of
``tests/test_services/test_confirmed_view.py``, moved verbatim by ``tools/split``.
"""

from datetime import date
from decimal import Decimal

from app.extensions import db
from app.models.loan_params import LoanParams
from app.models.scenario import Scenario
from app.services.balance_at import BalanceContext
# Pylint: ``shekel-private-module-import`` -- the seam publishes a loan's
# balance through ``positions``, over the pass's whole timeline; these cases
# grade the fold over the facts walk the rows are read off, which is the
# seam-private fold the confirmed view's balance read until task#4165.
# pylint: disable-next=shekel-private-module-import
from app.services.balance_at._fold import fold_from_walk
from tests._test_helpers import (
    create_loan_with_trueup,
    create_settled_transfer,
    LoanSpec,
    installment_day,
    seam_confirmed_rows,
    SPLIT_LOAN,
    StatedBalance,
)


_ORIGINATION_PRINCIPAL = SPLIT_LOAN.origination_principal


_ORIGINATION_DATE = SPLIT_LOAN.origination_date


_RATE = SPLIT_LOAN.rate


_ANCHOR_BALANCE = SPLIT_LOAN.anchor_balance


_ANCHOR_DATE = SPLIT_LOAN.anchor_date


_P1 = SPLIT_LOAN.p1


_P2 = SPLIT_LOAN.p2


_P3 = SPLIT_LOAN.p3


# The evaluation date every "all payments visible" assertion reads at, and the
# frozen today after it (the rows answered only as_of <= today until plan step
# recurrence:R16-e; a later read is pinned in ``test_the_contract_line_start``).
_AS_OF = date(2026, 12, 31)


_FROZEN_TODAY = date(2027, 1, 1)


def _loan_params(loan) -> LoanParams:
    """Return the loan account's :class:`LoanParams` row."""
    return db.session.query(LoanParams).filter_by(account_id=loan.id).one()


def _make_loan(
    seed_user, *, anchor_balance=_ANCHOR_BALANCE, anchor_date=_ANCHOR_DATE,
    rate=_RATE, escrow_annual=None, name="Split Loan",
    origination_date=_ORIGINATION_DATE,
):
    """Create the SPLIT_LOAN shape, optionally overriding the anchor or rate.

    A case that walks a payment before its true-up passes
    ``test_the_shape_matrix.py``'s :data:`_ORIGINATION_BEFORE_P1` as
    *origination_date* (plan step
    recurrence:R16-c-2, ruling R-R101).
    """
    return create_loan_with_trueup(
        seed_user, db.session,
        LoanSpec(
            name=name, principal=_ORIGINATION_PRINCIPAL, rate=rate, term=360,
            origination_date=origination_date,
        ), StatedBalance(anchor_balance, anchor_date), escrow_annual=escrow_annual,
    )


def _settle(seed_user, loan, period, cash=Decimal("1000.00"), settled_on=None):
    """Settle a Checking -> loan payment through the production transfer path.

    ``settled_on`` pins the payment's settle day, which is what its
    VISIBILITY keys on (plan step C2's one clock); it defaults to the pay
    period's own start so every payment in a shape is visible from a known day.
    """
    return create_settled_transfer(
        seed_user, seed_user["account"], loan, period,
        amount=cash,
        settled_on=period.start_date if settled_on is None else settled_on,
        due_date=installment_day(loan, period),
    )


def _rows(loan, seed_user, as_of=_AS_OF):
    """Return the seam's confirmed rows for *loan* at *as_of* (baseline scope)."""
    return seam_confirmed_rows(loan.id, seed_user["scenario"].id, as_of)


def _balance(loan, seed_user, as_of=_AS_OF, scenario_id=None):
    """Return the fold of *loan*'s walk at *as_of*: the balance its confirmed rows run to.

    The read pass's walk (``BalanceContext.loan_walk``) at the same scenario
    and as-of :func:`_rows` reads, a pure function of the three, folded at
    *as_of* (``balance_at._fold.fold_from_walk``): what the confirmed view's
    ``balance`` was until task#4165 deleted it.

    Args:
        loan: The loan account.
        seed_user: The seeded user, whose baseline scenario is the default scope.
        as_of: The read's as-of, and the date folded at.
        scenario_id: A scenario other than the baseline, or ``None``.

    Returns:
        The cent-quantized balance owed at *as_of*.
    """
    scenario = db.session.get(
        Scenario,
        seed_user["scenario"].id if scenario_id is None else scenario_id,
    )
    ctx = BalanceContext(user_id=loan.user_id, scenario=scenario, as_of=as_of)
    return fold_from_walk(ctx.loan_walk(loan), [as_of])[as_of]


def _economics(rows):
    """Return each row as ``(date, interest, principal, balance)`` -- the pins."""
    return [
        (row.payment_date, row.interest, row.principal, row.remaining_balance)
        for row in rows
    ]
