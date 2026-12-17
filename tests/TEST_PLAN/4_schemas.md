# Shekel Budget App -- Comprehensive Test Plan: Schemas

Section 4 of the test plan, whose contents, standards, coverage snapshot,
priority matrix and legend are [`tests/TEST_PLAN.md`](../TEST_PLAN.md).

## 4. Schemas

### 4.1 `schemas/validation.py` -- Priority P1 ✅

**Status: Complete (51 tests in `test_schemas/test_validation.py`).** All 16 schemas tested in
isolation covering required fields, type coercion, range validation, @pre_load stripping,
and @validates_schema cross-field rules.

| Schema (tests)                  | Key Validations Covered                                  |
| ------------------------------- | -------------------------------------------------------- |
| `TransactionCreateSchema` (3)   | Required fields; `estimated_amount >= 0`                 |
| `TransactionUpdateSchema` (3)   | @pre_load strips; partial update; invalid amount         |
| `InlineTransactionCreateSchema` (2) | Required fields; no name required                    |
| `TemplateCreateSchema` (5)      | Required fields; OneOf pattern; day_of_month range; @pre_load |
| `TemplateUpdateSchema` (3)      | All optional; Date parsing; invalid date                 |
| `TransferTemplateCreateSchema` (3) | `from != to` validator; `default_amount > 0`          |
| `TransferCreateSchema` (2)      | `from != to` validator; valid data                       |
| `TransferUpdateSchema` (2)      | `amount > 0`; partial update                             |
| `SavingsGoalCreateSchema` (3)   | `target_amount > 0`; required fields                     |
| `SavingsGoalUpdateSchema` (2)   | @pre_load strips; Boolean coercion                       |
| `SalaryProfileCreateSchema` (4) | Required fields; OneOf pay_periods; state_code length    |
| `RaiseCreateSchema` (5)         | percentage/flat_amount XOR; month range; both/neither    |
| `PaycheckLineCreateSchema` (3)     | Required fields; the frequency count left with its column (salary:R15-b) |
| `AccountCreateSchema` (3)       | Required fields; @pre_load strips empty optional         |
| `PayPeriodGenerateSchema` (4)   | Defaults; Range num_periods/cadence; missing start_date  |
| `CategoryCreateSchema` (2)      | Required fields; sort_order default                      |

**Added: 51 new tests**
