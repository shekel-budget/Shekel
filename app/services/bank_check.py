"""How an account that a typed balance only checks stands with its bank.

On checking, and on savings whose interest is not estimated, the records are the balance
and what the owner types is what they are checked against (ruling#5020).  This is what
the screens say of that, in one place for the budget grid, the dashboard and the
account's page (ruling#7032, ruling#7035):

* **what the bank should show today**: the records, less what was spent that it has not posted.
  It is the figure the owner holds against his bank's available balance;
* **how the last check came out**: the last balance he typed beside the records for its
  day, until a file imported since covers that day, and from then on that file.

**Money-neutral.**  Every figure is the balance seam's
(:func:`~app.services.balance_at.records_balance_at`,
:func:`~app.services.balance_at.cash_outstanding_difference`); this subtracts nothing the
seam has not named and writes nothing.

Services-boundary discipline (``CLAUDE.md`` Architecture): plain data in, plain data out,
no Flask import.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from app.models.account import Account
from app.models.user import UserSettings
from app.services import balance_at
from app.services.account_projection import typed_balance_sets_it
from app.services.bank_file_coverage import answered_through
from app.services.liability_sign import asks_owed
from app.utils.money import ZERO

#: How many days old a check may be before the screens warn of it, for an owner with no
#: settings row (``user_settings.anchor_staleness_days`` is his own answer).
_DEFAULT_STALENESS_DAYS = 14


@dataclass(frozen=True)
class Compared:
    """A balance typed for a day, beside what the account's records say it could hold.

    Attributes:
        typed: The balance typed, signed into the account.
        day: The day it is for.
        difference: What was typed less what the records come to: negative where the bank
            has less.
        owes: Whether the account is a debt, whose sentences say what is owed.
    """

    typed: Decimal
    day: date
    difference: Decimal
    owes: bool

    @property
    def agrees(self) -> bool:
        """Return whether the bank and the records match, to the cent."""
        return self.difference == ZERO

    @property
    def apart(self) -> Decimal:
        """Return how far apart they are, which has no sign."""
        return abs(self.difference)

    @property
    def side(self) -> str:
        """Return which way the bank is from the records, in the account's words.

        A debt's bank holding less has him owing more: $100.00 owed by the records and
        $120.00 typed is ``-120 - (-100) = -20``, "$20.00 more owed".
        """
        bank_has_less = self.difference < ZERO
        if self.owes:
            return "more owed" if bank_has_less else "less owed"
        return "less" if bank_has_less else "more"


@dataclass(frozen=True)
class BankCheck:
    """What an account's bank should show today, and how the last check of it came out.

    Attributes:
        shows: What the bank should show today, signed into the account: every record by
            today, less what the owner spent that the bank has not posted.
        not_posted: What that came to, an amount spent: positive, or ``0.00``.
        last: The last balance typed, compared for its own day.
        read_through: The last day the account's files cover, once one imported since the
            balance was typed covers its day, which ends the question the balance asked;
            ``None`` until then.
        is_old: Whether the last check is older than the owner's settings let it be.
    """

    shows: Decimal
    not_posted: Decimal
    last: Compared
    read_through: date | None
    is_old: bool

    @property
    def apart(self) -> bool:
        """Return whether the last check found a difference that still stands."""
        return self.read_through is None and not self.last.agrees

    @property
    def warns(self) -> bool:
        """Return whether the owner has something to look at: a difference, or an old check."""
        return self.apart or self.is_old


def is_old(day: date, settings: UserSettings | None, as_of: date) -> bool:
    """Return whether *day* is longer ago than the owner lets a balance go unchecked.

    Args:
        day: The day the balance was true for.
        settings: The owner's settings, or ``None`` where he has no row.
        as_of: The read pass's day.

    Returns:
        Whether more than ``anchor_staleness_days`` days have passed since.
    """
    allowed = (
        _DEFAULT_STALENESS_DAYS if settings is None else settings.anchor_staleness_days
    )
    return (as_of - day).days > allowed


def compared(
    account: Account, ctx: balance_at.BalanceContext, typed: Decimal, day: date,
) -> Compared | None:
    """Return *typed*, a balance for *day*, beside what the account's records come to.

    Args:
        account: The account, attached and belonging to ``ctx.user_id``.
        ctx: The read pass.
        typed: The balance, signed into the account.
        day: The day it is for, never past the pass's own.

    Returns:
        The :class:`Compared`, or ``None`` where a typed balance sets the account's balance.
    """
    if typed_balance_sets_it(account):
        return None
    records = balance_at.records_balance_at(account, ctx, day)
    return Compared(
        typed=typed, day=day, difference=typed - records.balance,
        owes=asks_owed(account.account_type),
    )


def bank_check(
    account: Account, ctx: balance_at.BalanceContext, settings: UserSettings | None,
) -> BankCheck | None:
    """Return how *account* stands with its bank today.

    Args:
        account: The account, attached and belonging to ``ctx.user_id``.
        ctx: The read pass, whose day is today.
        settings: The owner's settings, which say when a check is old.

    Returns:
        The :class:`BankCheck`, or ``None`` where a typed balance sets the account's balance
        (:func:`~app.services.account_projection.typed_balance_sets_it`), and for an account
        nobody has typed one for, which has not been checked.
    """
    if typed_balance_sets_it(account):
        return None
    typed = balance_at.cash_outstanding_difference(account, ctx)
    if typed is None:
        return None
    today = balance_at.records_balance_at(account, ctx, ctx.as_of)
    read_through = answered_through(account.id, typed.asserted_on, typed.asserted_at)
    return BankCheck(
        shows=today.balance,
        not_posted=-today.not_posted,
        last=Compared(
            typed=typed.asserted, day=typed.asserted_on, difference=typed.amount,
            owes=asks_owed(account.account_type),
        ),
        read_through=read_through,
        is_old=is_old(
            typed.asserted_on if read_through is None else read_through,
            settings, ctx.as_of,
        ),
    )


__all__ = ["BankCheck", "Compared", "bank_check", "compared", "is_old"]
