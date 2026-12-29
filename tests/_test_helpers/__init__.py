"""
Shekel Budget App -- shared test helper utilities.

Underscore-prefixed module name keeps pytest from collecting it as a
test file.  Import functions from here in test modules that need them.

The helpers live in this package's modules, one subject each, moved verbatim from the
single module this package replaced (task#3586).  This module imports every name they
define but the four globals the database clock rebinds as it runs, so
``from tests._test_helpers import X`` reads each helper where it always did.
"""

from tests._settle_days import (
    settle_instant_on,
    default_settle_day,
    typed,
    observed,
    settled_day_basis_id,
    an_entered_day,
    on_both_sides,
    an_asserted_day,
    an_observed_day,
    settle_day_columns,
    figure_source_columns,
    transfer_side_record,
    side_records_by_key,
    press_undo,
    undo_payment,
    press_paid_on_transfer,
)

from ._html_and_paths import APP_PACKAGE_DIR, select_option_values, field_is_disabled
from ._clock import (
    freeze_today,
    today_is,
    _DB_CLOCK_INSERT_ATTRS,
    _DB_CLOCK_BOUND_ENGINES,
    _DB_CLOCK_CALL_RX,
    _DB_CLOCK_TEXT_DEFAULT_RX,
    _DB_CLOCK_EXEMPT_VERBS,
    _FrozenDbClock,
    same_instant_writes,
    _db_clock_insert_attrs,
    _stamp_omitted_db_defaults,
    _db_clock_literal,
    _rewrite_db_clock_calls,
    bind_db_clock_rewriter,
    _freeze_db_clock,
)
from ._loans import (
    _SplitLoan,
    SPLIT_LOAN,
    LoanSpec,
    StatedBalance,
    first_zero_balance_due,
    insert_origination_rate,
    insert_trueup_event,
    insert_tracking_start_event,
    create_loan_account,
    loan_params_for,
    add_escrow_line,
    create_loan_with_trueup,
    create_loan_with_a_late_opening_record,
)
from ._debts import billed_debt
from ._accounts import (
    create_savings_account,
    create_hysa_account,
    _LEDGER_SUITE_ANCHOR_BALANCE,
    create_account_via_service,
    create_account_of_type,
    create_custom_debt,
    make_its_typed_balance_set_it,
    create_second_checking,
)
from ._migrations import (
    _C4C_REVISION_FILE,
    _C17A_REVISION_FILE,
    _C17D2_REVISION_FILE,
    _R18A_REVISION_FILE,
    _R18B_REVISION_FILE,
    _S11E_REVISION_FILE,
    restore_pay_schedule_rhythm_columns,
    rewind_pay_schedule_rhythm,
    _pay_schedule_carries_a_cadence,
    rewind_paycheck_lines_rename,
    replay_paycheck_lines_rename,
    paycheck_line_kind_names,
    _R5A_REVISION_FILE,
    restore_rule_due_day_column,
    restore_pay_period_derived_columns,
    relax_pay_schedule_shift_not_null,
    number_an_older_writers_rows,
    run_migration_callable,
    bring_the_leftover_setting_up,
    put_the_envelope_flag_back,
    with_the_archive_flag_back,
    with_the_envelope_flag_back,
    put_the_terms_back_on_the_rule,
    give_the_rules_their_sets_again,
    RAISE_EXCEPTION_SQLSTATE,
    refused_by_database_rule,
    constraint_name_from,
    load_migration_module,
    load_init_database_module,
)
from ._sides_with_no_day import plant_sides_with_no_day
from ._step_downs import (
    a_record_of_what_a_match_made,
    have_each_opening_state_itself,
    let_a_due_date_be_empty,
    give_the_bill_row_its_day_back,
    keep_the_version_of_what_a_match_made,
    with_the_bill_rows_day_back,
    with_the_version_of_what_a_match_made,
    require_a_due_date_again,
    step_down_through_the_old_credit_drop,
    step_down_through_the_payment_rule,
    step_down_through_the_transfer_column_drop,
    store_a_day_on_each_side,
)
from ._users_and_eras import (
    enable_mfa,
    store_backup_codes,
    register_form_data,
    cadence_form_values,
    shift_form_value,
    shift_id_of,
    rhythm_of,
    era_of,
    EMPTY_CALENDAR_PHASE,
    eras_of,
    mint_fixture_era,
    restate_fixture_era,
    strip_owner_schedule,
    registration_spec,
)
from ._transfers import (
    seam_confirmed_rows,
    contract_forward_references,
    seam_cash_balance_at,
    create_transfer,
    create_settled_transfer,
    create_settled_cash_transaction,
    set_default_grid_account,
)
from ._salary_and_entries import (
    start_test_pay_list,
    DEFAULT_TEST_PAY,
    make_salary_profile,
    make_recurring_raise,
    mark_purchase_settled,
)
from ._settlements import settlement_if_settling, leave_a_kept_payment, spoil_what_is_stored
from ._rows import (
    add_txn,
    cancelled_by_hand,
    generate_row_of,
    one_off_row_of,
    generate_transfer_of,
    _the_one_row_the_engine_writes,
    unheld_status_id,
)
from ._owner_edits import (
    repriced_by_the_owner,
    transfer_repriced_by_the_owner,
    moved_by_the_owner,
    an_archived_occurrence,
    months_deleted,
    months_offered,
    month_brought_back,
    clear_the_schedule,
    definition_firing_twice_in_a_paycheck,
)
from ._anchors import (
    left_unexplained,
    require_assertion_instant,
    observed_day_of,
    add_anchor_history,
    override_anchor,
    reassert_balance_on,
    append_only_guard_lifted,
    account_never_asserted,
    open_books_before_the_first_assertion,
    governing_opening_row,
    _governing_opening_day,
    restate_account_opening,
    restate_opening_equity,
    append_balance_assertion,
    assert_pay_period_invariants,
)
from ._prices_and_rules import (
    priced_alone,
    resolved_amount,
    state_template_price,
    leftover_answer_for,
    is_an_envelope,
    bare_expense_template,
    sole_rule_owned_by,
    make_every_period_rule,
    make_line_cadence_rule,
    first_occurrence_on_day,
    _default_first_occurrence,
    transient_cadence_rule,
    _cadence_spec,
    bare_rule,
    make_cadence_rule,
    state_end,
    walked_phase,
    rows_by_paycheck,
    WEEKLY_FIRST_ON_SEED_PERIODS,
)
from ._templates import (
    create_envelope_txn,
    create_spent_envelope,
    make_expense_template,
    make_income_template,
    make_projected_envelope_expense,
    _priced_repeating_template,
    populate_in_a_fresh_pass,
    make_transfer_template,
)
from ._loan_templates_and_assets import (
    bind_rule_to_loan,
    make_loan_payment_template,
    make_retired_loan_payment,
    make_appreciating_account,
    make_investment_account,
)
from ._sql_and_locks import (
    capture_sql_statements,
    table_read,
    without_parentheses,
    took_advisory_lock,
    advisory_lock_keys,
    OWNER_LOCK_BLOCK_TIMEOUT_MS,
    owner_lock_key,
    HeldOwnerKey,
    bound_lock_waits,
    assert_timed_out_on_owner_key,
)
from ._tax_law import (
    MADE_UP_SOURCES,
    EMPTY_TAX_LAW,
    zero_fica,
    made_up_fica,
    made_up_state,
    no_income_tax_state,
    made_up_year,
    bracket_set_law,
    NO_TAX_LAW,
    fica_only_law,
    state_and_fica_law,
    made_up_law,
)
from ._tax_year import make_tax_profile, make_full_year_periods, saved_paydays
from ._logs import LogCapture
from ._payloads_and_windows import (
    validated_cadence,
    end_bound_payload,
    cadence_payload,
    payroll_basis,
    pricing_over,
    derived_calendar,
    derived_window,
    balances_grown_by_period,
    biweekly_window,
    period_window,
    dashboard_section,
)
from ._read_passes import (
    current_pay_period,
    read_pass_over_paydays,
    read_pass,
    outstanding_set_of,
    parts_of,
    counting_calls,
    recording_folds,
    counting_read_passes,
    PlantedPricing,
    planted_basis,
    transfer_amount,
    basis_for,
    all_periods,
    derived_span,
    last_covered_day,
)
from ._calendar import (
    paycheck_holding,
    open_owner_calendar,
    record_paydays_across_a_hole,
    rebuild_calendar,
    rebuild_calendar_on,
    rebuild_calendar_from_spans,
    pay_periods_hydrated,
    a_later_period,
    a_payday_on,
)
from ._matches import (
    _A_MATCHED_GROUP,
    a_match_of,
    a_match_of_one_purchase,
    match_two_lines,
    matches_hydrated,
)
from ._amount_bases_and_stubs import (
    rendered_transfer_amount,
    rendered_due_date,
    amount_basis_for,
    count_amount_bases,
    write_past_the_amount_seam,
    _figure_column_of,
    make_flat_paycheck_line,
    build_pay_stub_world,
    add_test_pay_stub,
    record_test_pay_stub_year_to_date,
    empty_pay_stub_year_to_date,
    _stub_line_amount,
)
