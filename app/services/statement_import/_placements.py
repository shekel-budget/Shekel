"""Which days each balance the import door worked out the day of rests on.

A file whose header names only the day of the export has its balance placed on a day
worked out from its lines (:mod:`._anchor`).  Such a figure rests on the unbroken stretch
of days that were imported when it was worked out, so a change to a line on one of them
withdraws it: that is what the release asks here
(:func:`~._anchor.release_anchors_from`).

**Beside the door and not in** :mod:`app.services.bank_record`, which says what the bank
held on a day whoever asks (step#7917): which sources state their balance's own day is the
adapters' answer, and only the door that reads the files asks it.

Services-boundary discipline: no Flask import, no clock read.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta

from app.models.account import AccountAnchorHistory
from app.services.bank_file_coverage import coverage_by_import, merged_runs

from ._adapters import exact_balance_day_source_ids

_ONE_DAY = timedelta(days=1)


@dataclass(frozen=True)
class Placement:
    """One figure whose day was worked out, and the days it rests on.

    **It rests on the unbroken stretch of days that were imported when it was
    worked out**, from the first of them through the day it is for
    (**ruling#4890**, amending **ruling#4869** and **ruling#4873**; Josh
    2026-12-19).  Days imported later never join it, though they may join the
    same run of :func:`covered_runs`: nothing about the figure was worked out
    over them.

    Attributes:
        level: The placed figure's row in the level relation.
        rests_from: The stretch's first day.  The day AFTER the level's own
            when no imported day ends at it, which is a figure placed on the
            day before its file's window: the balance the stretch starts from,
            resting on no line of it.
    """

    level: AccountAnchorHistory
    rests_from: date

    def rests_on(self, day: date) -> bool:
        """Return whether the figure was worked out over *day*.

        Args:
            day: The day asked about.

        Returns:
            ``True`` from :attr:`rests_from` through the day the figure is
            the balance for, both included.
        """
        return self.rests_from <= day <= self.level.observed_on


def placements_of(
    account_id: int, levels: "list[AccountAnchorHistory]",
) -> "list[Placement]":
    """Return each WORKED-OUT one of *levels* with the days it was worked out over.

    **A level whose file states its balance's own day is absent**
    (:mod:`._stated_day`, **ruling#5117**): it was worked out from no line, so it
    rests on none and no change of lines can undercut it.  It was withdrawn like
    the rest until then, and deleting one of two statements that agreed took the
    other's balance with it.

    The stretch is read off what the imports up to and including the one that
    placed the level cover, in the order they ran
    (:func:`coverage_by_import`): the record as it stood when the
    figure was worked out.  **A day one of them has stopped covering since**
    (**ruling#5438**) is read as uncovered here too.  For a placement worked out
    after the removal that is the record as it stood, so a line re-imported
    onto the day does not undercut it; for one standing from before, it
    changes nothing, since the removal withdrew every placement resting on
    the day.

    **An import deleted since is not among them**, so a placement worked out
    over days that only a deleted import covered reads as resting from the
    first day a surviving one does.  Where a line on those days went with
    that import, the delete withdrew the placement then; this is the case
    where none did, because other imports had shown each of them.

    Args:
        account_id: The account the levels are on.
        levels: Bank levels of that account, each naming the import that
            placed it.

    Returns:
        One :class:`Placement` per worked-out level, in *levels*' order.  One
        query however many are asked about, and none for an empty list.
    """
    if not levels:
        return []
    acts = coverage_by_import(account_id)
    exact = exact_balance_day_source_ids()
    through = {
        act.import_id: count
        for count, act in enumerate(acts, start=1)
        if act.source_id not in exact
    }
    placements = []
    for level in levels:
        if level.statement_import_id not in through:
            continue
        # The run holding the level's own day, at most one since runs are
        # disjoint.  None holds a level on the day before its file's window
        # when no import covered that day, and the stretch ending at it is
        # then empty: it starts the day after.
        day = level.observed_on
        placements.append(Placement(level=level, rests_from=next(
            (
                first
                for first, last in merged_runs(
                    piece
                    for act in acts[:through[level.statement_import_id]]
                    for piece in act.pieces
                )
                if first <= day <= last
            ),
            day + _ONE_DAY,
        )))
    return placements
