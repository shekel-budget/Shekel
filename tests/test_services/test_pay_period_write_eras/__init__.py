"""The ERA rule at the writer: which batches mint, retire or continue an era.

Plan step ``pay_calendar:C17-a`` (ruling **R-PC58**).  ``record_paydays``
decides through ``pay_schedule_service.era_to_mint`` whether the batch states
a new era, and ``_apply`` retires the eras a mint supersedes.  The rule is
graded in ``test_pay_schedule_service.TestTheEraRule`` on values; these cases
drive the WRITER and read ``budget.pay_eras`` back, so a rule that is right and
a writer that ignores it fail here.

Every case names the eras it expects as ``(effective_from, cadence_days)``
pairs, ascending, read by SQL rather than through the model: the table is the
subject.
"""
