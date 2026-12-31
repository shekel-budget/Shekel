"""The day an envelope a bank line made is closed on: the latest of what it holds.

step#7759.  Such an envelope is closed as it is made, on the day the bank took the purchase it
was made for.  A line that joins it and a line whose match is undone each change what it holds,
and its day follows (:func:`close_on_the_latest_day`): Lowe's holds $30.00 of Jan 5 and closes
Jan 5; $45.00 of Jan 9 joins it and it closes Jan 9; the $45.00 is undone and it is Jan 5 again.

**Only while the day is still a line's own** (:func:`follows_its_purchases`).  An envelope its
owner made or changed, closed on a day of their own or opened again keeps what they said.  Who
gave it its day is not stored, so the day says it: one that is the day of nothing in it is
theirs.

**No balance turns on it**: every purchase counts on its own day, and an envelope closed from
its purchases books nothing of its own.

Services-boundary discipline (``CLAUDE.md`` Architecture): plain data in, no Flask import.  It
WRITES the row and does not commit.
"""

from __future__ import annotations

from collections.abc import Iterable
from datetime import date

from app.enums import SettledDayBasisEnum
from app.models.transaction import Transaction
from app.services import transaction_service
from app.services.money_moved import Share, purchases_of
from app.services.money_writer import match_that_made
from app.services.settle_day import SettleDay


def follows_its_purchases(envelope: Transaction, joining: Share) -> bool:
    """Return whether a purchase that has just joined *envelope* may move the day it closed on.

    Args:
        envelope: The envelope, holding *joining* already.
        joining: The purchase, which says nothing of the day the envelope had before it.

    Returns:
        Whether a match made it, nobody has changed it since, and it is closed on the day of
        something else in it.
    """
    before = [
        purchase for purchase in purchases_of(envelope) if purchase.side.id != joining.side.id
    ]
    return envelope.closed_on in _days_of(before) and match_that_made(envelope) is not None


def holds_one_of_its_day(envelope: Transaction) -> bool:
    """Return whether something in *envelope* is of the day it was closed on."""
    return envelope.closed_on in _days_of(purchases_of(envelope))


def close_on_the_latest_day(envelope: Transaction) -> None:
    """Close *envelope* on the latest day of what it holds.

    Args:
        envelope: A settled envelope whose day is still a bank line's own.  One holding nothing
            keeps the day it has.
    """
    latest = max(_days_of(purchases_of(envelope)), default=envelope.closed_on)
    if latest == envelope.closed_on:
        return
    transaction_service.apply_requested_status(
        envelope, envelope.status_id,
        settle_day=SettleDay(latest, SettledDayBasisEnum.ENTERED),
    )


def _days_of(purchases: Iterable[Share]) -> set[date]:
    """Return the days of some purchases.

    Each is the day the bank took it, or the day it was made where no line has shown it.
    """
    return {
        purchase.happened.day if purchase.side.bank_day is None
        else purchase.side.bank_day.civil
        for purchase in purchases
    }
