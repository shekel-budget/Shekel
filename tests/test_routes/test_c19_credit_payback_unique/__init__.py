"""Tests for commit C-19: TOCTOU duplicate CC Payback prevention.

Closes audit finding F-008.  Three load-bearing layers are exercised:

1. **Database invariant** -- the partial unique index
   ``uq_transactions_credit_payback_unique`` is declared on
   ``budget.transactions(credit_payback_for_id)`` with the predicate
   ``credit_payback_for_id IS NOT NULL AND is_deleted = FALSE``.  We
   assert the index exists and verify its predicate by attempting
   raw INSERTs that should and should not violate it.
2. **Serialisation** -- since plan step ``balance:X-bn`` (ruling
   **R-CC106**) the request's owner write lock
   (:mod:`app.db_transaction`) makes two concurrent requests wait for
   each other: every command transaction a signed-in request opens
   takes it before it reads any of the owner's data, so the second Credit
   press or CC-ticked purchase reads the first's committed write.  Since
   task#2929 that write is the row's money put on the card, never a payback.
   *Until that step* ``credit_workflow.mark_as_credit`` *and*
   ``entry_credit_workflow.sync_entry_payback`` *each wrapped their
   read-then-insert in* ``SELECT ... FOR NO KEY UPDATE`` *on the source
   row, and two tests here searched the SQL for that clause; they were
   deleted with it (the developer's rule-5 answer, 2026-09-29).*
3. **The route's IntegrityError arm** -- the Credit route answers one
   with the designed 400.  It turned the partial index's refusal into
   the 200 a serialised request would have seen until task#2929, when the
   press stopped writing a payback.  The index was the backstop for the
   envelope purchases' ``sync_entry_payback`` until step#1034 deleted it.

Concurrent-thread tests use ``threading.Barrier`` -- the same
pattern as ``tests/test_concurrent/test_race_conditions.py`` -- so
the two requests start together and race for the owner's lock.  Each
thread runs in its own Flask app context with its own SQLAlchemy
session so the session-scoped identity map does not mask the race we
are trying to verify.
"""
