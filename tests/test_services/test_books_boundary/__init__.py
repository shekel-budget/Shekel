"""A movement cannot predate the books it is in (plan step X-f3c-2b, **R-HG**).

**The rule, in one sentence.** An account's opening equity is the balance at the
CLOSE of ``budget.account_openings.opened_on`` -- the same rule
``account_anchor_history.observed_on`` states for an assertion (ruling R-DH (a))
-- so no cash movement may be dated ON OR BEFORE that day.

**Three tiers grade it here, and each covers what the one below cannot.**

* The PREDICATE (:func:`app.services.cash_ledger.reject_movement_before_books_open`),
  where the boundary itself is pinned from both sides so a ``<`` written where
  the code has ``<=`` fails.
* The two writers of a day (:func:`app.services.settle_day_writer.record_settle_day` for a
  plan row, :mod:`app.services.money_writer` for money that moved) and the doors above
  them, which is what makes the refusal a sentence a date box can render rather than a
  database exception at COMMIT.
* The DATABASE, which is the only tier that sees the writers the other two
  cannot: a bulk ``query.update()`` with no ORM instance, an opening restated
  FORWARD past a movement that already exists, and anything a future writer
  does that nobody enumerated.

**Why the third tier is graded here and not taken on trust.** The app's own
history is the argument: Reconcile stored its ticks by a bulk ``UPDATE`` no Python
guard saw, until step#6235. A guard whose scope nobody measured is a guard whose
scope is wrong.
"""
