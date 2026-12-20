"""Tests for ``app.services.loan_resolver`` (Commit 13 / E-18).

These tests pin the resolver's behavior with hand-computed Decimal
expectations.  The resolver is a pure function, so every test
constructs a duck-typed loan-params object and its rate-change feed
directly (and, for the contract line it reads, any balance true-up) --
no database fixtures are needed.  This keeps the tests fast (the full file runs in well
under a second) and isolates the resolver's logic from the rest of
the system.

Test IDs map to the Commit 13 plan in
``docs/audits/financial_calculations/remediation_plan.md`` section 9.
Every monetary expectation carries the arithmetic in a comment so a
future reader can verify the assertion by hand.

**The payoff composer's cases (``test_the_composer``) retired at plan task
plan#4006** with ``compute_payoff_scenarios``.  It had come to hand a confirmed
view's rows on and nothing more: the plan's trajectories are the balance seam's
fold (``test_loan_timeline``), the contract's the one replay's
(``test_the_contract_line``), and the rows ``balance_at.loan_confirmed_rows``'
(``test_confirmed_view``).
"""
