"""A file that starts before the record is checked against a balance INSIDE it.

**ruling#4859** and **ruling#4870** (Josh 2026-12-19): where nothing
recorded prices the day before a file's window, but the record does price one
of the file's own days, the file's opening is that balance worked back over
the file's own lines, and its claim is solved as any known opening's is.
Until then such a file read as a coverage gap
(``test_coverage_gap``): its claim was placed nowhere, while the lines it
added withdrew the balance that could have checked it.

Every file here goes through the upload door, and none carries the
Running Balance column, so the record alone decides -- except where a case
says a file PROVES itself, which is what gives the earlier balance a strength.

The worked figures, one account throughout: 1,000.00 before 03-01, then

    03-01 -20.00   980.00
    03-05 -10.00   970.00
    03-10  -5.00   965.00
    03-12  -3.00   962.00
    03-20  -7.00   955.00
"""

from datetime import date
from decimal import Decimal

from app.enums import StatementBalanceEvidenceEnum, StatementSourceEnum
from app.services.statement_import import (
    BankAnchor,
    CoverageGap,
    DayFinding,
    KnownOpening,
    ParsedStatement,
    StatementLine,
    record_statement,
    window_opening,
)

from . import _csv_builder as build

_FILE_CHAIN = StatementBalanceEvidenceEnum.FILE_CHAIN
_CORROBORATED = StatementBalanceEvidenceEnum.CORROBORATED

_MARCH_1 = (date(2026, 3, 1), "-20.00", "POS DEBIT (Food Lion)")
_MARCH_5 = (date(2026, 3, 5), "-10.00", "POS DEBIT (Big Cheese)")
_MARCH_10 = (date(2026, 3, 10), "-5.00", "POS DEBIT (Shell)")
_MARCH_12 = (date(2026, 3, 12), "-3.00", "POS DEBIT (Lowes)")
_MARCH_20 = (date(2026, 3, 20), "-7.00", "POS DEBIT (Ace)")


def _upload(seed_user, entries, stated, as_of, *, proved_from=None):
    """Record a SECU export through the upload door and return its outcome.

    Args:
        seed_user: The owner fixture.
        entries: ``(day, amount, description)`` triples, oldest first.
        stated: The header's figure.
        as_of: The header's day, ``MM/DD/YYYY``.
        proved_from: The balance before the first entry, for a file that
            carries the Running Balance column and so proves its own figure;
            ``None`` for one that does not.
    """
    return record_statement(
        account_id=seed_user["account"].id,
        user_id=seed_user["user"].id,
        source=StatementSourceEnum.SECU_CHECKING_CSV,
        file_name=f"{as_of.replace('/', '-')}.csv",
        payload=build.build(
            build.chained(
                proved_from or "0.00", entries,
                with_running=proved_from is not None,
            ),
            stated_balance=stated, balance_as_of=as_of,
        ),
    )


def _file(entries):
    """Return a parsed file over *entries*, for the opening read alone."""
    return ParsedStatement(
        external_account_id="acct",
        lines=[
            StatementLine(
                posted_on=day, transaction_on=None, amount=Decimal(amount),
                description=description,
            )
            for day, amount, description in entries
        ],
        declared_start=entries[0][0],
        declared_end=entries[-1][0],
        stated_balance=None,
        stated_balance_on=None,
    )


class TestTheClaimIsPlacedFromABalanceInsideTheFile:
    """The two rulings' own examples, through the upload door."""

    def test_a_LONGER_export_places_its_balance_on_the_day_it_is_for(
        self, app, db, seed_user,
    ):
        """**ruling#4859**.  The record holds 965.00 at 03-10, so
        965.00 + 35.00 of the file's charges through that day = 1,000.00
        before 03-01; 962.00 + 38.00 through 03-12 is that 1,000.00."""
        _upload(seed_user, [_MARCH_5, _MARCH_10], "965.00", "03/10/2026")

        longer = _upload(
            seed_user, [_MARCH_1, _MARCH_5, _MARCH_10, _MARCH_12],
            "962.00", "03/12/2026",
        )

        assert longer.balance.effective_on == date(2026, 3, 12)
        assert longer.balance.finding is DayFinding.WORKED_OUT
        # The 965.00 was a first import's, confirmed by nothing until this:
        # the -3.00 on 03-12 lies between the two and carries one to the other
        # (**ruling#5087**; it read uncorroborated under ruling#150).
        assert longer.balance.evidence is _CORROBORATED

    def test_a_figure_LAGGING_the_longer_export_lands_on_the_earlier_day(
        self, app, db, seed_user,
    ):
        """The same file still stating 965.00 as of 03-12: 965.00 + 35.00 =
        1,000.00 holds at 03-10 and not at 03-12 (1,003.00)."""
        _upload(seed_user, [_MARCH_5, _MARCH_10], "965.00", "03/10/2026")

        longer = _upload(
            seed_user, [_MARCH_1, _MARCH_5, _MARCH_10, _MARCH_12],
            "965.00", "03/12/2026",
        )

        assert longer.balance.effective_on == date(2026, 3, 10)
        assert longer.balance.finding is DayFinding.WORKED_OUT

    def test_an_OLDER_overlapping_export_is_placed_though_the_balance_is_later(
        self, app, db, seed_user,
    ):
        """**ruling#4870**.  The record holds 955.00 at 03-20, after the
        file's last day; its own lines put 955.00 + 7.00 = 962.00 at 03-12."""
        _upload(
            seed_user, [_MARCH_5, _MARCH_10, _MARCH_12, _MARCH_20],
            "955.00", "03/20/2026",
        )

        older = _upload(
            seed_user, [_MARCH_1, _MARCH_5, _MARCH_10, _MARCH_12],
            "962.00", "03/12/2026",
        )

        assert older.balance.effective_on == date(2026, 3, 12)
        assert older.balance.finding is DayFinding.WORKED_OUT
        # The -7.00 on 03-20 lies between the two (**ruling#5087**).
        assert older.balance.evidence is _CORROBORATED

    def test_a_figure_no_day_reconciles_is_unplaced_but_WAS_checked(
        self, app, db, seed_user,
    ):
        """961.00 is no day's closing.  The claim places nothing, and names the
        965.00 it was checked against, which the file's lines carry to 962.00
        on 03-12: the receipt must not send the owner looking for a missing
        span."""
        _upload(seed_user, [_MARCH_5, _MARCH_10], "965.00", "03/10/2026")

        longer = _upload(
            seed_user, [_MARCH_1, _MARCH_5, _MARCH_10, _MARCH_12],
            "961.00", "03/12/2026",
        )

        assert not longer.balance.is_anchored
        assert longer.balance.evidence is None
        assert longer.balance.disagreement.recorded.balance == Decimal("965.00")
        assert longer.balance.disagreement.recorded.day == date(2026, 3, 10)
        assert longer.balance.disagreement.on == date(2026, 3, 12)
        assert longer.balance.disagreement.comes_to == Decimal("962.00")
        assert longer.balance.disagreement.still_stands is True


class TestTheOpeningItWorksBackTo:
    """:func:`window_opening`, for a window the record reaches from inside."""

    def test_it_names_the_balance_it_was_worked_back_from(
        self, app, db, seed_user,
    ):
        """965.00 on 03-10 + 35.00 of the file's charges = 1,000.00, and the
        965.00 is the balance a disagreement would be about, not 1,000.00."""
        proved = _upload(
            seed_user, [_MARCH_5, _MARCH_10], "965.00", "03/10/2026",
            proved_from="980.00",
        )
        assert proved.balance.evidence is _FILE_CHAIN

        opening = window_opening(
            seed_user["account"].id, _file([_MARCH_1, _MARCH_5, _MARCH_10]),
        )

        assert opening == KnownOpening(Decimal("1000.00"), BankAnchor(
            day=date(2026, 3, 10), balance=Decimal("965.00"),
            evidence=_FILE_CHAIN, file_name="03-10-2026.csv",
            import_id=proved.import_id,
        ))

    def test_a_record_that_begins_the_day_AFTER_the_file_still_prices_it(
        self, app, db, seed_user,
    ):
        """No day is shared, and none is missing: the record opens on 03-13,
        so it prices the file's last day, 03-12, at 954.00 + 8.00 = 962.00,
        and 962.00 + 38.00 = 1,000.00 opens the file."""
        _upload(
            seed_user,
            [(date(2026, 3, 13), "-1.00", "POS DEBIT (Kiosk)"), _MARCH_20],
            "954.00", "03/20/2026",
        )

        opening = window_opening(
            seed_user["account"].id,
            _file([_MARCH_1, _MARCH_5, _MARCH_10, _MARCH_12]),
        )

        assert opening.amount == Decimal("1000.00")
        assert opening.worked_from.balance == Decimal("954.00")

    def test_a_record_one_day_FURTHER_off_is_a_gap(self, app, db, seed_user):
        """The control for the case above: the record opens on 03-20 and the
        file ends 03-12, so 03-13..03-19 were imported by nobody."""
        _upload(seed_user, [_MARCH_20], "955.00", "03/20/2026")

        opening = window_opening(
            seed_user["account"].id,
            _file([_MARCH_1, _MARCH_5, _MARCH_10, _MARCH_12]),
        )

        assert isinstance(opening, CoverageGap)

    def test_a_line_the_file_ADDS_inside_the_recorded_days_moves_nothing(
        self, app, db, seed_user,
    ):
        """The 965.00 was worked out over the recorded lines, so the recorded
        days are walked over those: 965.00 + 15.00 = 980.00 at 03-04, less
        the file's -20.00 = 1,000.00, whatever -6.00 the bank listed on 03-08
        since.  That makes the file's own closing, 956.00, solve at 03-12."""
        listed_late = (date(2026, 3, 8), "-6.00", "POS DEBIT (Late)")
        _upload(seed_user, [_MARCH_5, _MARCH_10], "965.00", "03/10/2026")

        longer = _upload(
            seed_user,
            [_MARCH_1, _MARCH_5, listed_late, _MARCH_10, _MARCH_12],
            "956.00", "03/12/2026",
        )

        assert longer.balance.effective_on == date(2026, 3, 12)


class TestWhichBalanceDecidesWhenTwoLieInside:
    """Two recorded stretches begin inside one window, and they disagree."""

    def test_the_STRONGER_decides_over_the_later(self, app, db, seed_user):
        """03-20 states 900.00, a first import's and so confirmed by nothing;
        it would open the month on 907.00 + 38.00 = 945.00.  03-05..03-10
        PROVES its 965.00, which opens it on 1,000.00.  The weaker figure
        moves nothing (ruling **R-BAL66**), though it is the later."""
        _upload(seed_user, [_MARCH_20], "900.00", "03/20/2026")
        _upload(
            seed_user, [_MARCH_5, _MARCH_10], "965.00", "03/10/2026",
            proved_from="980.00",
        )

        opening = window_opening(
            seed_user["account"].id,
            _file([_MARCH_1, _MARCH_5, _MARCH_10, _MARCH_12, _MARCH_20]),
        )

        assert opening.amount == Decimal("1000.00")
        assert opening.worked_from.balance == Decimal("965.00")

    def test_the_LATER_decides_between_two_equally_strong(
        self, app, db, seed_user,
    ):
        """Both files prove themselves.  03-05..03-10 proves 965.00, which
        would open the month on 1,000.00; 03-20 proves 900.00 from 907.00, so
        the month opens on 907.00 + 38.00 = 945.00.  The same rule picks the
        anchor of the one run the month's import merges them into."""
        _upload(
            seed_user, [_MARCH_5, _MARCH_10], "965.00", "03/10/2026",
            proved_from="980.00",
        )
        _upload(
            seed_user, [_MARCH_20], "900.00", "03/20/2026",
            proved_from="907.00",
        )

        opening = window_opening(
            seed_user["account"].id,
            _file([_MARCH_1, _MARCH_5, _MARCH_10, _MARCH_12, _MARCH_20]),
        )

        assert opening.amount == Decimal("945.00")
        assert opening.worked_from.balance == Decimal("900.00")
