"""Ruling R-FW, the bank owns both of a purchase's days: the correction and the money it does not
move, the earliest line, the receipt, the screen, the narrowness boundary and both clocks.
"""

from datetime import timedelta
from decimal import Decimal

from app.extensions import db
from app.services import balance_at, entry_service, statement_match
from app.services.balance_at import BalanceContext
from app.services.statement_match import MatchSubmission

from tests._events import event, payment_of
from tests._ledger_rows import a_purchase, a_transaction
from tests._review_pass import a_scope
from tests._statement_rows import a_bank_line, an_import
from tests._test_helpers import an_entered_day

from ._helpers import _submit


class TestItCorrectsThePurchaseDayTheBankContradicts:
    """Ruling **R-FW**: the bank owns BOTH of a purchase's days.

    A purchase carries the day it was MADE (``purchased_on``, the budget clock)
    beside the day the bank TOOK the money (``settled_on``, the cash clock).
    Accepting a match asserts that this bank line IS this purchase -- which
    asserts the purchase was made on or before the day the line posted.  A
    recorded day after that is refuted by the owner's own act, so it moves.

    **Measured, and it is why the step exists.**  On the developer's own
    2026-08-16 statement against a production clone, 14 unexplained bank lines
    worth `$1,028.66` were an exact amount at the same merchant as an unmatched
    purchase, and were blocked from being proposed only because the purchase
    had been recorded 1 to 5 days after the bank posted it -- six of them typed
    in one bookkeeping session on 2026-04-29 for swipes posted 04-24 and 04-27.
    The create-a-purchase door X-f6a-3b builds would have offered to record
    every one of them a SECOND time.

    **The narrowness is measured too.**  Taking the bank's day unconditionally
    would move 27 of the 44 purchases in today's proposals, 18 of them onto a
    CLEARING day, because the source states no transaction day on 179 of 361
    lines.  Correcting only what the bank contradicts moves 3.
    """

    @staticmethod
    def _envelope_and_purchase(seed_user, purchased_on):
        """Return an envelope and one unposted `$25.00` purchase under it."""
        envelope = a_transaction(
            seed_user, name="Groceries", amount="100.00", is_envelope=True,
        )
        return envelope, a_purchase(
            seed_user, envelope, amount="25.00", purchased_on=purchased_on,
        )

    def test_a_purchase_recorded_after_the_posting_day_is_re_dated(self, seed_user):
        """The refuted day moves back onto the day the bank posted.

        This is the six-in-one-session shape: the money left on the bank's day
        and the purchase was typed days later, so the recorded purchase day is
        an impossibility rather than a disagreement.
        """
        statement = an_import(seed_user)
        bank_day = seed_user["bootstrap_period"].start_date
        _, purchase = self._envelope_and_purchase(
            seed_user, bank_day + timedelta(days=5),
        )
        line = a_bank_line(
            seed_user, statement, amount="-25.00", posted_on=bank_day,
        )

        _submit(seed_user, line=line, entries=[purchase])

        assert event(purchase.ref).happened_on == bank_day
        assert event(purchase.ref).side.bank_day.day == bank_day

    def test_it_takes_the_day_the_bank_stated_over_the_day_it_cleared(self, seed_user):
        """Two different facts, and the swipe day is the one a purchase wants.

        SECU states the swipe day inside a card line's description on 182 of
        361 lines: 157 of them 1 to 4 days before it posts, and 25 on the
        posting day itself.  Writing the posting day instead would record the
        purchase as made on the day it cleared.
        """
        statement = an_import(seed_user)
        bank_day = seed_user["bootstrap_period"].start_date
        swipe_day = bank_day - timedelta(days=2)
        _, purchase = self._envelope_and_purchase(
            seed_user, bank_day + timedelta(days=5),
        )
        line = a_bank_line(
            seed_user, statement, amount="-25.00", posted_on=bank_day,
            transaction_on=swipe_day,
        )

        _submit(seed_user, line=line, entries=[purchase])

        assert event(purchase.ref).happened_on == swipe_day
        assert event(purchase.ref).side.bank_day.day == bank_day

    def test_a_purchase_the_bank_does_not_contradict_keeps_its_day(self, seed_user):
        """THE FIRING CONTROL for the narrowness, and it is the whole ruling.

        A purchase recorded BEFORE the bank posted it is not refuted by
        anything, so the day the owner typed stands -- even though the bank
        states a day of its own.  Without this arm the door would overwrite 27
        of 44 correct dates on the developer's own statement in order to fix 3
        wrong ones.  Delete the ``expected_on <= posts_on`` test in
        ``corrected_purchase_day`` and this fails.
        """
        statement = an_import(seed_user)
        bank_day = seed_user["bootstrap_period"].start_date + timedelta(days=6)
        made_on = bank_day - timedelta(days=4)
        _, purchase = self._envelope_and_purchase(seed_user, made_on)
        line = a_bank_line(
            seed_user, statement, amount="-25.00", posted_on=bank_day,
            transaction_on=bank_day - timedelta(days=1),
        )

        _submit(seed_user, line=line, entries=[purchase])

        assert event(purchase.ref).happened_on == made_on
        assert event(purchase.ref).side.bank_day.day == bank_day

    def test_a_transaction_has_no_purchase_day_to_correct(self, seed_user):
        """Only a purchase carries the second clock.

        A transaction's ``settled_on`` is its only date column -- what says
        when it was budgeted is its pay period -- so the correction must not
        leak onto the other kind.  ``update_entry`` is the only door that could
        write it, and a transaction never reaches one.
        """
        statement = an_import(seed_user)
        bank_day = seed_user["bootstrap_period"].start_date
        row = a_transaction(seed_user, name="Electricity", amount="180.00")
        line = a_bank_line(
            seed_user, statement, amount="-180.00", posted_on=bank_day,
            transaction_on=bank_day - timedelta(days=3),
        )

        accepted = _submit(seed_user, line=line, transactions=[row])

        assert payment_of(row).side.bank_day.day == bank_day
        assert accepted.settled_count == 1

    def test_a_re_dated_purchase_already_settled_counts_as_corrected(self, seed_user):
        """A day moved is work done, whichever of the two columns moved.

        A settled purchase already carrying the bank's posting day but a
        refuted purchase day is not "unchanged": the door writes to it, so
        reporting it as untouched would claim the opposite of what happened.
        """
        statement = an_import(seed_user)
        bank_day = seed_user["bootstrap_period"].start_date + timedelta(days=9)
        envelope = a_transaction(
            seed_user, name="Groceries", amount="100.00", is_envelope=True,
        )
        purchase = a_purchase(
            seed_user, envelope, amount="25.00",
            purchased_on=bank_day + timedelta(days=2),
            settled_on=bank_day + timedelta(days=2),
        )
        line = a_bank_line(
            seed_user, statement, amount="-25.00", posted_on=bank_day,
        )

        accepted = _submit(seed_user, line=line, entries=[purchase])

        assert event(purchase.ref).happened_on == bank_day
        assert event(purchase.ref).side.bank_day.day == bank_day
        assert accepted.corrected_count == 1
        assert accepted.settled_count == 0


class TestCorrectingAPurchaseDayMovesNoMoney:
    """The financial property ruling **R-FW** rests on, isolated by DIFFERENCE.

    A purchase carries two clocks and only ONE is cash.  ``settled_on`` is what
    :func:`~app.services.cash_ledger.posted_purchase_sum` buckets on and what
    the walk emits a dated leg for; ``purchased_on`` is the BUDGET clock, read
    outside the write doors only by ``reconcile_service``'s offer set and by
    the grid's out-of-period warning.

    **A purchase-day-ONLY correction cannot be built, which is why this is a
    differential.**  ``corrected_purchase_day`` fires only when the recorded
    day is after the bank's, and money cannot leave before it was spent
    (``ck_financial_events_spent_by_its_stated_day``), so the settle day moves too: every
    correction is accompanied by a cash write, and a first draft of this class asserted a
    hand-computed allow-set around it that passed vacuously.  Found by
    adversarial test-quality review 2026-08-18, which proposed this shape.

    **The shape:** two fixtures identical in every way that touches cash --
    same amount, same envelope, same bank line, so the same ``posts_on`` --
    differing only in whether the purchase day is REFUTED.  One is re-dated and
    one is not.  If ``purchased_on`` were a cash input the two daily balance
    series would diverge; the assertion is that they are identical.
    """

    @staticmethod
    def _series(seed_user, lo, hi):
        """Return the checking account's daily balance over ``[lo, hi]``."""
        out, day = {}, lo
        while day <= hi:
            ctx = BalanceContext(
                user_id=seed_user["user"].id,
                scenario=seed_user["scenario"], as_of=day,
            )
            out[day] = balance_at.balance_at(seed_user["account"], ctx, day)
            day += timedelta(days=1)
        return out

    @staticmethod
    def _accept_one(seed_user, made_on, bank_day, name):
        """Accept a match for one `$25.00` purchase made on *made_on*."""
        statement = an_import(seed_user)
        envelope = a_transaction(
            seed_user, name=name, amount="100.00", is_envelope=True,
        )
        purchase = a_purchase(
            seed_user, envelope, amount="25.00", purchased_on=made_on,
        )
        line = a_bank_line(
            seed_user, statement, amount="-25.00", posted_on=bank_day,
        )
        return purchase, _submit(seed_user, line=line, entries=[purchase])

    def test_a_re_dated_purchase_books_what_an_un_re_dated_one_books(self, seed_user):
        """The difference between the two runs is the purchase day and nothing.

        Delete the ``expected_on <= posted_first`` test so that BOTH are
        re-dated and this still passes -- correctly, because the property is
        that the budget clock is not cash, not that the correction is rare.
        Make ``purchased_on`` a cash input and it fails.
        """
        bank_day = seed_user["bootstrap_period"].start_date + timedelta(days=9)
        lo, hi = bank_day - timedelta(days=6), bank_day + timedelta(days=12)

        refuted, accepted_a = self._accept_one(
            seed_user, bank_day + timedelta(days=4), bank_day, "Groceries A",
        )
        db.session.flush()
        with_correction = self._series(seed_user, lo, hi)

        assert event(refuted.ref).happened_on == bank_day, "the budget clock did not move"
        assert accepted_a.redated_count == 1

        db.session.rollback()

        unrefuted, accepted_b = self._accept_one(
            seed_user, bank_day - timedelta(days=4), bank_day, "Groceries B",
        )
        db.session.flush()
        without_correction = self._series(seed_user, lo, hi)

        assert event(unrefuted.ref).happened_on == bank_day - timedelta(days=4)
        assert accepted_b.redated_count == 0
        assert with_correction == without_correction, (
            "the purchase day moved a balance: "
            f"{ {d: (held, without_correction[d])
                 for d, held in with_correction.items()
                 if held != without_correction[d]} }"
        )

    def test_the_window_can_see_a_money_move(self, seed_user):
        """THE POSITIVE CONTROL, without which the test above proves nothing.

        A null result over a window is worth what the window's sensitivity is
        worth.  This moves the CASH clock on the same helper over the same
        window and asserts the series changes by the purchase's own amount, so
        a harness that had gone blind fails here rather than reporting
        agreement forever.
        """
        bank_day = seed_user["bootstrap_period"].start_date + timedelta(days=9)
        envelope = a_transaction(
            seed_user, name="Groceries", amount="100.00", is_envelope=True,
        )
        purchase = a_purchase(
            seed_user, envelope, amount="25.00",
            purchased_on=bank_day, settled_on=bank_day,
        )
        lo, hi = bank_day - timedelta(days=5), bank_day + timedelta(days=12)
        before = self._series(seed_user, lo, hi)

        entry_service.update_entry(
            purchase.ref, seed_user["user"].id,
            settle_day=an_entered_day(bank_day + timedelta(days=4)),
        )
        db.session.flush()

        after = self._series(seed_user, lo, hi)
        moved = {d for d, held in before.items() if held != after[d]}
        assert moved, "the window cannot see a cash move, so it grades nothing"
        assert {after[d] - before[d] for d in moved} == {Decimal("25.00")}


class TestTheReceiptNamesAPurchaseDayCorrection:
    """A re-dated purchase that was still Projected reported only "settled".

    ``AcceptedMatch`` partitions the rows it changed into settled and
    corrected, and an unsettled purchase lands in the first -- so a
    purchase-day correction on one appeared in NEITHER count, and the flash
    said only "marked 1 row(s) as having happened".  That is the step's own
    motivating case: the six purchases typed in one bookkeeping session carry
    no settle day at all.  Found by two independent adversarial reviews
    2026-08-18.
    """

    def test_an_unsettled_purchase_that_is_re_dated_is_counted(self, seed_user):
        """It counts as settled AND as re-dated, because it was both."""
        statement = an_import(seed_user)
        bank_day = seed_user["bootstrap_period"].start_date
        envelope = a_transaction(
            seed_user, name="Groceries", amount="100.00", is_envelope=True,
        )
        purchase = a_purchase(
            seed_user, envelope, amount="25.00",
            purchased_on=bank_day + timedelta(days=5),
        )
        line = a_bank_line(
            seed_user, statement, amount="-25.00", posted_on=bank_day,
        )

        accepted = _submit(seed_user, line=line, entries=[purchase])

        assert accepted.settled_count == 1
        assert accepted.redated_count == 1, (
            "a purchase day moved and the receipt does not say so"
        )

    def test_a_match_that_moves_no_purchase_day_reports_none(self, seed_user):
        """THE FIRING CONTROL: the count is not simply the purchase count."""
        statement = an_import(seed_user)
        bank_day = seed_user["bootstrap_period"].start_date + timedelta(days=6)
        envelope = a_transaction(
            seed_user, name="Groceries", amount="100.00", is_envelope=True,
        )
        purchase = a_purchase(
            seed_user, envelope, amount="25.00",
            purchased_on=bank_day - timedelta(days=2),
        )
        line = a_bank_line(
            seed_user, statement, amount="-25.00", posted_on=bank_day,
        )

        accepted = _submit(seed_user, line=line, entries=[purchase])

        assert accepted.settled_count == 1
        assert accepted.redated_count == 0


class TestTheStoredTransactionDayReachesTheScreen:
    """The DB -> screen wiring, which nothing graded.

    Every proposer test hand-builds a :class:`BankLine`, so the path
    ``bank_statement_lines.transaction_on`` -> ``as_bank_line`` ->
    :attr:`MatchProposal.made_on` was exercised by nothing: deleting the copy
    in the reader left the whole suite green.  The consequence is the exact
    divergence :attr:`MatchProposal.days` says it exists to prevent -- the
    screen promising the CLEARING day while the door writes the STATED one.
    Found by adversarial test-quality review 2026-08-18.
    """

    def test_the_screen_offers_the_day_the_bank_stated(self, seed_user):
        """Through ``review_set``, not through a hand-built value."""
        statement = an_import(seed_user)
        bank_day = seed_user["bootstrap_period"].start_date + timedelta(days=6)
        swipe_day = bank_day - timedelta(days=2)
        envelope = a_transaction(
            seed_user, name="Groceries", amount="100.00", is_envelope=True,
        )
        a_purchase(
            seed_user, envelope, amount="25.00",
            purchased_on=bank_day + timedelta(days=3),
        )
        # A second purchase, so the ENVELOPE does not price at the same figure
        # as the one being matched -- otherwise the proposer offers the parent
        # and the purchase never reaches the assertion.
        a_purchase(
            seed_user, envelope, amount="31.00", description="Aldi",
            purchased_on=bank_day,
        )
        a_bank_line(
            seed_user, statement, amount="-25.00", posted_on=bank_day,
            transaction_on=swipe_day,
        )

        review = statement_match.review_set(a_scope(seed_user))

        offered = [p for p in review.proposals if p.redated_purchases]
        assert len(offered) == 1
        assert offered[0].made_on == swipe_day, (
            "the screen offers a day the reader did not carry through"
        )
        # Recorded 3 days after the bank posted it and moved to the swipe, 2
        # days before: 5 days in all.
        assert [
            (row.purchased_on - offered[0].made_on).days
            for row in offered[0].redated_purchases
        ] == [5]

    def test_a_proposal_from_the_screen_is_acceptable(self, seed_user):
        """The end-to-end claim "0 proposals whose Accept can never succeed".

        Nothing took a proposal from :func:`propose` and fed it to the accept
        door, so that claim was graded by no test at all.
        """
        statement = an_import(seed_user)
        bank_day = seed_user["bootstrap_period"].start_date + timedelta(days=6)
        envelope = a_transaction(
            seed_user, name="Groceries", amount="100.00", is_envelope=True,
        )
        a_purchase(
            seed_user, envelope, amount="25.00",
            purchased_on=bank_day + timedelta(days=3),
        )
        a_purchase(
            seed_user, envelope, amount="31.00", description="Aldi",
            purchased_on=bank_day,
        )
        a_bank_line(
            seed_user, statement, amount="-25.00", posted_on=bank_day,
            transaction_on=bank_day - timedelta(days=1),
        )
        review = statement_match.review_set(a_scope(seed_user))
        assert review.proposals

        for proposal in review.proposals:
            statement_match.accept_match(
                MatchSubmission(
                    line=statement_match.as_reviewed_line(proposal.line),
                    rows=frozenset(
                        statement_match.as_reviewed(r) for r in proposal.rows
                    ),
                ),
                a_scope(seed_user), filed_at_import=False,
            )


class TestTheNarrownessBoundary:
    """`expected_on <= posted_first` is where the 27-of-44 over-correction begins.

    A purchase recorded EXACTLY on the day the bank posted it is not refuted by
    anything, and turning that ``<=`` into ``<`` would drag it backwards onto
    the stated swipe day -- which is the behaviour the ruling measured and
    rejected.  The nearest existing test sat seven days off the boundary.
    Found by adversarial test-quality review 2026-08-18.
    """

    def test_a_purchase_made_on_the_posting_day_is_left_alone(self, seed_user):
        """Equal is not contradicted."""
        statement = an_import(seed_user)
        bank_day = seed_user["bootstrap_period"].start_date + timedelta(days=6)
        envelope = a_transaction(
            seed_user, name="Groceries", amount="100.00", is_envelope=True,
        )
        purchase = a_purchase(
            seed_user, envelope, amount="25.00", purchased_on=bank_day,
        )
        line = a_bank_line(
            seed_user, statement, amount="-25.00", posted_on=bank_day,
            transaction_on=bank_day - timedelta(days=2),
        )

        accepted = _submit(seed_user, line=line, entries=[purchase])

        assert event(purchase.ref).happened_on == bank_day
        assert accepted.redated_count == 0

    def test_a_purchase_made_one_day_after_it_is_corrected(self, seed_user):
        """The first refuted value, so the boundary is pinned from both sides."""
        statement = an_import(seed_user)
        bank_day = seed_user["bootstrap_period"].start_date + timedelta(days=6)
        envelope = a_transaction(
            seed_user, name="Groceries", amount="100.00", is_envelope=True,
        )
        purchase = a_purchase(
            seed_user, envelope, amount="25.00",
            purchased_on=bank_day + timedelta(days=1),
        )
        line = a_bank_line(
            seed_user, statement, amount="-25.00", posted_on=bank_day,
            transaction_on=bank_day - timedelta(days=2),
        )

        accepted = _submit(seed_user, line=line, entries=[purchase])

        assert event(purchase.ref).happened_on == bank_day - timedelta(days=2)
        assert accepted.redated_count == 1
