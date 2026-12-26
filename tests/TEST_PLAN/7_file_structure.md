# Shekel Budget App -- Comprehensive Test Plan: Suggested File Structure

Section 7 of the test plan, whose contents, standards, coverage snapshot,
priority matrix and legend are [`tests/TEST_PLAN.md`](../TEST_PLAN.md).

## 7. Suggested File Structure

```
tests/
├── conftest.py                          # Shared fixtures (existing)
├── test_audit_fixes.py                  # Audit-specific tests (existing)
├── TEST_PLAN.md                         # This plan's front page
├── TEST_PLAN/                           # Its numbered sections, this file among them
│
├── test_models/
│   ├── test_transaction_model.py        # effective_amount, is_income, is_expense
│   ├── test_transfer_model.py           # effective_amount
│   ├── test_category_model.py           # display_name
│   ├── test_pay_period_model.py         # label
│   └── test_paycheck_breakdown.py       # total_pre_tax, total_post_tax, total_taxes
│
├── test_schemas/
│   ├── test_transaction_schemas.py      # Create, Update, Inline schemas
│   ├── test_template_schemas.py         # Create, Update schemas
│   ├── test_transfer_schemas.py         # Template Create/Update, Transfer Create/Update
│   ├── test_savings_schemas.py          # Goal Create/Update
│   ├── test_salary_schemas.py           # Profile, Raise, Deduction, FICA schemas
│   └── test_account_schemas.py          # Account, AccountType, PayPeriod, Category schemas
│
├── test_services/
│   ├── test_auth_service.py             # hash, verify, authenticate
│   ├── test_balance_calculator.py       # Edge cases (existing + new)
│   ├── test_carry_forward.py            # Direct carry_forward_unpaid tests
│   ├── test_credit_workflow.py          # Edge cases (existing + new)
│   ├── test_pay_period_service.py       # generate, get_current, get_next, etc.
│   ├── test_paycheck_calculator.py      # Full pipeline (existing + new)
│   ├── test_recurrence_engine.py        # All patterns, regen, conflicts (existing + new)
│   ├── test_savings_goal_service/       # contribution, metrics, count_periods
│   ├── test_tax_calculator.py           # (existing, complete)
│   └── test_transfer_recurrence.py      # generate, regenerate, conflicts
│
├── test_routes/
│   ├── test_auth.py                     # (existing + edge cases)
│   ├── test_grid.py                     # (existing + balance_row)
│   ├── test_accounts.py                 # CRUD, anchor, types, IDOR
│   ├── test_categories.py              # CRUD, HTMX, IDOR
│   ├── test_pay_periods.py              # Generate form + POST
│   ├── test_salary.py                   # Profiles, raises, deductions, breakdown, tax config
│   ├── test_savings.py                  # Dashboard, goal CRUD, IDOR
│   ├── test_settings.py                 # Show, update, validation
│   ├── test_templates.py               # CRUD, preview, IDOR
│   ├── test_transaction_auth.py         # (existing)
│   └── test_transfers.py               # Template CRUD, instances, ad-hoc, IDOR
│
└── test_integration/
    ├── test_salary_grid_workflow.py      # Salary → template → grid transactions
    ├── test_transfer_balance_workflow.py # Transfer → balance calculator
    ├── test_credit_balance_workflow.py   # Credit → the card's payoff row → balance
    └── test_idempotency.py              # Double-submit on all POST routes
```
