# Shekel Budget App -- Comprehensive Test Plan: Test Count Summary

Section 6 of the test plan, whose contents, standards, coverage snapshot,
priority matrix and legend are [`tests/TEST_PLAN.md`](../TEST_PLAN.md).

## 6. Test Count Summary

| Module                                      | Priority | Estimated Tests   |
| ------------------------------------------- | -------- | ----------------- |
| **Services**                                |          |                   |
| paycheck_calculator (pipeline + deductions) | P0       | ~~30~~ 47 ✅ Done |
| recurrence_engine (patterns + regen)        | P0       | ~~22~~ 28 ✅ Done |
| balance_calculator (edge cases)             | P0       | ~~10~~ 14 ✅ Done |
| transfer_recurrence                         | P0       | ~~8~~ 10 ✅ Done  |
| pay_period_service                          | P1       | ~~16~~ 17 ✅ Done |
| savings_goal_service                        | P1       | ~~14~~ 14 ✅ Done |
| auth_service                                | P2       | ~~7~~ ✅ Done     |
| carry_forward_service                       | P2       | ~~9~~ ✅ Done     |
| credit_workflow (gaps)                      | P2       | ~~3~~ ✅ Done     |
| **Routes**                                  |          |                   |
| salary.py                                   | P1       | ~~35~~ 36 ✅ Done |
| accounts.py                                 | P1       | ~~30~~ 29 ✅ Done |
| transfers.py                                | P1       | ~~28~~ ✅ Done    |
| templates.py                                | P2       | ~~20~~ 24 ✅ Done |
| savings.py                                  | P1       | ~~16~~ 19 ✅ Done |
| categories.py                               | P2       | ~~10~~ 11 ✅ Done |
| settings.py                                 | P2       | ~~7~~ ✅ Done     |
| pay_periods.py                              | P2       | ~~6~~ ✅ Done     |
| grid.py (gaps)                              | P2       | ~~4~~ ✅ Done     |
| transactions.py (gaps)                      | P2       | ~~9~~ 7 ✅ Done   |
| auth.py (gaps)                              | P3       | ~~2~~ ✅ Done     |
| **Models**                                  |          |                   |
| transaction.py                              | P0       | ~~5~~ ✅ Done     |
| transfer.py                                 | P0       | ~~2~~ ✅ Done     |
| PaycheckBreakdown                           | P2       | ~~4~~ ✅ Done     |
| category.py, pay_period.py                  | P3       | ~~2~~ ✅ Done     |
| **Schemas**                                 |          |                   |
| validation.py (all schemas)                 | P1       | ~~40~~ 51 ✅ Done |
| **Integration**                             |          |                   |
| End-to-end workflows                        | P1       | ~~6~~ ✅ Done     |
| Idempotency                                 | P2       | ~~10~~ 4 ✅ Done  |
|                                             |          |                   |
| **Remaining estimated**                     |          | **0**             |
| **Current total (actual)**                  |          | **470**           |
| **Projected grand total**                   |          | **~467**          |
