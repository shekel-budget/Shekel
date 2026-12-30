"""WHAT A DEFINITION SAYS OF A DUE DAY ITS BANK IS CLOSED -- read for its walk.

step#1253.  A closed bank moves an item's money off its due day
(:mod:`app.utils.money_day`), and the recurrence walk asks that of occurrences no row is saved
for, reading no database.  This module reads the two facts it needs:
:func:`definition_closed_days`, laid on the resolved recurrence beside the books floor by the
one composition (:func:`~app.services.balance_at.resolved_with_books`).

Services-boundary discipline (``CLAUDE.md`` Architecture): plain data in, plain values out; no
Flask symbol, no writes, no clock.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from app.services.account_projection import is_revolving
from app.services.definition_accounts import MoneyAccounts, accounts_of
from app.utils.money_day import ClosedDays

if TYPE_CHECKING:
    from ._definition_card_days import CardRowMemo


def definition_closed_days(definition: object | None, memo: CardRowMemo) -> ClosedDays:
    """Return which way *definition*'s money goes on a closed day, and when it is on a card.

    Args:
        definition: What moves the money, as
            :func:`~app.services.definition_accounts.accounts_of` takes it, assumed the pass
            owner's as the books floor assumes its accounts are.  Its answer is read by name,
            as the accounts are.  ``None`` for a payroll line's rule, which moves none of its
            own.
        memo: The pass's :class:`~._definition_card_days.CardRowMemo`, which holds each account
            read.

    Returns:
        The :class:`~app.utils.money_day.ClosedDays`.
    """
    def is_on_a_card(accounts: MoneyAccounts) -> bool:
        """Return whether *accounts* have a card among them: a transfer never leaves one."""
        if accounts.destination_id is None:
            return False
        return is_revolving(memo.account(accounts.destination_id))

    return ClosedDays(
        # ``None`` on an item not flushed yet whose maker says nothing: the column's own no.
        before=getattr(definition, "business_day_before", None) is True,
        on_a_card=accounts_of(definition).map(is_on_a_card),
    )


__all__ = ["definition_closed_days"]
