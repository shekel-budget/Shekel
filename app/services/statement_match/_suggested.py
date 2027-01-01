"""What a suggested match is to the Reconcile page: what it says, and what a Yes changes.

step#7759.  The page asks *Are these right?* of the matches that change nothing its owner gave,
with one Yes for them all.  A match that changes an amount, the date of a purchase or a day he
typed has a Yes of its own and says what it changes; so does one that asks him something first
(the Decision of 2026-12-31, on ruling#7756).

**Every suggestion of a page is worked out together** (:func:`suggested_matches`): what was
recorded for them, the days he typed and what each asks are read once for all.

Services-boundary discipline (``CLAUDE.md`` Architecture): reads only, plain data in, frozen
values out, no Flask import.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from app.services.money_moved import shares_of

from ._payment_asks import proposals_that_ask
from ._typed_days import typed_days
from ._words import Words, matched_to, would_change

if TYPE_CHECKING:  # pragma: no cover -- annotations only
    from collections.abc import Collection

    from ._offers import MatchProposal
    from ._scope import ReviewScope


@dataclass(frozen=True)
class SuggestedMatch:
    """One suggested match, as the page says it.

    Attributes:
        proposal: The match, which is what a Yes sends.
        says: What the line is matched to, and whether that is marked paid yet.
        changes: What a Yes would change of what he gave, a sentence each; empty for none.
        asks: Whether the match needs an answer from him before it can be saved: which
            balance had a payment, or what an account was opened with
            (:func:`~._payment_asks.proposals_that_ask`).
    """

    proposal: "MatchProposal"
    says: Words
    changes: "tuple[str, ...]"
    asks: bool

    @property
    def shares_the_yes(self) -> bool:
        """Return whether one Yes may answer for this match and others together."""
        return not self.changes and not self.asks


def suggested_matches(
    scope: "ReviewScope", proposals: "Collection[MatchProposal]",
) -> "dict[int, SuggestedMatch]":
    """Return each of these matches as the page says it, by its bank line's id.

    Args:
        scope: The pass.
        proposals: The matches the page is to show.

    Returns:
        One :class:`SuggestedMatch` for each.
    """
    shares = shares_of({
        row.row_id for proposal in proposals for row in proposal.rows
        if row.kind.names_an_entry
    })
    typed = typed_days(shares)
    asking = proposals_that_ask(scope, proposals)
    return {
        proposal.line.line_id: SuggestedMatch(
            proposal=proposal,
            says=matched_to(proposal.line, proposal.rows, shares),
            changes=would_change(proposal, typed),
            asks=proposal.line.line_id in asking,
        )
        for proposal in proposals
    }
