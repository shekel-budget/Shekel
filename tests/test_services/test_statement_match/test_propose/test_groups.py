"""Several rows to one line: a group sums to its line, a group of rows nobody settled says so, and
the group search reports the days it skipped.
"""

from datetime import date, timedelta
from decimal import Decimal

from app.services.statement_match._subjects import CandidateRow, RowKind
from app.services.statement_match._propose import MAX_GROUP_DAY_ROWS, _day_buckets, propose

from ._helpers import _offers, _DAY, _line, _row, _bill


class TestAGroupSumsToTheLine:
    """R-FS's second shape: N app rows, one bank line."""

    def test_two_same_day_rows_summing_to_one_line(self):
        """The split payroll deposit, which is the shape this arm is for."""
        proposals = _offers(
            [_line(1, "2611.90", date(2026, 8, 13))],
            [
                _row(10, "39.54", date(2026, 8, 14)),
                _row(11, "2572.36", date(2026, 8, 14)),
            ],
        )

        assert len(proposals) == 1
        assert {r.row_id for r in proposals[0].rows} == {10, 11}
        assert proposals[0].difference == Decimal("0.00")
        assert proposals[0].posts_on == date(2026, 8, 13)

    def test_a_group_may_contain_a_row_NOBODY_HAS_SETTLED(self):
        """Ruling R-FV's third arm has to reach the group path too.

        **A first implementation excluded undated rows from grouping outright**
        -- "there is nothing to group them BY" -- which made a split payroll
        deposit with one unsettled member unproposable, and that population is
        exactly the one R-FV cites.  Found by adversarial design review
        2026-08-17.

        **What it composes with narrowed at plan step X-f6a-3c**: the
        unsettled member joins the days its own PAY PERIOD covers rather than
        every day on the account, so it is built here as the row production
        actually holds -- budgeted in the paycheck the deposit landed in.  The
        old "joins every day" reading is what forced a global pool over 674
        rows and switched this arm off wholesale.  What stops a coincidence is
        unchanged: the group must still sum exactly and be the only set that
        does.
        """
        proposals = _offers(
            [_line(1, "2611.90", date(2026, 8, 13))],
            [
                _bill(10, "39.54",
                      period=(date(2026, 8, 13), date(2026, 8, 26))),
                _row(11, "2572.36", date(2026, 8, 14)),
            ],
        )

        assert len(proposals) == 1
        assert {r.row_id for r in proposals[0].rows} == {10, 11}
        assert proposals[0].difference == Decimal("0.00")

    def test_a_group_that_does_not_sum_is_not_proposed(self):
        """The five-cent payroll gap: the app must not offer it as a match.

        Finding **N-239**: on 6 of 16 payroll deposits the app's rows sum
        `$0.05`-`$0.06` below what the bank paid.  Proposing that group would
        put a difference in front of the accept door, which refuses it -- so
        the honest place to stop is here.
        """
        assert _offers(
            [_line(1, "2573.43", date(2026, 5, 21))],
            [
                _row(10, "2473.38", date(2026, 5, 21)),
                _row(11, "100.00", date(2026, 5, 21)),
            ],
        ) == []

    def test_two_possible_groups_are_not_proposed(self):
        """An ambiguous proposal is a question dressed as an answer."""
        assert _offers(
            [_line(1, "-100.00", _DAY)],
            [
                _row(10, "-40.00", _DAY),
                _row(11, "-60.00", _DAY),
                _row(12, "-30.00", _DAY),
                _row(13, "-70.00", _DAY),
            ],
        ) == []

    def test_rows_on_different_days_are_not_grouped(self):
        """A group is what the bank took as ONE movement, on one day.

        Rows scattered across days that happen to sum to a line are a
        coincidence, and grouping them would settle several unrelated rows on a
        day none of them belongs to.
        """
        assert _offers(
            [_line(1, "-100.00", _DAY)],
            [
                _row(10, "-40.00", _DAY),
                _row(11, "-60.00", _DAY + timedelta(days=1)),
            ],
        ) == []

    def test_a_one_to_one_match_wins_over_a_group(self):
        """The simpler explanation of the same money is the one to show."""
        proposals = _offers(
            [_line(1, "-100.00", _DAY)],
            [
                _row(10, "-100.00", _DAY),
                _row(11, "-40.00", _DAY),
                _row(12, "-60.00", _DAY),
            ],
        )

        assert len(proposals) == 1
        assert [r.row_id for r in proposals[0].rows] == [10]


class TestAGroupOfROWSNOBODYSETTLEDSaysSo:
    """What a group of never-settled rows may and may not claim.

    Both defects here were newly REACHABLE at plan step X-f6a-3c-1: the undated
    pool it deleted had switched this arm off wholesale on any account with
    more than six unsettled rows, so nothing exercised it.  Found by
    adversarial financial review 2026-08-19.
    """

    def test_it_does_not_CONFIRM_a_day_it_never_had(self):
        """The bucket's key belongs to the rows that SETTLED on it.

        Reading it as the group's own day captioned a group of rows nobody has
        settled as *confirms the day you already had*, printed beside *marks 2
        row(s) as happened* -- the two contradicting captions
        :attr:`~._offers.MatchProposal.day_gap` was made three-valued to stop,
        reintroduced on the other arm.
        """
        rows = [
            _row(1, "-5.00", _DAY),
            _bill(10, "-100.00"),
            _bill(11, "-50.00"),
        ]

        proposals = _offers([_line(1, "-150.00", _DAY)], rows)

        assert len(proposals) == 1
        assert {r.row_id for r in proposals[0].rows} == {10, 11}
        assert proposals[0].day_gap is None
        assert not proposals[0].confirms

    def test_a_group_WITH_a_settled_member_still_states_its_gap(self):
        """The control: a settled member gives the group a day to be out by.

        A settled row joins only its OWN day's bucket, so where any member
        carries a day the bucket key IS that day.
        """
        rows = [_row(1, "-5.00", _DAY), _bill(10, "-145.00")]

        proposals = _offers(
            [_line(1, "-150.00", _DAY + timedelta(days=2))], rows,
        )

        assert len(proposals) == 1
        assert proposals[0].day_gap == 2

    def test_the_SAME_set_reachable_from_two_days_is_not_ambiguous(self):
        """One set counted twice is not two answers.

        A combo of rows nobody has settled appears in EVERY bucket its
        members' windows reach, so counting ``(day, combo)`` pairs made one
        unambiguous set look like several and the search refused it.  Measured:
        the group below is proposed with one settled row on the account and was
        REFUSED with two, the second being unrelated and two days away.
        """
        shared = [_bill(10, "-100.00"), _bill(11, "-50.00")]
        one_day = [_row(1, "-7.00", date(2026, 5, 3))]
        two_days = one_day + [_row(2, "-9.00", date(2026, 5, 5))]
        line = _line(1, "-150.00", date(2026, 5, 4))

        assert len(_offers([line], one_day + shared)) == 1
        assert len(_offers([line], two_days + shared)) == 1, (
            "an unrelated settled row two days away must not make this set "
            "ambiguous with itself"
        )


class TestTheGroupSearchSaysWhatItSkipped:
    """A bound that does not report itself reads as a clean sweep.

    **The amounts here are POWERS OF TWO deliberately.**  A first draft used
    1, 2, 3, ... and its control was a tautology: removing the bound left the
    test passing, because with consecutive amounts many subsets reach the same
    total and the search declines an AMBIGUOUS group anyway.  Powers of two
    make every subset sum unique, so the only thing that can stop the proposal
    is the bound itself -- which is what a firing control has to be.  Caught by
    mutating the bound away and finding the suite still green.
    """

    @staticmethod
    def _binary_rows(count):
        """Return *count* same-day rows whose every subset sums uniquely."""
        return [
            _row(100 + i, f"-{2 ** i}.00", _DAY) for i in range(count)
        ]

    def test_a_crowded_day_is_reported(self):
        """More rows on one day than the search will combine."""
        assert propose(
            [], self._binary_rows(MAX_GROUP_DAY_ROWS + 1),
        ).crowded_days == (_DAY,)

    def test_a_crowded_day_proposes_no_group(self):
        """The bound is real: the group that WOULD be found is not proposed.

        The firing control for the arm above.  The target is the sum of the two
        largest rows and no other subset reaches it, so a search that ran would
        certainly propose it.
        """
        rows = self._binary_rows(MAX_GROUP_DAY_ROWS + 1)
        target = rows[-1].cash_amount + rows[-2].cash_amount
        assert all(row.cash_amount != target for row in rows)

        assert _offers([_line(1, str(target), _DAY)], rows) == []

    def test_an_unsettled_row_joins_a_day_INSIDE_its_own_window(self):
        """Ruling **R-FV**'s third arm, which the undated pool switched off.

        A split payroll deposit with one member the app has not marked as
        having happened is the ordinary shape, so a row with no settle day has
        to reach the group path.  It reaches exactly the days its own window
        covers (:func:`~._propose._day_buckets`) -- here a bill budgeted
        2026-05-01..2026-05-14 joining the 2026-05-01 bucket.

        **The target needs the unsettled member**, so a search that left it out
        would propose nothing at all; that is what makes this a control rather
        than a restatement of the dated case below.
        """
        dated = self._binary_rows(2)
        bill = _bill(500, "-1000.00")
        target = dated[0].cash_amount + bill.cash_amount

        proposals = _offers([_line(1, str(target), _DAY)], dated + [bill])

        assert len(proposals) == 1
        assert {r.row_id for r in proposals[0].rows} == {
            dated[0].row_id, bill.row_id,
        }

    def test_a_group_may_not_hold_a_row_the_ACCEPT_DOOR_would_refuse(self):
        """The per-MEMBER half, and what is left of it.

        ``_groups`` re-asks :func:`~._pairing.within_window` of every member.
        Since :func:`~._propose._day_buckets` widens by the same
        :data:`DAY_WINDOW`, the window half of that test is now implied by
        membership -- what it still refuses on its own is the PURCHASE FLOOR:
        a line that posted before the purchase was made, with no day a match
        could write that satisfies ``settled_on >= purchased_on``, which
        ``entry_service.update_entry`` rejects outright.  Offering such a group
        is an Accept button that always raises.

        **The earlier version of this test was a tautology** -- it put the
        member outside the bucket, so no group was ever composed and deleting
        the clause changed nothing.  Found by adversarial financial review
        2026-08-19.
        """
        dated = self._binary_rows(2)
        # Made AFTER the line posted, and the line states a transaction day
        # later still, so no correction can legalise it (ruling R-FW).
        unreachable = CandidateRow(
            version_id=1,
            kind=RowKind.PURCHASE, row_id=600, label="Kroger",
            cash_amount=Decimal("-1000.00"), settled_on=None,
            is_settled=False, states_own_figure=True, parent_id=900,
            purchased_on=_DAY + timedelta(days=3),
        )
        target = dated[0].cash_amount + unreachable.cash_amount
        line = _line(1, str(target), _DAY,
                     transaction_on=_DAY + timedelta(days=1))

        assert unreachable in _day_buckets(dated + [unreachable])[0][_DAY], (
            "the member must be IN the bucket, or this controls the "
            "bucketing rather than the per-member refusal"
        )
        assert _offers([line], dated + [unreachable]) == []

    def test_a_bill_paid_just_OUTSIDE_its_paycheck_can_still_be_grouped(self):
        """The bucket and the pair test apply the SAME slack, or they disagree.

        A bill budgeted 2026-08-13..08-26 and paid on 08-30 beside a settled
        partner is legal for the line (:func:`~._pairing.within_window`
        widens the window by :data:`DAY_WINDOW`) -- and was unbuildable into a
        group while the bucket used the unwidened window, so the proposal
        vanished with nothing to report it.  A bound only one of two passes
        applies is a disagreement, not a bound.  Found by adversarial design
        review 2026-08-19.
        """
        day = date(2026, 8, 30)
        partner = _row(10, "-2572.36", settled_on=day,
                       period=(date(2026, 8, 27), date(2026, 9, 9)))
        bill = _bill(11, "-39.54",
                     period=(date(2026, 8, 13), date(2026, 8, 26)))
        target = partner.cash_amount + bill.cash_amount

        proposals = _offers([_line(1, str(target), day)], [partner, bill])

        assert len(proposals) == 1
        assert {r.row_id for r in proposals[0].rows} == {10, 11}

    def test_a_row_whose_window_misses_the_day_does_not_CROWD_it(self):
        """The firing control for the BUCKETING itself, and it needed one.

        The per-member refusal above cannot see this: it grades whether a
        composed group survives, and the bucket decides whether the day is
        searched AT ALL.  Under the deleted "an undated row joins every day"
        rule these bills would fill this day's bucket past
        :data:`MAX_GROUP_DAY_ROWS`, so the day would be passed over, the
        purely-dated group on it would be lost, and the screen would blame a
        crowded day -- which is exactly what the developer's account showed:
        51 days reported crowded and 0 groups proposed, where the real cause
        was 674 rows budgeted elsewhere.  Reverting the window test in
        :func:`~._propose._day_buckets` fails both assertions here and no
        other test in this file.
        """
        dated = self._binary_rows(2)
        elsewhere = [
            _bill(500 + i, f"-{1000 * 2 ** i}.00",
                  period=(date(2026, 7, 1), date(2026, 7, 14)))
            for i in range(MAX_GROUP_DAY_ROWS)
        ]
        target = dated[0].cash_amount + dated[1].cash_amount

        assert propose([], dated + elsewhere).crowded_days == ()
        assert len(_offers(
            [_line(1, str(target), _DAY)], dated + elsewhere,
        )) == 1

    def test_an_unsettled_PURCHASE_joins_the_day_it_was_MADE(self):
        """The other kind's window is one day, not a span.

        ``transaction_entries.purchased_on`` is NOT NULL, so a purchase is
        never truly undated (ruling **R-FW**): it belongs to the bucket for the
        day it was made and to no other.
        """
        dated = self._binary_rows(2)
        purchase = CandidateRow(
            version_id=1,
            kind=RowKind.PURCHASE, row_id=600, label="Kroger",
            cash_amount=Decimal("-1000.00"), settled_on=None,
            is_settled=False,
            states_own_figure=True, parent_id=900, purchased_on=_DAY,
        )
        target = dated[0].cash_amount + purchase.cash_amount

        assert len(_offers(
            [_line(1, str(target), _DAY)], dated + [purchase],
        )) == 1
        # ...and a purchase made two months later joins nothing on this day.
        elsewhere = CandidateRow(
            version_id=1,
            kind=RowKind.PURCHASE, row_id=601, label="Kroger",
            cash_amount=Decimal("-1000.00"), settled_on=None,
            is_settled=False, states_own_figure=True, parent_id=900,
            purchased_on=date(2026, 7, 1),
        )
        assert _offers(
            [_line(1, str(target), _DAY)], dated + [elsewhere],
        ) == []

    def test_a_day_crowded_BY_THE_ROWS_THAT_JOINED_IT_is_reported(self):
        """The search and the report read ONE bucketing.

        They were two implementations of "what does this day hold", each
        re-deriving the pool's membership test, and the reporting one then
        blamed crowded days for a bound that was really the pool's -- 51 of
        them on the developer's own account while the real cause was the 674
        undated rows.  Here the day carries only two settled rows of its own
        and is over the cap ONLY because unsettled rows joined it, so a
        reporter reading ``settled_on`` alone would call it uncrowded.
        """
        dated = self._binary_rows(2)
        joiners = [
            _bill(500 + i, f"-{1000 * 2 ** i}.00")
            for i in range(MAX_GROUP_DAY_ROWS - 1)
        ]
        target = joiners[0].cash_amount + joiners[1].cash_amount

        assert propose([], dated + joiners).crowded_days == (_DAY,)
        assert _offers([_line(1, str(target), _DAY)], dated + joiners) == []

    def test_an_ordinary_day_is_searched_and_not_reported(self):
        """The control for the control: inside the bound, the group is found."""
        rows = self._binary_rows(MAX_GROUP_DAY_ROWS)
        target = rows[-1].cash_amount + rows[-2].cash_amount

        assert propose([], rows).crowded_days == ()
        proposals = _offers([_line(1, str(target), _DAY)], rows)

        assert len(proposals) == 1
        assert {r.row_id for r in proposals[0].rows} == {
            rows[-1].row_id, rows[-2].row_id,
        }


class TestTheSearchReportsTheDaysITSkipped:
    """Finding **N-322**: the reported bound and the applied bound are ONE.

    A day is not searched for groups when its bucket holds more rows than
    :data:`MAX_GROUP_DAY_ROWS`.  Until plan step **X-f6a-3c-2** the review
    screen recomputed those days by bucketing EVERY candidate, while the search
    itself only ever saw the rows no one-to-one proposal had claimed -- two
    populations against one cap.  The reported set was therefore a strict
    SUPERSET, and the screen could name a day "too crowded to search" that had
    in fact been searched, on the one screen whose docstrings say four times
    that a bound must never be silent.

    The remedy is that :func:`~app.services.statement_match._propose.propose`
    publishes what its own search skipped, which is what these two cases
    separate.
    """

    @staticmethod
    def _binary_rows(count, day=_DAY):
        """Return *count* same-day rows whose every subset sums uniquely."""
        return [
            _row(200 + i, f"-{2 ** i}.00", day) for i in range(count)
        ]

    def test_a_day_the_one_to_one_pass_THINS_is_not_reported(self):
        """The firing control, and the whole of N-322 in one case.

        The day holds exactly one row too many, so bucketing every candidate
        reports it.  A bank line whose amount matches one of those rows is
        paired one-to-one, which removes that row from what the group search is
        handed -- and the day then fits.  The old reader could not see that,
        because it never looked at the population the search ran on.
        """
        rows = self._binary_rows(MAX_GROUP_DAY_ROWS + 1)
        claimed = rows[0]

        # Over EVERY candidate, which is what the reader used to do, the day is
        # over the cap.
        assert propose([], rows).crowded_days == (_DAY,)

        # With one of them spoken for by a one-to-one proposal, the search
        # itself has one fewer row and the day is searched.
        pass_over = propose(
            [_line(1, str(claimed.cash_amount), _DAY)], rows,
        )
        assert len(pass_over.proposals) == 1
        assert pass_over.proposals[0].rows[0].row_id == claimed.row_id
        assert pass_over.crowded_days == ()

    def test_a_day_that_is_still_over_the_cap_is_STILL_reported(self):
        """The other side, so the case above is not just "reports nothing".

        Two rows too many rather than one, so removing the row a one-to-one
        proposal claims still leaves the day over the cap.  Without this, a
        remedy that simply stopped reporting anything would pass.
        """
        rows = self._binary_rows(MAX_GROUP_DAY_ROWS + 2)
        claimed = rows[0]

        pass_over = propose(
            [_line(1, str(claimed.cash_amount), _DAY)], rows,
        )

        assert len(pass_over.proposals) == 1
        assert pass_over.crowded_days == (_DAY,)

    def test_every_reported_day_really_went_unsearched(self):
        """The report is a bound, not a caption: no group came off that day.

        Two crowded days and one quiet one.  The quiet day's group IS proposed
        and neither crowded day's is, so the reported set names exactly the
        days a proposal was lost on.
        """
        other = _DAY + timedelta(days=1)
        quiet = _DAY + timedelta(days=2)
        crowded = (
            self._binary_rows(MAX_GROUP_DAY_ROWS + 1, _DAY)
            + [
                _row(300 + i, f"-{2 ** i}.00", other)
                for i in range(MAX_GROUP_DAY_ROWS + 1)
            ]
        )
        # **The pair's total must not be any single row's amount**, or the
        # one-to-one pass claims a row off a crowded day first and thins it
        # below the cap -- which is the very effect the case above isolates,
        # and it would silently make this one assert the wrong thing.  Every
        # crowded row is a power of two, so 9 is reachable by no single one.
        pair = [
            _row(400, "-3.00", quiet), _row(401, "-6.00", quiet),
        ]

        pass_over = propose(
            [_line(1, "-9.00", quiet)], crowded + pair,
        )

        assert pass_over.crowded_days == (_DAY, other)
        assert len(pass_over.proposals) == 1
        assert {r.row_id for r in pass_over.proposals[0].rows} == {400, 401}
