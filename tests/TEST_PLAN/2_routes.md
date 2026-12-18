# Shekel Budget App -- Comprehensive Test Plan: Routes

Section 2 of the test plan, whose contents, standards, coverage snapshot,
priority matrix and legend are [`tests/TEST_PLAN.md`](../TEST_PLAN.md).

## 2. Routes

### 2.1 `routes/accounts.py` -- Priority P1 ✅

**Status: Complete (29 tests in `test_routes/test_accounts.py`).**

#### Account CRUD

| Category | Tests Needed                                                                                 | Status                                             |
| -------- | -------------------------------------------------------------------------------------------- | -------------------------------------------------- |
| HP       | GET `/accounts` -- renders list with user's accounts                                          | ✅ `test_list_accounts_renders`                    |
| HP       | GET `/accounts/new` -- renders create form                                                    | ✅ `test_new_account_form_renders`                 |
| HP       | POST `/accounts` -- creates account, redirects to list                                        | ✅ `test_create_account`                           |
| HP       | GET `/accounts/<id>/edit` -- renders edit form                                                | ✅ `test_edit_account_form_renders`                |
| HP       | POST `/accounts/<id>` -- updates account fields                                               | ✅ `test_update_account`                           |
| HP       | POST `/accounts/<id>/delete` -- soft-deactivates account                                      | ✅ `test_deactivate_account`                       |
| HP       | POST `/accounts/<id>/reactivate` -- reactivates account                                       | ✅ `test_reactivate_account`                       |
| SP       | POST `/accounts` -- validation error (missing name)                                           | ✅ `test_create_account_validation_error`          |
| SP       | POST `/accounts` -- duplicate name → flash warning                                            | ✅ `test_create_account_duplicate_name`            |
| SP       | POST `/accounts/<id>` -- duplicate name → flash warning                                       | ✅ `test_update_account_duplicate_name`            |
| IDOR     | GET `/accounts/<id>/edit` -- other user's account → redirect                                  | ✅ `test_edit_other_users_account_redirects`       |
| IDOR     | POST `/accounts/<id>` -- other user's account → redirect                                      | ✅ `test_update_other_users_account_redirects`     |
| IDOR     | POST `/accounts/<id>/delete` -- other user's account → redirect                               | ✅ `test_deactivate_other_users_account_redirects` |
| SM       | POST `/accounts/<id>/delete` -- account in use by active transfers → flash warning, no delete | ✅ `test_deactivate_account_with_active_transfers` |
| IDEM     | POST `/accounts` -- double-submit same name → duplicate flash on 2nd                          | ✅ `test_create_account_double_submit`             |

#### Anchor Balance (Grid Integration)

| Category | Tests Needed                                                            | Status                                          |
| -------- | ----------------------------------------------------------------------- | ----------------------------------------------- |
| HP       | PATCH `/accounts/<id>/true-up` -- updates balance, creates history entry | ✅ `test_true_up_updates_balance`               |
| SP       | PATCH `/accounts/<id>/true-up` -- no current period → 400                | ✅ `test_true_up_no_current_period`             |
| IDOR     | PATCH `/accounts/<id>/true-up` -- other user's account → 404             | ✅ `test_true_up_other_users_account`           |
| FIN      | True-up creates `AccountAnchorHistory` audit record                     | ✅ `test_true_up_updates_balance` (combined)    |

#### Account Type Management

| Category | Tests Needed                                                     | Status                                  |
| -------- | ---------------------------------------------------------------- | --------------------------------------- |
| HP       | POST `/accounts/types` -- creates new account type                | ✅ `test_create_account_type`           |
| HP       | POST `/accounts/types/<id>` -- renames account type               | ✅ `test_rename_account_type`           |
| HP       | POST `/accounts/types/<id>/delete` -- deletes unused type         | ✅ `test_delete_unused_account_type`    |
| SP       | POST `/accounts/types` -- duplicate name → flash warning          | ✅ `test_create_duplicate_account_type` |
| SP       | POST `/accounts/types/<id>/delete` -- type in use → flash warning | ✅ `test_delete_account_type_in_use`    |

**Estimated new tests: ~~30~~ 29 Done (FIN merged into HP true-up test)**

---

### 2.2 `routes/salary.py` -- Priority P1 ✅

**Status: Complete (36 tests in `test_routes/test_salary.py`).**

#### Profile CRUD

| Category | Tests Needed                                                                  | Status                                         |
| -------- | ----------------------------------------------------------------------------- | ---------------------------------------------- |
| HP       | GET `/salary` -- lists profiles with estimated net pay                         | ✅ `test_list_profiles`                        |
| HP       | GET `/salary/new` -- renders create form                                       | ✅ `test_new_profile_form`                     |
| HP       | POST `/salary` -- creates profile with linked template + recurrence + category | ✅ `test_create_profile`                       |
| HP       | GET `/salary/<id>/edit` -- renders edit form                                   | ✅ `test_edit_profile_form`                    |
| HP       | POST `/salary/<id>` -- updates profile, regenerates transactions               | ✅ `test_update_profile`                       |
| HP       | POST `/salary/<id>/delete` -- deactivates profile + template                   | ✅ `test_delete_profile`                       |
| SP       | POST `/salary` -- validation error → flash danger                              | ✅ `test_create_profile_validation_error`      |
| SP       | POST `/salary` -- no baseline scenario → flash danger                          | ✅ `test_create_profile_no_baseline_scenario`  |
| SP       | POST `/salary` -- no active account → flash danger                             | ✅ `test_create_profile_no_active_account`     |
| IDOR     | GET `/salary/<id>/edit` -- other user's profile → redirect                     | ✅ `test_edit_other_users_profile_redirects`   |
| IDOR     | POST `/salary/<id>` -- other user's profile → redirect                         | ✅ `test_update_other_users_profile_redirects` |
| IDOR     | POST `/salary/<id>/delete` -- other user's profile → redirect                  | ✅ `test_delete_other_users_profile_redirects` |
| FIN      | Created profile's yearly figure = its pay x the owner's paycheck count        | ✅ `test_create_profile_yearly_pay_follows_the_cadence` |
| IDEM     | POST `/salary` -- double-submit → 2nd attempt duplicate name or re-create      | ✅ `test_create_profile_double_submit`         |

#### Raises

| Category | Tests Needed                                                                       | Status                                       |
| -------- | ---------------------------------------------------------------------------------- | -------------------------------------------- |
| HP       | POST `/salary/<id>/raises` -- adds raise, regenerates transactions                  | ✅ `test_add_raise`                          |
| HP       | POST `/salary/raises/<id>/delete` -- removes raise, regenerates                     | ✅ `test_delete_raise`                       |
| SP       | POST `/salary/<id>/raises` -- validation error (missing percentage and flat_amount) | ✅ `test_add_raise_validation_error`         |
| SP       | POST `/salary/<id>/raises` -- profile not found → flash danger                      | ✅ `test_add_raise_profile_not_found`        |
| IDOR     | POST `/salary/raises/<id>/delete` -- other user's raise → "Not authorized"          | ✅ `test_delete_other_users_raise_redirects` |
| HP       | HTMX response returns `_raises_section.html` partial                               | ✅ `test_add_raise_htmx_returns_partial`     |

#### Deductions

| Category | Tests Needed                                                           | Status                                            |
| -------- | ---------------------------------------------------------------------- | ------------------------------------------------- |
| HP       | POST `/salary/<id>/lines` -- adds deduction, regenerates           | ✅ `test_add_deduction`                           |
| HP       | POST `/salary/lines/<id>/delete` -- removes deduction, regenerates | ✅ `test_delete_deduction`                        |
| SP       | POST `/salary/<id>/lines` -- validation error                      | ✅ `test_add_deduction_validation_error`          |
| IDOR     | POST `/salary/lines/<id>/delete` -- other user's deduction         | ✅ `test_delete_other_users_deduction_redirects`  |
| HP       | HTMX response returns `_lines_section.html` partial               | ✅ `test_add_deduction_htmx_returns_partial`      |
| BE       | Percentage input converted correctly (6 → 0.06)                        | ✅ `test_add_percentage_deduction_converts_input` |

#### Breakdown & Projection

| Category | Tests Needed                                                               | Status                                            |
| -------- | -------------------------------------------------------------------------- | ------------------------------------------------- |
| HP       | GET `/salary/<id>/breakdown/<period_id>` -- renders breakdown               | ✅ `test_breakdown_renders`                       |
| HP       | GET `/salary/<id>/breakdown` -- redirects to current period                 | ✅ `test_breakdown_current_redirects`             |
| HP       | GET `/salary/<id>/projection` -- renders multi-period projection            | ✅ `test_projection_renders`                      |
| SP       | GET `/salary/<id>/breakdown` -- no current period → flash warning           | ✅ `test_breakdown_no_current_period`             |
| IDOR     | GET `/salary/<id>/breakdown/<period_id>` -- other user's profile → redirect | ✅ `test_breakdown_other_users_profile_redirects` |

#### Tax Config

| Category | Tests Needed                                                             | Status                                    |
| -------- | ------------------------------------------------------------------------ | ----------------------------------------- |
| HP       | GET `/salary/tax-config` -- redirects to Settings (Tax Rates, read-only) | ✅ `test_tax_config_redirects_to_settings` |

The state-tax and FICA POST doors were deleted at plan step salary:X-at-1: the tax law lives in
`app/tax_law/`, and nothing in the app writes it.

**Estimated new tests: ~~35~~ 36 Done**

---

### 2.3 `routes/transfers.py` -- Priority P1 ✅

**Status: Complete (28 tests in `test_routes/test_transfers.py`).**

#### Template Management

| Category | Tests Needed                                                                 | Status                                          |
| -------- | ---------------------------------------------------------------------------- | ----------------------------------------------- |
| HP       | GET `/transfers` -- lists user's transfer templates                           | ✅ `test_list_templates`                        |
| HP       | GET `/transfers/new` -- renders create form with accounts                     | ✅ `test_new_template_form`                     |
| HP       | POST `/transfers` -- creates template with recurrence, generates transfers    | ✅ `test_create_template`                       |
| HP       | GET `/transfers/<id>/edit` -- renders edit form                               | ✅ `test_edit_template_form`                    |
| HP       | POST `/transfers/<id>` -- updates template, regenerates transfers             | ✅ `test_update_template`                       |
| HP       | POST `/transfers/<id>/delete` -- deactivates template, soft-deletes transfers | ✅ `test_delete_template`                       |
| HP       | POST `/transfers/<id>/reactivate` -- reactivates template, restores transfers | ✅ `test_reactivate_template`                   |
| SP       | POST `/transfers` -- validation error → flash danger                          | ✅ `test_create_template_validation_error`      |
| SP       | POST `/transfers` -- from_account == to_account → validation error            | ✅ `test_create_template_same_accounts`         |
| IDOR     | POST `/transfers/<id>` -- other user's template → redirect                    | ✅ `test_update_other_users_template_redirects` |
| IDOR     | POST `/transfers/<id>/delete` -- other user's template → redirect             | ✅ `test_delete_other_users_template_redirects` |
| IDEM     | POST `/transfers` -- double-submit same name → unique constraint              | ✅ `test_create_template_double_submit`         |

#### Grid Cell Routes

| Category | Tests Needed                                               | Status                                  |
| -------- | ---------------------------------------------------------- | --------------------------------------- |
| HP       | GET `/transfers/cell/<id>` -- returns cell partial          | ✅ `test_get_cell`                      |
| HP       | GET `/transfers/quick-edit/<id>` -- returns quick-edit form | ✅ `test_get_quick_edit`                |
| HP       | GET `/transfers/<id>/full-edit` -- returns full-edit form   | ✅ `test_get_full_edit`                 |
| IDOR     | GET `/transfers/cell/<id>` -- other user's transfer → 404   | ✅ `test_get_cell_other_users_transfer` |

#### Transfer Instance Operations

| Category | Tests Needed                                                                       | Status                                                                         |
| -------- | ---------------------------------------------------------------------------------- | ------------------------------------------------------------------------------ |
| HP       | PATCH `/transfers/instance/<id>` -- updates amount                                  | ✅ `test_update_transfer_amount`                                               |
| HP       | POST `/transfers/instance/<id>/mark-done` -- sets status to done                    | ✅ `test_mark_done`                                                            |
| HP       | POST `/transfers/instance/<id>/cancel` -- sets status to cancelled                  | ✅ `test_cancel_transfer`                                                      |
| HP       | DELETE `/transfers/instance/<id>` -- soft-delete (template) or hard-delete (ad-hoc) | ✅ `test_delete_ad_hoc_transfer`, `test_delete_template_transfer_soft_deletes` |
| SM       | Template transfer → `is_override=True` on amount change                            | ✅ `test_template_transfer_override_on_amount_change`                          |
| SM       | Cancel → `effective_amount` returns Decimal("0")                                   | ✅ `test_cancelled_transfer_effective_amount_zero`                             |
| IDOR     | PATCH `/transfers/instance/<id>` -- other user's transfer → 404                     | ✅ `test_update_other_users_transfer`                                          |

#### Ad-Hoc Creation

| Category | Tests Needed                                                                                | Status                                     |
| -------- | ------------------------------------------------------------------------------------------- | ------------------------------------------ |
| HP       | POST `/transfers/ad-hoc` -- creates transfer, returns 201                                    | ✅ `test_create_ad_hoc_transfer`           |
| SP       | POST `/transfers/ad-hoc` -- validation error → 400                                           | ✅ `test_create_ad_hoc_validation_error`   |
| SP       | POST `/transfers/ad-hoc` -- period not owned → 404                                           | ✅ `test_create_ad_hoc_other_users_period` |
| IDEM     | POST `/transfers/ad-hoc` -- double-submit → second succeeds (no unique constraint on ad-hoc) | ✅ `test_create_ad_hoc_double_submit`      |

**Estimated new tests: ~~28~~ Done**

---

### 2.4 `routes/savings.py` -- Priority P1

**Status: Complete (19 tests in `test_routes/test_savings.py`).**

#### Dashboard

| Category | Tests Needed                                                  | Status                                                   |
| -------- | ------------------------------------------------------------- | -------------------------------------------------------- |
| HP       | GET `/savings` -- renders dashboard with goals and projections | ✅ `test_dashboard_renders`, `test_dashboard_with_goals` |
| BE       | No savings accounts → empty dashboard                         | ✅ `test_dashboard_no_savings_accounts`                  |
| BE       | No goals → dashboard still renders account projections        | ✅ `test_dashboard_no_goals`                             |
| HP       | Unauthenticated request → redirect to login                   | ✅ `test_dashboard_requires_login`                       |

#### Goal CRUD

| Category | Tests Needed                                                       | Status                                        |
| -------- | ------------------------------------------------------------------ | --------------------------------------------- |
| HP       | GET `/savings/goals/new` -- renders form with accounts              | ✅ `test_new_goal_form`                       |
| HP       | POST `/savings/goals` -- creates goal, redirects to dashboard       | ✅ `test_create_goal_success`                 |
| HP       | POST `/savings/goals` -- optional fields omitted                    | ✅ `test_create_goal_without_optional_fields` |
| HP       | GET `/savings/goals/<id>/edit` -- renders edit form                 | ✅ `test_edit_goal_form`                      |
| HP       | POST `/savings/goals/<id>` -- updates goal fields                   | ✅ `test_update_goal_success`                 |
| HP       | POST `/savings/goals/<id>/delete` -- soft-deactivates goal          | ✅ `test_delete_goal_success`                 |
| SP       | POST `/savings/goals` -- validation error (missing fields)          | ✅ `test_create_goal_validation_error`        |
| SP       | POST `/savings/goals/<id>` -- negative target_amount                | ✅ `test_update_goal_validation_error`        |
| SP       | POST `/savings/goals` -- another user's account → invalid           | ✅ `test_create_goal_invalid_account`         |
| IDOR     | GET `/savings/goals/<id>/edit` -- other user's goal → redirect      | ✅ `test_edit_goal_idor`                      |
| IDOR     | POST `/savings/goals/<id>` -- other user's goal → redirect          | ✅ `test_update_goal_idor`                    |
| IDOR     | POST `/savings/goals/<id>/delete` -- other user's goal → redirect   | ✅ `test_delete_goal_idor`                    |
| BE       | POST `/savings/goals/999999/delete` -- nonexistent goal             | ✅ `test_delete_nonexistent_goal`             |
| IDEM     | POST `/savings/goals` -- duplicate name+account → unique constraint | ✅ `test_duplicate_goal_name_same_account`    |

**Tests: 19** (5 dashboard + 5 create + 5 update + 3 delete + 1 idempotency)

---

### 2.5 `routes/templates.py` -- Priority P2

**Status: Complete (24 tests in `test_routes/test_templates.py`).**

#### Template CRUD

| Category | Tests Needed                                                                 | Status                                        |
| -------- | ---------------------------------------------------------------------------- | --------------------------------------------- |
| HP       | GET `/templates` -- lists user's templates                                    | ✅ `test_list_templates`                      |
| HP       | GET `/templates` -- empty list                                                | ✅ `test_list_templates_empty`                |
| HP       | GET `/templates/new` -- renders form with categories, accounts, patterns      | ✅ `test_new_template_form`                   |
| HP       | POST `/templates` -- creates template without recurrence                      | ✅ `test_create_template_no_recurrence`       |
| HP       | POST `/templates` -- creates template with recurrence, generates transactions | ✅ `test_create_template_with_recurrence`     |
| HP       | GET `/templates/<id>/edit` -- renders edit form                               | ✅ `test_edit_template_form`                  |
| HP       | POST `/templates/<id>` -- updates template, regenerates                       | ✅ `test_update_template_success`             |
| HP       | POST `/templates/<id>/delete` -- deactivates, soft-deletes transactions       | ✅ `test_delete_deactivates_and_soft_deletes` |
| HP       | POST `/templates/<id>/reactivate` -- reactivates, restores transactions       | ✅ `test_reactivate_restores_transactions`    |
| SP       | POST `/templates` -- validation error (missing fields)                        | ✅ `test_create_template_validation_error`    |
| SP       | POST `/templates/<id>` -- validation error (invalid day_of_month)             | ✅ `test_update_template_validation_error`    |
| SP       | POST `/templates` -- another user's account → invalid                         | ✅ `test_create_template_invalid_account`     |
| SP       | POST `/templates` -- another user's category → invalid                        | ✅ `test_create_template_invalid_category`    |
| IDOR     | GET `/templates/<id>/edit` -- other user's template → redirect                | ✅ `test_edit_template_idor`                  |
| IDOR     | POST `/templates/<id>` -- other user's template → redirect                    | ✅ `test_update_template_idor`                |
| IDOR     | POST `/templates/<id>/delete` -- other user's template → redirect             | ✅ `test_delete_template_idor`                |
| IDOR     | POST `/templates/<id>/reactivate` -- other user's template → redirect         | ✅ `test_reactivate_template_idor`            |
| BE       | POST `/templates/999999/delete` -- nonexistent template                       | ✅ `test_delete_nonexistent_template`         |
| SM       | Update triggers `RecurrenceConflict` → flash warning                         | ✅ `test_update_triggers_recurrence_conflict` |

#### Preview Recurrence

| Category | Tests Needed                                                                                       | Status                            |
| -------- | -------------------------------------------------------------------------------------------------- | --------------------------------- |
| HP       | GET `/templates/preview-recurrence?recurrence_pattern=monthly&day_of_month=15` → returns HTML list | ✅ `test_preview_monthly`         |
| HP       | GET `/templates/preview-recurrence?recurrence_pattern=every_period` → returns list                 | ✅ `test_preview_every_period`    |
| BE       | Pattern = "once" → "No preview" message                                                            | ✅ `test_preview_once_pattern`    |
| BE       | Unknown pattern → "Unknown pattern" message                                                        | ✅ `test_preview_unknown_pattern` |
| BE       | No pattern parameter → "No preview" message                                                        | ✅ `test_preview_no_pattern`      |

**Tests: 24** (2 list + 6 create + 6 update + 3 delete + 2 reactivate + 5 preview)

---

### 2.6 `routes/categories.py` -- Priority P2

**Status: Complete (11 tests in `test_routes/test_categories.py`).**

| Category | Tests Needed                                                           | Status                                          |
| -------- | ---------------------------------------------------------------------- | ----------------------------------------------- |
| HP       | GET `/categories` -- renders list grouped by group_name                 | ✅ `test_list_categories`                       |
| HP       | POST `/categories` -- creates category, redirects                       | ✅ `test_create_category_success`               |
| HP       | POST `/categories` -- HTMX request → returns partial HTML               | ✅ `test_create_category_htmx`                  |
| HP       | POST `/categories/<id>/delete` -- deletes unused category               | ✅ `test_delete_unused_category`                |
| SP       | POST `/categories` -- validation error                                  | ✅ `test_create_category_validation_error`      |
| SP       | POST `/categories` -- HTMX validation error → 400 JSON                  | ✅ `test_create_category_htmx_validation_error` |
| SP       | POST `/categories` -- duplicate group+item → flash warning              | ✅ `test_create_category_duplicate`             |
| SP       | POST `/categories/<id>/delete` -- in use by template → flash warning    | ✅ `test_delete_category_in_use_by_template`    |
| SP       | POST `/categories/<id>/delete` -- in use by transaction → flash warning | ✅ `test_delete_category_in_use_by_transaction` |
| IDOR     | POST `/categories/<id>/delete` -- other user's category → flash danger  | ✅ `test_delete_category_idor`                  |
| BE       | POST `/categories/999999/delete` -- nonexistent category                | ✅ `test_delete_nonexistent_category`           |

**Tests: 11** (1 list + 5 create + 5 delete)

---

### 2.7 `routes/pay_periods.py` -- Priority P2

**Status: Complete (6 tests in `test_routes/test_pay_periods.py`).**

| Category | Tests Needed                                                        | Status                                            |
| -------- | ------------------------------------------------------------------- | ------------------------------------------------- |
| HP       | GET `/pay-periods/generate` -- renders form                          | ✅ `test_generate_form_renders`                   |
| HP       | POST `/pay-periods/generate` -- creates periods, redirects to grid   | ✅ `test_generate_periods_success`                |
| SP       | POST `/pay-periods/generate` -- invalid start_date → 422 with errors | ✅ `test_generate_missing_start_date`             |
| SP       | POST `/pay-periods/generate` -- cadence_days=0 → validation error    | ✅ `test_generate_cadence_zero`                   |
| BE       | `num_periods=1` → creates single period                             | ✅ `test_generate_single_period`                  |
| IDEM     | POST `/pay-periods/generate` -- double-submit → duplicates skipped   | ✅ `test_generate_double_submit_skips_duplicates` |

**Tests: 6**

---

### 2.8 `routes/settings.py` -- Priority P2

**Status: Complete (7 tests in `test_routes/test_settings.py`).**

| Category | Tests Needed                                                    | Status                                     |
| -------- | --------------------------------------------------------------- | ------------------------------------------ |
| HP       | GET `/settings` -- renders settings page                         | ✅ `test_settings_page_renders`            |
| HP       | GET `/settings` -- auto-creates UserSettings if missing          | ✅ `test_settings_auto_creates_if_missing` |
| HP       | POST `/settings` -- updates all three fields                     | ✅ `test_update_all_fields`                |
| SP       | POST `/settings` -- non-numeric grid_periods → flash danger      | ✅ `test_invalid_grid_periods`             |
| SP       | POST `/settings` -- invalid Decimal for inflation → flash danger | ✅ `test_invalid_inflation_rate`           |
| SP       | POST `/settings` -- non-numeric threshold → flash danger         | ✅ `test_invalid_threshold`                |
| BE       | Blank fields skipped (partial update)                           | ✅ `test_blank_fields_skipped`             |

**Tests: 7** (2 show + 5 update)

---

### 2.9 `routes/grid/` -- Priority P2

**Status: Complete (12 tests in `test_routes/test_grid.py` -- 8 existing + 4 new).**

| Category | Tests Needed                                                   | Status                                  |
| -------- | -------------------------------------------------------------- | --------------------------------------- |
| HP       | GET `/grid/balance-row` -- returns recalculated balance partial | ✅ `test_balance_row_returns_partial`   |
| BE       | GET `/grid/balance-row` -- no current period → 204 empty        | ✅ `test_balance_row_no_current_period` |
| BE       | GET `/grid/balance-row` -- custom offset shifts window          | ✅ `test_balance_row_custom_offset`     |
| BE       | GET `/` -- `periods` larger than available → renders available  | ✅ `test_grid_periods_large_value`      |

**Tests: 4 new** (added to existing 8)

---

### 2.10 `routes/transactions.py` -- Priority P2

**Status: Complete (19 tests in `test_routes/test_grid.py` + 13 in
`test_routes/test_transaction_auth.py`).**

| Category | Tests Needed                                                         | Status                                                |
| -------- | -------------------------------------------------------------------- | ----------------------------------------------------- |
| SM       | `mark_done` with `actual_amount` provided → sets actual, status=done | ✅ `test_mark_expense_done` (existing)                |
| SM       | `mark_done` without `actual_amount` → status only                    | ✅ `test_mark_done_without_actual_amount`             |
| SM       | `cancel_transaction` → status=cancelled, `effective_amount`=0        | ✅ `test_cancel_transaction`                          |
| SM       | `mark_credit` → creates payback in next period                       | ✅ `test_mark_credit_creates_payback`                 |
| SM       | `unmark_credit` → reverts to projected, deletes payback              | ✅ `test_unmark_credit_reverts_and_deletes_payback`   |
| HP       | `create_transaction` (full form) → creates with all fields           | ✅ `test_create_transaction_full_form`                |
| BE       | `create_inline` when no baseline scenario → 400                      | ✅ `test_create_inline_no_scenario`                   |
| SM       | Delete template-linked txn → soft-delete (`is_deleted=True`)         | ✅ `test_soft_delete_template_transaction` (existing) |
| SM       | Delete ad-hoc txn → hard-delete                                      | ✅ `test_hard_delete_adhoc_transaction`               |

**Tests: 7 new** (added to existing 12 in test_grid.py)

---

### 2.11 `routes/auth/` (pre-split `routes/auth.py`) -- Priority P3 ✅

**Status: Complete (7 tests).** All edge cases covered.

| Status | Test                                  |
| ------ | ------------------------------------- |
| ✅     | `test_login_disabled_account`         |
| ✅     | `test_rate_limiting_after_5_attempts` |

**Added: 2 new tests**
