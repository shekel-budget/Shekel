"""The bank lines the Reconcile page asks about, each in the list it belongs to.

step#7759.  Four lists, in the order the page draws them:

* **Are these right?**  A suggested match that changes nothing its owner gave.  One Yes covers
  them all (:attr:`Standing.TOGETHER`).
* **Check each of these**.  A match with a Yes of its own, because it changes something he gave,
  asks a question first or was refused at the last press; a line that is exactly the rest of a
  paid bill (step#8039); and one of his store rules has a place for (:attr:`Standing.ALONE`).
* **What was this?**  A line nothing answers for (:attr:`Standing.UNANSWERED`).
* **Paid to another account of yours**.  A payment the bank says went to another account he
  holds, with no transfer to match (:attr:`Standing.PAYS_ANOTHER`).  It is never counted as
  needing him, which is what the grid's badge counts too
  (:func:`~._undisposed.inbox_partition`).

**A line that came back is drawn as he left it** (:class:`~._came_back.FormEcho`): in its own
list, its choices open, with the reason and what he had picked.

Services-boundary discipline (``CLAUDE.md`` Architecture): reads only, plain data in, frozen
values out, no Flask import.
"""

from __future__ import annotations

import enum
from dataclasses import dataclass
from typing import TYPE_CHECKING

from ._came_back import FormEcho
from ._choices import Choices, Refused, choices_for, left_in
from ._creations import (
    RECORD_AS_INCOME,
    BillCharge,
    IncomeCreation,
    PurchaseCreation,
)
from ._leftovers import CreatableLine, RecordableInflow
from ._same_name import asked_again
from ._short_bills import ShortBills, short_bills
from ._suggested import SuggestedMatch, suggested_matches
from ._transfer import transfers_came_back
from ._words import Words, by_your_rule, rest_of

if TYPE_CHECKING:  # pragma: no cover -- annotations only
    from collections.abc import Collection, Mapping
    from decimal import Decimal

    from ._bills import TakenBill
    from ._choices import Leftover
    from ._creations import NewEnvelope
    from ._offers import BankLine
    from ._reads import ReviewSet
    from ._scope import ReviewScope
    from ._subjects import CandidateRow
    from ._transfer_ends import CameBackTransfer


class Standing(enum.Enum):
    """Which of the page's lists a waiting line is in."""

    TOGETHER = "together"
    ALONE = "alone"
    UNANSWERED = "unanswered"
    PAYS_ANOTHER = "pays_another"


@dataclass(frozen=True)
class SuggestedAdd:
    """What one line is suggested to be added as, where no item of his is its match.

    Attributes:
        says: What a Yes does with it.
        destination: What a Yes sends as where it goes, which the page's form is read for.
        makes: The envelope a Yes makes, where his store's rule asks for one the paycheck has
            not; else ``None``.
        bill_id: The paid bill a Yes adds it to, which any other answer says it is no part
            of; else ``None``.
    """

    says: Words
    destination: str
    makes: "NewEnvelope | None" = None
    bill_id: "int | None" = None


@dataclass(frozen=True)
class WaitingLine:
    """One bank line with no answer yet, as the page draws it.

    Attributes:
        line: The bank line.
        standing: Which list it is in.
        suggested: The match the app suggests for it, or ``None``.
        suggested_add: What it is suggested to be added as: the rest of a paid bill, or what
            his store's rule has a place for, where nothing holds that back; else ``None``.
            Never beside *suggested*.
        choices: What else it may be answered with.
        refusal: Why the last press recorded nothing for it, or ``None``.
        is_open: Whether its choices are drawn open: a line nothing answers for, one whose
            match asks him something first, one that came back, and the one the page was asked
            to open.
    """

    line: "BankLine"
    standing: Standing
    suggested: "SuggestedMatch | None"
    suggested_add: "SuggestedAdd | None"
    choices: Choices
    refusal: "str | None"
    is_open: bool

    @property
    def order(self) -> str:
        """Return where the line stands in its list: the greatest first, so the newest bank day.

        The page carries it, so a line put back in a list there lands where a page drawn
        afresh has it.
        """
        return f"{self.line.posted_on.isoformat()}-{self.line.line_id:010d}"

    @property
    def turned_down(self) -> "tuple[CandidateRow, ...]":
        """Return the items any answer but a Yes says this line is not: its suggested match's."""
        return () if self.suggested is None else self.suggested.proposal.rows

    @property
    def no_part_of(self) -> "tuple[int, ...]":
        """Return the paid bills any answer but a Yes says this line is no part of.

        The one it is suggested as the rest of, and on a line that came back the ones its owner
        had said so of already, so that nothing is asked twice (:mod:`._same_name`).
        """
        said = set()
        if self.suggested_add is not None and self.suggested_add.bill_id is not None:
            said.add(self.suggested_add.bill_id)
        adding = self.choices.adding
        if adding is not None and isinstance(adding.tab.refused, PurchaseCreation):
            said |= adding.tab.refused.no_part_of
        return tuple(sorted(said))


@dataclass(frozen=True)
class Waiting:
    """Every waiting line one page draws, each list newest bank day first.

    Attributes:
        lines: The lines, in all four lists.
    """

    lines: "tuple[WaitingLine, ...]"

    def standing(self, standing: Standing) -> "tuple[WaitingLine, ...]":
        """Return the lines of one list."""
        return tuple(line for line in self.lines if line.standing is standing)

    @property
    def together(self) -> "tuple[WaitingLine, ...]":
        """Return the matches one Yes covers."""
        return self.standing(Standing.TOGETHER)

    @property
    def alone(self) -> "tuple[WaitingLine, ...]":
        """Return the lines that each have a Yes of their own."""
        return self.standing(Standing.ALONE)

    @property
    def unanswered(self) -> "tuple[WaitingLine, ...]":
        """Return the lines nothing answers for."""
        return self.standing(Standing.UNANSWERED)

    @property
    def pays_another(self) -> "tuple[WaitingLine, ...]":
        """Return the payments to another account of his that no transfer accounts for."""
        return self.standing(Standing.PAYS_ANOTHER)

    @property
    def line_ids(self) -> "frozenset[int]":
        """Return the bank line ids of every line held."""
        return frozenset(line.line.line_id for line in self.lines)

    @property
    def count(self) -> int:
        """Return how many lines need him: every one but the payments to another account."""
        return len(self.lines) - len(self.pays_another)


@dataclass(frozen=True)
class _ReadOnce:
    """What every line one page draws is worked out from, read once for them all.

    Attributes:
        review: The pass's review.
        echo: What the last press submitted.
        matches: The match suggested for each line, by the line's id.
        transfers: The refused TRANSFERs, each as it is drawn again, by its line's id.
        left: What is left in each open envelope (:func:`~._choices.left_in`).
        bills: The paid bills the lines could be more of.
        asked: The paid bills each refused ADD is asked about, by its line's id
            (:func:`~._same_name.asked_again`).
    """

    review: "ReviewSet"
    echo: FormEcho
    matches: "Mapping[int, SuggestedMatch]"
    transfers: "Mapping[int, CameBackTransfer]"
    left: "Mapping[int, Decimal | None]"
    bills: ShortBills
    asked: "Mapping[int, tuple[TakenBill, ...]]"


def waiting_lines(
    scope: "ReviewScope", review: "ReviewSet", echo: FormEcho = FormEcho(),
    only: "Collection[int] | None" = None,
) -> Waiting:
    """Return the lines with no answer yet, each in its list.

    Args:
        scope: The pass.
        review: Its review.
        echo: What the last press submitted and the doors refused, and the line the page was
            asked to open.
        only: The bank lines to answer for, or ``None`` for every one.  What a press's own
            answer asks, which draws the lines it pressed and no others.

    Returns:
        The :class:`Waiting` lines.
    """
    items = [
        item for item in _items(review)
        if only is None or item.line.line_id in only
    ]
    shown = {item.line.line_id for item in items}
    page = _ReadOnce(
        review=review,
        echo=echo,
        matches=suggested_matches(
            scope, [one for one in review.proposals if one.line.line_id in shown],
        ),
        transfers=transfers_came_back(scope, review, echo.refused_transfers),
        left=left_in(scope, items),
        bills=short_bills(scope, review),
        asked=asked_again(scope, review, echo.refused_adds),
    )
    lines = [_waiting_line(item, page) for item in items]
    return Waiting(lines=tuple(sorted(lines, key=lambda one: one.order, reverse=True)))


def _waiting_line(item: "Leftover", page: _ReadOnce) -> WaitingLine:
    """Return one waiting line in its list.

    Args:
        item: The line, as no item explains it.
        page: What the page read for every line.

    Returns:
        The :class:`WaitingLine`.
    """
    line_id = item.line.line_id
    suggested = page.matches.get(line_id)
    rest = _rest_of_a_bill(item, page)
    choices = choices_for(
        page.review, item, page.left,
        Refused(
            add=_refused_add(page.echo, item), transfer=page.transfers.get(line_id),
            # The Yes and No over a bill's rest ask about that bill already.
            asked=tuple(bill for bill in page.asked.get(line_id, ()) if bill != rest),
        ),
        # The bill he is asked about is no second choice once he has said No to it.
        tuple(bill for bill in page.bills.for_line(line_id) if bill != rest),
    )
    suggested_add = None
    if rest is not None:
        suggested_add = SuggestedAdd(
            says=rest_of(rest), destination=rest.select_value, bill_id=rest.transaction_id,
        )
    elif suggested is None:
        suggested_add = _by_rule(item, choices)
    refusal = page.echo.reasons.get(line_id)
    if suggested is not None and suggested.shares_the_yes and refusal is None:
        standing = Standing.TOGETHER
    elif suggested is not None or suggested_add is not None:
        standing = Standing.ALONE
    elif choices.pays_another:
        standing = Standing.PAYS_ANOTHER
    else:
        standing = Standing.UNANSWERED
    return WaitingLine(
        line=item.line, standing=standing, suggested=suggested,
        suggested_add=suggested_add, choices=choices, refusal=refusal,
        is_open=refusal is not None or page.echo.asked_to_open(line_id)
        or (suggested is not None and suggested.asks)
        or standing in (Standing.UNANSWERED, Standing.PAYS_ANOTHER),
    )


def _items(review: "ReviewSet") -> "tuple[Leftover, ...]":
    """Return every waiting line, each as the review holds one no item explains.

    A line with a suggested match is held so too, for once its owner says No to the match
    (:attr:`~._reads.ReviewSet.if_turned_down`).
    """
    declined = review.if_turned_down
    return (
        *review.creatable, *review.recordable_inflows, *review.add_shut, *review.parked,
        *declined.creatable, *declined.recordable_inflows,
        *declined.add_shut, *declined.parked,
    )


def _refused_add(
    echo: FormEcho, item: "Leftover",
) -> "PurchaseCreation | BillCharge | IncomeCreation | None":
    """Return the ADD the last press refused for one line, if it may still be added."""
    if isinstance(item, CreatableLine):
        return echo.refused_for((PurchaseCreation, BillCharge), item)
    if isinstance(item, RecordableInflow):
        return echo.refused_for((IncomeCreation,), item)
    return None


def _rest_of_a_bill(item: "Leftover", page: _ReadOnce) -> "TakenBill | None":
    """Return the paid bill one line is suggested as the rest of, or ``None`` (step#8039).

    Args:
        item: The line.
        page: What the page read for every line.

    Returns:
        The bill the line is exactly the rest of, held back as a store's rule is
        (:func:`_by_rule`): where an item of his could already be this money, and where the
        search for one was not finished.
    """
    rest = page.bills.rest_for(item.line.line_id)
    if rest is None or item.already_held is not None:
        return None
    return rest if page.review.search_gap_for(item.line) is None else None


def _by_rule(item: "Leftover", choices: Choices) -> "SuggestedAdd | None":
    """Return what a store's rule suggests one line be added as, or ``None``.

    Args:
        item: The line.
        choices: What it may be answered with, whose reasons are what held a rule back.

    Returns:
        The :class:`SuggestedAdd`, where a rule has a place for the line and nothing holds it
        back: no item of his that could already be this money, no search left unfinished, and
        no reason it cannot be added.
    """
    if not isinstance(item, CreatableLine | RecordableInflow) or choices.reasons:
        return None
    placement = item.placement
    if placement is None or item.already_held is not None:
        return None
    if isinstance(item, RecordableInflow):
        return SuggestedAdd(
            says=by_your_rule(placement), destination=RECORD_AS_INCOME,
        ) if placement.records else None
    return SuggestedAdd(
        says=by_your_rule(placement), destination=placement.select_value,
        makes=placement.new_envelope,
    ) if placement.names_a_home else None
