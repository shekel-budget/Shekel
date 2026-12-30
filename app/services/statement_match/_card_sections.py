"""A TAB's list of cards, assembled from one pass.

Plan step ``bank_import:X-gj-4b``, split out of :mod:`._cards` under ruling
**balance:R-IR**, which puts a module split on the session that BREAKS the
1,000-line bound rather than on a later tidy-up.  That module stood at 992
lines with eight to spare, and lighting the SKIP verb spent them.

**The seam is the GRAIN and not the line count.**  Everything left in
:mod:`._cards` builds ONE card -- a bank line, an applied act, a recorded skip
-- and everything here builds a TAB's list of them: which of the pass's lists
feed which section, what order a section renders in, and the bound each list
carries.  A reader asking *what does one card show* and a reader asking *what
is on this tab* were reading one file.

**Nothing changed on the way across** except three builders' names.
``_proposal_card``, ``_creatable_card`` and ``_inflow_card`` are
``proposal_card``, ``creatable_card`` and ``inflow_card`` now, because a
builder a sibling module calls is public -- which is the rule
:func:`~._cards.parked_card` has already followed since plan step
``bank_import:X-gj-1b``, when :mod:`._reconcile` began calling it for the
Transfers tab.  The three were private only because their one caller happened
to sit in the same file.

Services-boundary discipline (``CLAUDE.md`` Architecture): plain data in,
frozen dataclasses out, no Flask import, no clock read, no query -- the pass
and the registers arrive already derived.
"""

from __future__ import annotations

from dataclasses import replace
from types import MappingProxyType
from typing import TYPE_CHECKING

from ._came_back import FormEcho
from ._cards import (
    ActCard,
    CardSection,
    LineCard,
    Section,
    SkipCard,
    add_shut_card,
    creatable_card,
    inflow_card,
    proposal_card,
)
from ._creations import IncomeCreation, PurchaseCreation
from ._sentence import for_accepted, for_skip

if TYPE_CHECKING:  # pragma: no cover -- annotations only
    from collections.abc import Mapping

    from ._reads import ReviewSet
    from ._transfer_ends import CameBackTransfer

#: No TRANSFER came back: the pass a page draws when nothing was pressed.
_NONE_CAME_BACK: "Mapping[int, CameBackTransfer]" = MappingProxyType({})


def to_explain_sections(
    review: "ReviewSet",
    echo: FormEcho = FormEcho(),
    came_back: "Mapping[int, CameBackTransfer]" = _NONE_CAME_BACK,
    asking: "frozenset[int]" = frozenset(),
) -> "tuple[CardSection, ...]":
    """Return the inbox, grouped by what suggested each card's verb.

    Ruling **bank_import:R-HP**.  **The four source lists are DISJOINT and
    that is what lets them be concatenated**: ``creatable``,
    ``recordable_inflows`` and ``add_shut`` are all subsets of
    ``unmatched``, which :func:`~._reads._unexplained` has already taken every
    proposal's line out of, and :func:`~._leftovers._creatable_lines` puts each
    barred line in exactly one of its two lists -- so no line can appear on two
    cards.  *It said THREE until plan step ``bank_import:X-gj-4c``.*

    **``parked`` is absent** (**R-HQ**): a line a source files as paying an
    account the owner holds is a holding state on its own tab, never inbox
    work.  **``add_shut`` is PRESENT** (**R-JH**), and the two used to be
    one list: a standing *never a purchase* answer shuts the ADD door and
    claims nothing about what the line is, so such a line is still work and
    still has MATCH.  So does a payment to this card, which is matched to the
    transfer that made it (ruling#5048).

    Args:
        review: The pass.
        echo: What the request's form holds (:class:`~._came_back.FormEcho`),
            of which this reads the refused ADDs: each is drawn again as it was
            left, where its line still has that ADD to go back to.
        came_back: The refused TRANSFERs, each as its pane is drawn again, by
            line (:func:`~._transfer.transfers_came_back`, task#5524).  The
            page asks them, since what they ask reads the database and no
            card builder does.
        asking: The lines whose suggested match waits for an answer about a
            payment into a card (:func:`~._payment_asks.proposals_that_ask`,
            ruling#6760), which the page asks for the same reason.

    Returns:
        One :class:`CardSection` per :class:`Section` that has a card, in the
        enum's order.  An empty section is ABSENT rather than rendered empty.
    """
    cards = (
        [
            proposal_card(review, one, one.lines[0].line_id in asking)
            for one in review.proposals
        ]
        + [
            creatable_card(
                review, one, echo.refused_for(PurchaseCreation, one),
                came_back.get(one.line.line_id),
            )
            for one in review.creatable
        ]
        + [
            inflow_card(
                review, one, echo.refused_for(IncomeCreation, one),
                came_back.get(one.line.line_id),
            )
            for one in review.recordable_inflows
        ]
        + [
            add_shut_card(review, one, came_back.get(one.line.line_id))
            for one in review.add_shut
        ]
    )
    sections = []
    for section in Section:
        mine = _newest_first(
            card for card in cards if card.section is section
        )
        if mine:
            sections.append(
                CardSection(section=section, cards=mine, withheld=0),
            )
    return tuple(sections)


def matches_came_back(
    sections: "tuple[CardSection, ...]", lines: "frozenset[int]",
) -> "tuple[CardSection, ...]":
    """Return *sections* with each card told whether the last press refused its MATCH.

    Apart from the builders above, which are handed a refused ADD and TRANSFER: a
    pane is priced for a card the page holds
    (:func:`~._opened_panes.opened_panes`), so its answer comes after the cards.

    Args:
        sections: The open tab's sections.
        lines: The lines whose refused match is drawn again
            (:attr:`~._opened_panes.OpenedPanes.came_back`).  Only a tab of
            :class:`~._cards.LineCard` holds one, and most renders hold none.

    Returns:
        The sections, in their order.
    """
    if not lines:
        return sections
    return tuple(
        replace(section, cards=tuple(
            replace(card, panel=replace(
                card.panel, match=replace(card.panel.match, came_back=True),
            ))
            if card.line.line_id in lines else card
            for card in section.cards
        ))
        for section in sections
    )


def _newest_first(cards) -> "tuple[LineCard, ...]":
    """Return *cards* with the most recent bank day first.

    The locked direction's own rule for a section (``docs/design
    /bank_import_audit.md``, *Within a section, newest first*), and it was not
    kept until plan step ``bank_import:X-gj-1b``: the pass hands its lines
    over ASCENDING by day (:attr:`~._reads.ReviewSet.unmatched`), so every
    section rendered oldest first -- the owner's most recent swipes, which are
    the ones they can still remember, at the bottom of a 27-card list.

    **Sorted HERE rather than in Jinja**, because the order a screen presents
    work in is a decision and a template restating it is a second place for it
    to be wrong -- the rule this package keeps for every count and every
    partition.

    Args:
        cards: The section's cards, in the pass's own order.

    Returns:
        Them, descending by the bank's POSTED day.  **A STABLE sort**, so two
        lines the bank posted on one day keep the pass's own order rather than
        an arbitrary one that could differ between two renders of the same
        page -- which is what a reader comparing a screenshot would see.
    """
    return tuple(
        sorted(cards, key=lambda card: card.line.posted_on, reverse=True)
    )


def skip_sections(register) -> "tuple[CardSection, ...]":
    """Return the recorded skips, as one unnamed section of cards.

    Plan step ``bank_import:X-gj-4c-2``.  :func:`act_sections`' twin one act
    over, and a separate builder rather than a parameter on that one, because
    the two build DIFFERENT card types from different values -- which is the
    whole reason :class:`SkipCard` is not an :class:`ActCard`.

    Args:
        register: The :class:`~._skipping.SkippedRegister` -- the acts to
            render, in the reader's own order (newest bank day first), and how
            many the bound left out.

    Returns:
        One :class:`CardSection`, or ``()`` where the account has no skip --
        because an empty section is ABSENT rather than rendered empty, which
        is this module's rule for every other list.  **The bound travels with
        the cards**, exactly as :func:`act_sections` carries the settled one,
        so the tab can say how many it did not render (ruling
        **bank_import:R-GX**).
    """
    if not register.shown:
        return ()
    return (
        CardSection(
            section=None,
            cards=tuple(
                SkipCard(skip=act, sentence=for_skip())
                for act in register.shown
            ),
            withheld=register.withheld_count,
        ),
    )


def act_sections(register) -> "tuple[CardSection, ...]":
    """Return acts already applied, as one unnamed section of cards.

    Args:
        register: The :class:`~._accepted_view.AcceptedRegister` for ONE half
            of the accepted set -- narrowed before its bound, so its
            ``withheld_count`` is this tab's own truncation and not the whole
            account's.

    Returns:
        One :class:`CardSection`, or nothing at all when there are no acts.
        **The bound travels with the cards**, so the tab can say how many it
        did not render.
    """
    if not register.shown:
        return ()
    return (
        CardSection(
            section=None,
            cards=tuple(
                ActCard(act=act, sentence=for_accepted(act))
                for act in register.shown
            ),
            withheld=register.withheld_count,
        ),
    )
