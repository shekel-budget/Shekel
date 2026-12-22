"""One line to one row: which of several equally priced pairings the proposer chooses, the floor it
applies per pair, the order a reviewer scans, and which of three things each proposal would do.
"""

from datetime import date, timedelta
from decimal import Decimal

from app.services.statement_match import DAY_WINDOW
from app.services.statement_match._subjects import CandidateRow, RowKind
from app.services.statement_match._propose import _day_buckets

from ._helpers import _offers, _DAY, _PERIOD, _period, _line, _row, _bill


class TestTheWindowAccessorItself:
    """:attr:`~._subjects.CandidateRow.expected_window` in its own right.

    Every bound in this module rests on this one accessor, and its three
    branches -- observation, purchase day, pay period -- plus its two absent
    cases decide what "unbounded" means.  Reached only through
    :func:`~._propose.propose` until adversarial financial review 2026-08-19
    measured that one of the absent cases could be inverted with the file
    green.
    """

    def test_an_OBSERVED_day_is_a_point_and_beats_the_period(self):
        """A settled row's window is the day it settled, whatever it budgets."""
        row = _row(1, "-25.00", settled_on=date(2026, 5, 20),
                   period=(date(2026, 5, 1), date(2026, 5, 14)))

        assert row.expected_window == (date(2026, 5, 20), date(2026, 5, 20))

    def test_a_PURCHASE_day_is_a_point(self):
        """``transaction_entries.purchased_on`` is NOT NULL, so every purchase
        has one and "undated" is true only of its cash clock."""
        purchase = CandidateRow(
            version_id=1,
            kind=RowKind.PURCHASE, row_id=1, label="Kroger",
            cash_amount=Decimal("-25.00"), settled_on=None, is_settled=False,
            states_own_figure=True,
            parent_id=900, purchased_on=_DAY, period=_period(*_PERIOD),
        )

        assert purchase.expected_window == (_DAY, _DAY)

    def test_a_BILL_is_its_whole_pay_period(self):
        """Both ends, because the period is the whole of what the app says."""
        assert _bill(1, "-25.00").expected_window == _PERIOD

    def test_a_PURCHASE_window_is_its_day_and_NEVER_its_paycheck(self):
        """The period a purchase carries is where it is BUDGETED, not when.

        Plan step ``bank_import:X-gz`` put the envelope's period on every
        purchase so the MATCH pane can print it; the window still opens and
        closes on the purchase day, because a purchase made three days before
        its paycheck opened (entry 68 on the developer's own books, bought
        07-13 and budgeted 07-16 .. 07-29) is dated by the day it was made.
        *A HALF-STATED window stood here until that step* -- a row carrying
        ``expected_on`` and no ``expected_through`` -- and read as a point;
        both ends derive from one fact now, so the shape is unconstructible.
        """
        early = CandidateRow(
            version_id=1,
            kind=RowKind.PURCHASE, row_id=1, label="Gas: Bjs",
            cash_amount=Decimal("-47.61"), settled_on=None, is_settled=False,
            states_own_figure=True, parent_id=900,
            purchased_on=date(2026, 7, 13),
            period=_period(date(2026, 7, 16), date(2026, 7, 29)),
        )

        assert early.expected_window == (date(2026, 7, 13), date(2026, 7, 13))

    def test_a_row_with_NO_window_is_NOT_OFFERABLE(self):
        """The other reading of "no window" is finding N-312 itself.

        Unconstructible through either candidate arm -- a purchase's day is a
        NOT NULL column and a transaction's constructor declines a row whose
        period the calendar lacks -- and stated rather than left
        to a default, because "no window means no bound" is the defect this
        step exists to remove.  It joins no group either, so the two passes
        cannot disagree about what an undatable row is worth.
        """
        nowhere = CandidateRow(
            version_id=1,
            kind=RowKind.TRANSACTION, row_id=1, label="Bill",
            cash_amount=Decimal("-25.00"), settled_on=None, is_settled=False,
            states_own_figure=True,
        )

        assert nowhere.expected_window is None
        assert _offers([_line(1, "-25.00", _DAY)], [nowhere]) == []
        assert _day_buckets([_row(2, "-5.00", _DAY), nowhere])[0][_DAY] == [
            _row(2, "-5.00", _DAY),
        ]


class TestOneLineToOneRow:
    """R-FS's first shape."""

    def test_an_equal_amount_inside_the_window_is_proposed(self):
        """The ordinary case: same figure, a few days apart."""
        proposals = _offers(
            [_line(1, "-180.00", _DAY)],
            [_row(10, "-180.00", _DAY + timedelta(days=3))],
        )

        assert len(proposals) == 1
        assert proposals[0].lines[0].line_id == 1
        assert proposals[0].rows[0].row_id == 10
        assert proposals[0].day_gap == 3

    def test_a_different_amount_is_not_proposed(self):
        """The predicate is EXACT: a near miss is not a match."""
        assert _offers(
            [_line(1, "-180.00")], [_row(10, "-180.05")],
        ) == []

    def test_outside_the_window_is_not_proposed(self):
        """One day past the bound, and the bound is what it says it is."""
        far = _DAY + timedelta(days=DAY_WINDOW + 1)
        assert _offers([_line(1, "-180.00")], [_row(10, "-180.00", far)]) == []

    def test_at_the_window_edge_is_proposed(self):
        """The control for the arm above: the bound is inclusive."""
        edge = _DAY + timedelta(days=DAY_WINDOW)
        proposals = _offers([_line(1, "-180.00")], [_row(10, "-180.00", edge)])

        assert len(proposals) == 1
        assert proposals[0].day_gap == DAY_WINDOW

    def test_a_SETTLED_row_is_bounded_by_its_settle_day_not_its_period(self):
        """An OBSERVATION beats a belief, and the branch order is the rule.

        ``_candidates`` fills a pay period on every row, settled ones
        included, so :attr:`~._subjects.CandidateRow.expected_window` has to
        choose -- and reading the period first would widen a settled row's
        window from one day to a fortnight plus the slack at each end.  Here
        the line is 16 days from the row's own settle day and comfortably
        inside its pay period widened, so the two readings disagree and only
        the correct one refuses.
        """
        row = _row(10, "-180.00", settled_on=date(2026, 5, 1),
                   period=(date(2026, 5, 1), date(2026, 5, 14)))

        assert _offers([_line(1, "-180.00", date(2026, 5, 17))], [row]) == []

    def test_a_row_with_no_recorded_day_is_reachable_at_all(self):
        """The bank is the only evidence about a row nobody has settled.

        This is the arm that SETTLES a row rather than re-dating one, and it
        has to survive every bound put on it.  The row is built as production
        holds one -- budgeted in a paycheck -- because since plan step
        X-f6a-3c that paycheck is what bounds it
        (:attr:`~._subjects.CandidateRow.expected_window`); the class below is
        where the bound itself is graded.
        """
        proposals = _offers(
            [_line(1, "-180.00", _DAY)], [_bill(10, "-180.00")],
        )

        assert len(proposals) == 1
        assert proposals[0].day_gap is None

    def test_an_undated_proposal_does_not_CONFIRM_a_day(self):
        """``None`` is not zero, and reading it as zero told the user a lie.

        **This test asserted ``day_gap == 0`` until an adversarial design
        review 2026-08-17.**  ``_day_distance`` answers ``None`` for a row
        carrying no day and the proposer wrote ``or 0``, so the screen printed
        *confirms the day you already had* beside *marks 1 row(s) as happened*
        -- two captions contradicting each other on the arm built for rows
        nobody has settled.  The three states are distinct acts and the value
        type now says so.
        """
        undated = _offers(
            [_line(1, "-180.00", _DAY)], [_bill(10, "-180.00")],
        )[0]
        agreeing = _offers(
            [_line(2, "-90.00", _DAY)], [_row(11, "-90.00", _DAY)],
        )[0]

        assert undated.day_gap is None and not undated.confirms
        assert agreeing.day_gap == 0 and agreeing.confirms

    def test_a_dated_row_outranks_an_undated_one(self):
        """A row that genuinely sits near the line wins the pairing.

        Both are legal partners, so a matcher with no preference could take
        either -- and taking the undated one would settle a row nobody has
        evidence about while leaving the real correction unmade.
        """
        proposals = _offers(
            [_line(1, "-180.00", _DAY)],
            [
                _bill(10, "-180.00"),
                _row(11, "-180.00", _DAY + timedelta(days=2)),
            ],
        )

        assert [p.rows[0].row_id for p in proposals] == [11], (
            "the unsettled row is a LEGAL partner here -- its pay period "
            "covers the line's day -- so this is a preference and not a "
            "bound refusing one of the two"
        )


class TestRepeatedAmountsAreAssignedGlobally:
    """The mortgage-transfer shape, which is where greedy fails."""

    def test_the_pairing_minimises_total_distance(self):
        """Two lines and two rows that a first-come pass would cross.

        Lines on the 1st and the 20th, rows on the 19th and the 2nd, all four
        `$1,910.95`.  Read in order, a greedy matcher pairs line 1 with the
        FIRST equal row it meets (the 19th, 18 days away and outside the
        window, so it proposes nothing at all) -- while the cheapest complete
        pairing is 1<->2nd and 20th<->19th, one day each.
        """
        proposals = _offers(
            [
                _line(1, "-1910.95", date(2026, 5, 1)),
                _line(2, "-1910.95", date(2026, 5, 20)),
            ],
            [
                _row(10, "-1910.95", date(2026, 5, 19)),
                _row(11, "-1910.95", date(2026, 5, 2)),
            ],
        )

        pairs = {p.lines[0].line_id: p.rows[0].row_id for p in proposals}
        assert pairs == {1: 11, 2: 10}
        assert [p.day_gap for p in proposals] == [1, 1]

    def test_five_monthly_transfers_pair_in_order(self):
        """The developer's own shape, at its real size.

        Five bank lines a month apart and five rows a month apart, every one
        `$1,910.95`.  The only correct answer is the order-preserving one, and
        it is the one an optimal assignment finds.
        """
        lines = [
            _line(i, "-1910.95", date(2026, month, 1))
            for i, month in enumerate((3, 4, 5, 6, 7), start=1)
        ]
        rows = [
            _row(10 + i, "-1910.95", date(2026, month, 2))
            for i, month in enumerate((3, 4, 5, 6, 7))
        ]

        proposals = _offers(lines, rows)

        assert {p.lines[0].line_id: p.rows[0].row_id for p in proposals} == {
            1: 10, 2: 11, 3: 12, 4: 13, 5: 14,
        }

    def test_more_rows_than_lines_uses_the_nearest(self):
        """Three candidates, one line: the closest is the pairing."""
        proposals = _offers(
            [_line(1, "-50.00", date(2026, 5, 10))],
            [
                _row(10, "-50.00", date(2026, 5, 2)),
                _row(11, "-50.00", date(2026, 5, 9)),
                _row(12, "-50.00", date(2026, 5, 20)),
            ],
        )

        assert [p.rows[0].row_id for p in proposals] == [11]

    def test_more_lines_than_rows_leaves_the_rest_unmatched(self):
        """A statement may show movements the app never recorded."""
        proposals = _offers(
            [
                _line(1, "-50.00", date(2026, 5, 2)),
                _line(2, "-50.00", date(2026, 5, 3)),
            ],
            [_row(10, "-50.00", date(2026, 5, 2))],
        )

        assert len(proposals) == 1
        assert proposals[0].lines[0].line_id == 1


class TestTheOrderPutsConfirmationsFirst:
    """What a reviewer scans first."""

    def test_proposals_are_ordered_by_day_gap(self):
        """A proposal that merely confirms is cheaper to review than one that
        corrects, so the corrections are what a reviewer's attention reaches
        last rather than what it has to dig for."""
        proposals = _offers(
            [
                _line(1, "-10.00", date(2026, 5, 1)),
                _line(2, "-20.00", date(2026, 5, 2)),
            ],
            [
                _row(10, "-10.00", date(2026, 5, 6)),
                _row(11, "-20.00", date(2026, 5, 2)),
            ],
        )

        assert [p.day_gap for p in proposals] == [0, 5]


class TestTheFloorIsAppliedPerPAIRAndNotPerAmountGroup:
    """A row legal against ONE line was being handed a DIFFERENT one.

    ``_one_to_one`` filters the amount group with ``any(_within_window(...))``
    -- so a row legal against at least one of the group's lines survives -- and
    :func:`_assign`'s undated arm then paired a surviving row with whichever
    line was still free, with no check of its own.  A per-GROUP survival test
    stood in for a per-PAIR legality test.

    **What makes it reachable is the window, not the floor**, and an
    adversarial review of X-f6a-3a is what established that: the FLOOR (a line
    posted before its purchase, unrescuable) needs a line whose stated
    transaction day is after its posting day, which the only adapter cannot
    produce.  The WINDOW does the work instead -- an undated purchase's window
    is the day it was MADE
    (:attr:`~._subjects.CandidateRow.expected_window`), so a line more than
    :data:`DAY_WINDOW` days from it is illegal, and that is an ordinary SECU
    line.
    """

    @staticmethod
    def _undated_purchase(made_on):
        """Return an undated purchase made on *made_on*."""
        return CandidateRow(
            version_id=1,
            kind=RowKind.PURCHASE, row_id=10, label="Kroger",
            cash_amount=Decimal("-25.00"), settled_on=None, is_settled=False,
            states_own_figure=True,
            parent_id=900, purchased_on=made_on,
        )

    def test_it_is_paired_with_the_line_it_is_LEGAL_against(self):
        """Two ordinary lines share an amount; only one is near the purchase.

        The illegal line posts EARLIER, so a loop taking lines in day order
        reaches it first -- which is exactly how the shipped defect chose it.
        Revert :func:`_assign`'s per-pair check to ``undated.pop(0)`` and this
        fails.
        """
        far = _line(1, "-25.00", date(2026, 3, 1))
        near = _line(2, "-25.00", date(2026, 5, 20))
        purchase = self._undated_purchase(date(2026, 5, 18))

        proposals = _offers([far, near], [purchase])

        assert len(proposals) == 1
        assert proposals[0].lines[0].line_id == near.line_id

    def test_a_purchase_near_NEITHER_line_is_not_offered(self):
        """No line in the group is legal, so no proposal survives.

        **It is NOT a control for the ``any()`` group filter**, and a first
        docstring claimed it was: deleting that filter entirely leaves the
        whole suite green, because the per-pair tests inside :func:`_assign`
        refuse the same pairings one level down.  The filter is an
        optimisation -- it keeps the assignment's pool to rows that can pair
        with something -- and what makes the ANSWER right is the per-pair
        test.  Measured by adversarial test-quality review 2026-08-18.
        """
        first = _line(1, "-25.00", date(2026, 3, 1))
        second = _line(2, "-25.00", date(2026, 3, 4))
        purchase = self._undated_purchase(date(2026, 7, 27))

        assert _offers([first, second], [purchase]) == []


class TestAProposalSaysWhichOfThreeThingsItWouldDO:
    """``review_class``, the partition the review screen's sweeps rest on.

    It had no direct test: the only control was a route case counting three
    rendered captions, which grades the property through two Jinja filters.
    The distinction it exists for is that ``day_gap`` is THREE-valued, and a
    reading that treats ``None`` as falsy collapses "marks a row as having
    happened" into "confirms the day you already had" -- which is the sweep
    that must never be one click with the safest class.  Named by adversarial
    test-quality review 2026-08-19.
    """

    def test_no_gap_at_all_is_SETTLE_and_not_confirm(self):
        """``None`` is not zero, and reading it as falsy is the whole risk."""
        proposal = _offers(
            [_line(1, "-25.00", _DAY)], [_bill(10, "-25.00")],
        )[0]

        assert proposal.day_gap is None
        assert proposal.review_class == "settle"
        assert proposal.confirms is False

    def test_a_zero_gap_is_CONFIRM(self):
        """The class it must not be collapsed into."""
        proposal = _offers(
            [_line(1, "-25.00", _DAY)], [_row(10, "-25.00", _DAY)],
        )[0]

        assert proposal.day_gap == 0
        assert proposal.review_class == "confirm"

    def test_a_real_gap_is_CORRECT(self):
        """The third, so the partition is exercised in all three arms."""
        proposal = _offers(
            [_line(1, "-25.00", _DAY)],
            [_row(10, "-25.00", _DAY + timedelta(days=3))],
        )[0]

        assert proposal.day_gap == 3
        assert proposal.review_class == "correct"

    def test_the_three_classes_PARTITION_a_mixed_pass(self):
        """Every proposal has exactly one class, and the three cover them all.

        The property the screen's captions rely on: they count by class and
        the counts must sum to the proposals, or a proposal is sweepable twice
        or not at all.
        """
        proposals = _offers(
            [
                _line(1, "-25.00", _DAY),
                _line(2, "-31.00", _DAY),
                _line(3, "-42.00", _DAY),
            ],
            [
                _bill(10, "-25.00"),
                _row(11, "-31.00", _DAY),
                _row(12, "-42.00", _DAY + timedelta(days=3)),
            ],
        )

        assert len(proposals) == 3
        classes = [p.review_class for p in proposals]
        assert sorted(classes) == ["confirm", "correct", "settle"]
