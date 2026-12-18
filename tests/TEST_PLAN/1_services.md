# Shekel Budget App -- Comprehensive Test Plan: Services

Section 1 of the test plan, whose contents, standards, coverage snapshot,
priority matrix and legend are [`tests/TEST_PLAN.md`](../TEST_PLAN.md).

## 1. Services

### 1.1 `services/tax_calculator.py` -- Priority P0

**Status: Well covered (30 tests).** No new tests needed.

Existing tests cover: zero-tax scenarios, positive tax scenarios, high income, bracket boundaries,
input validation, dependent credits, legacy wrapper, and marginal bracket application.

| Category | Covered | Notes                              |
| -------- | ------- | ---------------------------------- |
| HP       | Yes     | 7 positive-tax scenarios           |
| SP       | Yes     | 6 input validation tests           |
| BE       | Yes     | 4 bracket boundary tests           |
| FIN      | Yes     | All bracket/credit/deduction paths |

**Estimated new tests: 0**

---

### 1.2 `services/paycheck_calculator.py` -- Priority P0

**Status: Complete (47 tests in `test_services/test_paycheck_calculator.py`).** Full pipeline,
deductions, 3rd-paycheck detection, inflation, cumulative wages, and projections all covered.

#### `calculate_paycheck()` -- Full Pipeline

| Category | Tests Needed                                                                |
| -------- | --------------------------------------------------------------------------- |
| HP       | Basic paycheck: gross → pre-tax → taxes → post-tax → net pay                |
| HP       | Paycheck with no deductions (tax-only)                                      |
| HP       | Paycheck with pre-tax and post-tax deductions                               |
| FIN      | Verify `net_pay = gross - pre_tax - fed - state - ss - medicare - post_tax` |
| FIN      | Verify `taxable_income = gross - pre_tax` (floored at 0)                    |
| FIN      | State tax annualization and de-annualization                                |
| BE       | Zero annual salary                                                          |
| BE       | Missing tax configs (None bracket_set, None state_config, None fica_config) |
| BE       | `taxable_biweekly` floors at Decimal("0") when pre-tax > gross              |

#### `_calculate_deductions()` -- Deduction Logic

| Category | Tests Needed                                                   |
| -------- | -------------------------------------------------------------- |
| HP       | Flat pre-tax deduction applied correctly                       |
| HP       | Flat post-tax deduction applied correctly                      |
| HP       | Percentage-based deduction (calc_method="percentage")          |
| SM       | 24-per-year deduction skipped on 3rd paycheck                  |
| SM       | 12-per-year deduction applied only on first paycheck of month  |
| SM       | 12-per-year deduction skipped on non-first paycheck            |
| BE       | Inactive deduction skipped                                     |
| BE       | Deduction with annual_cap (not yet enforced -- verify behavior) |

#### `_month_ordinal()` -- where a payday sits in its month

Both month-position judgements read this one number since plan step
`balance:X-bh-1`; `_is_third_paycheck()` and `_is_first_paycheck_of_month()`
were separate scans of a caller-supplied period list and are gone.

| Category | Tests Needed                                    |
| -------- | ----------------------------------------------- |
| HP       | Month with exactly 2 paychecks → second is 2    |
| HP       | Month with 3 paychecks → third is 3             |
| BE       | First payday of a month → 1                     |
| BE       | A neighbouring month's paydays are not counted  |
| BE       | A payday past the schedule horizon is projected |
| BE       | A payday below the opening payday is not (N-390)|

#### Inflation Adjustment

| Category | Tests Needed                                           |
| -------- | ------------------------------------------------------ |
| HP       | 1 year of inflation applied correctly                  |
| HP       | 2 years of inflation compounded                        |
| BE       | Period before inflation effective_month → years - 1    |
| BE       | `profile.created_at` is None → 0 years                 |
| BE       | Same year as creation → 0 years                        |
| FIN      | Compound formula: `amount * (1 + rate)^years` verified |

#### Cumulative Wages (`_get_cumulative_wages`)

| Category | Tests Needed                                      |
| -------- | ------------------------------------------------- |
| HP       | Sums gross pay for all prior periods in same year |
| BE       | First period of year → cumulative = 0             |
| BE       | Period in different year than prior periods       |
| FIN      | Cumulative correctly passed to FICA for SS cap    |

#### `project_salary()` -- Multi-Period Projection

| Category | Tests Needed                                         |
| -------- | ---------------------------------------------------- |
| HP       | Returns one breakdown per period                     |
| HP       | Raise events appear in correct period                |
| BE       | Empty periods list → empty result                    |
| FIN      | Cumulative wages accumulate correctly across periods |

**Estimated new tests: 30**

---

### 1.3 `services/recurrence_engine.py` -- Priority P0

**Status: Complete (28 tests in `test_services/test_recurrence_engine.py`).** All 8 patterns,
`generate_for_template()`, `regenerate_for_template()`, `resolve_conflicts()`, and salary-linked
amounts covered.

#### Pattern Matching -- `match_periods()`

| Category | Tests Needed                                                      |
| -------- | ----------------------------------------------------------------- |
| HP       | `monthly` -- generates in correct period for day 15                |
| BE       | `monthly` -- day 31 clamped to 28 in February                      |
| BE       | `monthly` -- day 30 clamped to 28 in February                      |
| HP       | `monthly_first` -- picks first period starting in each month       |
| HP       | `quarterly` -- generates in 4 correct months                       |
| BE       | `quarterly` -- start_month=11 wraps correctly (Nov, Feb, May, Aug) |
| HP       | `semi_annual` -- generates in 2 correct months                     |
| BE       | `semi_annual` -- start_month=8 wraps correctly (Aug, Feb)          |
| HP       | `annual` -- one match per calendar year                            |
| BE       | `annual` -- Feb 29 target in non-leap year                         |
| HP       | `once` -- returns empty list                                       |
| BE       | No periods match any pattern → empty result                       |

#### `generate_for_template()`

| Category | Tests Needed                                                                         |
| -------- | ------------------------------------------------------------------------------------ |
| SM       | Skips periods with immutable-status transactions (done, received, credit, cancelled) |
| SM       | Skips periods with `is_override=True` transactions                                   |
| SM       | Skips periods with `is_deleted=True` transactions                                    |
| HP       | Uses `effective_from` to skip earlier periods                                        |
| HP       | Salary-linked template uses `calculate_paycheck()` net_pay as amount                 |
| BE       | Salary linkage fallback: paycheck calc fails → uses `template.default_amount`        |

#### `regenerate_for_template()`

| Category | Tests Needed                                                |
| -------- | ----------------------------------------------------------- |
| HP       | Deletes unmodified auto-generated entries and recreates     |
| SM       | Raises `RecurrenceConflict` when overrides or deletes exist |
| SM       | Overridden entries preserved through regeneration           |
| SM       | Deleted entries preserved through regeneration              |

#### `resolve_conflicts()`

| Category | Tests Needed                                                 |
| -------- | ------------------------------------------------------------ |
| HP       | `action='keep'` -- no changes made                            |
| HP       | `action='update'` -- clears flags, applies new_amount         |
| BE       | `action='update'` with `new_amount=None` -- clears flags only |

**Estimated new tests: 22**

---

### 1.4 `services/transfer_recurrence.py` -- Priority P0

**Status: Complete (10 tests in `test_services/test_transfer_recurrence.py`).** Generate,
regenerate, resolve_conflicts, and edge cases covered.

| Category | Tests Needed                                                     |
| -------- | ---------------------------------------------------------------- |
| HP       | `generate_for_template()` creates transfers for matching periods |
| HP       | Amount always = `template.default_amount` (no salary linkage)    |
| SM       | Skips immutable-status transfers                                 |
| SM       | Skips overridden and deleted transfers                           |
| HP       | `regenerate_for_template()` deletes and recreates                |
| SM       | Raises `RecurrenceConflict` with overrides                       |
| HP       | `resolve_conflicts()` keep and update actions                    |
| BE       | Template with no recurrence rule → empty result                  |

**Estimated new tests: 8**

---

### 1.5 `services/balance_calculator.py` -- Priority P0

**Status: Complete (14 tests in `test_services/test_balance_calculator.py`).** Edge cases for
pre-anchor periods, None anchor_balance, mixed transactions + transfers all covered.

| Category | Tests Needed                                                               |
| -------- | -------------------------------------------------------------------------- |
| BE       | `anchor_balance=None` → defaults to Decimal("0.00")                        |
| BE       | Pre-anchor periods → not included in output dict                           |
| FIN      | Mixed income + expense in same period                                      |
| FIN      | Mixed transactions AND transfers in same period                            |
| FIN      | Multiple transfers in same period (1 incoming + 1 outgoing)                |
| SM       | Settled transactions (done/received) excluded from anchor period remaining |
| SM       | Credit and cancelled transfers excluded                                    |
| BE       | Empty transactions list + empty transfers list → anchor balance only       |
| BE       | No periods match anchor_period_id (all pre-anchor)                         |
| FIN      | 5-period rollforward with income, expense, and transfers                   |

**Estimated new tests: 10**

---

### 1.6 `services/pay_period_service.py` -- Priority P1

**Status: Complete (17 tests in `test_services/test_pay_period_service.py`).** Generate,
get_current, get_next, get_all, get_periods_in_range all covered.

#### `generate_pay_periods()`

| Category | Tests Needed                                            |
| -------- | ------------------------------------------------------- |
| HP       | Generates correct number of periods with 14-day cadence |
| HP       | Period indices are sequential                           |
| HP       | `end_date = start_date + cadence_days - 1`              |
| BE       | Duplicate start_date silently skipped                   |
| BE       | Appending to existing periods (max index + 1)           |
| SP       | Invalid `start_date` type → raises error                |
| SP       | `cadence_days < 1` → raises error                       |
| BE       | `num_periods=0` → empty result                          |
| BE       | `num_periods=1` → single period                         |

#### `get_current_period()`

| Category | Tests Needed                            |
| -------- | --------------------------------------- |
| HP       | Returns period containing today         |
| BE       | No period contains today → returns None |
| HP       | Custom `as_of` date parameter           |

#### `get_periods_in_range()`

| Category | Tests Needed                                    |
| -------- | ----------------------------------------------- |
| HP       | Returns correct window by index                 |
| BE       | Range beyond available periods → partial result |

#### `get_next_period()` -- RETIRED at plan step `pay_calendar:C2-f1`

Deleted with `companion_service.get_previous_period`.  Both cases below moved,
with the behaviour, to
`test_services/test_pay_calendar_value/test_which_period_holds_a_day.py::TestPeriodStartingAfter`,
which grades `PayCalendar.period_starting_after` and its `period_starting_before`
mirror.

| Category | Tests Needed                             |
| -------- | ---------------------------------------- |
| HP       | Returns the immediately following period |
| BE       | Last period → returns None               |

#### `get_all_periods()`

| Category | Tests Needed                         |
| -------- | ------------------------------------ |
| HP       | Returns all periods ordered by index |

**Estimated new tests: 16**

---

### 1.7 `services/savings_goal_service.py` -- Priority P1

**Status: Complete (14 tests in `test_services/test_savings_goal_service.py`).** Required
contribution, savings metrics, and count_periods_until all covered.

#### `calculate_required_contribution()`

| Category | Tests Needed                                              |
| -------- | --------------------------------------------------------- |
| HP       | Gap exists → returns `gap / remaining_periods`            |
| BE       | Already met (balance >= target) → returns Decimal("0.00") |
| BE       | `remaining_periods = 0` → returns None                    |
| BE       | `remaining_periods < 0` → returns None                    |
| FIN      | Decimal precision: ROUND_HALF_UP to 2 places              |

#### `calculate_savings_metrics()`

Each unit is quantized ONCE from the raw `savings / expenses` ratio, never from
the rounded months figure (plan step X-z5, ruling R-CS, finding N-120). The
non-divisible row is the shape that tells the two rules apart: every other case
here divides exactly, so both give identical answers.

| Category | Tests Needed                                                     |
| -------- | ---------------------------------------------------------------- |
| HP       | Returns months/paychecks/years covered                           |
| FIN      | `paychecks_covered = raw_months * ppy / 12`, rounded once        |
| FIN      | `years_covered = raw_months / 12`, rounded once                  |
| FIN      | Non-divisible ratio: 4076.92/5667.63 → 0.7 / 1.6 / 0.1          |
| FIN      | `ppy` is the OWNER's: 6 months = 13 paychecks biweekly, 26 weekly |
| BE       | `average_monthly_expenses = 0` → all zeros                       |
| BE       | `savings_balance = 0` → all zeros                                |

`ppy` is `PayCadence.periods_per_year`, an argument since plan step R7a-2a; it
was the hardcoded `26` this table used to name.

#### `count_periods_until()`

| Category | Tests Needed                             |
| -------- | ---------------------------------------- |
| HP       | Counts periods from today to target_date |
| BE       | `target_date = None` → returns None      |
| BE       | Target date in the past → returns 0      |
| BE       | No periods in range → returns 0          |

**Estimated new tests: 14**

---

### 1.8 `services/credit_workflow.py` -- Priority P2 ✅

**Status: Complete (9 tests).** All edge cases covered.

| Category | Tests Needed                                                                       | Status |
| -------- | ---------------------------------------------------------------------------------- | ------ |
| IDEM     | `mark_as_credit()` called twice → returns same payback (existing test covers this) | ✅     |
| BE       | Payback uses `actual_amount` when set, `estimated_amount` when not                 | ✅     |
| BE       | Auto-creates "Credit Card: Payback" category if missing                            | ✅     |
| SM       | `unmark_credit()` reverts status to projected                                      | ✅     |
| BE       | No next period → raises ValidationError                                            | ✅     |

**New tests added: 3** (`test_payback_uses_actual_amount_when_set`,
`test_auto_creates_cc_category_if_missing`, `test_no_next_period_raises_validation_error`)

---

### 1.9 `services/carry_forward_service.py` -- Priority P2 ✅

**Status: Complete (9 tests in `test_credit_workflow.py::TestCarryForward`).**

| Category | Tests Needed                                     | Status                                                                              |
| -------- | ------------------------------------------------ | ----------------------------------------------------------------------------------- |
| HP       | Moves projected transactions to target period    | ✅ `test_carry_forward_moves_projected_items`                                       |
| HP       | Returns correct count of moved items             | ✅ `test_carry_forward_moves_projected_items`                                       |
| SM       | Template-linked items flagged `is_override=True` | ✅ `test_carry_forward_flags_template_items_as_override`                            |
| SM       | Done/received items NOT moved                    | ✅ `test_carry_forward_skips_done_items`, `test_carry_forward_skips_received_items` |
| SM       | Cancelled items NOT moved                        | ✅ `test_carry_forward_skips_cancelled_items`                                       |
| SM       | Soft-deleted items NOT moved                     | ✅ `test_carry_forward_skips_soft_deleted_items`                                    |
| SP       | Source period doesn't exist → NotFoundError      | ✅ `test_carry_forward_source_not_found`                                            |
| SP       | Target period doesn't exist → NotFoundError      | ✅ `test_carry_forward_target_not_found`                                            |
| BE       | No projected items → returns 0                   | ✅ `test_carry_forward_empty_source_returns_zero`                                   |

**Estimated new tests: ~~9~~ Done**

---

### 1.10 `services/auth_service.py` -- Priority P2 ✅

**Status: Complete (7 tests in `test_auth_service.py`).**

| Category | Tests Needed                                          | Status                                                       |
| -------- | ----------------------------------------------------- | ------------------------------------------------------------ |
| HP       | `hash_password()` returns bcrypt hash                 | ✅ `test_hash_password_returns_bcrypt_hash`                  |
| HP       | `verify_password()` returns True for matching pair    | ✅ `test_verify_password_returns_true_for_correct_password`  |
| SP       | `verify_password()` returns False for wrong password  | ✅ `test_verify_password_returns_false_for_wrong_password`   |
| HP       | Stranger sign-in returns User on valid credentials    | ✅ `test_authenticate_returns_user_on_valid_credentials`     |
| SP       | Stranger sign-in raises AuthError on wrong email      | ✅ `test_authenticate_raises_auth_error_on_wrong_email`      |
| SP       | Stranger sign-in raises AuthError on wrong password   | ✅ `test_authenticate_raises_auth_error_on_wrong_password`   |
| SP       | Stranger sign-in raises AuthError on disabled account | ✅ `test_authenticate_raises_auth_error_on_disabled_account` |

**Estimated new tests: ~~7~~ Done**
