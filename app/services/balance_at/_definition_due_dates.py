"""WHERE A DUE-DATE REPEAT'S DATES COME FROM -- the card it pays into.

Plan step ``credit_card:CC-6``, its task#2787 (ruling#2671: a card
payment's dates are its repeat, and a new repeat is each statement's due
date, worked out from the card's dated terms).  The recurrence package walks
such a repeat over a :class:`~app.services.card_statement.DueDateSchedule`
it never loads (``recurrence._occurrence``): the pure package reads no
database, and a value without the schedule is refused there rather than
walked as a payment that never falls due.  This module answers where the
schedule comes from: :func:`definition_due_dates`, read beside the books
floor by :meth:`~app.services.balance_at.BalanceContext.resolved_for` and by
every other caller of the one composition
(:func:`~app.services.balance_at.resolved_with_books`), which lays it on
the resolved value.

**The dates are the DESTINATION's, read every pass and stored nowhere.**  A
due date is a day the card's terms decide, and the owner restates terms (a
mistyped due day corrected in place, or a new version from a day on), so a
copy of it on the rule would be a second home with no reconciler
(``CLAUDE.md`` rule 14) -- the ruling's own words were that nothing should
remember a day.  Read here on every pass, a terms change moves the walk on
the next one with nothing to keep in step (re-placing the rows a pass already
stored is task#2675's).

**A payment moved to another card from a day on takes each card's dates while it is on it**
(step#5218, **ruling#5374**), so the answer is by the day
(:func:`~app.services.card_statement.due_dates_of_each_card` walks it).

**One that repeats on due dates now and pays no configured card is refused**,
with :class:`~app.services.recurrence.RecurrenceResolutionError` naming the
account: no destination at all (a transaction template, a payroll line's
rule), an account that is not revolving, or a card with no terms (dormant,
design 3.4, so it has no statement to fall due).  Each is a state the write
doors refuse (task#2788), so here it is a broken invariant, and the read side
fails loudly on one rather than walking it as no dates -- the disposition the
resolver takes for a stored cadence it cannot model.  An older repeat on the due dates of a
card the payment has left names none for the days it is on no card.

**Why a module of its own**: :mod:`._definition_books` answers which books
bound a definition, a fact about every account it moves money in; this
answers which days a repeat falls on, a fact about the one account it pays,
and only for one unit.  The composition that attaches both stays there.

Services-boundary discipline (``CLAUDE.md`` Architecture): plain data in,
plain values out; no Flask symbol, no writes, no clock.
"""

from __future__ import annotations

from app.models.account import Account
from app.services.account_projection import is_revolving
from app.services.card_statement import DueDateSchedule
from app.services.card_terms import due_dates_of_account
from app.services.definition_accounts import MoneyAccounts, accounts_of
from app.services.recurrence import (
    AuthoredLine,
    RecurrenceResolutionError,
    follows_card_due_dates,
)
from app.services.recurring_transfer_query import account_paid_into, destination_account
from app.utils.by_day import ByDay


def definition_due_dates(
    line: AuthoredLine, definition: object | None,
    memo: "dict[int, DueDateSchedule]",
) -> ByDay[DueDateSchedule | None]:
    """Return the due dates of the card *line* pays, by the day it pays it.

    Each card's terms are read once per *memo* -- the caller's, one per read
    pass -- so a render resolving several repeats into one card pays one
    read, and the value handed back for two of them is the same schedule.

    Args:
        line: The authored line.  Only its units are read: a line none of whose terms
            repeat on the due date is answered without a query.
        definition: What moves the money: a transfer template, the form
            preview's unsaved definition, or anything else
            :func:`~app.services.definition_accounts.accounts_of`
            reads the accounts of -- assumed the pass owner's, as the
            books floor assumes its accounts are.  ``None`` for a payroll
            line's rule.
        memo: The pass's ``card account id -> schedule`` memo, filled here.
            An account with no due dates is not memoised, so its refusal fires on every call.

    Returns:
        For each day, the schedule of the card it pays then; ``None`` for the days it pays
        none, and for every line none of whose terms repeat on a due date.

    Raises:
        RecurrenceResolutionError: The line repeats on due dates now, and what it pays now is
            not a configured card: none named, not revolving, or no terms.
    """
    if not any(follows_card_due_dates(unit) for unit in line.units):
        return ByDay(None)

    def paid_on(accounts: MoneyAccounts) -> DueDateSchedule | None:
        """Return the due dates of the card *accounts* pay, each card's read once."""
        account = account_paid_into(accounts)
        if account is None:
            return None
        if account.id not in memo:
            due_dates = due_dates_of_account(account)
            if due_dates is None:
                return None
            memo[account.id] = due_dates
        return memo[account.id]

    found = accounts_of(definition).map(paid_on)
    if found.newest is None and follows_card_due_dates(line.newest.unit):
        raise RecurrenceResolutionError(_why_none(destination_account(definition)))
    return found


def _why_none(account: Account | None) -> str:
    """Return why a repeat on each statement's due date has no dates on *account*.

    Args:
        account: What it pays now, which is no configured card.

    Returns:
        The refusal's sentence.
    """
    if account is None:
        return (
            "A repeat on each statement's due date pays no account: only a "
            "transfer into a credit card repeats on its due dates, so there "
            "is no card whose due dates it could fall on."
        )
    if not is_revolving(account):
        return (
            f"A repeat on each statement's due date pays account {account.id}, "
            f"which is not a credit card: only a card has statements to fall "
            f"due."
        )
    return (
        f"A repeat on each statement's due date pays card {account.id}, "
        f"which has no terms yet: its due dates are worked out from its "
        f"terms, so it has none to fall on until they are stated."
    )
