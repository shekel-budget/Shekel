"""How firmly each balance a statement stated is held, worked out from those standing.

**Derived every time it is asked, and stored nowhere** (ruling#5086, Josh
2026-12-21).  A label written at the import said what stood THEN, and a balance
goes on standing after the one it was checked against is deleted or withdrawn:
the label read *corroborated* with nothing left agreeing with it (finding#4894).
Worked out from the balances that stand, it cannot outlive its reason, and there
is no second home to keep in step.

**Three rungs** (:class:`~app.enums.StatementBalanceEvidenceEnum`), over the
balances ONE unbroken run of recorded days holds:

* its file states a balance beside every line, so it proves itself;
* another balance in the run agrees with it to the cent, and that agreement is
  a test: the other one proves itself, or at least one line lies between the two
  days (ruling#5087, Josh 2026-12-21, amending ruling#150's weakest link);
* neither.

**A line between them is what makes agreement mean anything.**  Two statements
state two figures, and the lines between them have to carry the one to the other;
a wrong figure, a missing line or an extra one breaks it by its own amount.  With
no line between, the second statement repeats the first one's figure, which is
what importing one file twice does, and an assumption must never confirm itself.
What this cannot see is one error made in both files.

Services-boundary discipline: no Flask import, no clock read and no query.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass
from decimal import Decimal

from app.enums import StatementBalanceEvidenceEnum


@dataclass(frozen=True)
class StandingFigure:
    """One standing balance of a run, as the facts its evidence turns on.

    Attributes:
        import_id: The import that placed it.  An import places at most one
            (``uq_anchor_history_statement_import``), so this names the balance.
        proves_itself: Whether its file states a balance beside every line.
        starts_from: What the account held before its first recorded line, going
            by this figure: the figure less every recorded line through its day.
            **Two balances of one run agree exactly when these are equal**,
            because the lines before the earlier day are in both.  It means
            nothing across two runs, whose gap holds lines nobody imported.
        line_days: How many recorded line days fall on or before its day.  Two
            balances have a line between them exactly when these differ.
    """

    import_id: int
    proves_itself: bool
    starts_from: Decimal
    line_days: int


def evidence_among(
    figures: "Iterable[StandingFigure]",
) -> "dict[int, StatementBalanceEvidenceEnum]":
    """Return how firmly each standing balance of ONE run is held.

    Args:
        figures: Every standing balance the run reaches.

    Returns:
        ``{import_id: evidence}``, one entry per figure.
    """
    agreeing: "dict[Decimal, list[StandingFigure]]" = defaultdict(list)
    for figure in figures:
        agreeing[figure.starts_from].append(figure)
    evidence: "dict[int, StatementBalanceEvidenceEnum]" = {}
    for group in agreeing.values():
        # Asked of the group and true of each member in it: where the group
        # stands on more than one line day, every member has another across a
        # line; and a member that does not prove itself sits beside one that does.
        confirmed = (
            any(figure.proves_itself for figure in group)
            or len({figure.line_days for figure in group}) > 1
        )
        for figure in group:
            if figure.proves_itself:
                rung = StatementBalanceEvidenceEnum.FILE_CHAIN
            elif confirmed:
                rung = StatementBalanceEvidenceEnum.CORROBORATED
            else:
                rung = StatementBalanceEvidenceEnum.UNCORROBORATED
            evidence[figure.import_id] = rung
    return evidence
