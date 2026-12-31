"""Which cards' MATCH panes the Reconcile page draws IN the document.

A card's MATCH pane is a fragment htmx fetches when its tab is first shown, so a page draws
none of them but these:

* **the card** ``?open=<line_id>`` **names** (plan step ``bank_import:X-gi-1``, ruling
  **bank_import:R-KA**), which is how the tab is reached with scripting off;
* **a match the press just refused for want of something only its owner can say**.  One press
  records many cards, so such a match is refused alone, and its card comes back open with what
  was ticked, what was said, and what is still asked:

  * whether a card's balance already had a payment (ruling#6760);
  * what to do with the difference, where its two sides do not agree (task#7669).  An edit
    states a card's act (ruling#7666), so one left half done is submitted as an ordinary thing
    and has to come back as it was left.  *It came back shut until then, by step#6528's
    comments 4480 and 4539, which this departs from.*

  One refused for anything else, a row that changed under the page or a pair the door would
  never record, comes back as a fresh page draws it, and the receipt says why.

**Never every card's**: rendering them all was measured at 143,298 bytes of a 238,645-byte
page (plan step ``bank_import:X-gj-1b``).

Split out of :mod:`._reconcile` when the second kind arrived.

Services-boundary discipline (``CLAUDE.md`` Architecture): plain data in, a frozen dataclass
out, no Flask import.  It READS and never writes.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from types import MappingProxyType
from typing import TYPE_CHECKING

from ._named_rows import CardPicks
from ._opened import (
    MatchAsk,
    MatchReach,
    opened_match,
    proposed_submission,
)
from ._submission import as_reviewed_line

if TYPE_CHECKING:  # pragma: no cover -- annotations only
    from collections.abc import Collection, Mapping

    from ._came_back import FormEcho
    from ._opened import OpenedMatch
    from ._reads import ReviewSet
    from ._scope import ReviewScope
    from ._submission import MatchSubmission


@dataclass(frozen=True)
class OpenedPanes:
    """The MATCH panes one render draws in the document.

    Attributes:
        asked: The line ``?open=`` named, where this render draws its pane, which the
            Apply form carries on in its address so a refused press comes back to it;
            else ``None``.
        panes: Every pane drawn, by bank line id.
        came_back: The lines of those whose match the press just refused, which their
            cards are told (:func:`~._card_sections.matches_came_back`).
    """

    asked: int | None
    panes: "Mapping[int, OpenedMatch]"
    came_back: "frozenset[int]"

    def of(self, line_id: int) -> "OpenedMatch | None":
        """Return the pane drawn for *line_id*'s card, or ``None`` for a card with none."""
        return self.panes.get(line_id)


#: A render that draws no pane.
NO_PANES = OpenedPanes(asked=None, panes=MappingProxyType({}), came_back=frozenset())


def opened_panes(
    scope: "ReviewScope", review: "ReviewSet",
    held: "Collection[int]", echo: "FormEcho",
) -> OpenedPanes:
    """Return the MATCH panes this render draws in the document.

    **Only for a card this render holds**: a stale ``?open=``, an answered line and a card
    another list holds are one absence, and pricing a pane for any of them would be a read
    for a value nothing draws.

    Args:
        scope: The pass's scope, which prices a pane.
        review: The pass, which resolves a line to its card.
        held: The bank lines whose cards this render holds.
        echo: What the request's form holds.  A card it names with no form
            (``OpenedAsk.submitted`` is ``None``) is priced from the proposal it offers.

    Returns:
        The :class:`OpenedPanes`.
    """
    held = frozenset(held)
    panes, asked = {}, None
    if echo.opened is not None and echo.opened.line_id in held:
        # EVERY row, not the line's own pay period (developer, 2026-09-05): with
        # scripting off nothing can widen the list.
        pane = _pane(
            scope, review, echo.opened.line_id, echo.opened.submitted,
            MatchReach.EVERY_ROW,
        )
        if pane is not None:
            asked = echo.opened.line_id
            panes[asked] = pane
    refused = set()
    for match in echo.refused_matches:
        refused |= match.line_ids
        for line_id in sorted(held.intersection(match.line_ids) - panes.keys()):
            pane = _pane(scope, review, line_id, match, echo.reach)
            if pane is not None and (pane.owes_an_answer or pane.owes_an_agreement):
                panes[line_id] = pane
    return OpenedPanes(
        asked=asked, panes=panes, came_back=frozenset(refused & panes.keys()),
    )


def _pane(
    scope: "ReviewScope", review: "ReviewSet", line_id: int,
    submitted: "MatchSubmission | None", reach: MatchReach,
) -> "OpenedMatch | None":
    """Return one card's MATCH pane, priced from what was submitted for it.

    Args:
        scope: The pass's scope.
        review: The pass.
        line_id: The card's bank line.
        submitted: What the request's form holds for the card, or ``None`` for no form,
            which prices the proposal the card already offers: a first render priced at
            `$0.00` over a proposal stating a correction would report another act.
        reach: How far it looks for rows.

    Returns:
        The :class:`~._opened.OpenedMatch`, or ``None`` where the pass holds no card for
        the line.
    """
    subject = review.card_subject(line_id)
    if subject is None:
        return None
    return opened_match(
        scope, review,
        MatchAsk(
            subject=subject,
            # **THE LINE IS THIS PAGE'S AND NEVER THE FORM'S** (task#5106): the header
            # drawn with this pane prints the day the pass holds and submits it with the
            # next press, so the pane is priced on that day.  The form states the day the
            # page it was pressed on had shown, and a press refused because the bank
            # moved it came back telling the owner to reload the page over the header
            # that already showed the new day.  The live fragment does not redraw the
            # header, so it keeps the form's day (task#5055).
            submitted=(
                proposed_submission(subject) if submitted is None
                else replace(submitted, line=as_reviewed_line(subject.line))
            ),
            query="",
            reach=reach,
            # Its ADD and TRANSFER are drawn fresh beside it, since the act
            # the form stated was MATCH, so they hold no pick of the owner's.
            picks=CardPicks(),
        ),
    )
