"""Plan step ``credit_card:CC-5-4a-4``, its second review: what a DELETED row still offers.

Ruling **R-CC75** (developer 2026-09-23): deleting a recurring occurrence takes
its payments and purchases off the books, and "A hidden row then never holds
money".  Review 2 found three places that promise or permit more than that:

* **H1** -- the add-purchase door wrote a movement under a hidden row
  (``entry_service.create_entry`` never asked ``is_deleted``), so a stale page
  -- a companion's open grid -- put money back under a row no screen shows,
  which locked its pay period with no row to delete it from;
* **M1** -- ruling **R-CC83**'s "Archiving and then un-archiving that item would
  bring it back, empty." showed on every recurring occurrence, but un-archive
  restores only Projected rows (ruling **R-CC86**: "The un-archive sentence
  appears only on a not-yet-paid occurrence");
* the dialog called a Paid bill's own payment record "the 1 purchase filed
  under it".

And ruling **R-CC84**'s reachable case (a statement-minted envelope whose item
later gained a cadence, then deleted) is pinned here: the tombstone counts as
leaving, so the dialog and the receipt report no created row as kept.

Review 3 found H1's second door: the popover's Actual correction wrote a $125.00
payment record under a deleted Paid Hotel from a stale second tab, and a stale
Mark Credit on a deleted occurrence created a live card payback.  Ruling
**R-CC89** (developer 2026-09-23, "All three layers"): the database refuses a
payment or purchase written under a deleted row
(``tests/test_models/test_cc5_4a4_deleted_row_takes_no_money.py``); every page
and button treats a deleted row as not found; and the two code paths that write
money under a row refuse first with a sentence.  The last two are pinned here,
each against its live-row control.

Review 5 found the sentence never reached the screen: Mark Paid and the
popover's Save answered a deleted row with a bare "Not found" that htmx drops,
and a purchase on a one-off row deleted while it waited was a 500.  Rulings
**R-CC101** ("Show the sentence") and, from Round 14, **R-CC102** (the cell's
red "Deleted"), **R-CC103** (the purchase list's banner alone), **R-CC104**
(a stale tab is told too, and a row it may not name reads the same words
whoever's it was) and **R-CC105** (one sentence for every Save) are pinned in
:class:`TestAStaleTabIsToldTheRowIsGone`; the doors those rulings do not
name keep R-CC89's bare "not found" (:class:`TestTheOtherDoorsStillSayNotFound`).
*Until plan step ``balance:X-bn`` a second class,
``TestADeleteThatWinsTheRaceIsNamed``, pinned the same words for a Delete
that committed WHILE the request ran, after its door read the row and before
the row's lock.  That step deleted the row lock and the answer those words
were; the class, the two archive races in
:class:`TestAnArchivedItemsRowSaysArchived` and Mark Credit's in
:class:`TestTheOtherDoorsStillSayNotFound` -- twelve cases -- went with
them.  The moment they staged cannot occur now: the request's owner write
lock (ruling **R-CC106**) precedes the door's first read, so the read and
the act share one locked transaction.  A LATER moment is reachable: the
lock belongs to the TRANSACTION, and a request that commits and then draws
its answer, or rolls back and then redraws its refusal, does that in a
second transaction, so a Delete queued on the lock commits in between
(finding **BAL-565**).  Review A of the step's ninth checkpoint measured a
server error where the answer re-reads a one-off row the Delete removed, a
bare "not found" for a refused Mark Paid, and a refused purchase's list
drawn under a deleted recurring row; the review of its thirteenth, a
successful Mark Paid's cell drawn Paid over the deleted recurring row.
The developer ruled to ship that so, money correct (**R-BAL156**), so the
twelve cases stay deleted and no answer replaces theirs; plan step
``balance:X-dc`` makes each save one transaction.  That the second click
waits on the owner's lock is graded by
``tests/test_services/test_cc5_4a4_row_lock_races/test_door_pairs.py``.*
Finding **CC-376** -- a refused purchase removal was a 500 -- is
``test_a_payment_record_is_named_by_its_row``.

Review 6 found a row its recurring item's ARCHIVE hid told "was deleted"
(L1), and a deleted transfer shadow named where a live one is not (L2).
Rulings **R-CC107** ("Say archived") and **R-CC108** (the desktop cell's word
"Archived") are :class:`TestAnArchivedItemsRowSaysArchived`.  L2's case, the
deleted leg in :class:`TestNothingLeaksThroughTheName`, was deleted at plan
step ``balance:X-bi-6-4d-2`` (ruling **R-BAL300**), where no shadow can be
stored; the note where it stood says why nothing grades its order now.

Review 7 found the archive's read flushing a caller's staged state from the
settle verbs' first refusal (M1, :class:`TestTheHiddenRowsWordsFlushNothing`)
and two of review 6's corrected payback sentences graded by no test (L4,
``TestThePaybackSentencesSayDollars``); review 8 found the same flush
for an EXPIRED row, the third payback sentence's format and the salary case
ungraded (L1, L5, L4).  The payback sentences' cases went with the payback
sync at step#1034's task#5585.  Every figure is made up.

**Since step#5217 a month its owner deletes has no row**: a hidden row is one its item's archive
hid.  So the cases about a deletion find no row and are told it no longer exists, as a deleted
one-time bill's are, and the cases about a hidden row hide it by the archive.

The statement-match builders are the one way a test stages an act that MINTS
an envelope as the app does.
"""
