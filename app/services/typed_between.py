"""
Shekel Budget App -- Whether a balance was typed between two days a row could be due

A card and a loan count a row by the day it is due, and a balance typed for one is taken to hold
every such row due on or before its day (ruling#2926 for a card's charge; the walk of a loan,
``loan_ledger.replay_loan_events``, for a payment into it).  So a row moved from one side of a
typed balance to the other changes what is owed though nothing was bought or paid.  A $50.00
charge due Dec 31 is in no balance typed Dec 30; due Dec 30 it is read as already in it, and
nothing plans to pay it.

:func:`counts_by_its_day` says which rows those are and :class:`BalancesTyped` whether such a
balance lies between two days, for the one act that moves a day no owner typed: a payday put
right (:mod:`app.services.rows_on_a_payday`, step#7747).

Services-boundary discipline (``CLAUDE.md`` Architecture): rows and plain values in and out; no
Flask symbol, no write.
"""

from dataclasses import dataclass, field
from datetime import date

from app.models.account import Account
from app.models.transaction import Transaction
from app.models.transfer import Transfer
from app.services.account_projection import is_revolving
from app.services.loan_loaders import load_loan_anchor_facts
from app.services.typed_balances import cash_anchor_facts


def counts_by_its_day(row: Transaction | Transfer) -> Account | None:
    """Return the card or the loan whose typed balances hold *row* by the day it is due.

    Args:
        row: A row in any state, its accounts loaded or loadable.

    Returns:
        A charge's card, whatever the charge's state, since one marked unpaid again is counted
        by its day again.  A payment's loan the same.  **A payment's card only once it is
        paid**: until then it is inside no balance typed for the card (ruling#6516,
        ``balance_at._cash_plan.own_day_on_a_card``).  ``None`` for every other row, an envelope
        on a card among them, whose unspent money has no day.
    """
    if isinstance(row, Transaction):
        on_a_card = is_revolving(row.account) and not row.tracks_purchases
        return row.account if on_a_card else None
    into = row.to_account
    if into.loan_params is not None or (is_revolving(into) and row.status.is_settled):
        return into
    return None


@dataclass(frozen=True)
class BalancesTyped:
    """The days a balance was typed for each account asked about, each account read once."""

    _days: dict[int, frozenset[date]] = field(default_factory=dict)

    def between(self, account: Account, one: date, other: date) -> bool:
        """Whether one was typed for *account* that holds a row due on one day and not the other.

        Args:
            account: A card or a loan (:func:`counts_by_its_day`).
            one: A day.
            other: Another, before it or after it.

        Returns:
            ``True`` for a balance of the earlier day, or of any up to the day before the later
            one: a balance holds what is due on its own day.  The day a loan began, and the day
            an account's records opened, are among them.
        """
        if account.id not in self._days:
            self._days[account.id] = _days_typed_for(account)
        return any(
            min(one, other) <= day < max(one, other) for day in self._days[account.id]
        )


def _days_typed_for(account: Account) -> frozenset[date]:
    """Return each day a balance of *account*, a card or a loan, was typed for."""
    if account.loan_params is not None:
        return frozenset(
            fact.anchor_date for fact in load_loan_anchor_facts(account.loan_params)
        )
    return frozenset(
        fact.observed_on.civil for fact in cash_anchor_facts(account.id)
    )


__all__ = ["BalancesTyped", "counts_by_its_day"]
