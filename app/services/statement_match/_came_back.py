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
second still says *a new envelope*, and pressed again as it stands it would make
another beside the one its press just made.  So a refused ADD is aimed again at
what its destination is now (:func:`aimed_again`), once, and everything the card
draws for it reads the answer: the option its control opens on and the rows its
list searches.

Services-boundary discipline (``CLAUDE.md`` Architecture): plain data in, plain
data out, no Flask import, no query.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from typing import TYPE_CHECKING, TypeVar

from ._opened import MatchReach

if TYPE_CHECKING:  # pragma: no cover -- annotations only
    from ._accounts import PassAccounts
    from ._batch import ReviewedBatch
    from ._creations import IncomeCreation, PurchaseCreation, TransferCreation
    from ._leftovers import CreatableLine, RecordableInflow
    from ._opened import OpenedAsk
    from ._outcome import BatchOutcome
    from ._placement import Placement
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
    """

    opened: "OpenedAsk | None" = None
    refused_adds: "tuple[PurchaseCreation | IncomeCreation, ...]" = ()
    refused_transfers: "tuple[TransferCreation, ...]" = ()
    refused_matches: "tuple[MatchSubmission, ...]" = ()
    reach: MatchReach = MatchReach.EVERY_ROW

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


def aimed_again(
    refused: "PurchaseCreation", item: "CreatableLine",
    accounts: "PassAccounts",
) -> "PurchaseCreation":
    """Return a refused ADD naming what its destination has since become.

    Args:
        refused: The ADD, as submitted.
        item: The same line as this pass offers it, with the envelopes it could
            go in and what the merchant's rule comes to for it.
        accounts: The pass's accounts, for where a new envelope goes.

    Returns:
        The same ADD with one of these for a destination:

        * the envelope of that name and category this paycheck now holds, on
          the account a new one goes on, where a new one was asked for
          (:meth:`~._creations.PurchaseDestination.is_the_envelope`, the test a
          rule's own new envelope is put to), but one paid at one amount, which
          only the owner picks;
        * what the merchant's rule comes to now, where it names the definition
          that was asked for, or, where the paycheck holds no row of it yet, the
          definition a new envelope of that name and category has become there;
        * otherwise what was submitted.  Where that is no longer on offer the
          control has no such option and opens on none.
    """
    if refused.new_envelope is not None:
        made = [
            destination for destination in item.destinations
            if destination.is_the_envelope(refused.new_envelope, accounts)
            and not destination.standing.holds_payment
        ]
        if len(made) == 1:
            return replace(
                refused, new_envelope=None,
                transaction_id=made[0].transaction_id,
            )
    placement = item.placement
    if placement is None or not _is_what_was_asked_for(
        refused, placement, accounts,
    ):
        return refused
    now = placement.creation_for(refused.line_id)
    return refused if now is None else replace(
        now, reviewed_line=refused.reviewed_line,
        separate_from=refused.separate_from,
    )


def _is_what_was_asked_for(
    refused: "PurchaseCreation", placement: "Placement",
    accounts: "PassAccounts",
) -> bool:
    """Return whether a rule now files where a refused ADD was aimed.

    Args:
        refused: The ADD, as submitted.
        placement: What the merchant's rule comes to for its line.
        accounts: The pass's accounts, for where a new envelope goes.

    Returns:
        Whether both name one definition, or the rule places the definition
        that the ADD asked for as a new envelope, by its name, its category and
        its account (:meth:`~._placement.NamedDefinition.is_the_envelope`).
    """
    if refused.template_id is not None:
        return refused.template_id == placement.definition_id
    return (
        refused.new_envelope is not None
        and placement.places
        and placement.definition.is_the_envelope(refused.new_envelope, accounts)
    )
