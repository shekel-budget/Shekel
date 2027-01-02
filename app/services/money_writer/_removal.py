"""Taking money off the books: the one function that deletes a record of it.

**A record a bank line is matched to does not leave** (**ruling#563**): undo the match first.
The rest are each deleted, and taken out of the list its plan loaded it into, so a later read
in the same request never meets one that is gone.

**It is the only delete of a record there is** (ruling **R-CC64**): no key cascades to one from
a plan, so no delete of a plan, single or in bulk, can take money with it.  An event goes
whole, its sides and its share with it.

**It says nothing of the plan, and refuses to leave one paid with a payment gone** (step#6239)
unless its caller says so of a bill another payment paid (step#8039): whether a bill stays, goes
or waits to be paid again is its caller's, which writes it first.
"""

from collections.abc import Collection

from app.extensions import db
from app.models.financial_event import EventSide, FinancialEvent
from app.models.transaction import Transaction
from app.models.transfer import Transfer
from app.services.cash_ledger import account_opening_fact
from app.utils.balance_predicates import settled_status_ids

from ._matched import BanksWord, reject_unsaying_the_bank
from ._records import raise_plans_version, records


def remove(
    side_ids: Collection[int], *, plans_leaving: Collection[Transaction | Transfer] = (),
    stays_paid: Transaction | None = None,
) -> None:
    """Take these records off the books, unless a bank line is matched to one of them.

    Flushes nothing: the status code runs this inside its callers' ``no_autoflush`` blocks,
    and a door that deletes the plan next has its deletes ordered by the session, or flushes
    itself.

    Args:
        side_ids: The records (``money_moved.Side.id``), already proven the caller's: the
            whole set one press takes.  Both sides of a transfer, or neither.
        plans_leaving: The bills or transfers the caller deletes in the same press.
        stays_paid: The bill that was Paid before the one payment named here was added to it,
            and stays so by what else paid it.

    Raises:
        MatchedToABankLine: When a bank line is matched to one of them.  Nothing is written.
        ValueError: When handed one side of a transfer without the other, or the payment of a
            plan that would stay paid without it, and is not *stays_paid* or has no other: a
            programming error.
    """
    reject_unsaying_the_bank(side_ids, BanksWord.PLACE)
    for event in _whole_events(records(side_ids)):
        if event.transfer_id is not None:
            _take_off_its_transfer(event, leaves=event.transfer in plans_leaving)
        else:
            _take_off_its_plan(event, plans_leaving, stays_paid)
        db.session.delete(event)


def _take_off_its_transfer(event: FinancialEvent, *, leaves: bool) -> None:
    """Leave *event*'s transfer unpaid, and with what it says of its accounts' balances.

    **The transfer keeps what he said of the balance it is not in**: it has not moved, and its
    popup shows the answer and lets him change it.  Of the account it would leave, only where
    that is the balance the account was opened with (step#7251): one about a balance typed
    since goes with the payment, since no page of an unpaid transfer shows it.

    **The transfer lets go of its event last**, so the delete is the next thing done: the
    account's opening is read from the database, and a read in between saves an event that
    names no transfer, which the table refuses.

    Args:
        event: The event about to be deleted.
        leaves: Whether the caller deletes the transfer too.
    """
    transfer = event.transfer
    if not leaves:
        for side in event.sides:
            said = side.after_balance_id
            if side.to_transfer_id is not None:
                transfer.after_balance_id = said
            elif said is not None and said == account_opening_fact(side.account_id).balance_id:
                transfer.paying_after_balance_id = said
        raise_plans_version(transfer)
    transfer.event = None


def _take_off_its_plan(
    event: FinancialEvent, plans_leaving: Collection[Transaction | Transfer],
    stays_paid: Transaction | None,
) -> None:
    """Take *event*'s share off its plan's list, a payment's raising the plan's version.

    **Taking a payment back opens its plan** (a Decision on step#6239).  The database holds
    that a paid plan has a payment or says the day it was closed, and one that has another
    payment passes it: a ``$120.00`` bill paid ``$70.00`` and ``$50.00`` would read paid with
    the ``$50.00`` gone.  So it is asked here, and a charge that was added to a bill already
    Paid is the one that may go and leave it so, while another payment is left (step#8039).

    Args:
        event: The event about to be deleted.
        plans_leaving: As :func:`remove` takes it.
        stays_paid: As :func:`remove` takes it.

    Raises:
        ValueError: When the plan is still paid, and says no day it was closed: a programming
            error, since the act that takes a payment writes what becomes of the plan first.
    """
    for share in event.shares:
        plan = share.transaction
        if not share.is_purchase and plan not in plans_leaving:
            still_paid = plan is stays_paid and any(
                other is not share and not other.is_purchase for other in plan.shares
            )
            if (
                plan.status_id in settled_status_ids() and plan.closed_on is None
                and not still_paid
            ):
                raise ValueError(
                    f"Transaction {plan.id} would stay paid with payment {share.id} taken "
                    "back. Open it, or write the day it was closed, first."
                )
            raise_plans_version(plan)
        plan.shares.remove(share)


def _whole_events(leaving: list[EventSide]) -> list[FinancialEvent]:
    """Return the events these records are the sides of, each with every side it holds.

    Money that left one account arrived in another, so one side alone is never removed.

    Args:
        leaving: The records going.

    Returns:
        Each event once, in the order first named.

    Raises:
        ValueError: When an event's other side is not among them.
    """
    events = list({side.event.id: side.event for side in leaving}.values())
    going = {side.id for side in leaving}
    for event in events:
        left = {side.id for side in event.sides} - going
        if left:
            raise ValueError(
                f"Transfer {event.transfer_id}'s sides leave the books together: "
                f"{sorted(left)} would stay behind {sorted(going)}."
            )
    return events
