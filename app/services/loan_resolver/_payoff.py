"""Loan-resolver payoff composer: the loan's confirmed history.

Hands a loan page's x-axis and its amortization table the confirmed rows the
record holds, from one view of it.

**It composed three scenarios -- Original / Committed / Accelerated -- until
plan step R7d-g-3** (ruling **R-R88**): the committed slice routed the loan's
projected transfer rows through ``project_forward``'s ``monthly_override`` and
priced the months no row covered from the contract plus ONE picked definition's
extra, and the accelerated slice added the pay-off-sooner lever's what-if on
top.  Both were a SECOND forward walk beside the balance seam's plan fold
(``balance_at._plan`` / ``_plan_fold``), which prices every definition's own
occurrences; the seam's fold is the one forward walk now, read by the loan
page through ``balance_at.loan_installments`` / ``positions`` /
``loan_what_if_owed_at_dates``.

**It projected the CONTRACT's forward too until plan step recurrence:R16-f**
(ruling **R-R53**): ``original_forward``, ``project_forward`` seeded at the
confirmed view's balance from the first installment after the record's last
event (ruling plan#3382), or at the loan's latest assertion when no view was
supplied.  That was a walk of its own beside the one replay, with its own seed,
its own extra clamp and its own closing rule.  The contract line is the one
replay over the loan's facts with the contract's cash now
(:func:`app.services.balance_at.loan_contract_installments`), so what is left
here is the record's confirmed rows.

Pure: no Flask, no ``db.session``; the caller loads the data and passes it in.
"""

from dataclasses import dataclass

from app.services.amortization_engine import AmortizationRow

from ._periods import ConfirmedLedgerView


@dataclass(frozen=True)
class PayoffScenarios:
    """The loan's confirmed history, from ONE view of the record.

    Frozen because the composer returns a snapshot the caller renders; every
    consumer reads one instance.  One of what were ten fields until plan step
    R7d-g-3, and two until plan step recurrence:R16-f -- see the module
    docstring for the slices that moved to the balance seam's fold and the
    contract line.

    Attributes:
        history_rows: The confirmed view's rows, from origination through
            the evaluation date, each ``is_confirmed=True``
            (:attr:`ConfirmedLedgerView.history_rows`).  Empty when the loan
            has no confirmed payment, and when no view was supplied.
    """

    history_rows: list[AmortizationRow]


def compute_payoff_scenarios(
    *,
    confirmed_view: ConfirmedLedgerView | None,
) -> PayoffScenarios:
    """Return the loan's confirmed history off *confirmed_view*.

    **It projected the owner's PLAN too until plan step R7d-g-3** (ruling
    **R-R88**): the committed and accelerated slices routed the projected
    transfer rows through ``monthly_override`` and applied a loan-level
    ``extra_principal`` and the lever's ``extra_monthly`` on top.  The
    override amounts were priced by amount rule 4 with each definition's
    extra INSIDE them (since ``balance:X-au-g-2c-1``), so the loan-level
    extra paid twice on every row-covered month (measured 2026-09-14: P&I
    ``$526.46`` + a ``$100`` extra arrived as ``$626.46`` and the month then
    paid ``$676.46``), and the months no row covered were priced from the
    contract plus ONE picked definition's extra (plan ledger row **D49**).

    **It projected the CONTRACT until plan step recurrence:R16-f** (ruling
    **R-R53**), and so took the loan's :class:`LoanInputs` to read its terms
    and, with no view, its latest assertion; the contract line is the one
    replay's now (:func:`app.services.balance_at.loan_contract_installments`),
    and the record's rows need neither.

    Args:
        confirmed_view: The loan's genesis-ledger confirmed view (via
            ``balance_at.confirmed_view``), whose ledger-derived rows become
            ``history_rows``, or ``None`` where the seam has none: no
            baseline scenario, or a loan that has not originated by the
            read's as-of.

    Returns:
        A :class:`PayoffScenarios` with the confirmed history: empty for a
        ``None`` view, as there is no record to read rows off.
    """
    if confirmed_view is None:
        return PayoffScenarios(history_rows=[])
    return PayoffScenarios(history_rows=list(confirmed_view.history_rows))
