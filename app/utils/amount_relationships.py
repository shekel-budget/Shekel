"""
Shekel Budget App -- the load option for a TRANSFER's pay period.

**What is left of the amount model's ``utils`` leaf** (task#4596,
ruling#4613).  This module held the whole declared graph of what pricing reads,
below the cash-ledger package for one reason: ``app.services.loan_loaders``,
a loan TERM primitive the cash ledger itself imports
(``cash_ledger._loan_installment``, ``cash_ledger._loan_pricing``), added the
graph's pay-period node to its own queries, and ``cyclic-import`` (R0401)
forbids it asking the cash ledger for one, at module level or at call time.
Every other reader of the graph was inside the package, so the graph moved
there (:mod:`app.services.cash_ledger._input_graph`), beside the rules whose
questions its test for a missing input asks; what loaders outside the package
named here, :func:`transfer_period_load_option`, stays.

It names SQLAlchemy and one model, and no service.
"""

from __future__ import annotations

from sqlalchemy.orm import selectinload

from app.models.transfer import Transfer


def transfer_period_load_option():
    """Return the loader option for a TRANSFER's pay period.

    One spelling for the loaders that read a transfer's period themselves:
    :func:`app.services.loan_loaders.projected_income_legs` and
    :func:`app.services.loan_loaders.settled_payments` sort on the parent's
    period start (plan step X-bi-6a), and the
    dashboard's bills show each bill's (task#4569).  ``selectinload``,
    the strategy the amount model's own graph loads the period with too.

    It was read off that graph's pay-period node until task#4596, so
    that a loader applying it and the amount model's options in one query
    named the path one way: two options naming one path with different
    strategies in one query is a hard SQLAlchemy error, which is how a
    duplicate load was found in ``loan_loaders.query_shadow_income`` (deleted
    at plan step balance:X-bi-6-4b).  No loader has applied the amount
    model's options since task#4569, and they are applied only by the
    model's own re-select, which applies nothing else, so the two can no
    longer meet in one query.

    Returns:
        The ``selectinload`` option for :attr:`Transfer.pay_period`.
    """
    return selectinload(Transfer.pay_period)
