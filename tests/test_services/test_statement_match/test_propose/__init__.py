"""What the app OFFERS -- the proposer, which touches no database.

Plan step **bank_import:X-f6a-2**, ruling **R-FP** (*a match is a PROPOSAL,
never a silent apply*).  :mod:`app.services.statement_match._propose` is pure:
lines and candidates in, proposals out, no query and no clock.  So these tests
are pure too, and they can therefore assert the thing that matters most about a
matcher -- **which of several equally-priced pairings it chooses** -- without
building a database state for each.

**The assignment is the subject.**  A greedy left-to-right matcher and an
optimal one agree on every input with distinct amounts, so a test suite built
only from distinct amounts would pass against either.  The developer's own data
is not like that: five monthly `$1,910.95` mortgage transfers appear on both
sides, and the whole difference between the two algorithms shows up there.
"""
