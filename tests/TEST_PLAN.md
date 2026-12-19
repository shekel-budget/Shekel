# Shekel Budget App -- Comprehensive Test Plan

## Contents

This page holds the testing standards, the coverage snapshot, the priority matrix and the
legend the sections use; each numbered section is a file of its own under `tests/TEST_PLAN/`.

1. [Services](TEST_PLAN/1_services.md#1-services)
2. [Routes](TEST_PLAN/2_routes.md#2-routes)
3. [Models](TEST_PLAN/3_models.md#3-models)
4. [Schemas](TEST_PLAN/4_schemas.md#4-schemas)
5. [Integration / Cross-Cutting Tests](TEST_PLAN/5_integration.md#5-integration--cross-cutting-tests)
6. [Test Count Summary](TEST_PLAN/6_test_count_summary.md#6-test-count-summary)
7. [Suggested File Structure](TEST_PLAN/7_file_structure.md#7-suggested-file-structure)
8. [Implementation Order](TEST_PLAN/8_implementation_order.md#8-implementation-order)

---

## Testing Standards

- **Framework:** pytest with fixtures from `tests/conftest.py`
- **All tests need docstrings** explaining what is verified and why
- **Inline comments** on non-obvious assertions or setup steps
- **Use `Decimal`, never `float`**, for all monetary amounts
- **Conform to Pylint standards** (snake_case, docstrings, no unused imports)
- **Mirror directory structure:** `tests/test_services/`, `tests/test_routes/`,
  `tests/test_models/`, `tests/test_schemas/`
- **Run pytest after writing tests;** fix all failures before reporting done
- **Fixtures:** Reuse `seed_user`, `seed_periods`, `auth_client` from conftest. Create new fixtures
  in conftest or local helpers for salary, transfers, etc.

---

## Current Coverage Snapshot

| File                                         | Tests   | Notes                                             |
| -------------------------------------------- | ------- | ------------------------------------------------- |
| `test_routes/test_auth.py`                   | 7       | Login/logout, disabled acct, rate limit; complete |
| `test_routes/test_grid.py`                   | 19      | Grid view, balance row, txn CRUD+SM               |
| `test_routes/test_transaction_auth.py`       | 13      | IDOR on transactions; thorough                    |
| `test_routes/test_accounts.py`               | 29      | CRUD, anchor, types; complete                     |
| `test_routes/test_salary.py`                 | 36      | Profiles, raises, deductions, tax                 |
| `test_routes/test_transfers.py`              | 28      | Templates, grid, instances; complete              |
| `test_routes/test_savings.py`                | 19      | Dashboard, goals CRUD; complete                   |
| `test_routes/test_templates.py`              | 24      | CRUD, recurrence preview; complete                |
| `test_routes/test_categories.py`             | 11      | CRUD, HTMX, in-use checks; complete               |
| `test_routes/test_pay_periods.py`            | 6       | Generate form + validation; complete              |
| `test_routes/test_settings.py`               | 7       | Show, update, validation; complete                |
| `test_services/test_auth_service.py`         | 7       | Hash, verify, authenticate; complete              |
| `test_services/test_balance_calculator.py`   | 14      | Edge cases + transfers; complete                  |
| `test_services/test_credit_workflow.py`      | 15      | Credit + carry-forward; complete                  |
| `test_services/test_pay_period_service.py`   | 17      | Generate, current, range, next; complete          |
| `test_services/test_paycheck_calculator.py`  | 47      | Full pipeline + deductions; complete              |
| `test_services/test_recurrence_engine.py`    | 28      | All patterns + regen; complete                    |
| `test_services/test_savings_goal_service.py` | 14      | Contributions, metrics, periods; complete         |
| `test_services/test_tax_calculator.py`       | 30      | Excellent coverage                                |
| `test_services/test_transfer_recurrence.py`  | 10      | Generate, regen, conflicts; complete              |
| `test_models/test_computed_properties.py`    | 13      | effective_amount, is_income/expense, label; complete |
| `test_schemas/test_validation.py`            | 51      | All 16 schemas; complete                          |
| `test_integration/test_workflows.py`         | 6       | End-to-end cross-service workflows; complete      |
| `test_integration/test_idempotency.py`       | 4       | Double-submit: login, templates, raises, deductions |
| `test_audit_fixes.py`                        | 15      | Decimal, IDOR, constraints                        |
| **Total**                                    | **470** |                                                   |

---

## Priority Matrix

Tests are prioritized by risk severity from the adversarial audit.

| Priority          | Criteria                                    | Modules                                                                                          |
| ----------------- | ------------------------------------------- | ------------------------------------------------------------------------------------------------ |
| **P0 -- Critical** | Financial correctness bugs, data corruption | Paycheck calculator pipeline, balance calculator edge cases, recurrence engine advanced patterns |
| **P1 -- High**     | Security gaps, IDOR, mass assignment        | Account routes, salary routes, transfer/savings happy paths, schema validation                   |
| **P2 -- Medium**   | Functional gaps in core workflows           | Template CRUD, category/pay-period routes, settings, carry-forward                               |
| **P3 -- Low**      | Model properties, idempotency, edge polish  | Computed properties, double-submit, rate limiting                                                |

---

## Module Inventory and Test Categories

### Legend

Each subsection marks the test categories needed:

- **HP** -- Happy path (expected inputs produce expected outputs)
- **SP** -- Sad path (malformed input, missing fields, wrong types)
- **IDOR** -- Authorization (User B cannot access User A's resources)
- **BE** -- Boundary/edge cases (zero amounts, max values, empty sets)
- **SM** -- State machine transitions (status workflows, recurrence states)
- **IDEM** -- Idempotency (double-submit on every POST route)
- **FIN** -- Financial calculation correctness

Existing coverage is marked with a checkmark. Gaps are flagged with **[AUDIT GAP]** when identified
in the adversarial audit.
