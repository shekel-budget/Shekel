"""
Shekel Budget App -- Cash ledger: what a DERIVE-mode loan payment comes to.

:func:`derive_cash` is amount rule 4's derive arm, over the read pass's
:class:`~._amount_basis.AmountBasis`.  The loan's terms are the pass's own
(:attr:`~._amount_basis.AmountBasis.loans`), the memo its loan walk builds the loan's
charges from, so a price and a charge read one calendar, loaded once however many
payments ask (plan step recurrence:R25, ruling **R-R105**) and never by a pass that prices
no loan payment.

**It reads no clock.**  A loan's contractual terms resolve on the installment they
govern (ruling **R-IJ**), so there is no date to hand it but the payment's own.

**It reads the basis's SCENARIO for one installment** (ruling#3980).  A loan's terms are no
scenario's, but the term's LAST installment bills what closes the loan on its record, and
the record's settled payments live in a scenario.

Sits above :mod:`._loan_installment`, whose per-installment rules it delegates to, and
:mod:`._amount_basis`.
"""

from datetime import date
from decimal import Decimal

from ._amount_basis import AmountBasis
from ._loan_installment import _installment_cash


def derive_cash(
    basis: AmountBasis,
    due_date: date | None,
    period_start: date,
    loan_account_id: int,
    extra_principal: Decimal,
) -> Decimal | None:
    """Return a DERIVE-mode payment's cash: P&I + its installment's escrow + extra.

    It reads no status, not ``is_projected``, not ``is_override``, not ``is_deleted``:
    those say whether a row COUNTS and who last touched it, never what prices it (finding
    **N-262**).  It takes the payment's dating values rather than its row, so a written
    transfer and an occurrence nobody has written are priced alike (ruling **R-BAL10**).

    Args:
        basis: The read pass's basis.
        due_date: The payment's own stored due date, or ``None``.
        period_start: The first day of the payment's pay period: the installment
            fallback for a payment carrying no due date.
        loan_account_id: The destination loan.
        extra_principal: The recurring payment's standing extra principal (``0.00`` when
            none), from
            :func:`~app.services.recurring_transfer_query.loan_payment_config`.

    Returns:
        The derived cash, or ``None`` when the loan will not resolve: an account carrying
        no ``LoanParams``, which rule 4 turns into a refusal rather than a fallback to a
        stored figure.
    """
    calendar = basis.loans.contract_of(loan_account_id).calendar
    if calendar is None:
        return None
    return _installment_cash(
        calendar, due_date, period_start, extra_principal,
        lambda: basis.loans.recorded_stream_of(loan_account_id, basis.scenario_id),
    )
