# Shekel Budget App -- Comprehensive Test Plan: Models

Section 3 of the test plan, whose contents, standards, coverage snapshot,
priority matrix and legend are [`tests/TEST_PLAN.md`](../TEST_PLAN.md).

## 3. Models

### 3.1 `models/transaction.py` -- Priority P0 ✅

**Status: Complete (5 tests in `test_models/test_computed_properties.py`).**

| Status | Test                                                                       |
| ------ | -------------------------------------------------------------------------- |
| ✅     | `test_projected_returns_estimated`                                         |
| ✅     | `test_done_with_actual_returns_actual`                                     |
| ✅     | `test_done_without_actual_returns_estimated`                               |
| ✅     | `test_is_income`                                                           |
| ✅     | `test_is_expense`                                                          |

**Added: 5 new tests**

---

### 3.2 `models/transfer.py` -- Priority P0 ✅

**Status: Complete (2 tests in `test_models/test_computed_properties.py`).**

| Status | Test                                       |
| ------ | ------------------------------------------ |
| ✅     | `test_projected_returns_amount`            |
| ✅     | `test_done_returns_amount`                 |

**Added: 2 new tests**

---

### 3.3 `models/category.py` -- Priority P3 ✅

| Status | Test                                |
| ------ | ----------------------------------- |
| ✅     | `test_display_name_format`          |

**Added: 1 new test**

---

### 3.4 `models/pay_period.py` -- Priority P3 ✅

| Status | Test                                     |
| ------ | ---------------------------------------- |
| ✅     | `test_label_format`                      |

**Added: 1 new test**

---

### 3.5 `models/paycheck_line.py` (PaycheckBreakdown dataclass) -- Priority P2 ✅

| Status | Test                                     |
| ------ | ---------------------------------------- |
| ✅     | `test_total_pre_tax`                     |
| ✅     | `test_total_post_tax`                    |
| ✅     | `test_total_taxes`                       |
| ✅     | `test_empty_deductions_return_zero`      |

**Added: 4 new tests**
