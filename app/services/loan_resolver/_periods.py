"""Loan-resolver shared foundation: the note's accrual convention, the confirmed view.

How a loan's note accrues interest (:func:`accrual_convention`), which every
builder of the loan's terms reads, and the :class:`ConfirmedLedgerView` the
seam hands the payoff composer (:mod:`._payoff`).

*It built the loan's rate periods too (``resolve_periods``), and carried the
params and rate changes they came from into the resolver (``LoanInputs``),
until plan step recurrence:R16-f (ruling plan#3984): a recast the lender did
not state is derived from the one replay's balance, which the loan ledger
above this package holds, so the builder is
:func:`app.services.loan_ledger.resolve_periods` and
:func:`._state.resolve_loan` takes the periods themselves.*

*It replayed a loan's confirmed payments forward from its governing anchor
too, one contractual step per payment record (``_replay_from_anchor`` over
``rate_period_engine.replay_schedule``), until plan step recurrence:R16-e
deleted the replay (ruling plan#3382, finding D60's third walk): what the
composer kept of it were two calendar facts, and the loan's record stated
both until plan step recurrence:R16-f deleted the composer's contractual
forward that read them (ruling R-R53).  What only that forward read went at
plan task plan#4165: the governing anchor's selection
(``select_latest_anchor``), the anchors it chose from
(``LoanInputs.anchor_events``), and the view's balance and last event's
date.*

Pure: no Flask, no ``db.session``; the caller loads the data and passes it in.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from app import ref_cache
from app.enums import InterestAccrualConventionEnum
from app.services.amortization_engine import AmortizationRow

if TYPE_CHECKING:
    # Typing-only import: keeps this resolver a runtime model-free leaf
    # (no Flask, no db.session, duck-typed ``loan_params``) while still
    # giving :func:`accrual_convention` a precise hint.  ``from __future__
    # import annotations`` makes the reference a lazy string, so the model
    # layer is never imported at runtime.
    from app.models.loan_params import LoanParams


def accrual_convention(loan_params: LoanParams) -> InterestAccrualConventionEnum:
    """Return how *loan_params*'s note accrues interest, as the enum member.

    THE one reading of ``LoanParams.interest_accrual_convention_id`` (plan step
    recurrence:R16-d, finding **D52**): the stored id becomes the
    :class:`~app.enums.InterestAccrualConventionEnum` member the one interest
    producer (:func:`app.utils.money.installment_interest`) takes.  A stored
    loan's rate periods read it here
    (:func:`app.services.loan_ledger.resolve_periods`), and so do the
    two readers that hold a loan's params outside those periods --
    the payoff strategy's terms
    (:func:`app.services.balance_at.loan_terms`) and the refinance
    calculator's hypothetical loan
    (:func:`app.services.balance_at.loan_refinance_installments`) -- so the
    conversion is spelled once.

    **An id that names no member is refused HERE**, where it is read: a
    ``LoanParams`` built in memory without the column reads ``None``, and
    handed on it would fail only at a walk's first charge, or never on a path
    that charges nothing.  A row the database holds cannot reach the refusal
    (the column is NOT NULL under a foreign key onto the list).  A
    ``KeyError``, the :func:`app.ref_cache.ledger_class_is_debit_normal`
    precedent for a lookup that drives logic, and not a ``ValueError``, which
    the debt-strategy page's handlers turn into a form message.

    Args:
        loan_params: A LoanParams-shaped object exposing
            ``interest_accrual_convention_id``.

    Returns:
        The member the id names.

    Raises:
        KeyError: When the id names no member: ``None``, or an id the ref
            cache does not hold.  The message names the id read.
    """
    convention_id = loan_params.interest_accrual_convention_id
    member = ref_cache.interest_accrual_convention_member(convention_id)
    if member is None:
        raise KeyError(
            f"interest_accrual_convention_id {convention_id!r} names no "
            f"InterestAccrualConventionEnum member.  A loan row the database "
            f"holds cannot (NOT NULL, a foreign key onto "
            f"ref.interest_accrual_conventions), so a LoanParams built in "
            f"memory must state the column."
        )
    return member


@dataclass(frozen=True)
class ConfirmedLedgerView:
    """A loan's genesis-ledger confirmed rows: the payments its record holds.

    What the seam's :func:`app.services.balance_at.confirmed_view` folds off
    the loan's walk, and the loan page's composer
    (:func:`._payoff.compute_payoff_scenarios`) hands its amortization table
    and its band chart.  Produced only there (the single reader call site);
    the pure resolver consumes it blind.

    *It bundled two more values beside the rows until plan task plan#4165:
    the record-confirmed balance owed as of the evaluation date, and the date
    of the latest fact the view folded.  Bundled so the composer's contractual
    forward (seeded at the balance, started at the first installment after
    that date, ruling plan#3382) and the table's rows could never desync:
    they all came from the ledger, or all from the loan's latest assertion
    when no view was supplied.  That forward went at plan step
    recurrence:R16-f (ruling R-R53) and nothing read either value since.  The
    balance was a second home of the fold's balance at the read, which the
    seam folds once (:func:`app.services.balance_at.positions`); the date is
    the record's own (:func:`app.services.loan_ledger.latest_recorded_on`),
    which the contract line starts after
    (:func:`app.services.loan_ledger.contract_projections`).*

    Attributes:
        history_rows: The record-derived confirmed schedule rows (the seam's
            :func:`app.services.balance_at.confirmed_view`, folded from the loan's
            walk since plan step E1d-b),
            chronological, each carrying its payment's ACTUAL principal /
            interest and the real running balance.  Becomes the loan page's
            confirmed rows (``PayoffScenarios.history_rows``), and was
            ``LoanState.schedule``'s confirmed slice until plan step
            recurrence:R16-f.  May be empty (a configured loan with no
            confirmed payment yet).
    """

    history_rows: list[AmortizationRow]
