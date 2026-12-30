"""What a card would SAY for each thing its owner can pick on the page.

step#1928, task#7668 (ruling#7666).  A card's sentence is its suggestion until its
owner edits it or presses its button, and from then on what Apply will do with it.
Which of these a card says turns on controls only its browser can see, so the page
carries the sentence of every pick ONCE, hidden, and the page's script shows the one
the card's own control names (``app/static/js/statement_reconcile.js``).  The words
stay :mod:`._sentence`'s, and a card with scripting off keeps its suggestion.

**Once a page and not once a card**: two cards in one paycheck offer the same
envelopes, so a sentence a card would be the same words over again.

**What is not here is what no pick names.**  Money coming in is recorded as what its
card says it is (:attr:`~._panel.AddTab.says`), and a match is the rows ticked in it
(:attr:`~._opened.OpenedMatch.says`), so each of those panes carries its own.  Between
a tick and the pane that answers it, a match is *the rows you ticked*.

Services-boundary discipline (``CLAUDE.md`` Architecture): plain data in, frozen
values out, no Flask import, no clock read, no query.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from ._creations import NEW_ENVELOPE
from ._sentence import (
    NEW_ENVELOPE_PARTS,
    for_card_item,
    for_envelope,
    for_new_envelope,
    for_no_row,
    for_nowhere_picked,
    for_placed_row,
    for_rows_just_ticked,
    for_skipping,
    for_transfer,
)

if TYPE_CHECKING:  # pragma: no cover -- annotations only
    from collections.abc import Iterable

    from ._cards import LineCard
    from ._item_lines import ItemChoice
    from ._panel import AddTab
    from ._sentence import Span
    from ._transfer_ends import TransferTab


def said_of_each_pick(
    cards: "Iterable[LineCard]", item_choices: "tuple[ItemChoice, ...]",
) -> "dict[str, tuple[Span, ...]]":
    """Return the sentence of every pick these cards offer.

    Args:
        cards: The bank lines' cards the page draws.
        item_choices: The card's own items every ADD pane offers.

    Returns:
        The spans, by what names the pick: the control's ``data-rec-pick`` and its
        value, joined by a colon, with nothing after it where nothing is picked.  A
        verb that takes no pick is named by itself, the same way.
    """
    said = {
        "match:": for_no_row(),
        "match:ticked": for_rows_just_ticked(),
        "skip:": for_skipping(),
        "add:": for_nowhere_picked(),
        f"add:{NEW_ENVELOPE}": for_new_envelope(),
    }
    for part in NEW_ENVELOPE_PARTS:
        said[f"add:{NEW_ENVELOPE}-no-{part}"] = for_new_envelope(part)
    for choice in item_choices:
        said[f"add:{choice.select_value}"] = for_card_item(choice)
    for card in cards:
        if card.panel.add is not None:
            said |= _said_of_the_envelopes(card.panel.add)
        if card.panel.transfer is not None:
            said |= _said_of_the_accounts(card.panel.transfer)
    return said


def _said_of_the_envelopes(add: "AddTab") -> "dict[str, tuple[Span, ...]]":
    """Return the sentence of each envelope one ADD pane offers that exists or is placed."""
    said = {
        f"add:{destination.transaction_id}": for_envelope(destination)
        for destination in add.destinations
    }
    placement = add.placement
    if placement is not None and placement.places:
        said[f"add:{placement.select_value}"] = for_placed_row(placement.home_name)
    return said


def _said_of_the_accounts(
    transfer: "TransferTab",
) -> "dict[str, tuple[Span, ...]]":
    """Return the sentence of each account one TRANSFER pane offers, and of none."""
    return {f"{transfer.picks}:": for_transfer(None, arriving=transfer.arriving)} | {
        f"{transfer.picks}:{end.account_id}": for_transfer(
            end.name, arriving=transfer.arriving,
        )
        for end in transfer.accounts
    }
