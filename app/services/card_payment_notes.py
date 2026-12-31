"""
Shekel Budget App -- Why a card payment asks what it does, said on its cell and in its window

Two things move a card's worked-out payment with no row of their own on the grid to say
so: the cash back the card redeems by itself, which lowers it (ruling#5805, task#5809),
and the interest the card charges, which raises it (ruling#6717 and ruling#6786,
task#6726).  Each says by how much and why, in a tip on a small icon beside the
payment, and under the amount in its window, which is where a phone says it.  One payment
can carry both, the interest first.

**The figures are the read pass's own**, the ones the cell's amount was priced from
(:func:`~app.services.balance_at.payments_raised_on`,
:func:`~app.services.balance_at.payments_lowered_on`); this only words them.  The one sum
here is for a sentence: what several charges, or several redemptions, come to together.

A module of its own since task#6726, its code moved from :mod:`app.services.grid_view_service`
when interest became the second reason.

Boundary discipline (``CLAUDE.md``): no Flask symbol, no query, no write.
"""

from collections.abc import Hashable, Iterable, Sequence
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from app.models.transfer import Transfer
from app.services.balance_at import (
    AutomaticRedemption,
    BalanceContext,
    CloseCharge,
    LoweredPayment,
    RaisedPayment,
    payments_lowered_on,
    payments_raised_on,
)
from app.services.cash_ledger import is_card_payment_definition
from app.services.transfer_legs import PlanItem, TransferLeg, cell_key
from app.services.unpaid_item import key_of
from app.utils.dates import day_in_words
from app.utils.money import ZERO, money_text

#: The most redemptions, or charges, a payment's marker names one by one; past it, the
#: sentence gives their sum, their number and their first and last days.
_MOST_NAMED = 3


@dataclass(frozen=True)
class PaymentNote:
    """One reason a card payment asks what it does.

    Attributes:
        raises: Whether it raises the payment, as interest does; ``False`` where it
            lowers it, as cash back does.  It picks the icon.
        sentence: The reason, with its figure and its day.
    """

    raises: bool
    sentence: str


@dataclass(frozen=True)
class _Words:
    """What one kind of move is called in a sentence.

    Attributes:
        made: What the card did, by the pass's day.
        to_come: What it does after it.
        what: What was moved, said once, after the first figure.
        many: What several of them are called.
    """

    made: str
    to_come: str
    what: str
    many: str


_CASH_BACK = _Words("redeemed", "redeems", " of cash back by itself", "redemptions")
_INTEREST = _Words("charged", "charges", " of interest", "charges")


def payment_notes_by_key(
    items: "Iterable[PlanItem]", ctx: BalanceContext,
) -> "dict[Hashable, tuple[PaymentNote, ...]]":
    """Return ``{cell_key(item): why a card payment asks what it does}``.

    Both sides of a payment carry its notes, checking's and the card's: it is one
    payment.

    **Every surface that draws the payment's cell publishes this map**: the grid
    page (its cell, its phone card and its Plan row), and the fragment a click
    swaps in.  A template INDEXES it for a transfer's side, so a surface that
    forgets it raises rather than drawing no marker.

    Args:
        items: The items being drawn, rows and transfer sides.
        ctx: The read pass that prices them.  Only a card's worked-out payment
            asks it anything, and that card's fold is what priced it.

    Returns:
        One entry per item: its notes, the one that raises it first; ``()`` for every
        item but a card payment still planned that its card's interest raises or its
        automatic redemptions lower.

    Raises:
        ForeignAccountError: A payment's card belongs to another owner than
            *ctx*'s.
    """
    return {
        cell_key(item): (
            payment_notes(item.transfer, ctx) if isinstance(item, TransferLeg) else ()
        )
        for item in items
    }


def payment_notes(transfer: Transfer, ctx: BalanceContext) -> "tuple[PaymentNote, ...]":
    """Return why *transfer* asks what it does, as its window says under its amount.

    Args:
        transfer: Any transfer.
        ctx: The read pass that prices it.

    Returns:
        The notes, interest's before cash back's; ``()`` for every transfer but a card's
        payment still planned that its card's interest raises or its automatic redemptions
        lower.

    Raises:
        ForeignAccountError: The payment's card belongs to another owner than *ctx*'s.
    """
    if not is_card_payment_definition(transfer.template):
        return ()
    card, item_key = transfer.to_account, key_of(transfer)
    raised = payments_raised_on(card, ctx).get(item_key)
    lowered = payments_lowered_on(card, ctx).get(item_key)
    notes = []
    if raised is not None:
        notes.append(PaymentNote(raises=True, sentence=raised_in_words(raised, ctx.as_of)))
    if lowered is not None:
        notes.append(PaymentNote(raises=False, sentence=lowered_in_words(lowered, ctx.as_of)))
    return tuple(notes)


def raised_in_words(raised: RaisedPayment, as_of: date) -> str:
    """Return the sentence of a payment the card's interest raises.

    ruling#6717's words where one charge is the whole of the rise: "$19.94 more:
    interest the card charges on Feb 5."  Where it is not, a minimum going up by its
    share of a charge or a payment holding more than one, each charge is said with its
    own figure (:func:`_moves_in_words`): "$41.25 more: the card charged $19.94 of
    interest on Feb 5 and charges $21.31 on Mar 5."

    Args:
        raised: The payment.
        as_of: The read pass's day: a close by it is said in the past.

    Returns:
        The sentence.
    """
    only = raised.charges[0]
    if len(raised.charges) == 1 and only.amount == raised.more:
        verb = _INTEREST.made if only.on <= as_of else _INTEREST.to_come
        said = f"interest the card {verb} on {day_in_words(only.on, raised.dated_on)}"
    else:
        said = _moves_in_words(raised.charges, _INTEREST, raised.dated_on, as_of)
    return f"{money_text(raised.more)} more: {said}."


def lowered_in_words(lowered: LoweredPayment, as_of: date) -> str:
    """Return the sentence of a payment the card's own redemptions lower.

    ruling#5805's words for one redemption: "$25.00 less: the card redeems
    $25.00 of cash back by itself on Jan 15."  One the card has already made, whose
    day is *as_of* or before it, is said in the past: "the card redeemed $25.00 of
    cash back by itself on Jan 15" (task#6167).

    Args:
        lowered: The payment.
        as_of: The read pass's day.

    Returns:
        The sentence.
    """
    said = _moves_in_words(lowered.redemptions, _CASH_BACK, lowered.dated_on, as_of)
    return f"{money_text(lowered.less)} less: {said}."


def _moves_in_words(
    moves: "Sequence[AutomaticRedemption | CloseCharge]",
    words: _Words,
    dated_on: date,
    as_of: date,
) -> str:
    """Return what the card did and will do, as one clause.

    Two or three are each named with their day; more, which a minimum on a carried
    balance comes to, are given as their sum, their number, and their first and last
    days, those made and those to come each on their own.

    Args:
        moves: The redemptions or the charges, one or more, in date order.
        words: What they are called.
        dated_on: The payment's day, whose year goes unsaid.
        as_of: The read pass's day.

    Returns:
        The clause, "the card" its subject.
    """
    summed = len(moves) > _MOST_NAMED

    def said(some: "Sequence[AutomaticRedemption | CloseCharge]", what: str) -> str:
        """*some*, one or more, with *what* after the first figure: named, or summed."""
        first, *others = some
        if others and summed:
            together: Decimal = sum((each.amount for each in some), ZERO)
            return (
                f"{money_text(together)}{what} in {len(some)} {words.many} "
                f"from {day_in_words(first.on, dated_on)} "
                f"to {day_in_words(others[-1].on, dated_on)}"
            )
        *middle, last = [
            f"{money_text(first.amount)}{what} on {day_in_words(first.on, dated_on)}",
            *(
                f"{money_text(each.amount)} on {day_in_words(each.on, dated_on)}"
                for each in others
            ),
        ]
        return f"{', '.join(middle)} and {last}" if middle else last

    made = [each for each in moves if each.on <= as_of]
    to_come = [each for each in moves if each.on > as_of]
    # What is moved is said once, on whichever comes first.
    clauses = [
        f"{verb} {said(some, words.what if opens else '')}"
        for verb, some, opens in (
            (words.made, made, True), (words.to_come, to_come, not made),
        )
        if some
    ]
    return f"the card {' and '.join(clauses)}"
