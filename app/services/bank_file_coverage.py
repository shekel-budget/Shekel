"""What an account's imported bank files say of a day: that they cover it, and all it held.

step#1241, **ruling#5438**.  An import's window says every line the bank posted
on each of its days is recorded (ruling **R-BAL71**), and that is what lets the
bank's balance be walked across a day (:func:`covered_runs`).  A line removed
on its own (:func:`~app.services.statement_import.remove_line`) leaves every
import that showed it standing, so each of them stops covering the line's day
(:func:`withdraw_coverage`, :class:`~app.models.coverage_withdrawal
.CoverageWithdrawal`): otherwise its window would go on saying the day is fully
described without the line, and a balance placed before the day would be walked
across it to a figure the bank never stated.

**ONE reading of an import's coverage** (:func:`coverage_by_import`), for both
readers of the one window merge (:func:`merged_runs`): the runs the bank's
balance is walked over (:func:`covered_runs`), and the stretch each placed
balance was worked out over (:func:`~app.services.statement_import._placements
.placements_of`); and for whether a file has covered a day since a balance was typed
for it (:func:`answered_through`), and whether everything spent in a stretch of days has been
shown (:func:`spending_shown`).  A reader taking the declared window instead would be a
second spelling of coverage, and would walk across a removed line's day.

**A module of its own, outside** :mod:`app.services.statement_import` (step#1247):
the interest a card charges at a close gives way to a file that shows none
(:func:`charges_shown`), and that is read inside the balance seam, which the
import package itself imports.  It reads models and the one reader of money that
moved (:mod:`app.services.money_moved`), which stands below the balance seam too, so
both sides reach the one reading.

Services-boundary discipline (``CLAUDE.md`` Architecture): plain data in, plain
data out, no Flask import, no clock read.  :func:`withdraw_coverage` INSERTS and
does NOT commit -- the caller owns the unit of work.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from itertools import groupby

from sqlalchemy.dialects.postgresql import insert as pg_insert

from app.extensions import db
from app.models.coverage_withdrawal import CoverageWithdrawal
from app.models.statement_import import BankStatementLine, StatementImport
from app.services.money_moved import lines_explaining_money_on
from app.utils.money import ZERO

_ONE_DAY = timedelta(days=1)

#: The most days from the day money was spent to the day the bank posted it, over every line
#: that states both (``docs/design/envelopes.md`` section 6, measured 2026-12-31: three bought
#: on Dec 23 posted on Dec 28).
LONGEST_TO_POST = timedelta(days=5)


@dataclass(frozen=True)
class ImportCoverage:
    """The days one import covers, as the record stands.

    Attributes:
        import_id: The import.
        source_id: The adapter that read its file, which says whether its
            balance's day is stated or worked out (:mod:`._stated_day`).
        imported_at: The moment it was imported.
        pieces: Its declared window less every day it stopped covering, as
            ``(first, last)`` stretches, ascending and never adjacent.  The
            whole window, as one stretch, for an import that stopped covering
            no day; empty for one that stopped covering every day of it.
    """

    import_id: int
    source_id: int
    imported_at: datetime
    pieces: "tuple[tuple[date, date], ...]"

    def covers(self, day: date) -> bool:
        """Return whether the import covers *day*."""
        return any(first <= day <= last for first, last in self.pieces)


def _window_less(
    start: date, end: date, uncovered: "list[date]",
) -> "tuple[tuple[date, date], ...]":
    """Return the days *start* through *end* that are not *uncovered*, as stretches.

    Args:
        start: The window's first day.
        end: Its last.
        uncovered: The days it no longer covers, ascending.  Each lies inside
            the window (:class:`~app.models.coverage_withdrawal
            .CoverageWithdrawal`); a day outside it removes nothing, which is
            what the set difference means rather than a case handled.

    Returns:
        The stretches, ascending; two are separated by at least one uncovered
        day.
    """
    pieces: "list[tuple[date, date]]" = []
    first = start
    for day in uncovered:
        if first <= day <= end:
            if first < day:
                pieces.append((first, day - _ONE_DAY))
            first = day + _ONE_DAY
    if first <= end:
        pieces.append((first, end))
    return tuple(pieces)


def coverage_by_import(account_id: int) -> "list[ImportCoverage]":
    """Return the days each of *account_id*'s imports covers, in the order they ran.

    Args:
        account_id: The account whose imports to read.

    Returns:
        One :class:`ImportCoverage` per import, ordered by
        :meth:`~app.models.statement_import.StatementImport.act_order`, oldest
        first: the order
        :func:`~app.services.statement_import._placements.placements_of` reads
        the record as it stood at each placement in.  Empty for an account with no import.

    ONE statement: the imports, each joined to the days it stopped covering.
    """
    rows = (
        db.session.query(
            StatementImport.id, StatementImport.source_id,
            StatementImport.created_at,
            StatementImport.declared_start, StatementImport.declared_end,
            CoverageWithdrawal.uncovered_on,
        )
        .outerjoin(CoverageWithdrawal, CoverageWithdrawal.of_its_import())
        .filter(StatementImport.account_id == account_id)
        .order_by(
            *StatementImport.act_order(), CoverageWithdrawal.uncovered_on,
        )
        .all()
    )
    return [
        ImportCoverage(
            import_id=import_id,
            source_id=source_id,
            imported_at=imported_at,
            pieces=_window_less(
                start, end,
                # The outer join's one NULL row is an import with no
                # withdrawal.
                [
                    row.uncovered_on for row in group
                    if row.uncovered_on is not None
                ],
            ),
        )
        for (import_id, source_id, imported_at, start, end), group in groupby(
            rows, key=lambda row: tuple(row[:5]),
        )
    ]


def answered_through(account_id: int, day: date, moment: datetime) -> date | None:
    """Return the last day the files cover, once one imported after *moment* covers *day*.

    What a balance typed for checking is no longer asked about (ruling#5020): the bank's
    own lines for the day have landed since, and they are what the records are compared
    with now.  Typed Dec 17 for that day, and a file covering Dec 1 to Dec 18 imported on
    Dec 21: from then on the file says what the day held, and the bank has been read
    through Dec 18.  One already imported when the balance was typed does not count,
    since a balance typed after a file is the owner asking again.

    Args:
        account_id: The account.
        day: The day.
        moment: The moment, aware.

    Returns:
        The last day any of its files covers, or ``None`` while no file imported since
        covers *day*.
    """
    coverages = coverage_by_import(account_id)
    if not any(
        coverage.imported_at > moment and coverage.covers(day)
        for coverage in coverages
    ):
        return None
    return max(last for coverage in coverages for _, last in coverage.pieces)


def withdraw_coverage(
    account_id: int, import_ids: "Iterable[int]", day: date,
) -> None:
    """Record that each of *import_ids* no longer covers *day*.

    What a line removed on its own does to the imports that showed it
    (:func:`~app.services.statement_import.remove_line`, **ruling#5438**): each stands, and
    stops counting as covering the line's day until a file covering it is
    imported.

    **Idempotent at the database** (``ON CONFLICT DO NOTHING`` against
    ``uq_coverage_withdrawals_import_day``): removing a second line one import
    showed on the same day finds that import already withdrawn there, and
    writes nothing for it.

    Args:
        account_id: The account the imports are on.
        import_ids: The imports that showed the removed line.  Empty writes
            nothing and issues no statement.
        day: The line's day.
    """
    wanted = sorted(set(import_ids))
    if not wanted:
        return
    db.session.execute(
        pg_insert(CoverageWithdrawal)
        .values([
            {"account_id": account_id, "import_id": import_id,
             "uncovered_on": day}
            for import_id in wanted
        ])
        .on_conflict_do_nothing(
            index_elements=[
                CoverageWithdrawal.import_id, CoverageWithdrawal.uncovered_on,
            ],
        )
    )


def covered_runs(account_id: int) -> "list[tuple[date, date]]":
    """Return the days this account's imports cover, merged into contiguous runs.

    Args:
        account_id: The account whose imports to read.

    Returns:
        ``[(first_day, last_day), ...]`` ascending and disjoint, with
        overlapping or ADJACENT stretches merged into one run.  Two runs in the
        list are therefore separated by at least one day no import covers.

    **What an import covers is its declared window, less each day it stopped
    covering** (:func:`coverage_by_import`, **ruling#5438**): a
    line removed on its own takes its day out of every window that showed it,
    until a file whose window holds that day is imported.  Without that, the
    windows went on saying the day was fully described without the line, and a
    balance placed before the day was walked across it (the adversarial
    review's H1: 29.19 on 03-06 where the bank said 19.19).

    **Adjacent counts as contiguous** -- a window ending on the 4th and one
    starting on the 5th leave no day unimported between them -- which is what
    makes a run's interior a stretch the recorded lines fully describe.

    **Coverage is the window each import DECLARES, for as long as the import
    exists** (ruling **R-BAL71**, amending **R-BAL53**; plan step
    ``bank_import:X-f6b-1``): a CSV declares its first..last line day, and a
    source that states its own range declares that, so a quiet day inside it
    is covered and a file showing no line still covers its range.  **No
    import is excluded for owning no line**, and the gate that excluded one
    was scaffolding around a defect the sighting relation removed.  An
    adversarial review reproduced that defect end to end on 2026-08-24: a
    re-import of an identical file recorded zero fresh lines while keeping
    the full span, deleting the import that owned the lines took them and
    left the re-import's span claiming 28 unimported days, and the walk
    reported ``$1,000.00`` where the truth was ``$850.00``.  Under the
    sighting relation the re-import SIGHTED those lines, so deleting the
    first import removes nothing they rested on: an import's deletion takes
    only the lines no other import sighted.  What a surviving window claims
    is therefore ITS OWN evidence -- the lines it sighted, and the quiet days
    it declared -- never a line only the deleted import showed; where the
    survivor did not sight a line the deleted import alone held inside its
    window (a same-source disappearance, or a second source that missed
    it), the window stands on what the survivor said, which is what a
    declared window means.
    """
    return runs_of(coverage_by_import(account_id))


def runs_of(files: "Iterable[ImportCoverage]") -> "list[tuple[date, date]]":
    """Return the days *files* cover together, as :func:`covered_runs` merges them.

    For a reader that has asked what each file covers already, and would read it twice
    (:func:`~app.services.bank_record.bank_record`).

    Args:
        files: What each import covers (:func:`coverage_by_import`).

    Returns:
        The runs, ascending and disjoint.
    """
    return merged_runs(piece for file in files for piece in file.pieces)


def merged_runs(
    windows: "Iterable[tuple[date, date]]",
) -> "list[tuple[date, date]]":
    """Return *windows* merged into contiguous runs, ascending and disjoint.

    THE merge rule, for the two readers that differ in WHICH imports they
    hold: :func:`covered_runs`, every import's as the record stands, and
    :func:`~app.services.statement_import._placements.placements_of`, those that
    stood when one figure was placed.  Both hand it what each import covers
    now (:func:`coverage_by_import`), never its declared window.

    Args:
        windows: ``(first day, last day)`` pairs, in any order.

    Returns:
        The runs; overlapping and ADJACENT windows are one.
    """
    runs: "list[tuple[date, date]]" = []
    for start, end in sorted(windows):
        if runs and start <= runs[-1][1] + _ONE_DAY:
            runs[-1] = (runs[-1][0], max(runs[-1][1], end))
        else:
            runs.append((start, end))
    return runs


@dataclass(frozen=True)
class ChargesShown:
    """What an account's files say was charged to it: the days covered, and what is not recorded.

    Attributes:
        covered: The days its files cover together (:func:`covered_runs`).
        not_recorded_on: The days holding a line of money out that explains
            nothing recorded (``money_moved.lines_explaining_money_on``): one
            still to be explained, or one skipped, which says only that the
            owner did not say what it was.
    """

    covered: "list[tuple[date, date]]"
    not_recorded_on: "frozenset[date]"

    def all_recorded(self, first: date, last: date) -> bool:
        """Return whether every charge the bank made from *first* to *last* is recorded.

        Args:
            first: The first day.
            last: The last, on or after it.

        Returns:
            Whether the files cover every one of the days, and every line of
            money out on them is matched to a record.
        """
        return any(
            start <= first and last <= end for start, end in self.covered
        ) and not any(first <= day <= last for day in self.not_recorded_on)


def charges_shown(account_id: int) -> ChargesShown:
    """Return what *account_id*'s files say was charged to it.

    What a card's close is asked against (step#1247's Decisions): where every
    charge the bank made around it is recorded and none of them is interest,
    the bank charged none.

    Args:
        account_id: The account whose imports to read.

    Returns:
        The :class:`ChargesShown`.  Two statements.
    """
    lines = (
        db.session.query(BankStatementLine.posted_on)
        .filter(
            BankStatementLine.account_id == account_id,
            BankStatementLine.amount < ZERO,
            ~lines_explaining_money_on(account_id),
        )
        .distinct()
        .all()
    )
    return ChargesShown(
        covered=covered_runs(account_id),
        not_recorded_on=frozenset(day for (day,) in lines),
    )


@dataclass(frozen=True)
class SpendingShown:
    """What the files of several accounts show together of the days money was spent on.

    Attributes:
        covered: The days each account's files cover (:func:`covered_runs`), for the accounts
            that have one at all.
    """

    covered: "tuple[tuple[tuple[date, date], ...], ...]"

    def all_of(self, first: date, last: date) -> bool:
        """Return whether the files hold everything spent from *first* to *last*.

        Each account's cover every one of those days **and the 5 after**, since money spent on
        the last day can post that much later.  A day before an account's first covered one is
        not waited for: its files began later, and nothing will ever show it.

        Worked, for files of checking from Mar 1 on and a paycheck of Mar 5 to Mar 18: files
        through Mar 18 answer no, and through Mar 23 yes.

        Args:
            first: The first day.
            last: The last, on or after it.

        Returns:
            Whether nothing spent on them is still to be shown.  ``True`` where no account has
            a file: nothing is waited for.
        """
        through = last + LONGEST_TO_POST
        return all(
            runs[0][0] > through or any(
                start <= max(first, runs[0][0]) and through <= end for start, end in runs
            )
            for runs in self.covered
        )


def spending_shown(account_ids: "Iterable[int]") -> SpendingShown:
    """Return what the files of *account_ids* show of the days money was spent on.

    **THE one answer to "has the bank shown all of this paycheck's spending"** (step#7650): what
    an average counts a paycheck by, and what step#6535 lets a hold go by.

    Args:
        account_ids: The accounts the spending can be on.  One with no file is not waited for.

    Returns:
        The :class:`SpendingShown`.  One statement for each account.
    """
    return SpendingShown(tuple(
        tuple(runs) for account_id in account_ids if (runs := covered_runs(account_id))
    ))


__all__ = [
    "LONGEST_TO_POST",
    "ChargesShown",
    "ImportCoverage",
    "SpendingShown",
    "answered_through",
    "charges_shown",
    "coverage_by_import",
    "covered_runs",
    "merged_runs",
    "runs_of",
    "spending_shown",
    "withdraw_coverage",
]
