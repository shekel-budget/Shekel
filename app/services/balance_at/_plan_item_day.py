"""Balance-at-T seam -- the day a plan item is drawn on, the day its account counts it from.

**One answer for the balance and the analytics calendar** (task#2959).
The calendar drew every row on its paycheck's clamp while a card counts a dated
row from its own date (ruling#2926), so a card's row dated outside its
paycheck was drawn on one day and stepped its card's balance on another:
$800.00 bought Jan 14 with its row in the Jan 16 paycheck was drawn Jan 16 while
the card owed it from Jan 14.  :func:`plan_item_day` asks the rule the fold's plan
load asks (:func:`~._cash_plan.counted_day`), with the day the card's books opened
read off the card's fold on this pass rather than a second time.

**A module of its own** because :mod:`._cash_flow`, where the cash readers live,
stands within fifty lines of the 1,000-line ceiling; and it cannot live in
:mod:`._cash_plan`, which :mod:`._cash_fold` imports and which imports nothing
of it.

Boundary discipline (``CLAUDE.md``): no Flask symbol, no writes, no money.
"""

from datetime import date
from typing import TYPE_CHECKING

from app.models.account import Account
from app.services.account_projection import is_revolving
from app.services.transfer_legs import PlanItem

from . import _cash_fold
from ._cash_plan import counted_day
from ._inputs import _require_scenario

if TYPE_CHECKING:
    # Type-only: the read pass imports the seam, never the reverse
    # (``_context``'s docstring, task#4520).
    from ._context import BalanceContext


def plan_item_day(item: PlanItem, account: Account, ctx: "BalanceContext") -> date:
    """Return the day *item* is on: the day *account* counts it from, before ruling R-G's floor.

    Its paycheck's attribution day, or, for an item a card counts from its own
    date, that date (:func:`~._cash_plan.counted_day`), projected or settled
    (ruling#4575: a marked row on a card stays on its own date).  The
    calendar draws a row on it, and checking's calendar draws a card's row on it
    too (ruling#4576).  Where a settled row's money was recorded on another
    day, or ruling R-G floors a planned one to tomorrow, the balance moves on that
    day instead: finding N-58, open for every account.

    Args:
        item: A row or a transfer leg *account* counts, as the calendar loads it.
        account: The account that counts *item*: the one it is filed on, or the
            card Credit put it on (``calendar_items._counted_on``).  It must
            belong to the pass's owner (:func:`~._cash_fold.assembled_fold`
            refuses another's).  Its fold is assembled only when it is a card.
        ctx: The read pass.

    Returns:
        The civil day.

    Raises:
        BaselineMissingError: When ``ctx`` carries no scenario.
        RuntimeError: An item on its paycheck's day names a pay period the
            pass's calendar does not hold.
    """
    _require_scenario(ctx)
    card_opened_on = (
        _cash_fold.assembled_fold(account, ctx).plan.card_opened_on
        if is_revolving(account) else None
    )
    return counted_day(item, ctx.calendar(), card_opened_on).day
