"""The undo: end some matches, and take back what they said and what they made.

:mod:`._undo_plan` works out what that comes to and why it may be refused, and
:func:`release_matches` does it, for one match or for every match on an import's lines, in one
order (step#7253):

1. everything is asked, and a refusal writes nothing;
2. the matches end, and with them what they said of each record (``money_writer.release``): the
   record of what a match made passes to the match still showing it, and what stays as the
   owner's own is written as his;
3. each payment that only a match said was made is undone, as its own Undo button undoes it.
   After the matches, since a matched payment is not undone (``money_writer._matched``);
4. what they made goes, each thing through the door that owns it: purchases, then the envelopes
   that held them and the items made whole, then transfers with their one-time item;
5. an envelope left standing that closed on an ended line's day closes on the latest day of what
   is still in it (:func:`_close_again`), but for one he has changed, which keeps its day.

**Only what a match recorded making is removed.**  The 230 matches accepted before the record
existed carry none, and no migration can infer it: the tightest rule tried also claimed 62
purchases that were there before their match (measured 2026-08-24).

Services-boundary discipline: plain data in, a frozen value out, no Flask import.  It writes and
does NOT commit; the route owns the unit of work.
"""

from __future__ import annotations

import logging
from collections.abc import Collection

from app.enums import SettledDayBasisEnum
from app.exceptions import ValidationError
from app.extensions import db
from app.models.transaction import Transaction
from app.services import entry_service, transaction_service
from app.services.money_moved import purchases_of
from app.services.money_writer import release
from app.services.one_time_transfer import remove_one_time_transfer
from app.services.settle_day import SettleDay
from app.services.transfer_legs import parent_of
from app.services.transfer_service import undo_transfer
from app.utils.log_events import BUSINESS, EVT_STATEMENT_MATCH_RELEASED, log_event

from ._acts import acts_of, shares_named
from ._naming import unname_the_disposed_definition
from ._undo_plan import undo_plan
from ._undone import UndoneItem, UndoPlan

_logger = logging.getLogger(__name__)


def release_match(match_id: int, owner_id: int, account_id: int) -> UndoPlan:
    """Undo one match: :func:`release_matches` of a set of one.

    Args:
        match_id: The match.
        owner_id: The user the route proved owns the account.
        account_id: The account it must belong to.

    Returns:
        What the undo did.

    Raises:
        ValidationError: As :func:`release_matches`.
    """
    return release_matches((match_id,), owner_id, account_id)


def release_matches(
    match_ids: Collection[int], owner_id: int, account_id: int,
) -> UndoPlan:
    """Undo these matches together, and take back what they said and what they made.

    Args:
        match_ids: The matches, each ending whole.
        owner_id: The user the route proved owns the account.
        account_id: The account they must belong to.

    Returns:
        What the undo did (:class:`~._undone.UndoPlan`), an empty one for no matches.

    Raises:
        ValidationError: Before anything is written, when one of them is not this owner's on
            this account (the project's one answer for "not there" and "not yours"), or when
            the plan is refused (:mod:`._undo_plan`).
    """
    asked = set(match_ids)
    if not asked:
        return UndoPlan()
    matches = acts_of(owner_id, account_id, asked)
    if len(matches) != len(asked):
        raise ValidationError(
            "That match is no longer there.  Reload the page; nothing was changed."
        )
    named = shares_named(matches)
    plan = undo_plan(matches, named)
    if plan.refusal is not None:
        raise ValidationError(plan.refusal)

    release(asked, hand_on=plan.handed_on, his=plan.his)
    for item in plan.unpaid:
        _unpay(item, owner_id)
    for item in sorted(plan.removed, key=_removal_order):
        _remove(item, owner_id)
    for envelope in plan.closing:
        _close_again(envelope)
    db.session.flush()

    log_event(
        _logger, logging.INFO, EVT_STATEMENT_MATCH_RELEASED, BUSINESS,
        "Statement matches were undone; their lines are unexplained again.",
        user_id=owner_id, account_id=account_id, match_ids=sorted(asked),
        unpaid_count=len(plan.unpaid),
        removed_count=len(plan.removed), removed_cash=str(plan.removed_cash),
        kept_count=len(plan.stays), handed_on=sorted(set(plan.handed_on.values())),
    )
    return plan


def _unpay(item: UndoneItem, owner_id: int) -> None:
    """Undo one payment that only a match said was made, as its own Undo button does.

    **The one the line was matched to** (finding#6439): a bill can hold others, and those stay.
    Taking it back opens the bill it finished, whatever else was paid toward it.

    Args:
        item: The bill, deposit or transfer.
        owner_id: The owner.
    """
    paid = parent_of(item.plan)
    if isinstance(paid, Transaction):
        transaction_service.undo_payment(paid, item.matched.side_id)
    else:
        undo_transfer(paid.id, owner_id)


def _removal_order(item: UndoneItem) -> int:
    """Return when *item* is removed: purchases, then rows, then transfers.

    An envelope's delete takes what it still holds, so its purchases go first, each through its
    own door.
    """
    if item.purchase_id is not None:
        return 0
    return 1 if isinstance(item.plan, Transaction) else 2


def _remove(item: UndoneItem, owner_id: int) -> None:
    """Remove one thing a match made, through the door that owns it.

    **It is handed the thing itself and looks none up** (finding **N-371**), but for a purchase,
    whose door takes its id and proves the owner.

    A definition a merchant's rule came to name when the match made it has the rule put back
    first (:func:`~._naming.unname_the_disposed_definition`), and goes with its last row or its
    transfer.

    Args:
        item: The thing.
        owner_id: The owner.
    """
    if item.purchase_id is not None:
        entry_service.delete_entry(item.purchase_id, owner_id)
        return
    made = parent_of(item.plan)
    if isinstance(made, Transaction):
        unname_the_disposed_definition(made)
        transaction_service.delete_transaction(
            made, owner_id,
            # What its page would have named: the payment the match recorded.  Its purchases
            # went first, and one that holds more by now is not the match's to remove.
            named=frozenset() if item.matched is None else frozenset({item.matched.side_id}),
        )
    else:
        remove_one_time_transfer(made, owner_id)


def _close_again(envelope: Transaction) -> None:
    """Close *envelope* on the latest day of what is left in it, its own day having gone.

    $10.00 on Oct 1, $20.00 on Oct 2 and $30.00 on Oct 5 filled one envelope, closed Oct 5.  With
    the $30.00 line undone it holds $30.00 and says Oct 2.  Unless something else in it is of the
    day it was closed on, which then still stands.

    Args:
        envelope: An envelope a match made, settled, closed on the day of a line now undone.
    """
    days = [
        purchase.happened.day if purchase.side.bank_day is None
        else purchase.side.bank_day.civil
        for purchase in purchases_of(envelope)
    ]
    if not days or envelope.closed_on in days:
        return
    transaction_service.apply_requested_status(
        envelope, envelope.status_id,
        settle_day=SettleDay(max(days), SettledDayBasisEnum.ENTERED),
    )
