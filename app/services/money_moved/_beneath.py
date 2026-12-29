"""What is stored of money a bank line is matched to, beneath what the line says.

While a line is matched to a record the line is read in its place
(:mod:`app.models._line_word`), and what somebody else said of the same money stays stored
beneath it.  Undoing the match asks whether anybody did (step#7253): $115.00 he marked paid on
Oct 4 is still paid once the line goes, and a bill he never marked paid is not.

**A match stores nothing on a record that was there before it** (step#7252), so a day stored
there as the bank's own says the match recorded the payment, and that nobody had until then.
"""

from __future__ import annotations

from dataclasses import replace

from app.enums import SettledDayBasisEnum
from app.extensions import db
from app.models.transaction_entry import TransactionEntry
from app.services.settle_day import settle_day_from_columns
from app.services.transfer_legs import TransferLeg, movement_parent, side_legs
from app.utils.kinds_of_day import MovedOn

from ._figure import signed_by_type
from ._read import share_of
from ._share import DayKnown, HappenedDay, Share


def put_down(side_id: int) -> Share:
    """Return a purchase as its owner put it down, whatever a bank line matched to it says.

    Args:
        side_id: The purchase, proven the caller's.

    Returns:
        Its share with the amount, the bought day and the bank's day that are stored.
    """
    purchase = db.session.get_one(TransactionEntry, side_id)
    shown = share_of(purchase)
    posted = settle_day_from_columns(purchase.settled_on, purchase.settled_day_basis_id)
    return replace(
        shown,
        amount=signed_by_type(shown.plan, purchase.amount),
        happened=HappenedDay(purchase.purchased_on, DayKnown.OWN),
        side=replace(
            shown.side,
            bank_day=None if posted is None else MovedOn(posted.day, posted.basis),
        ),
    )


def only_a_line_says_so(entry: TransactionEntry) -> bool:
    """Return whether nobody but a bank line has said that *entry*'s money moved.

    **A transfer's two sides are asked together**: they are one payment, so a day he gave for
    the account it reached, or a tick in a balance typed for it, says that it left the other.

    Args:
        entry: A record a bank line is matched to.

    Returns:
        ``True`` where a match recorded it, and no side of it holds a day anybody else gave
        or is ticked in a typed balance.  ``False`` where it was recorded before any match,
        with a day or with none.
    """
    plan = movement_parent(entry)
    sides = [entry] if not isinstance(plan, TransferLeg) else [
        leg.record for leg in side_legs(plan.transfer) if leg.record is not None
    ]
    stored = [
        settle_day_from_columns(side.settled_on, side.settled_day_basis_id) for side in sides
    ]
    given = [day.basis for day in stored if day is not None]
    return (
        SettledDayBasisEnum.OBSERVED in given
        and all(basis is SettledDayBasisEnum.OBSERVED for basis in given)
        and all(side.reconciled_by_id is None for side in sides)
    )
