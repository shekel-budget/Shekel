"""Which of the four verbs one card offers, and what its TRANSFER tab offers.

task#5274 of step#5047.  Every card builder (:mod:`._cards`) asks this once
per line: MATCH is open where the pass offers a row, ADD where the line's
mechanism says, SKIP everywhere but a payment to an account the owner holds,
and TRANSFER wherever an account of the owner's could be the money's other end,
no row the app suggests already holds it, the line is not the card's cash back,
and the door takes the line's day.
*It was ``_cards._offers``*,
moved here when TRANSFER's tab took the builder past the 1,000-line ceiling:
what a card OFFERS is one subject, and how each kind of card is DRAWN is
another.

Services-boundary discipline (``CLAUDE.md`` Architecture): plain data in,
frozen dataclasses out, no Flask import, no clock read, no query.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from ._bars import CreationBar
from ._verbs import (
    MATCH_SHUT_NO_REDEMPTION,
    MATCH_SHUT_NO_ROWS,
    SKIP_SHUT_PAYS_AN_ACCOUNT,
    TRANSFER_SHUT_BY_A_PROPOSAL,
    TRANSFER_SHUT_CASH_BACK,
    VerbOffer,
    offers_for,
)

if TYPE_CHECKING:  # pragma: no cover -- annotations only
    from ._offers import BankLine, MatchProposal
    from ._reads import ReviewSet
    from ._transfer_ends import CameBackTransfer, TransferTab


def transfer_waits(
    review: "ReviewSet", line: "BankLine", proposal: "MatchProposal | None",
) -> "str | None":
    """Return why TRANSFER may not be pressed for one line, or ``None``.

    The one statement of it, for :func:`card_offers`, for the page asking
    which refused TRANSFERs come back (:func:`~._transfer
    .transfers_came_back`, task#5524), and for the route that draws the
    pane's question (``routes/accounts/statement_transfer.py``, task#5698):
    a pane drawn where the verb is shut would ask the door's question of a
    line it refuses.

    **It is every refusal the door raises of a carded line whatever account
    is picked** (task#5698): a suggested row, the card's cash back, money
    leaving an account no transfer may leave, no account to pick, and the
    line's own day, posted after today or in no saved paycheck
    (:meth:`~._transfer_ends.TransferEnds.waits`).  The door's other
    refusals of the line, already matched or inside this account's books,
    are of lines the pass draws no card for.  A
    control whose submission can never succeed is the defect :mod:`._verbs`
    names; a refusal that turns on the account picked is the pane's
    question instead (:func:`~._transfer.transfer_question`).

    Args:
        review: The pass, for which accounts a transfer may name and what its
            statement calls the line's merchant.
        line: The bank line.
        proposal: The match a tier offers for this line, or ``None``.  Where
            there is one, MATCH is the answer and the door refuses TRANSFER
            until it is turned down (:func:`~._adding.reject_suggested_line`),
            which this card has no control for.

    Returns:
        :data:`~._verbs.TRANSFER_SHUT_BY_A_PROPOSAL`,
        :data:`~._verbs.TRANSFER_SHUT_CASH_BACK`, or
        :meth:`~._transfer_ends.TransferEnds.waits`' answer.
    """
    if proposal is not None:
        return TRANSFER_SHUT_BY_A_PROPOSAL
    if review.held_rows.cash_back.is_one(line):
        return TRANSFER_SHUT_CASH_BACK
    returned = review.answers.bars.bar_for(
        amount=line.amount, merchant_id=line.merchant_id,
    ) is CreationBar.PAYMENT_RETURNED
    return review.transfer_ends.waits(line, returned=returned)


def _match_waits(
    review: "ReviewSet", line: "BankLine", proposal: "MatchProposal | None",
) -> "str | None":
    """Return why MATCH has no row to offer one line, or ``None``.

    Args:
        review: The pass, which owns the pool of unexplained app rows.
        line: The bank line.
        proposal: The match a tier offers for this line, or ``None``.

    Returns:
        ``None`` where the line has a suggestion or a row to pick; else
        :data:`~._verbs.MATCH_SHUT_NO_REDEMPTION` for the card's cash back
        (task#6256) and :data:`~._verbs.MATCH_SHUT_NO_ROWS` for any other.
    """
    if proposal is not None or review.held_rows.offers_any_to(line):
        return None
    if review.held_rows.cash_back.is_one(line):
        return MATCH_SHUT_NO_REDEMPTION
    return MATCH_SHUT_NO_ROWS


@dataclass(frozen=True)
class CardOffers:
    """One line's four verb offers, and what its TRANSFER tab offers.

    One value so the tab and the offer read ONE answer to why TRANSFER is
    shut (:func:`transfer_waits`): asked twice, a card could carry an open
    TRANSFER and no tab to press it from.

    Attributes:
        verbs: The four :class:`~._verbs.VerbOffer` values.
        transfer: The :class:`~._transfer_ends.TransferTab`, or ``None``
            where TRANSFER is shut.
    """

    verbs: "tuple[VerbOffer, ...]"
    transfer: "TransferTab | None"


def card_offers(
    review: "ReviewSet", line: "BankLine", add_waits: "str | None",
    proposal: "MatchProposal | None",
    came_back: "CameBackTransfer | None" = None,
) -> CardOffers:
    """Return all four verb offers for one line, and its TRANSFER tab.

    **The one place the pass-level MATCH and SKIP facts are applied.**  A
    proposal names its own rows, which its line's pane draws ticked and never
    offers (:meth:`~._already_held.HeldRows.offered_to`) -- so a pass whose
    every row a proposal claims would shut MATCH on the very lines it had just
    matched, were the proposal not asked about first.

    **SKIP is shut HERE and for every builder**, which is the only placement
    that is total (plan step ``bank_import:X-gj-4b``, ruling
    **bank_import:R-JI**): the screen shuts the verb on exactly the set
    :func:`~._skipping.skip_line` refuses.  Why the narrower per-list spelling
    cannot do it, and why a line naming no merchant is never shut, are stated
    once on :attr:`~._reads.ReviewSet.answers`, which is where the
    fact is published.  **It stays open for a payment to THIS card**
    (task#5052), so a payment the owner has no transfer for, and wants none
    for, has an act.  What keeps it shut for a payment to ANOTHER account the
    owner holds is ruling#5257: since task#5273 that line is proposed its
    transfer as this card's payment is, and the ruling kept ADD and SKIP shut
    on it, leaving question#2424 untouched.  *Until task#5273 the reason
    given was that the app proposed no match for such a line (finding#1292).*

    Args:
        review: The pass, which owns the pool of unexplained app rows and the
            merchants a source files as account payments.
        line: The bank line this card is about, for its merchant.
        add_waits: Why ADD is shut for this line, or ``None``.
        proposal: The match a tier offers for this line, or ``None``.
        came_back: The TRANSFER the last press refused for this line, as
            its pane is drawn again (task#5524), or ``None``.

    Returns:
        The :class:`CardOffers`.
    """
    waits = transfer_waits(review, line, proposal)
    return CardOffers(
        verbs=offers_for(
            add_waits=add_waits,
            match_waits=_match_waits(review, line, proposal),
            transfer_waits=waits,
            skip_waits=(
                SKIP_SHUT_PAYS_AN_ACCOUNT
                if review.answers.bars.pays_an_account(line.merchant_id)
                else None
            ),
        ),
        transfer=review.transfer_ends.tab_for(line, waits, came_back),
    )
