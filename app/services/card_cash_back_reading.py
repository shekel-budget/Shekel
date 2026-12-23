"""
Shekel Budget App -- A card's cash back read off the card company's site, as a check

step#1038, task#5578, **ruling#5570**: "a rewards balance read off the
issuer's site is stored as a check beside the walk's figure, never a reset".
The owner reads the cash back on the card company's site and records it on
the card's page (:func:`record_reading`); the page sets the newest reading
beside the walk's figure for the same day, with their difference
(:func:`cash_back_check`).

**A reading never moves the walk.**  The card's cash back is derived in one
place (:func:`app.services.balance_at.card_rewards`), and nothing there reads a
reading.  A difference is a sign that something the walk reads is missing or
wrong (a purchase or a refund, a redemption, the opening's figure, the rate),
or that the reading was mistyped; the card names each, and a reset would hide
all of them under the issuer's figure until the next difference.

**Which reading is shown**: the newest day's, and of several that day the last
recorded (:class:`~app.models.card_cash_back_reading.CardCashBackReading` says
why the order is ``id`` and not ``created_at``).  A mistyped reading is
answered by recording the site's figure again.

**The figures are set side by side at the close of the reading's day**: the
walk's :meth:`~app.services.balance_at.CardRewards.balance_on`, so a purchase
the issuer has not yet posted is outside both, and the opening's figure is the
walk's on the books' opening day itself.

Boundary discipline (``CLAUDE.md`` Architecture): ORM rows in, plain values
out, no Flask import, no clock read (the door's day is its read pass's).
:func:`record_reading` MUTATES and FLUSHES and does NOT commit; the caller owns
the unit of work.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from app.exceptions import ValidationError
from app.extensions import db
from app.models.account import Account
from app.models.card_cash_back_reading import CardCashBackReading
from app.services.balance_at import BalanceContext, CardRewards, card_rewards
from app.services.card_statement_payment import DAY_IN_WORDS
from app.utils.log_events import BUSINESS, EVT_CASH_BACK_READ, log_event
from app.utils.money import ZERO

_logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class CashBackCheck:
    """A card's newest cash back reading, set beside the walk's figure for its day.

    Attributes:
        read_on: The day the reading is the card's cash back at the close of.
        read: What the card company's site showed.
        worked_out: What the walk works the cash back out to at the close of
            :attr:`read_on`, or ``None`` where that day is before the card's
            books open (the opening was restated to a later day after the
            reading), which the walk holds no figure for.
        opened_on: The books' opening day, which a page names beside a
            reading it cannot check.
    """

    read_on: date
    read: Decimal
    worked_out: "Decimal | None"
    opened_on: date

    @property
    def difference(self) -> "Decimal | None":
        """``read - worked_out``: above zero where the site shows more; ``None`` with no figure."""
        return None if self.worked_out is None else self.read - self.worked_out

    @property
    def agrees(self) -> bool:
        """Whether the site and the walk give the same figure for the day."""
        return self.difference == ZERO

    @property
    def site_shows_more(self) -> bool:
        """Whether the site's figure is above the walk's."""
        difference = self.difference
        return difference is not None and difference > ZERO

    @property
    def gap(self) -> "Decimal | None":
        """How far apart the two figures are, never negative; ``None`` with no figure."""
        difference = self.difference
        return None if difference is None else abs(difference)


def newest_reading(card: Account) -> "CardCashBackReading | None":
    """Return *card*'s newest reading: the newest day's, the last recorded that day.

    One read over ``idx_card_cash_back_readings_account``, scoped to the
    card's owner as well as the card.

    Args:
        card: The card, owner-checked by the caller.

    Returns:
        The reading, or ``None`` before the first.
    """
    return (
        db.session.query(CardCashBackReading)
        .filter(
            CardCashBackReading.account_id == card.id,
            CardCashBackReading.user_id == card.user_id,
        )
        .order_by(CardCashBackReading.read_on.desc(), CardCashBackReading.id.desc())
        .first()
    )


def cash_back_check(card: Account, rewards: CardRewards) -> "CashBackCheck | None":
    """Return *card*'s newest reading set beside the walk's figure for its day.

    Args:
        card: The card, owner-checked by the caller.
        rewards: Its cash back on the page's pass, which works the figure out
            for any day from the books' opening through the pass's day.

    Returns:
        The :class:`CashBackCheck`, or ``None`` before the card's first
        reading.
    """
    reading = newest_reading(card)
    if reading is None:
        return None
    worked_out = (
        None if reading.read_on < rewards.opened_on
        else rewards.balance_on(reading.read_on)
    )
    return CashBackCheck(
        read_on=reading.read_on,
        read=reading.cash_back,
        worked_out=worked_out,
        opened_on=rewards.opened_on,
    )


def record_reading(
    card: Account, ctx: BalanceContext, *, on: date, cash_back: Decimal,
) -> CardCashBackReading:
    """Record *cash_back* as *card*'s cash back at the close of *on*, read off the site.

    The card page's door (ruling#5570).  The ONE writer of a reading.  Any
    figure is taken, below zero too (the walk's own range,
    :mod:`app.models.card_cash_back_reading`), and a second reading of a day
    is taken as well: the newest is the one shown, so recording the figure
    again is how a mistyped reading is put right.

    **Every refusal fires before anything is written, each in a sentence the
    owner can act on**:

    * a card with no terms, which derives no cash back (the door's gate
      answers it first);
    * a day after the pass's, which no site can have shown yet;
    * a day before the books' opening, which the walk holds no figure for.

    Does NOT commit: the door owns the unit of work.  FLUSHES, so the row has
    its id for the log.

    Args:
        card: The card, owner-checked by the door's gate.
        ctx: The door's read pass for the card's owner: its day is today.
        on: The day the figure is the cash back at the close of.
        cash_back: The figure the site showed, as the owner typed it.

    Returns:
        The flushed reading.

    Raises:
        ValidationError: On any refusal above.  Nothing is written.
    """
    rewards = card_rewards(card, ctx)
    if rewards is None:
        raise ValidationError(
            f"{card.name} has no card terms, so this app works out no cash "
            f"back to check a reading against.  State its terms on its page "
            f"first.  Nothing was changed."
        )
    if on > rewards.as_of:
        raise ValidationError(
            f"A reading is what the card company's site showed, so it is "
            f"dated {rewards.as_of.strftime(DAY_IN_WORDS)} or earlier, and "
            f"{on.strftime(DAY_IN_WORDS)} is later.  Nothing was changed."
        )
    if on < rewards.opened_on:
        opened = rewards.opened_on.strftime(DAY_IN_WORDS)
        raise ValidationError(
            f"{card.name}'s books open on {opened}, and this app works out its "
            f"cash back from that day on, so a reading dated "
            f"{on.strftime(DAY_IN_WORDS)} has no figure to be set beside.  "
            f"Date it {opened} or later.  Nothing was changed."
        )
    reading = CardCashBackReading(
        account_id=card.id, user_id=card.user_id, read_on=on, cash_back=cash_back,
    )
    db.session.add(reading)
    db.session.flush()
    log_event(
        _logger, logging.INFO, EVT_CASH_BACK_READ, BUSINESS,
        "A card's cash back was read off the card company's site.",
        user_id=card.user_id,
        account_id=card.id,
        reading_id=reading.id,
        cash_back=str(cash_back),
        read_on=on.isoformat(),
    )
    return reading


__all__ = ["CashBackCheck", "cash_back_check", "newest_reading", "record_reading"]
