"""Whether a day an item's money moved on is one its owner typed (step#7759).

Shekel keeps the day it was given for each payment and purchase, and not whether he typed it.
Pressing Paid gives today, a payment on a card is given its own date, and a day he picks is
given the same way.  A match changes what the item says to the day the bank took it, and one
Yes over several matches must never change a day he chose (ruling#7756), so the record is asked
which days those are.

Services-boundary discipline (``CLAUDE.md`` Architecture): one read, plain data in and out, no
Flask import, no write.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from app.services.money_moved import days_typed
from app.utils.dates import to_display_date

if TYPE_CHECKING:  # pragma: no cover -- annotations only
    from collections.abc import Mapping
    from datetime import date

    from app.services.money_moved import Share


def typed_days(shares: "Mapping[int, Share]") -> "dict[int, date]":
    """Return the day its owner typed for each of these items, where he typed one.

    A day counts as typed where it was given for the item itself, and it is neither the day
    the item was recorded, which is what pressing Paid gives, nor the item's own date: the day
    a purchase was made, or the day a bill or a transfer is due, which is what the app gives a
    payment on a card.

    Args:
        shares: What was recorded for each item, by its side's id.

    Returns:
        ``{side id: the day}``, holding only the items he typed one for.
    """
    return {
        side_id: day for side_id, day in days_typed(tuple(shares)).items()
        if day not in _days_nobody_typed(shares[side_id])
    }


def _days_nobody_typed(share: "Share") -> "tuple[date | None, date | None]":
    """Return the two days the app itself would have given what was recorded.

    Args:
        share: What was recorded.

    Returns:
        The day it was recorded, on his clock, and the item's own date where it has one.
    """
    own = share.happened.day if share.is_purchase else share.plan.due_date
    return to_display_date(share.side.recorded_at), own
