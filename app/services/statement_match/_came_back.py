"""An act that was refused, drawn again as the owner left it.

Card step#4856, under ruling **bank_import:R-BI3**: a form that answers a press
gives back what was submitted wherever it is still on offer.  An ADD is refused
where the books may already hold the line, and the owner then has rows to look
at and the same envelope to file it in, so the card comes back open on ADD with
that envelope picked and those rows listed (:func:`~._cards.creatable_card`).

**A TRANSFER comes back too** (task#5524 of step#5047): open on TRANSFER, the
account its owner picked chosen, and what that account asks drawn under it,
answered as they left it.  What it asks reads a loan's record, so the page
asks it (:func:`~._transfer.transfers_came_back`) and the cards are handed
the answer.

**A MATCH comes back where it waits for something only its owner can say**: one
press records many cards, so one that did not say whether a card's balance
already had a payment (ruling#6760), or what to do with a difference
(task#7669), is refused alone, and its card is drawn open on MATCH with its
ticks, what was said, and what is still asked (:mod:`._opened_panes`).

**What was submitted can have become something else by the time it is drawn.**
Two lines filed under one new envelope reach one envelope: the first makes it
and the second joins it.  Where the first lands and the second is refused, the
second still says *a new envelope*, so its card is drawn from what that is now
(:meth:`~._reads.ReviewSet.aimed`, which the ADD door asks too): the option its
control opens on and the rows its list searches.

Services-boundary discipline (``CLAUDE.md`` Architecture): plain data in, plain
data out, no Flask import, no query.
"""

from __future__ import annotations

from dataclasses import dataclass
from types import MappingProxyType
from typing import TYPE_CHECKING, TypeVar

from ._opened import MatchReach

if TYPE_CHECKING:  # pragma: no cover -- annotations only
    from collections.abc import Mapping

    from ._batch import ReviewedBatch
    from ._creations import IncomeCreation, PurchaseCreation, TransferCreation
    from ._leftovers import CreatableLine, RecordableInflow
    from ._opened import OpenedAsk
    from ._outcome import BatchOutcome
    from ._submission import MatchSubmission

#: One door's submitted act: each names the one bank line it is about.
_Act = TypeVar("_Act", "PurchaseCreation", "IncomeCreation", "TransferCreation")


@dataclass(frozen=True)
class FormEcho:
    """What a request's form holds for the cards the page is about to draw.

    Attributes:
        opened: The one card whose MATCH pane is drawn in the document, and
            what was submitted for it (:class:`~._opened.OpenedAsk`), or
            ``None``.
        refused_adds: Every ADD this request submitted that was refused
            (:func:`refused_adds`).  Empty for a request that pressed nothing.
        refused_transfers: Every TRANSFER it submitted that was refused
            (:func:`refused_transfers`), likewise.
        refused_matches: Every MATCH it submitted that was refused
            (:func:`refused_matches`), likewise.
        reach: How far a MATCH pane drawn again looks for rows: every row where
            the page runs no script, whose list nothing can widen, and otherwise
            the line's pay period, which the pane's own search widens.
        reasons: Why each line the request pressed was refused, by its id
            (:func:`refusal_reasons`), which its own line says.
    """

    opened: "OpenedAsk | None" = None
    refused_adds: "tuple[PurchaseCreation | IncomeCreation, ...]" = ()
    refused_transfers: "tuple[TransferCreation, ...]" = ()
    refused_matches: "tuple[MatchSubmission, ...]" = ()
    reach: MatchReach = MatchReach.EVERY_ROW
    reasons: "Mapping[int, str]" = MappingProxyType({})

    def asked_to_open(self, line_id: int) -> bool:
        """Return whether the page was asked to draw this line open."""
        return self.opened is not None and self.opened.line_id == line_id

    def refused_for(
        self, kind: type, item: "CreatableLine | RecordableInflow",
    ) -> "PurchaseCreation | IncomeCreation | None":
        """Return the refused ADD one line's card is drawn again from.

        Only where the line still has that ADD to go back to.  A press can be
        refused because the line has since become something else: its paycheck
        is gone and nothing may add it, or its merchant was answered for and a
        deposit is a refund now.  Its card is then drawn as a fresh page draws
        it, and the receipt says why the press did nothing.

        Args:
            kind: What the card's own ADD submits, :class:`~._creations
                .PurchaseCreation` or :class:`~._creations.IncomeCreation`.
            item: The line as this pass offers it.

        Returns:
            The ADD as submitted, or ``None``.
        """
        if item.withheld is not None:
            return None
        return next(
            (
                add for add in self.refused_adds
                if add.line_id == item.line.line_id and isinstance(add, kind)
            ),
            None,
        )


def refusal_reasons(outcome: "BatchOutcome") -> "dict[int, str]":
    """Return why each line of one pass was refused, in the doors' own words.

    Args:
        outcome: What the pass did.

    Returns:
        ``{bank line id: the reason}``, one for each line of each act refused.
    """
    return {
        line_id: item.reason for item in outcome.refused for line_id in item.line_ids
    }


def refused_adds(
    batch: "ReviewedBatch", outcome: "BatchOutcome",
) -> "tuple[PurchaseCreation | IncomeCreation, ...]":
    """Return the ADDs one pass submitted and refused, as they were submitted.

    Args:
        batch: The pass.
        outcome: What it did.

    Returns:
        Them, in the order the doors ran.
    """
    return _refused_of(batch.creations + batch.incomes, outcome)


def refused_transfers(
    batch: "ReviewedBatch", outcome: "BatchOutcome",
) -> "tuple[TransferCreation, ...]":
    """Return the TRANSFERs one pass submitted and refused, as they were submitted.

    Args:
        batch: The pass.
        outcome: What it did.

    Returns:
        Them, in the order the door ran.
    """
    return _refused_of(batch.transfers, outcome)


def refused_matches(
    batch: "ReviewedBatch", outcome: "BatchOutcome",
) -> "tuple[MatchSubmission, ...]":
    """Return every MATCH one pass submitted and refused, as it was submitted.

    Args:
        batch: The pass.
        outcome: What it did.

    Returns:
        Them, in the order the door ran.
    """
    refused = {item.line_ids for item in outcome.refused}
    return tuple(
        match for match in batch.matches
        if tuple(sorted(match.line_ids)) in refused
    )


def _refused_of(
    acts: "tuple[_Act, ...]", outcome: "BatchOutcome",
) -> "tuple[_Act, ...]":
    """Return those of *acts* the pass refused, each naming one bank line.

    Args:
        acts: One door's submitted acts.
        outcome: What the pass did, whose refusals name their lines
            (:attr:`~._outcome.RefusedItem.line_ids`).

    Returns:
        The refused ones, in submitted order.
    """
    refused = {
        line_id for item in outcome.refused for line_id in item.line_ids
    }
    return tuple(act for act in acts if act.line_id in refused)
