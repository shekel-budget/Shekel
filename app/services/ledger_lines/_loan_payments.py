"""A loan payment's split as ledger lines.

The REAL principal / interest / escrow / refund split of a confirmed loan
payment, as the balanced CORRECTION the ledger layers on top of the payment's
cash movement (:mod:`._movements`, plan step ``balance:X-bi-6-3``: the
loan-side covering movement's own legs ``Loan +cash / Transit -cash``).  Those
legs put the ENTIRE cash onto the loan, when only the PRINCIPAL portion pays
the debt down, so the ledger books a second balanced set of legs that moves
the non-principal off the loan::

    Loan     -(interest + escrow + excess)
    Interest +interest                        [Expense]
    Escrow   +escrow                          [Expense]
    Refund   +excess                          [Asset]
             --------------------------------
             0

The loan's NET (the cash leg + this correction) is then exactly the real
principal paid.  The split (:mod:`app.services.loan_ledger`) is computed from
the ACTUAL cash (``principal = cash - interest - escrow``), so an extra or short
payment is captured honestly -- and a payment of ``$0.00`` (a missed
installment recorded as paid) carries the whole standing charge as an
underpayment, growing the debt by exactly the interest and escrow it did not
clear.

**A DERIVATION, and its lines link no row** (ruling **R-BAL102**, which
re-ruled **R-BAL100**).  The split is re-computed from scratch by every walk,
exactly as the loan's opening and true-ups are, so it is worked out in the
SAME pass as they are (:func:`._loan_corrections.loan_correction_lines`).  Its
lines carry the paycheck the payment counts in and its visible day, and nothing names
the payment: not its covering movement, which a ``$0.00`` payment does not
have (the seam writes no movement for a figure of nothing, and the walk still
charges the installment).  WHICH payment paid what is the walk's answer
(``loan_walk_reads``), never the ledger's.  Two payments on one day in one
paycheck book a split each (ruling#4779, :mod:`._line`).

It was ``loan_posting_service._payments`` until task#2526 moved it
beside the worked-out read, which sums it.

**Flask-isolated**: plain data in, plain values out; never imports
``request`` / ``session``.
"""

from decimal import Decimal

from app.enums import LedgerAccountKindEnum
from app.models.account import Account
from app.services.balance_at import BalanceContext
from app.services.loan_ledger import PaymentOutcome

from ._chart import linked_key, loan_key
from ._line import LedgerLine, booking_lines

_ZERO_MONEY = Decimal("0.00")

# The three per-loan correction components, each the per-loan ledger account
# KIND it books onto and the :class:`~app.services.loan_ledger.PaymentOutcome`
# attribute holding its amount (its flat read-through properties).  The
# loan-linked leg is handled separately -- it books onto the loan's existing
# Asset/Liability account mirror (the ``linked`` line), not a per-loan account
# -- and is summed from the legs this table emits (finding#2972), so this
# table is the one list of what a split moves off the loan: adding a component
# is a one-line change, and dropping one cannot unbalance the booking.
_LOAN_CORRECTION_COMPONENTS = (
    (LedgerAccountKindEnum.LOAN_INTEREST, "interest"),
    (LedgerAccountKindEnum.LOAN_ESCROW, "escrow"),
    (LedgerAccountKindEnum.LOAN_REFUND, "excess"),
)


def payment_split_lines(
    splits: list[PaymentOutcome], loan: Account, ctx: BalanceContext,
) -> list[LedgerLine]:
    """Return a loan's payment-split lines, one booking for each settled payment.

    Each payment's legs, the loan's own first:

    * the loan's LINKED line (the Asset/Liability mirror the cash movement
      dumped the whole cash onto) gets the negative of the component legs'
      sum, ``-(interest + escrow + excess)``, so the loan's NET across the
      cash leg and this correction is exactly ``principal``;
    * the per-loan ``loan_interest`` Expense line gets ``+interest``;
    * the per-loan ``loan_escrow`` Expense line gets ``+escrow``;
    * the per-loan ``loan_refund`` Asset line gets ``+excess``.

    A component of nothing books ``$0.00``, and an all-principal payment books
    ``$0.00`` on every one, since the loan already nets to principal from the
    cash leg; the read drops each (:func:`._worked_out.worked_out_lines`).  A
    second payment inside one accrual period clears no fresh interest or
    escrow (plan step X-au-g-2c-3b-2).

    **The legs sum to zero by construction, because the loan's leg is summed
    from the component legs as built** (finding#2972).  It was a second
    spelling of them, ``-(outcome.interest + outcome.escrow +
    outcome.excess)`` beside the component table, so a component dropped from
    one and not the other left the booking unbalanced.  Now a dropped
    component books a balanced but WRONG split, the loan keeping the part no
    leg carries off it, and that is a wrong loan balance: the loan's figure
    tests grade it (``test_payoff_overpayment`` in ``tests/test_services/
    test_loan_fold_oracle.py`` for the excess).

    **The PAYCHECK is the one the payment counts in**
    (:meth:`~app.services.loan_loaders.SettledPayment.counted_in`), the paycheck of the
    cash movement's lines too -- and the DAY is the fold's one
    clock for the payment
    (:attr:`~app.services.loan_ledger.PaymentOutcome.visible_on`, the settled
    day the cash movement's lines carry too), so the split and the cash it
    re-classifies land in one paycheck on one date.

    Args:
        splits: The loan's settled outcomes from
            :func:`~app.services.loan_ledger.walk_loan_ledger`
            (``settled_splits`` -- the WHOLE list: the walk bounds nothing),
            each a RECORDED payment's, whose ``source`` is its
            :class:`~app.services.loan_loaders.SettledPayment`.
        loan: The loan the walk is of, with ``account_type`` loaded, which is
            the account every one of its payments' legs is on.
        ctx: The read pass, of the loan's owner, asked for its calendar only where
            there is a payment.

    Returns:
        One line per leg, payment by payment in the splits' order; empty when
        the loan has no settled payment.
    """
    own = linked_key(loan)
    lines: list[LedgerLine] = []
    for outcome in splits:
        components = {
            loan_key(ledger_kind, loan.id): getattr(outcome, attr)
            for ledger_kind, attr in _LOAN_CORRECTION_COMPONENTS
        }
        lines.extend(booking_lines(
            {own: -sum(components.values(), _ZERO_MONEY), **components},
            budgeted_period_id=outcome.source.counted_in(ctx.calendar()).period_id,
            entry_date=outcome.visible_on,
        ))
    return lines
