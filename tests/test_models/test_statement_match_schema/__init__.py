"""The match tables refuse what no writer should be trusted to avoid.

Plan step **bank_import:X-f6a-2**, rulings **R-FS** and **R-FV**.  Migration
``c1e7d4b3a850`` lands two tables whose whole job is to say that a set of bank
lines and a set of the app's own rows are ONE movement -- a claim the accept
door checks in Python and the schema must be able to hold independently.
Migration ``d1a4f7c9e620`` lands the THIRD (plan step ``bank_import:X-f6f``,
ruling **R-GG**): what an act brought into EXISTENCE, which is not the same set
as what it names, and which the undo has to be able to find.

**Every test here is a FIRING CONTROL** (``docs/plans/verification.md``
standard 4).  The door refuses each of these states before it writes, so
nothing in ordinary use reaches the database tier -- and a test that merely
asserted a constraint EXISTS would pass against one admitting everything.  Each
writes the state through the ORM, flushes, and asserts the refusal BY NAME,
which is the only tier that can see a future writer bypassing the door.

The shapes under test, and what each would cost if writable:

* **a member naming two subjects, or none** -- the exclusive arc.  A member
  naming a bank line AND a transaction would make "which side of the match is
  this" unanswerable, and every reader would have to guess;
* **a subject in two matches** -- one bank line explained twice, with both acts
  looking complete;
* **a member whose account disagrees with its act's, or with its subject's** --
  a match spanning two accounts, which is money booked against a statement that
  never showed it;
* **an act whose owner is not its account's owner**;
* **a creation naming two subjects, or none, or a subject a second act also
  claims to have made** -- the same three shapes on the creations relation,
  where a subject minted twice would be offered for removal twice and the
  second undo would find it gone.

It also pins the two SUPERKEYS the composite keys target: they constrain
nothing on their own, so an arm that only tested a rejection could not see one
being dropped.
"""
