"""A claim whose opening lies in a COVERAGE GAP is recorded unsolved, never assumed.

Ruling **bank_import:R-BI35** (plan step ``bank_import:X-f6b-2``): the import
door's ASSUMED arm -- a day guessed for a claim with nothing to check it
against -- fires for a TRUE first import only, meaning the account's record
prices no day at all.  When the record prices other days and does not reach
the file's window (a span nobody imported lies between them), the
claim is recorded UNSOLVED and places no level.  Until the ruling the assumed
arm fired for both, so a CSV imported after a gap placed its header as a level
on a guessed day with nothing to expose a wrong figure.  A record that
reaches a day INSIDE the window is not a gap (**ruling#4859** and
**ruling#4870**): ``test_worked_back_opening`` holds that half.

The cases run the arm three ways: pure (:func:`resolve_anchor` over a stated
opening), through the one opening read that tells the three states apart
(:func:`window_opening`, one fold), and through the upload door end to end.
"""

from datetime import date
from decimal import Decimal

from app.enums import StatementBalanceEvidenceEnum, StatementSourceEnum
from app.services.statement_import import (
    BankBalances,
    BankAnchor,
    CoverageGap,
    DayFinding,
    KnownOpening,
    ParsedStatement,
    RecordedRun,
    StatementLine,
    bank_levels,
    record_statement,
    resolve_anchor,
)

from . import _csv_builder as build
from ._placement_builder import opening_of_a_file_on

_SOURCE = StatementSourceEnum.SECU_CHECKING_CSV
_UNCORROBORATED = StatementBalanceEvidenceEnum.UNCORROBORATED
_CORROBORATED = StatementBalanceEvidenceEnum.CORROBORATED


def _claiming(stated, stated_on, lines, start, end):
    """Return a statement with no running balance stating *stated* as of *stated_on*.

    No chain, so the file-chain arm never answers and the opening the caller
    hands :func:`resolve_anchor` decides.
    """
    return ParsedStatement(
        external_account_id="acct",
        lines=[
            StatementLine(
                posted_on=day, transaction_on=None, amount=Decimal(amount),
                description=f"LINE {index}",
            )
            for index, (day, amount) in enumerate(lines)
        ],
        declared_start=start,
        declared_end=end,
        stated_balance=Decimal(stated),
        stated_balance_on=stated_on,
    )


def _upload(seed_user, entries, stated, as_of, file_name):
    """Record a SECU export with no running-balance column through the upload door.

    The 10-column export the developer actually downloads, so the file states
    no chain of its own and its claim is resolved against the record.
    """
    return record_statement(
        account_id=seed_user["account"].id,
        user_id=seed_user["user"].id,
        source=_SOURCE,
        file_name=file_name,
        payload=build.build(
            build.chained("100.00", entries, with_running=False),
            stated_balance=stated, balance_as_of=as_of,
        ),
    )


#: The first file: 03-02 and 03-03, closing 100.00 - 25.00 + 1,500.00 =
#: 1,575.00, stated as of 03-03.  A first import, so its day is assumed.
_MARCH_2_TO_3 = [
    (date(2026, 3, 2), "-25.00", "POINT OF SALE DEBIT L340 COFFEE (Big Cheese)"),
    (date(2026, 3, 3), "1500.00", "ACH DEPOSIT PAYROLL (TOWN OF CLAYTON)"),
]


def _march(balance, import_id=1):
    """Return the first file's *balance* on 03-03, as a run's anchor states it."""
    return BankAnchor(
        day=date(2026, 3, 3), balance=Decimal(balance),
        evidence=_UNCORROBORATED, file_name="march.csv", import_id=import_id,
    )


class TestTheArmIsPure:
    """:func:`resolve_anchor`'s answer for each kind of opening."""

    def test_a_GAP_records_the_claim_unsolved_and_disagrees_with_nothing(self):
        """The claim is kept verbatim and places no day, the day is not solved,
        and no recorded balance is named as disagreeing with it -- which is
        what the receipt reads to name the gap."""
        parsed = _claiming(
            "1571.00", date(2026, 3, 10), [(date(2026, 3, 10), "-4.00")],
            date(2026, 3, 10), date(2026, 3, 10),
        )

        balance = resolve_anchor(parsed, CoverageGap())

        assert balance.stated == Decimal("1571.00")
        assert balance.stated_on == date(2026, 3, 10)
        assert not balance.is_anchored
        assert balance.effective_on is None
        assert balance.finding is DayFinding.BEYOND_A_GAP
        assert balance.disagreement is None

    def test_NOTHING_priced_is_a_first_import_and_still_assumes_its_day(self):
        """``None`` is the record pricing no day: the day is ASSUMED, the
        window's end bounded by the header's day (03-10)."""
        parsed = _claiming(
            "1571.00", date(2026, 3, 10), [(date(2026, 3, 10), "-4.00")],
            date(2026, 3, 10), date(2026, 3, 10),
        )

        balance = resolve_anchor(parsed, None)

        assert balance.effective_on == date(2026, 3, 10)
        assert balance.finding is DayFinding.ASSUMED
        assert balance.disagreement is None

    def test_a_PRICED_opening_solves_or_names_what_it_disagreed_with(self):
        """Opening 1,575.00: 1,571.00 - (-4.00) = 1,575.00 solves on 03-10;
        an opening of 1,000.00 solves on no candidate day, and comes to 996.00
        on 03-10.  It had an opening to check against, so it is not the gap's
        sentence."""
        parsed = _claiming(
            "1571.00", date(2026, 3, 10), [(date(2026, 3, 10), "-4.00")],
            date(2026, 3, 10), date(2026, 3, 10),
        )

        solved = resolve_anchor(
            parsed, KnownOpening(Decimal("1575.00"), _march("1575.00")),
        )
        unsolved = resolve_anchor(
            parsed, KnownOpening(Decimal("1000.00"), _march("1000.00")),
        )

        assert solved.effective_on == date(2026, 3, 10)
        assert solved.disagreement is None
        assert unsolved.effective_on is None
        assert unsolved.disagreement.recorded == _march("1000.00")
        assert unsolved.disagreement.comes_to == Decimal("996.00")


class TestTheOpeningReadTellsTheThreeStatesApart:
    """:func:`window_opening`: priced, a gap, or nothing priced -- one fold."""

    def test_an_account_with_no_import_is_priced_nowhere(
        self, app, db, seed_user,
    ):
        """Nothing recorded: ``None``, the first-import state."""
        assert opening_of_a_file_on(seed_user["account"].id, date(2026, 3, 2)) is None

    def test_a_day_the_run_reaches_is_priced_and_a_day_past_a_gap_is_a_gap(
        self, app, db, seed_user,
    ):
        """The first file's level is 1,575.00 at 03-03.  Before 03-04 the
        crossing is empty, so the opening is the level itself; before 03-10,
        03-04..03-09 were imported by nobody, so the record that prices
        03-03 does not reach 03-09."""
        first = _upload(
            seed_user, _MARCH_2_TO_3, "1575.00", "03/03/2026", "march.csv",
        )
        account_id = seed_user["account"].id

        priced = opening_of_a_file_on(account_id, date(2026, 3, 4))
        gap = opening_of_a_file_on(account_id, date(2026, 3, 10))

        assert priced == KnownOpening(
            Decimal("1575.00"), _march("1575.00", first.import_id),
        )
        assert isinstance(gap, CoverageGap)

    def test_whether_any_day_is_priced_is_the_runs_answer(self):
        """An unanchored run prices nothing, so a fold of one prices no day;
        an anchored run prices at least its anchor's day."""
        unanchored = RecordedRun(date(2026, 3, 2), date(2026, 3, 3), None, ())
        anchored = RecordedRun(
            date(2026, 3, 2), date(2026, 3, 3),
            _march("1575.00"),
            (),
        )

        assert not BankBalances(runs=[], balances={}).prices_any_day
        assert not BankBalances(runs=[unanchored], balances={}).prices_any_day
        assert BankBalances(
            runs=[unanchored, anchored], balances={},
        ).prices_any_day


class TestThroughTheUploadDoor:
    """The arm end to end: what is recorded, and what level stands after."""

    def test_a_file_after_a_GAP_records_its_claim_and_places_no_level(
        self, app, db, seed_user,
    ):
        """The first file places 1,575.00 at 03-03 (assumed: a first
        import).  The second opens on 03-10 with 03-04..03-09 imported by
        nobody and states 1,571.00 as of 03-10.  Before the ruling it was
        placed at 03-10 on a guess; now the claim is recorded on its row and
        the first file's level stands alone."""
        first = _upload(
            seed_user, _MARCH_2_TO_3, "1575.00", "03/03/2026", "march.csv",
        )
        after_gap = _upload(
            seed_user, [(date(2026, 3, 10), "-4.00", "POS DEBIT (Food Lion)")],
            "1571.00", "03/10/2026", "after-a-gap.csv",
        )

        assert first.balance.effective_on == date(2026, 3, 3)
        assert first.balance.evidence is _UNCORROBORATED
        assert after_gap.balance.stated == Decimal("1571.00")
        assert not after_gap.balance.is_anchored
        assert after_gap.balance.disagreement is None
        [(level, release)] = bank_levels(seed_user["account"].id)
        assert level.statement_import_id == first.import_id
        assert release is None

    def test_a_file_CONTIGUOUS_with_the_record_solves_against_it(
        self, app, db, seed_user,
    ):
        """The control: the second file opens on 03-04, the day after the
        first's level.  1,571.00 - (-4.00) = 1,575.00 is the opening, so the
        day solves on 03-04, two levels stand, and the 4.00 between them is
        what makes the two confirm each other (**ruling#5087**; it read
        uncorroborated under ruling#150)."""
        _upload(seed_user, _MARCH_2_TO_3, "1575.00", "03/03/2026", "march.csv")
        next_day = _upload(
            seed_user, [(date(2026, 3, 4), "-4.00", "POS DEBIT (Food Lion)")],
            "1571.00", "03/04/2026", "march-4.csv",
        )

        assert next_day.balance.effective_on == date(2026, 3, 4)
        assert next_day.balance.finding is DayFinding.WORKED_OUT
        assert next_day.balance.evidence is _CORROBORATED
        assert len(bank_levels(seed_user["account"].id)) == 2

    def test_once_every_level_is_released_the_next_import_re_establishes_one(
        self, app, db, seed_user,
    ):
        """A released level prices nothing, so it must not keep the account
        out of the first-import arm, or no statement could place a level
        again.  The first file's level (03-03) is released by a second file
        that freshly records a line on 03-02, inside the days it rests on
        (a line on 03-01 alone withdraws nothing since
        **ruling#4869**).  That second file's
        opening is worked back from the first's record
        (**ruling#4870**): 1,575.00 - 1,500.00 + 25.00 = 100.00 at 03-01, less
        its own 10.00 that day = 90.00, which its 85.00 reconciles with on no
        day (85.00, 75.00, 106.00), so it places nothing.  The account now
        holds no standing level, and a third file after a gap is resolved as
        a first import: assumed, placed at 03-20."""
        _upload(seed_user, _MARCH_2_TO_3, "1575.00", "03/03/2026", "march.csv")
        earlier = _upload(
            seed_user,
            [(date(2026, 3, 1), "10.00", "DEPOSIT (Branch)"),
             _MARCH_2_TO_3[0],
             (date(2026, 3, 2), "-6.00", "POS DEBIT (Late)")],
            "85.00", "03/02/2026", "march-1.csv",
        )
        later = _upload(
            seed_user, [(date(2026, 3, 20), "-4.00", "POS DEBIT (Food Lion)")],
            "1581.00", "03/20/2026", "march-20.csv",
        )

        assert earlier.anchors_released == 1
        assert not earlier.balance.is_anchored
        # ruling#4870 (Josh 2026-12-19): the record reaches a day inside
        # the file, so there WAS a balance to check the claim against -- and
        # the file's own line then withdrew it.
        assert earlier.balance.disagreement.recorded.file_name == "march.csv"
        assert earlier.balance.disagreement.still_stands is False
        assert later.balance.effective_on == date(2026, 3, 20)
        assert later.balance.evidence is _UNCORROBORATED
        assert later.balance.finding is DayFinding.ASSUMED
        standing = [
            level for level, release in bank_levels(seed_user["account"].id)
            if release is None
        ]
        assert [level.statement_import_id for level in standing] == [
            later.import_id,
        ]
