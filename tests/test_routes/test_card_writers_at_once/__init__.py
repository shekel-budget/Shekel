"""Two writers at once put the money on the card once, and the Credit route answers an
IntegrityError with a 400.

Commit C-19's tests (audit finding F-008, duplicate CC Payback prevention) until step#1034
deleted the payback (ruling#5552): its partial unique index
``uq_transactions_credit_payback_unique`` and that index's tests went with it, and what is
left grades the writers that took the payback's place.

1. **Serialisation** -- since plan step ``balance:X-bn`` (ruling **R-CC106**) the request's
   owner write lock (:mod:`app.db_transaction`) makes two concurrent requests wait for each
   other: every command transaction a signed-in request opens takes it before it reads any
   of the owner's data, so the second Credit press or CC-ticked purchase reads the first's
   committed write, the row's money put on the card.
2. **The route's IntegrityError arm** -- the Credit route answers one with the designed 400.

Concurrent-thread tests run both requests by :func:`tests._request_race.run_at_once`, as
``tests/test_concurrent/test_race_conditions.py`` does, so the two start together and race
for the owner's lock.  Each thread runs in its own Flask app context with its own
SQLAlchemy session so the session-scoped identity map does not mask the race we are trying
to verify.
"""
