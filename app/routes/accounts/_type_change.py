"""
Shekel Budget App -- What changing an account's type does to its balance, said after the save

Some accounts go by the last balance typed for them and some by their records, a typed
balance only checking those (:func:`app.services.account_projection.typed_balance_sets_it`,
ruling#5020).  The type says which, so changing it can change the balance: an interest savings
opened at $1,000.00 with $3,000.00 typed, changed to Savings, holds $1,000.00.  Nothing stored
moves, and changing the type back brings the $3,000.00 back.

The save says so (step#1226's Decision), at both doors that change a type: the account's own
form (:mod:`app.routes.accounts.crud`) and the edit of a type the owner made
(:mod:`app.routes.accounts.types`).  Each reads the balances before its write and calls
:func:`say_what_moved` after it.
"""

from collections.abc import Iterable
from decimal import Decimal
from typing import NamedTuple

from flask import flash
from flask_login import current_user

from app.models.account import Account
from app.services import liability_sign
from app.services.account_projection import (
    AccountProjectionKind,
    classify_account,
    typed_balance_sets_it,
)
from app.services.balance_at import BalanceContext, balance_at
from app.utils.dates import display_today
from app.utils.money import money_text, round_money

#: Why the balance is what it is now, by whether a typed balance sets it.
_WHY = {
    True: "this kind of account goes by the last balance you typed.",
    False: "a balance you type for this kind of account only checks what you have recorded.",
}


class _Held(NamedTuple):
    """What an account holds today, and by which of the two.

    Attributes:
        balance: Its balance, signed into the account.
        stated: The same as its own page states it (``$600.00 owed`` on a card's).
        sets_it: Whether a typed balance sets it.
    """

    balance: Decimal
    stated: str
    sets_it: bool


def balances_held(
    accounts: Iterable[Account], ctx: BalanceContext,
) -> dict[int, _Held]:
    """Return what each of *accounts* holds today, by its id.

    A loan is left out: its balance is no typed one's (ruling D4), and an account that holds
    any record cannot be changed into one or out of it.

    Args:
        accounts: The owner's accounts whose type a save changes.
        ctx: A read pass opened on the same side of the write as this call.

    Returns:
        The balances, for :func:`say_what_moved`.
    """
    held = {}
    for account in accounts:
        if classify_account(account) is AccountProjectionKind.AMORTIZING:
            continue
        balance = round_money(balance_at(account, ctx, display_today()))
        held[account.id] = _Held(
            balance, _stated(account, balance), typed_balance_sets_it(account),
        )
    return held


def _stated(account: Account, balance: Decimal) -> str:
    """Return *balance* as *account*'s own page states it, its word after it."""
    worded = liability_sign.worded_balance(account.account_type, balance)
    figure = money_text(worded.figure)
    return figure if worded.word is None else f"{figure} {worded.word}"


def say_what_moved(accounts: Iterable[Account], before: dict[int, _Held]) -> None:
    """Flash, for each account whose balance the change of type moved, what it is now and why.

    Only where the change is from one of the two kinds to the other.  Between two kinds a
    typed balance sets, that balance stands, and what still moves is the new kind's own
    estimate of growth since.

    Args:
        accounts: The accounts, the change of type committed.
        before: What :func:`balances_held` answered before it.
    """
    changed = [account for account in accounts if account.id in before]
    now = balances_held(changed, BalanceContext.build(current_user.id))
    for account in changed:
        was, held = before[account.id], now.get(account.id)
        if held is None or held.sets_it == was.sets_it or held.balance == was.balance:
            continue
        flash(
            f"The balance of '{account.name}' is now {held.stated}, and was {was.stated}: "
            f"{_WHY[held.sets_it]} Changing the type back brings the old balance back.",
            "warning",
        )
