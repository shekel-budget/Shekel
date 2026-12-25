"""
Shekel Budget App -- a card's cash-back one-offs become its redemptions (step#1038)

Migration ``d98d419b349b`` (task#5677, task#5815) makes every live income
one-off on a card that is matched to a cash-back line a redemption under the
card's Cash back item (ruling#5568): an entry below zero in a spending row, as
a refund is (ruling#5812).  Its downgrade gives each redemption back a one-off
of its own.

**The one-offs are what the import wrote before step#1038**, and production's
import still writes: money coming in on a card from a merchant the card's
words call cash back was the income door's whatever nobody had answered
(``CreationBars.unclaimed_money_in`` answered INCOME for it), and the door
minted a one-off of its own (``mint_uncategorized``).  Since step#1038 the
door records such a line as a redemption, so :func:`_as_before_the_ruling`
restates the old routing for the one call: no line redeems cash back, and
money nobody answered for is income.  An ordinary deposit on a card reached
the income door, then as now, only through the owner's income answer for its
merchant (ruling R-HT(a)), so the store's deposit is staged that way.

Graded both ways on that, beside the deposit and a cash back one-off on
checking, which neither direction touches.  The upgrade is graded against the
import itself: the same lines recorded on a second card by the door as it is
now leave the same rows, column for column.  The two together are graded
against where they started: up and down leaves each one-off as it was.  No
balance moves, an undo takes back what it would have, and each refusal is
fired, naming its rows and leaving the books as they were.

The migration's steps are driven through ``run_migration_callable`` on the
session's own connection, the idiom the chain's other migration tests use,
with the definitions' ``is_envelope`` back around each (step#6530 dropped it).
The figures and the store are made up; the cash back names are the bank's own
words.
"""
