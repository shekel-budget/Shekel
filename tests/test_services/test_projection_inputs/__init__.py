"""
Tests for the shared projection-inputs loaders (F-22 / Commit 18).

- Query-builder shape: the deduction-loader helpers return rows that
  match the filter contract the consumers depend on (active
  profile, active deduction, target_account_id membership).  Uses
  the live test DB.

- The payroll feeds, priced by the paycheck engine against real rows.
"""
