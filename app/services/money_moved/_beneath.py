"""What is stored of money a bank line is matched to, beneath what the line says.

While a line is matched to money that moved the line is read in its place
(:mod:`app.models._line_word`), and what somebody else said of the same money stays stored
beneath it.  Undoing the match asks whether anybody did (step#7253): $115.00 he marked paid on
Oct 4 is still paid once the line goes, and a bill he never marked paid is not.

**A match stores no day and no amount of its own** (step#7254), so an event holding none says
that a line alone says it happened.
"""

from __future__ import annotations

from dataclasses import replace

from app.enums import SettledDayBasisEnum
from app.extensions import db
from app.models.financial_event import EventSide
from app.utils.kinds_of_day import MovedOn

from ._read import share_of
from ._share import DayKnown, HappenedDay, Share


def put_down(side_id: int) -> Share:
    """Return a purchase with the days its owner gave it, whatever a bank line says.

    Args:
        side_id: The purchase, proven the caller's.

    Returns:
        Its share, bought the day he says and reaching the bank the day he says, or on none
        where he gave none.  A tick gives no day here: the day it gives is read from the
        purchase's own date (:mod:`._given`), so a corrected date needs nothing put right.
    """
    purchase = db.session.get_one(EventSide, side_id)
    shown = share_of(purchase)
    bought, posted = purchase.event.occurred_on, purchase.stated_bank_day
    return replace(
        shown,
        happened=shown.happened if bought is None else HappenedDay(bought, DayKnown.OWN),
        side=replace(
            shown.side,
            bank_day=None if posted is None else MovedOn(posted, SettledDayBasisEnum.ENTERED),
        ),
    )


def only_a_line_says_so(side: EventSide) -> bool:
    """Return whether nobody but a bank line has said that *side*'s money moved.

    **A transfer's two sides are asked together**: they are one event, so a day he gave for
    the account it reached, or a tick in a balance typed for it, says that it left the other.

    Args:
        side: A side a bank line is matched to.

    Returns:
        ``True`` where its event holds no day he gave and no tick, on any side.
    """
    return side.event.occurred_on is None and all(
        one.stated_bank_day is None and one.in_balance_id is None
        for one in side.event.sides
    )
