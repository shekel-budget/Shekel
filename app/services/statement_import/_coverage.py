"""Which days each import covers: its declared window, less the days it stopped covering.

step#1241, **ruling#5438**.  An import's window says every line the bank posted
on each of its days is recorded (ruling **R-BAL71**), and that is what lets the
bank's balance be walked across a day (:func:`~._balance.covered_runs`).  A
line removed on its own (:func:`~._line_removal.remove_line`) leaves every
import that showed it standing, so each of them stops covering the line's day
(:func:`withdraw_coverage`, :class:`~app.models.coverage_withdrawal
.CoverageWithdrawal`): otherwise its window would go on saying the day is fully
described without the line, and a balance placed before the day would be walked
across it to a figure the bank never stated.

**ONE reading of an import's coverage** (:func:`coverage_by_import`), for both
readers of the one window merge (:func:`~._balance._merged_runs`): the runs the
bank's balance is walked over (:func:`~._balance.covered_runs`), and the
stretch each placed balance was worked out over (:func:`~._balance
.placements_of`).  A reader taking the declared window instead would be a
second spelling of coverage, and would walk across a removed line's day.

Services-boundary discipline (``CLAUDE.md`` Architecture): plain data in, plain
data out, no Flask import, no clock read.  :func:`withdraw_coverage` INSERTS and
does NOT commit -- the caller owns the unit of work.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date, timedelta
from itertools import groupby

from sqlalchemy.dialects.postgresql import insert as pg_insert

from app.extensions import db
from app.models.coverage_withdrawal import CoverageWithdrawal
from app.models.statement_import import StatementImport

_ONE_DAY = timedelta(days=1)


@dataclass(frozen=True)
class ImportCoverage:
    """The days one import covers, as the record stands.

    Attributes:
        import_id: The import.
        source_id: The adapter that read its file, which says whether its
            balance's day is stated or worked out (:mod:`._stated_day`).
        pieces: Its declared window less every day it stopped covering, as
            ``(first, last)`` stretches, ascending and never adjacent.  The
            whole window, as one stretch, for an import that stopped covering
            no day; empty for one that stopped covering every day of it.
    """

    import_id: int
    source_id: int
    pieces: "tuple[tuple[date, date], ...]"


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
        first: the order :func:`~._balance.placements_of` reads the record as
        it stood at each placement in.  Empty for an account with no import.

    ONE statement: the imports, each joined to the days it stopped covering.
    """
    rows = (
        db.session.query(
            StatementImport.id, StatementImport.source_id,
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
        for (import_id, source_id, start, end), group in groupby(
            rows, key=lambda row: tuple(row[:4]),
        )
    ]


def withdraw_coverage(
    account_id: int, import_ids: "Iterable[int]", day: date,
) -> None:
    """Record that each of *import_ids* no longer covers *day*.

    What a line removed on its own does to the imports that showed it
    (:func:`~._line_removal.remove_line`, **ruling#5438**): each stands, and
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
