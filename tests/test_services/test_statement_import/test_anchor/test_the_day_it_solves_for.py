"""The day a file's stated balance is for, solved from the file's own lines: which day it is, what
an unplaced one disagreed with, and the file whose running balances contradict its header.
"""

from datetime import date
from decimal import Decimal

import pytest

from app.services.statement_import import (
    CoverageGap,
    StatementBalanceUnexplained,
    ParsedStatement,
    resolve_anchor,
    solve_effective_day,
)

from ._helpers import (
    _parsed,
    _line,
    _chain,
    _plain,
    _known,
)


class TestTheSolveFindsTheDayTheFigureIsFor:
    """``stated - sum(lines up to d) == opening``, over the file's own days."""

    def test_a_figure_matching_the_last_day_solves_there(self):
        """The ordinary export: the header is the closing after everything.

        Arithmetic: opening 1000.00, then +100.00, -40.00, +25.00, so the
        cumulative figures are 1100.00 / 1060.00 / 1085.00 and only the last
        matches.
        """
        lines = _plain(["100.00", "-40.00", "25.00"])

        assert solve_effective_day(
            _parsed(lines, Decimal("1085.00"), date(2026, 3, 9)),
            Decimal("1000.00")) == date(2026, 3, 3,
        )

    def test_a_figure_LAGGING_its_own_file_solves_at_the_EARLIER_day(self):
        """The 2026-08-16 shape, in miniature.

        The header states a balance the file's own tail has already moved past
        -- 1060.00 is the 03-02 cumulative, not the 03-03 one.  Nothing is
        wrong with the file; the bank computed the figure before it ledgered
        the last day.
        """
        lines = _plain(["100.00", "-40.00", "25.00"])

        assert solve_effective_day(
            _parsed(lines, Decimal("1060.00"), date(2026, 3, 9)),
            Decimal("1000.00")) == date(2026, 3, 2,
        )

    def test_a_figure_equal_to_the_opening_solves_BEFORE_the_first_line(self):
        """The day before the first line is a candidate in its own right."""
        lines = _plain(["100.00", "-40.00"])

        assert solve_effective_day(
            _parsed(lines, Decimal("1000.00"), date(2026, 3, 9)),
            Decimal("1000.00")) == date(2026, 2, 28,
        )

    def test_a_figure_no_day_reaches_solves_NOWHERE(self):
        """The range-export shape: the answer is None, not a nearest day."""
        lines = _plain(["100.00", "-40.00", "25.00"])

        assert solve_effective_day(
            _parsed(lines, Decimal("2459.60"), date(2026, 8, 23)),
            Decimal("1000.00"),
        ) is None

    def test_two_solving_days_take_the_LATER_one(self):
        """Harmless, and PROVEN so rather than assumed.

        Two satisfying days differ by lines summing to exactly zero, so every
        balance the app later derives is identical either way; taking the later
        is a choice about which day to NAME.  Here 03-02 and 03-03 both satisfy
        it because -40.00 and +40.00 cancel between them.
        """
        lines = _plain(["100.00", "-40.00", "40.00"])

        assert solve_effective_day(
            _parsed(lines, Decimal("1100.00"), date(2026, 3, 9)),
            Decimal("1000.00")) == date(2026, 3, 3,
        )

    def test_no_candidate_may_be_AFTER_the_day_the_header_names(self):
        """A bank cannot state a balance for a day it has not reached.

        **The bound is what stops a 500**: without it the solve returned 03-03
        under a header dated 03-02, and
        ``ck_statement_imports_effective_day_within_file`` refused the row at
        flush -- so a file the app could describe exactly became "Something
        went wrong saving this statement".  Found by two independent
        adversarial reviews, 2026-08-23.

        Here 1085.00 solves at 03-03 and at no earlier day, so bounding at
        03-02 must yield nothing rather than the later day.
        """
        lines = _plain(["100.00", "-40.00", "25.00"])

        assert solve_effective_day(
            _parsed(lines, Decimal("1085.00"), date(2026, 3, 2)),
            Decimal("1000.00"),
        ) is None

    def test_the_bound_also_covers_the_day_BEFORE_the_first_line(self):
        """The extra candidate is bounded too, or it escapes the same check."""
        lines = _plain(["100.00"])

        assert solve_effective_day(
            _parsed(lines, Decimal("1000.00"), date(2026, 2, 27)),
            Decimal("1000.00"),
        ) is None

    def test_a_QUIET_day_after_the_solving_line_day_is_NOT_named(self):
        """The line day, never the quiet day after it (ruling **R-BAL74**).

        Lines 03-01 +100, 03-02 -40, 03-04 +25 with 03-03 quiet; 1060.00 is
        03-02's closing and 03-03's too, because nothing moved.  The bank's
        walk cannot tell the two apart; the CASH walk can, because it
        absorbs an app row settled on 03-03 into a level dated 03-03 and not
        into one dated 03-02.  The build's first cut named 03-03 -- every
        window day was a candidate and the latest won -- and its docstring
        said it could not happen.  THE FIRING CONTROL for the candidate set.
        """
        lines = [
            _line(date(2026, 3, 1), "100.00"),
            _line(date(2026, 3, 2), "-40.00"),
            _line(date(2026, 3, 4), "25.00"),
        ]

        assert solve_effective_day(
            _parsed(lines, Decimal("1060.00"), date(2026, 3, 9)),
            Decimal("1000.00"),
        ) == date(2026, 3, 2)

    def test_a_window_WIDER_than_its_lines_lands_on_the_STATED_day(self):
        """The wide-window case R-BAL71 was ruled for, with a line in it (R-BAL74).

        A window 03-01..03-10 holding one line on 03-02; the header states
        1100.00 (the closing after it) as of 03-08.  The figure is the
        balance at the end of 03-08 too, and 03-08 is the day the bank
        stated it, so 03-08 is named -- not 03-02, and not 03-10, which the
        bank had not reached.
        """
        lines = [_line(date(2026, 3, 2), "100.00")]

        assert solve_effective_day(
            _parsed(
                lines, Decimal("1100.00"), date(2026, 3, 8),
                window=(date(2026, 3, 1), date(2026, 3, 10)),
            ),
            Decimal("1000.00"),
        ) == date(2026, 3, 8)

    def test_a_window_with_NO_line_lands_on_the_stated_day_or_nowhere(self):
        """A quiet window: the figure IS the opening, or the file says nothing."""
        placed = resolve_anchor(
            ParsedStatement(
                external_account_id="X", lines=[],
                declared_start=date(2026, 3, 1), declared_end=date(2026, 3, 7),
                stated_balance=Decimal("1000.00"),
                stated_balance_on=date(2026, 3, 7),
            ),
            _known("1000.00"),
        )
        unplaced = resolve_anchor(
            ParsedStatement(
                external_account_id="X", lines=[],
                declared_start=date(2026, 3, 1), declared_end=date(2026, 3, 7),
                stated_balance=Decimal("1001.00"),
                stated_balance_on=date(2026, 3, 7),
            ),
            _known("1000.00"),
        )

        assert placed.effective_on == date(2026, 3, 7)
        assert placed.day_is_solved
        assert unplaced.effective_on is None
        assert not unplaced.is_anchored


class TestWhichOpeningItSolvesAgainst:
    """The file's own chain, then what is recorded, then nothing at all.

    **How firmly the answer is held is not this function's to say**
    (**ruling#5086**): that turns on which other balances stand once the import
    is recorded, and ``test_how_firmly_a_balance_is_held`` is where it is graded.
    """

    def test_a_running_balance_answers_from_the_file_itself(self):
        """Nothing outside the file is consulted."""
        lines = _chain("1000.00", ["100.00", "-40.00"])

        balance = resolve_anchor(
            _parsed(lines, Decimal("1060.00"), date(2026, 3, 5)),
            None,
        )

        assert balance.effective_on == date(2026, 3, 2)
        assert balance.day_is_solved
        assert balance.is_anchored
        assert balance.evidence is None

    def test_a_recorded_opening_answers_for_a_file_with_no_chain(self):
        """1,000.00 + 100.00 - 40.00 = 1,060.00, which is 03-02's closing."""
        lines = _plain(["100.00", "-40.00"])

        balance = resolve_anchor(
            _parsed(lines, Decimal("1060.00"), date(2026, 3, 5)),
            _known("1000.00"),
        )

        assert balance.effective_on == date(2026, 3, 2)
        assert balance.day_is_solved
        assert balance.evidence is None

    def test_with_NOTHING_to_check_against_the_day_is_ASSUMED(self):
        """A FIRST import: the last line's day, and it says it is no proof."""
        lines = _plain(["100.00", "-40.00"])

        balance = resolve_anchor(
            _parsed(lines, Decimal("9999.99"), date(2026, 3, 5)),
            None,
        )

        assert balance.effective_on == date(2026, 3, 2)
        assert not balance.day_is_solved
        assert balance.disagreement is None

    def test_the_assumed_day_is_BOUNDED_by_the_day_the_header_names(self):
        """The other arm the CHECK constraint refused, and it had no guard.

        ``effective_on`` was ``lines[-1].posted_on`` with no comparison to the
        header's day at all, so a file listing a line past its own header --
        a bank showing a future-dated item -- raised ``IntegrityError`` inside
        the door's flush and reached the owner as a 500.  Found by two
        independent adversarial reviews, 2026-08-23.
        """
        lines = _plain(["100.00", "-40.00", "25.00"])

        balance = resolve_anchor(
            _parsed(lines, Decimal("2000.00"), date(2026, 3, 1)),
            None,
        )

        assert balance.effective_on == date(2026, 3, 1)
        assert balance.effective_on <= balance.stated_on

    def test_the_CHAIN_wins_where_both_openings_are_known(self):
        """It needs nothing outside the file, so it is the one used.

        The recorded opening here would solve at a DIFFERENT day, so the
        precedence is observable rather than a tie-break over one answer.
        """
        lines = _chain("1000.00", ["100.00", "-40.00"])

        balance = resolve_anchor(
            _parsed(lines, Decimal("1060.00"), date(2026, 3, 5)),
            _known("1100.00"),
        )

        assert balance.effective_on == date(2026, 3, 2)

    def test_a_file_stating_no_balance_determines_nothing(self):
        """No claim, so no anchor and no refusal."""
        assert resolve_anchor(
            _parsed(_plain(["100.00"]), None, None),
            _known("1000.00"),
        ) is None

    def test_a_figure_with_no_DAY_determines_nothing_either(self):
        """Total over its inputs rather than resting on the adapter's pairing.

        The adapter reads the two as one fact, so this is unreachable through
        the door -- and a function whose whole job is to be total may not rest
        a guard on another module's invariant.  Without it the arms would
        ``TypeError`` on the bound comparison.  Found by adversarial review
        2026-08-23.
        """
        assert resolve_anchor(
            _parsed(_plain(["100.00"]), Decimal("500.00"), None),
            _known("1000.00"),
        ) is None


class TestAFileMayStateABalanceItsOwnLinesCannotReach:
    """The RANGE export, which a refusal would have rejected."""

    def test_a_header_the_lines_cannot_reach_records_the_claim_and_no_anchor(
        self,
    ):
        """The claim is real; the placement is undeterminable, and says so."""
        lines = _plain(["100.00", "-40.00"])

        balance = resolve_anchor(
            _parsed(lines, Decimal("2459.60"), date(2026, 8, 23)),
            _known("1000.00"),
        )

        assert balance.stated == Decimal("2459.60")
        assert balance.stated_on == date(2026, 8, 23)
        assert balance.effective_on is None
        assert not balance.is_anchored

    def test_a_mismatch_against_RECORDED_history_is_never_the_files_fault(
        self,
    ):
        """No refusal on this arm, whatever the header's day.

        **An earlier draft refused here** when the header sat on or before the
        file's last line, and an adversarial review reproduced it rejecting an
        honest export and telling the owner to delete an import -- blaming the
        file for the app's own stale anchor.  Only the file's own CHAIN can
        convict the file.
        """
        lines = _plain(["100.00", "-40.00"])

        balance = resolve_anchor(
            _parsed(lines, Decimal("9999.99"), date(2026, 3, 1)),
            _known("1000.00"),
        )

        assert not balance.is_anchored


class TestAnUnplacedFigureNamesWhatItDisagreedWith:
    """What the receipt needs to say which file is wrong (task#5054)."""

    def test_the_recorded_balance_is_carried_to_the_day_the_file_states_for(
        self,
    ):
        """1,000.00 on 02-28 + 100.00 - 40.00 = 1,060.00 on 03-02, the file's
        last day and earlier than the 03-05 its header names.  The file says
        1,060.01, so the two are a cent apart."""
        recorded = _known("1000.00")

        balance = resolve_anchor(
            _parsed(
                _plain(["100.00", "-40.00"]), Decimal("1060.01"),
                date(2026, 3, 5),
            ),
            recorded,
        )

        assert not balance.is_anchored
        assert balance.disagreement.recorded == recorded.worked_from
        assert balance.disagreement.on == date(2026, 3, 2)
        assert balance.disagreement.comes_to == Decimal("1060.00")

    def test_a_header_dated_INSIDE_the_file_is_compared_on_its_own_day(self):
        """The bank had not reached 03-02 when it stated this, so only the
        100.00 of 03-01 is in what the two are compared on: 1,100.00."""
        balance = resolve_anchor(
            _parsed(
                _plain(["100.00", "-40.00"]), Decimal("1100.01"),
                date(2026, 3, 1),
            ),
            _known("1000.00"),
        )

        assert balance.disagreement.on == date(2026, 3, 1)
        assert balance.disagreement.comes_to == Decimal("1100.00")

    def test_a_placed_figure_disagrees_with_nothing(self):
        """The control: the same file stating the balance the lines reach."""
        balance = resolve_anchor(
            _parsed(
                _plain(["100.00", "-40.00"]), Decimal("1060.00"),
                date(2026, 3, 5),
            ),
            _known("1000.00"),
        )

        assert balance.is_anchored
        assert balance.disagreement is None


class TestAFileThatCONTRADICTSItselfIsRefused:
    """The firing control, and the ONLY refusal: the chain against the header.

    A per-line running balance states what the account held on every day the
    file covers, so a header figure the chain reaches on no such day is the
    file disagreeing with itself -- which needs no evidence from outside it and
    is the one disagreement a re-export can be expected to fix.
    """

    def test_a_chain_that_reaches_the_header_on_no_day_is_refused(self):
        """The whole arm."""
        lines = _chain("1000.00", ["100.00", "-40.00"])

        with pytest.raises(StatementBalanceUnexplained) as raised:
            resolve_anchor(
                _parsed(lines, Decimal("9999.99"), date(2026, 3, 9)),
                None,
            )

        assert raised.value.stated == Decimal("9999.99")
        assert raised.value.implied == Decimal("1060.00")

    def test_the_refusal_carries_BOTH_figures(self):
        """The pair is what says the file disagrees with ITSELF."""
        lines = _chain("1000.00", ["100.00"])

        with pytest.raises(StatementBalanceUnexplained) as raised:
            resolve_anchor(
                _parsed(lines, Decimal("500.00"), date(2026, 3, 5)),
                None,
            )

        assert raised.value.stated == Decimal("500.00")
        assert raised.value.implied == Decimal("1100.00")
        assert "500.00" in str(raised.value)
        assert "1100.00" in str(raised.value)

    def test_a_chained_file_whose_header_merely_LAGS_is_NOT_refused(self):
        """The complement, or the arm above passes for the wrong reason.

        A header the chain DOES reach, just not on the last day, is an
        ordinary file -- the 2026-08-16 shape.
        """
        lines = _chain("1000.00", ["100.00", "-40.00"])

        balance = resolve_anchor(
            _parsed(lines, Decimal("1100.00"), date(2026, 3, 9)),
            None,
        )

        assert balance.effective_on == date(2026, 3, 1)
        assert balance.day_is_solved


class TestABalanceDatedBeforeTheFilesOwnDays:
    """**finding#5090**: one answer, whichever arm would have taken the file.

    Every file here covers 03-01 and 03-02, so 02-28 is the earliest day it can
    vouch for a balance on: what the account held before its first line.
    """

    @pytest.mark.parametrize("lines, recorded", [
        # Its own running balance puts it at 1,060.00, and it is not
        # contradicting itself: 777.00 was the balance eight days earlier.
        (_chain("1000.00", ["100.00", "-40.00"]), None),
        (_plain(["100.00", "-40.00"]), _known("1000.00")),
        (_plain(["100.00", "-40.00"]), CoverageGap()),
        (_plain(["100.00", "-40.00"]), None),
    ], ids=["proves-itself", "recorded-opening", "after-a-gap", "first-import"])
    def test_it_is_placed_on_no_day_and_disagrees_with_nothing(self, lines, recorded):
        """The claim is kept as stated, and nothing is said to disagree."""
        balance = resolve_anchor(
            _parsed(lines, Decimal("777.00"), date(2026, 2, 20)), recorded,
        )

        assert balance.stated == Decimal("777.00")
        assert balance.stated_on == date(2026, 2, 20)
        assert not balance.is_anchored
        assert balance.disagreement is None

    @pytest.mark.parametrize("stated_on, placed_on", [
        (date(2026, 2, 27), None), (date(2026, 2, 28), date(2026, 2, 28)),
    ])
    def test_the_day_before_the_first_line_is_the_earliest_that_counts(
        self, stated_on, placed_on,
    ):
        """1,000.00 is what the 100.00 of 03-01 was added to."""
        balance = resolve_anchor(
            _parsed(
                _plain(["100.00", "-40.00"]), Decimal("1000.00"), stated_on,
            ),
            None,
        )

        assert balance.effective_on == placed_on
