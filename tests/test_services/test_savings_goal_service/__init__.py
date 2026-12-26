"""
Shekel Budget App -- Unit Tests for Savings Goal Service

Tests the pure calculation functions in savings_goal_service.py:
calculate_required_contribution, calculate_savings_metrics,
count_periods_until, resolve_goal_target, and calculate_trajectory.

**Every hand-computed figure below assumes the BIWEEKLY cadence.**  Plan step
R7a-2a made "how often is this owner paid" an explicit input where it was a
hardcoded ``PAY_PERIODS_PER_YEAR = 26``, so each case passes :data:`_BIWEEKLY`
and every pre-existing assertion is unchanged.  ``TestCadenceIsTheOwners``
below is where a different cadence is exercised -- and it is the point of the
step: the same dollars answer differently for an owner paid weekly.
"""
