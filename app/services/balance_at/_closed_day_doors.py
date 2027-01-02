"""Balance-at-T seam -- the doors to a card's day that goes by the bank's own balance.

:mod:`._closed_days` decides which days do and what each is set to, and :mod:`._cash_fold`
asks it once as it assembles the card's fold.  These read the answer off the pass's fold for
a screen that names one balance he typed, so it can say what the card goes by there
(step#7917).  They import the fold and it imports nothing of this: the shape of
:mod:`._card_rewards_door`.

**What a screen calls the figure is "by your bank file"**, never what the bank held: it
holds the same payments as the balance typed, and the bank's own of the day can lack one sent
and still to post, or have one he said was not in his.

Boundary discipline (``CLAUDE.md``): no Flask symbol, no writes.  Seam-PRIVATE: the seam's
face re-exports the doors.
"""

from dataclasses import replace
from datetime import date
from decimal import Decimal
from typing import TYPE_CHECKING

from app.models.account import Account
from app.services.account_projection import is_revolving
from app.services.cash_ledger import AnchorPoint

from ._cash_fold import assembled_fold

if TYPE_CHECKING:
    # Type-only: the read pass imports the seam, never the reverse
    # (``_context``'s docstring, task#4520).
    from ._context import BalanceContext


def set_by_the_bank(
    account: Account, ctx: "BalanceContext", day: date,
) -> Decimal | None:
    """Return what *day* is set to by the bank's file, in place of the last balance typed for it.

    Args:
        account: The account.  Any but a card answers ``None`` and reads nothing.
        ctx: The read pass.
        day: The day.

    Returns:
        The figure, signed into the account; ``None`` where the day goes by what was typed,
        and where nothing was typed for it.

    Raises:
        ForeignAccountError: The card belongs to another owner.
        BaselineMissingError: This pass has no baseline scenario.
    """
    if not is_revolving(account):
        return None
    walk = assembled_fold(account, ctx).walk
    typed = [
        anchor.anchor_id for anchor in walk.anchor_facts
        if anchor.observed_on.civil == day
    ]
    return walk.set_by_bank.get(typed[-1]) if typed else None


def as_its_day_stands(
    account: Account, ctx: "BalanceContext", typed: AnchorPoint,
) -> AnchorPoint:
    """Return *typed* at the figure its day is set to, for a screen showing it as the balance.

    Args:
        account: The account.
        ctx: The read pass.
        typed: The last balance typed for its day.

    Returns:
        *typed*, its balance :func:`set_by_the_bank`'s where the day goes by the bank.

    Raises:
        ForeignAccountError: As :func:`set_by_the_bank`.
        BaselineMissingError: As :func:`set_by_the_bank`.
    """
    figure = set_by_the_bank(account, ctx, typed.observed_on)
    return typed if figure is None else replace(typed, balance=figure)


__all__ = ["as_its_day_stands", "set_by_the_bank"]
