# Shekel Budget App -- Comprehensive Test Plan: Integration / Cross-Cutting Tests

Section 5 of the test plan, whose contents, standards, coverage snapshot,
priority matrix and legend are [`tests/TEST_PLAN.md`](../TEST_PLAN.md).

## 5. Integration / Cross-Cutting Tests

### 5.1 End-to-End Workflows -- Priority P1 ✅

**Status: Complete (6 tests in `test_integration/test_workflows.py`).**

| Status | Test                         | Description                                                                                |
| ------ | ---------------------------- | ------------------------------------------------------------------------------------------ |
| ✅     | Salary → Grid                | `test_salary_generates_income_per_period`                                                  |
| ✅     | Template → Recurrence → Grid | `test_monthly_recurrence_hits_correct_periods`                                             |
| ✅     | Transfer → Balance           | `test_transfer_reduces_source_balance`                                                     |
| ✅     | Credit → Payback → Balance   | `test_credit_creates_payback_and_zeroes_effective`                                         |
| ✅     | Anchor True-Up → Balance     | `test_anchor_change_shifts_all_balances`                                                   |
| ✅     | Carry Forward                | `test_carry_forward_moves_projected_items`                                                 |

**Added: 6 new tests**

---

### 5.2 Idempotency -- Priority P2 ✅

**Status: Complete.** All POST endpoints tested for double-submission behavior.
6 tests already existed in route test files; 4 new tests added.

| Status | Route                          | Expected Behavior                                          | Test Location                                    |
| ------ | ------------------------------ | ---------------------------------------------------------- | ------------------------------------------------ |
| ✅     | POST `/login`                  | Second login succeeds (session refresh)                    | `test_integration/test_idempotency.py`           |
| ✅     | POST `/accounts`               | Duplicate name → flash warning, no second account          | `test_routes/test_accounts.py` (existing)        |
| ✅     | POST `/salary`                 | Duplicate profile name → unique constraint error           | `test_routes/test_salary.py` (existing)          |
| ✅     | POST `/templates`              | Creates duplicate (no unique constraint)                   | `test_integration/test_idempotency.py`           |
| ✅     | POST `/transfers`              | Duplicate name → unique constraint error                   | `test_routes/test_transfers.py` (existing)       |
| ✅     | POST `/savings/goals`          | Duplicate name+account → unique constraint error           | `test_routes/test_savings.py` (existing)         |
| ✅     | POST `/categories`             | Duplicate group+item → flash warning                       | `test_routes/test_categories.py` (existing)      |
| ✅     | POST `/pay-periods/generate`   | Duplicate dates silently skipped                           | `test_routes/test_pay_periods.py` (existing)     |
| ✅     | POST `/salary/<id>/raises`     | Creates duplicate raise (no unique constraint)             | `test_integration/test_idempotency.py`           |
| ✅     | POST `/salary/<id>/lines` | Creates duplicate deduction (no unique constraint)         | `test_integration/test_idempotency.py`           |

**Added: 4 new tests**
