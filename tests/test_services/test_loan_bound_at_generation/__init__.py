"""R7d-c-2: a GENERATE pass bounds a loan payment by asking the loan.

``recurrence_engine.resolve_generation_plan`` is the preamble both engines run
before they write a row: the ownership check, the rule-present gate, and the
occurrence walk narrowed to the pass's window.  Plan step **R7d-c-2** moves
that walk onto the composed door
(:func:`app.services.recurring_definition.read_definition`), so every
occurrence is narrowed by the rule's authored bound AND by the stop its
destination derives -- a transfer paying a loan stops where the loan's balance
folds to zero -- instead of by the rule's own columns alone.

**What the column is, and why asking beats reading it.**
``budget.recurrence_rules.end_date`` holds the loan's projected payoff as a
snapshot, written by ten chokepoints between them.  A payoff is a fold over the
loan's whole forward plan, so a value persisted at mutation time is a CACHE,
and any reader can arrive before the next writer runs -- plan ledger row
**D35**, measured on production 2026-08-25 as ``2029-01-22`` stored against
``2029-02-22`` derived: one ``$531.94`` installment never generated.

**Since plan step R7d-g the column is the owner's word for EVERY definition,
the standing payment included** (ruling **R-R82**): the ten chokepoints that
wrote the cache are deleted and the cache is NULLed (ruling **R-R80**), so a
date in that column can only be one an owner authored, and the door composes
it with the derived stop -- both bind, the earlier wins.  Between R7d-c-2
and R7d-g the door read the standing payment's column as the cache it was
(ruling **R-R56**) and :class:`TestAStoredStopOnTheStandingPaymentIsTheOwnersWord`
pinned that a cache in either direction bound nothing; it now pins the
opposite for the same two directions.  A SECOND recurring transfer into the
same loan was always its owner's -- the pair
:class:`TestTheRulesOwnBoundStillBinds` grades.

**Measured on a production clone, 2026-09-11** (harness
``tests/manual/verify_loan_bound_at_generation.py``, base ``584b30fa``): the
two LIVE doors -- extend past the payoff, regenerate the tail -- came back
byte-identical, because both loan-payment rules store exactly what the loan
derives today.  The three PLANTED doors moved: the column re-authored one
month early wrote 34 rows on the base tree against 35 on the branch (the
``2029-02-22`` installment); a second ``$50.00`` definition into the same loan
bound ``2035-12-22`` wrote 65 rows to ``2031-08-22`` on the base tree against
35 to ``2029-02-22`` on the branch; and a true-up moving the payoff to
``2027-08-22`` with the column left behind had the base tree's maintain pass
retire nothing while the branch's retired 18 rows.

**Cut twice.**  The first build (``de8d1a56``) was HELD, because its own
adversarial review measured door-bounded generation writing one installment
PAST a loan's life through the reset door: the forward plan priced a slot
behind ``as_of`` that no row answered by neither tier, so a pass opened in
the rebuild's hole read the payoff one installment late (plan ledger row
**D46**).  The developer ruled root cause first (**R-R64**, **R-R65**): the
plan prices every occurrence a definition names that the schedule places and
no row in any state answers, past or future, and that rule shipped with plan
step **R16-b-2** AHEAD of this one.  This module was re-cut on that tree, and
:class:`TestThePopulationDoor` now carries the reset door as a control.  The
harness re-run on that tree (its module docstring has the figures): the two
live doors byte-identical again, and the planted second definition now stops
at the SUMMED payoff ``2028-11-22`` on the branch (32 rows) where the base
tree -- R16-b-2's fold without this step -- writes the Van's own rows to the
column's ``2029-02-22`` and the sweep's to ``2031-08-22``: the sum reaches
the rows only through generation taking the door.

All money is ``Decimal`` from strings.
"""
