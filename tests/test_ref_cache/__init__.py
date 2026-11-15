"""
Shekel Budget App -- Reference Cache and Status Boolean Column Tests

Tests for the ref_cache module (Commit #1) and the boolean columns added
to the Status model.  Verifies that:

  - The cache loads all StatusEnum and TxnTypeEnum members at startup.
  - The cache raises RuntimeError when a database row is missing.
  - The Status boolean columns (is_settled, is_immutable, excludes_from_balance)
    are correct for every status.
  - settled_contribution(Transaction) respects the boolean columns.
  - The grid shows "Paid" instead of "Done" for the mark-done button.
  - GoalMode and IncomeUnit ref_cache accessors return valid IDs.
  - GoalModeEnum and IncomeUnitEnum match their database rows exactly.
  - The two-axis recurrence vocabulary (RecurrenceUnit / PeriodPlacement /
    BusinessDayShift) resolves and matches its rows exactly (step R2a).
  - The amount model's AmountSource vocabulary resolves and matches its rows
    exactly, and has no ``own`` row (plan step X-au-c1, ruling R-FI).
"""
