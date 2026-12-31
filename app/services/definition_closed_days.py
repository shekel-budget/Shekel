"""
Shekel Budget App -- What an item says of a due day its bank is closed

step#1253.  A closed bank moves an item's money off its due day (:mod:`app.utils.money_day`), and
an occurrence is asked that by its definition alone, whether or not a row is saved for it: which
paycheck it is in is its schedule's to say.  :func:`definition_closed_days` is the two facts the
definition gives.

**Two askers**: the one composition of a repeat with what its definition decides
(:func:`~app.services.balance_at.resolved_with_books`), for its walk; and
:func:`app.services.saved_money_day.scheduled_paycheck_of`, for one saved row.  It stands below
both, since the second is read by modules the balance package stands on.

Services-boundary discipline (``CLAUDE.md`` Architecture): plain data in, plain values out; no
Flask symbol, no writes, no clock, and no query of its own.
"""

from collections.abc import Callable

from app.models.account import Account
from app.services.account_projection import is_revolving
from app.services.definition_accounts import MoneyAccounts, accounts_of
from app.utils.money_day import ClosedDays


def definition_closed_days(
    definition: object | None, account_of: Callable[[int], Account | None],
) -> ClosedDays:
    """Return which way *definition*'s money goes on a closed day, and when it is on a card.

    Args:
        definition: What moves the money, as
            :func:`~app.services.definition_accounts.accounts_of` takes it, the owner's own.  Its
            answer is read by name, as the accounts are.  ``None`` for a payroll line's rule,
            which moves none of its own.
        account_of: Reads one of its accounts by id, the caller's own way: a read pass holds each
            it has read (:meth:`~app.services.balance_at.CardRowMemo.account`).

    Returns:
        The :class:`~app.utils.money_day.ClosedDays`.
    """
    def is_on_a_card(accounts: MoneyAccounts) -> bool:
        """Return whether *accounts* have a card among them: a transfer never leaves one."""
        if accounts.destination_id is None:
            return False
        return is_revolving(account_of(accounts.destination_id))

    return ClosedDays(
        # ``None`` on an item not flushed yet whose maker says nothing: the column's own no.
        before=getattr(definition, "business_day_before", None) is True,
        on_a_card=accounts_of(definition).map(is_on_a_card),
    )


__all__ = ["definition_closed_days"]
