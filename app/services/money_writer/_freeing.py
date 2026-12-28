"""Freeing the bank lines of records that leave the books or their account, as the page said.

What taking a record off the books and moving one to another account share: a page that
offers either names each bank line it will free, and a save that would free a line its page
did not name is refused before anything is written (rulings **R-CC127**, **R-CC135**).
Undoing a match is asked of the line itself, so it calls :func:`~._bank_line.release` alone.
"""

import logging
from collections.abc import Collection
from functools import partial

from app.models.transaction import Transaction
from app.models.transfer import Transfer
from app.services.match_press import NOTHING_SHOWN, Press
from app.services.match_withdrawal import MatchWithdrawal, pending_for_removal
from app.services.money_moved import shares_of
from app.utils.log_events import (
    BUSINESS,
    EVT_STATEMENT_MATCH_WITHDRAWN,
    log_event,
)

from ._bank_line import release

_logger = logging.getLogger(__name__)

#: What the event says when records left the books with a deleted row, purchase or transfer.
LEFT_THE_BOOKS = (
    "Rows left the books and took the last app row of the matches naming "
    "them; those bank lines are unexplained again."
)

#: What it says when a payment moved to another account (ruling **R-CC46**).  Its own
#: sentence because the payment STAYS on the books, and production is watched through
#: these lines.
MOVED_ACCOUNTS = (
    "A payment moved to another account and took the last app row of the "
    "matches naming it; those bank lines are unexplained again."
)

#: What it says when a paid item is corrected to ``$0.00``, which takes its payment
#: (finding **CC-358**).  Its own sentence because the item stays paid.
RE_RECORDED = (
    "A payment was re-recorded as nothing and took the last app row of the "
    "matches naming it; those bank lines are unexplained again."
)

#: What it says when a payment is UNDONE: its plan left the settled band, so nothing moved
#: (step#6229).
UNDONE = (
    "A payment was undone and took the last app row of the matches naming "
    "it; those bank lines are unexplained again."
)


def free_lines(
    side_ids: Collection[int], owner_id: int, *, because: str, press: Press | None,
    plans_leaving: Collection[Transaction | Transfer] = (),
) -> MatchWithdrawal:
    """Free these records' bank lines, or refuse where the page did not name one.

    Refused before anything is written.  What it frees is recorded for the save's close,
    where the whole save is compared with the page and the event is logged
    (:class:`~app.services.match_press.Press`), so a save its door then refuses logs
    nothing its rollback undid.

    Flushes only when a match named one of the records.

    Args:
        side_ids: The records leaving (``money_moved.Side.id``): the whole set one press
            takes.
        owner_id: Whose books they are.
        because: The event's sentence: the caller's, since a removal, a correction and a
            move free a line for different reasons and the log is read.
        press: The save's open press, or ``None`` for a door whose page named nothing,
            which is a press of this one call naming none.
        plans_leaving: The bills or transfers going in the same press, soft or hard
            (ruling **R-CC84**), so that what a match made of them is not said to stay.

    Returns:
        What came free, as the page's own read would have said it.

    Raises:
        PageOutOfDate: When this frees a line the page did not name.
        ValidationError: A companion's press's own refusal, when it would free a line
            (ruling **R-CC130**); or when one of the records shares its line with another
            that stays (:func:`~._bank_line.release`).
    """
    if press is None:
        with Press(NOTHING_SHOWN) as one_call:
            return _free(side_ids, owner_id, because, one_call, plans_leaving)
    return _free(side_ids, owner_id, because, press, plans_leaving)


def _free(
    side_ids: Collection[int], owner_id: int, because: str, press: Press,
    plans_leaving: Collection[Transaction | Transfer],
) -> MatchWithdrawal:
    """Free the lines as one call of *press*'s save (:func:`free_lines` states the contract)."""
    planned = pending_for_removal(side_ids, plans_leaving=plans_leaving)
    press.take(planned)
    if planned.matches:
        press.owe_event(partial(
            log_event, _logger, logging.INFO, EVT_STATEMENT_MATCH_WITHDRAWN,
            BUSINESS, because,
            user_id=owner_id,
            match_count=planned.matches,
            freed_line_count=len(planned.lines),
            kept_row_count=planned.kept_rows,
            **_recorded_for(side_ids, plans_leaving),
            transaction_entry_ids=sorted(side_ids),
            freed_line_ids=[line.line_id for line in planned.lines],
        ))
    if planned.matches or planned.standing:
        release(side_ids)
    return planned


def _recorded_for(
    side_ids: Collection[int], plans_leaving: Collection[Transaction | Transfer],
) -> dict[str, list[int]]:
    """Return the event's coordinates: the plans these records were recorded for.

    Read while the records stand, and only where a match goes, which is the one case that
    logs an event.  A plan that stays is named too: an undone payment's bill does.

    Args:
        side_ids: The records leaving.
        plans_leaving: The plans the press deletes, whose rows are named whether or not one
            of the records was theirs.

    Returns:
        ``{"transaction_ids": [...], "transfer_ids": [...]}``, each sorted.
    """
    row_ids = {plan.id for plan in plans_leaving if isinstance(plan, Transaction)}
    transfer_ids = set()
    for share in shares_of(side_ids).values():
        if isinstance(share.plan, Transaction):
            row_ids.add(share.plan.id)
        else:
            transfer_ids.add(share.plan.transfer.id)
    return {
        "transaction_ids": sorted(row_ids),
        "transfer_ids": sorted(transfer_ids),
    }
