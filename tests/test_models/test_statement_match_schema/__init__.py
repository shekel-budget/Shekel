"""The match tables refuse what no writer should be trusted to avoid.

``budget.statement_matches`` says that one bank line is some of the owner's money, and
``budget.statement_match_creations`` what the match brought into existence (ruling **R-GG**),
which is not the same set as what it names and which the undo has to find.

**Every test here is a FIRING CONTROL** (``docs/plans/verification.md`` standard 4).  The app
refuses each of these states before it writes, so nothing in ordinary use reaches the database,
and a test that asserted only that a constraint EXISTS would pass against one admitting
everything.  Each writes the state and asserts the refusal BY NAME.

What each would cost if it could be stored:

* **a line in two matches**: one bank line explained twice, with both looking complete;
* **a match of another account's line**: money booked against a statement that never showed it;
* **a match whose owner is not its account's**;
* **a match whose rest goes to money that is not on its line, or to none**: a line's amount given
  to a purchase the bank never showed, or lost;
* **a creation naming two things, or none, or one a second match also claims to have made**: it
  would be offered for removal twice, and the second undo would find it gone.

What a side or a share says of its match is asked in
``tests/test_models/test_financial_events``.

The SUPERKEYS the composite keys target are pinned too: they constrain nothing on their own, so a
test of a refusal could not see one being dropped.
"""
