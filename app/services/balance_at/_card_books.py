"""Balance-at-T seam -- a card's books beside its records: the ledger's, and the tick list's.

Plan step ``credit_card:CC-6``, task#4582 (ruling#4578, from the
root-cause check of task#2960).  A card counts some of its plan from each item's
own date, marked or not (ruling#2926; :mod:`._cash_plan`), and redeems its cash
back by itself with nothing recorded (ruling#5569, task#6167), so its books hold
more than the movements recorded on it: those items, those redemptions, and the
true-ups measured with them in, all but a purchase nobody has seen post, which
counts on top (ruling#5060).  They hold the interest worked out for its closes too,
which nothing records either (step#1247).  The worked-out ledger the Statements read
books all of it, and reads it here, off the fold every balance of the card is read
from, so it neither prices an item nor replays a true-up a second time.

The card's tick list reads the same fold (:func:`movements_on_top`,
task#5094): what it offers is what that balance counts on top, so the list never
states the rule itself.

Boundary discipline (``CLAUDE.md``): no Flask symbol, no writes; all money is
:class:`~decimal.Decimal`.
"""

from dataclasses import dataclass
from datetime import date
from typing import TYPE_CHECKING

from app.models.account import Account

from . import _cash_fold
from ._assertions import CashAnchorCorrection, on_top_by
from ._card_owed import InterestCharge
from ._card_rewards import AutomaticRedemption
from ._cash_plan import OwnDatedItem
from ._inputs import _require_scenario

if TYPE_CHECKING:
    # Type-only: the read pass imports the seam, never the reverse
    # (``_context``'s docstring, task#4520).
    from ._context import BalanceContext


@dataclass(frozen=True)
class CardBooks:
    """What a card's books hold beside its recorded movements.

    Attributes:
        on_their_dates: Each plan item the card counts from its own date, with
            its parent, its day and its price, past or future: a day after the
            reader's is a date like any other here, and a reader stating what
            has happened stops at its own day (ruling#4580).  Grouped by
            day, in no promised order.
        redemptions: Each redemption of cash back the card makes by itself that no
            record shows, through the last saved paycheck or the pass's day, the
            later, in date order (:attr:`~._cash_fold.AssembledCashFold.redemptions`).
        charges: The interest worked out for each close through that same day, none of
            them zero, in date order (:attr:`~._card_payment.CardPayments.charges`).
        corrections: One :class:`~._assertions.CashAnchorCorrection` per true-up,
            by business date, each measured with the items, redemptions and
            worked-out interest dated by it in, but the items that count on top
            (:attr:`~._cash_plan.OwnDatedItem.counts_on_top`).
    """

    on_their_dates: "tuple[OwnDatedItem, ...]"
    redemptions: "tuple[AutomaticRedemption, ...]"
    charges: "tuple[InterestCharge, ...]"
    corrections: "tuple[CashAnchorCorrection, ...]"


def card_books(account: Account, ctx: "BalanceContext") -> CardBooks:
    """Return what *account*'s books hold beside its recorded movements.

    Read off the pass's one assembled fold (:func:`~._cash_fold.assembled_fold`),
    so each figure is the one the card's own balance steps by: the opening, the
    recorded movements, these items, redemptions, charges and corrections through a
    day sum to that balance, short of what is still to happen.

    **It asks no account's kind.**  Only a card counts an item from its own date,
    and only a card redeems cash back or is charged at a close, so off one
    :attr:`CardBooks.on_their_dates`, :attr:`CardBooks.redemptions` and
    :attr:`CardBooks.charges` are empty and the corrections are the records' alone,
    those ``assertion_corrections`` gives for its walk.

    Args:
        account: The account to read, a card for any item to be found.  Must be
            session-attached.
        ctx: The read pass's :class:`~app.services.balance_at.BalanceContext`.

    Returns:
        The :class:`CardBooks`.

    Raises:
        BaselineMissingError: When ``ctx`` carries no scenario.
    """
    _require_scenario(ctx)
    folded = _cash_fold.assembled_fold(account, ctx)
    return CardBooks(
        on_their_dates=folded.plan.priced_on_their_dates,
        redemptions=folded.redemptions,
        charges=folded.card_payments.charges,
        corrections=tuple(folded.corrections),
    )


def movements_on_top(
    account: Account, ctx: "BalanceContext", day: date,
) -> frozenset[int]:
    """Return the movements a card owes on top of the balance typed for *day*.

    The purchases ticked CC and the rows Credit put there that no balance typed by
    *day* holds (ruling#5060 and ruling#5061), by their
    ``budget.transaction_entries`` ids: the rows behind the figure the balance form
    says counts on top (:attr:`~._records.RecordsBalance.on_top`).  The card's tick
    list offers them (``reconcile_service._purchases``).  *It spelled the rule for a
    Credit row in SQL until task#5094, beside the balance's own in Python, and
    dropping a condition from the SQL alone failed no test.*

    Empty off a card, whose balance holds everything dated by it.

    Args:
        account: The account to read.  Must be session-attached.
        ctx: The read pass, opened after whatever the caller has locked or written.
        day: A day a balance was typed for (:func:`~._assertions.on_top_by`).

    Returns:
        The movements' ids.

    Raises:
        BaselineMissingError: When ``ctx`` carries no scenario.
    """
    _require_scenario(ctx)
    folded = _cash_fold.assembled_fold(account, ctx)
    return on_top_by(folded.walk, folded.card_lines, day).purchase_ids
