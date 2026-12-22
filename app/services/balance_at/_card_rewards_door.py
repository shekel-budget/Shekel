"""Balance-at-T seam -- the doors to a card's cash back, read off its fold.

step#1038, task#5579.  :mod:`._card_rewards` holds the walk, which
:mod:`._cash_fold` builds before it prices a card's payments, so the card's
balance and every payment worked out from it read the automatic redemptions
the walk works out.  These read the answers off the pass's fold, the cash back
itself (:func:`card_rewards`) and the payments it lowers
(:func:`payments_lowered_on`, task#5809), so they import
that module and it imports nothing of this: the shape of
:mod:`._card_payment_doors`, its own module for that one arrow.

Boundary discipline (``CLAUDE.md``): no Flask symbol, no writes.  Seam-PRIVATE:
the seam's face re-exports the doors.
"""

from typing import TYPE_CHECKING

from app.models.account import Account

from ._card_rewards import CardRewards
from ._cash_fold import assembled_fold
from ._lowered_payments import LoweredPayment

if TYPE_CHECKING:
    # Type-only: the read pass imports the seam, never the reverse
    # (``_context``'s docstring, task#4520).
    from ._context import BalanceContext


def card_rewards(account: Account, ctx: "BalanceContext") -> CardRewards | None:
    """Return *account*'s cash back on the pass's day, and its automatic redemptions after.

    The automatic redemptions are worked out to the saved horizon
    (:meth:`~app.services.pay_calendar.PayCalendar.horizon`), as far as the plan
    a page shows goes, and the card's statements still to fall due are listed
    to (:meth:`~._card_payment.CardPayments.statements_to_fall_due`); to the
    pass's day for an owner with no saved paycheck, which works out none.
    They are the very redemptions the card's balance reads in the plan
    (:meth:`~._card_rewards.RewardsWalk.in_the_plan`), from one walk held on
    the card's fold.

    **Only a configured card has cash back** (:class:`~._card_rewards.RewardsWalk`):
    a revolving account with a terms version, which states the rate; any
    other account, and a dormant card, derives none (design 3.4).

    Args:
        account: The account to read.  Must belong to ``ctx.user_id``.
        ctx: The read pass, whose day the balance is taken at.

    Returns:
        The :class:`~._card_rewards.CardRewards`, or ``None`` for an account
        that is no card and for a card with no terms.

    Raises:
        ForeignAccountError: The card belongs to another owner.
        BaselineMissingError: This pass has no baseline scenario: a card's
            plan is one scenario's rows.
        AmountUnresolvable: A planned or estimated item states no price.
    """
    folded = assembled_fold(account, ctx)
    if not folded.rewards.versions:
        return None
    horizon = folded.calendar.horizon()
    return folded.rewards.walked(ctx.as_of if horizon is None else horizon)


def payments_lowered_on(
    card: Account, ctx: "BalanceContext",
) -> "dict[int, LoweredPayment]":
    """Return the planned payments *card*'s automatic redemptions lower, by transfer id.

    What the grid marks a payment's cell from (ruling#5805): how much less it
    asks than it would if the card redeemed nothing by itself, and which
    redemptions lower it (:mod:`._lowered_payments`).  The payments still
    planned and worked out, to the last saved paycheck: one marked paid, typed
    over or cancelled asks what it asks whatever the card redeems.

    Args:
        card: The account to read.  Must belong to ``ctx.user_id``.
        ctx: The read pass, whose prices for those payments these explain.

    Returns:
        The :class:`~._lowered_payments.LoweredPayment` of each; ``{}`` for
        none, for a card redeemed by hand and for an account that is no card.

    Raises:
        ForeignAccountError: The card belongs to another owner.
        BaselineMissingError: This pass has no baseline scenario: a card's
            plan is one scenario's rows.
        AmountUnresolvable: A planned item states no price.
    """
    return assembled_fold(card, ctx).lowered_payments


__all__ = ["card_rewards", "payments_lowered_on"]
