"""
Shekel Budget App -- What a save says of an account a typed balance only checks

On checking, and on savings whose interest is not estimated, typing a balance changes no
balance (ruling#5020), so what a save has to say is whether the bank and the records match,
and by how much if they do not (ruling#7032).

**A match is said at once, and a difference once nothing is left to tick** (step#1226's
Decision).  A save that has something to offer opens the list of it
(:func:`app.routes.accounts.reconcile.prompt_fragment`), and a bill still waiting there for
its tick reads as a difference until it is ticked, so that message comes with the list's own
save.  Both doors render it here, off a read pass opened after their write.
"""

from datetime import date
from decimal import Decimal

from flask import render_template
from flask_login import current_user

from app.models.account import Account
from app.services import cash_ledger, liability_sign
from app.services.balance_at import BalanceContext
from app.services.bank_check import Compared, bank_check, compared


def _toast(
    account: Account, answer: Compared, governing: "cash_ledger.AnchorPoint",
) -> str:
    """Return *answer* as the out-of-band toast.

    Args:
        account: The account.
        answer: The balance typed, compared.
        governing: The balance the account's page compares, the last by its day.  A message
            about an older one offers no link to a card that is not about it.

    Returns:
        The rendered fragment.
    """
    return render_template(
        "accounts/_bank_check_toast.html",
        account=account, compared=answer,
        typed=liability_sign.shown_figure(account.account_type, answer.typed),
        on_the_page=(
            (answer.typed, answer.day) == (governing.balance, governing.observed_on)
        ),
    )


def check_message(
    account: Account, typed: Decimal, day: date,
    governing: "cash_ledger.AnchorPoint", *, list_opened: bool,
) -> str:
    """Return what saving *typed*, a balance for *day*, has to say, or ``""``.

    Args:
        account: The owned, attached :class:`Account`.
        typed: The balance typed, signed into the account.
        day: The day it is for.
        governing: The balance the account's page compares (:func:`_toast`).
        list_opened: Whether the save opened the list of what could be ticked.

    Returns:
        The out-of-band toast, or ``""`` where a typed balance sets the account's balance,
        and for a difference the open list may yet settle.
    """
    answer = compared(
        account, BalanceContext.build(current_user.id), typed, day,
    )
    if answer is None or (list_opened and not answer.agrees):
        return ""
    return _toast(account, answer, governing)


def ticked_message(account: Account, governing: "cash_ledger.AnchorPoint") -> str:
    """Return the message once the list a typed balance opened is saved, or ``""``.

    Args:
        account: The owned, attached :class:`Account`.
        governing: The balance the list was for.

    Returns:
        The message, or ``""`` where a typed balance sets the account's balance and where a
        bank file imported since has answered it, which leaves nothing to compare.
    """
    check = bank_check(
        account, BalanceContext.build(current_user.id), current_user.settings,
    )
    if check is None or check.read_through is not None:
        return ""
    return _toast(account, check.last, governing)
