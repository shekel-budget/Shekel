"""Tests for loan_recurrence_sync: the resolver, and the one bound still written.

``app.services.loan_recurrence_sync`` answers a loan payment's CLOSING bound on
every read (:func:`~app.services.loan_recurrence_sync.loan_payment_window`,
the resolver plan step R7d-b built) and WRITES its OPENING bound from the
loan's contract (:func:`~app.services.loan_recurrence_sync.sync_loan_payment_start`,
ruling **R-R29**).  Until plan step R7d-g it also wrote the closing bound into
``budget.recurrence_rules.end_date`` from ten chokepoints, and the first class
here pinned that writer against real loans; **R7d-g deleted the writer**, so
that class now pins the opposite -- the column is NEVER written -- and the
payoff figures it used to assert on the column (``2028-07-01``,
``2028-08-01``) are asserted on the resolver, which is where they always came
from (``LoanFigures.closing_date``, plan step ``recurrence:R7d-h``).

All money is ``Decimal`` from strings.
"""
