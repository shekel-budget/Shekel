"""
Shekel Budget App -- a purchase its owner is trying, which nobody has saved

An owner asks whether he can afford something before he buys it (step#7085).  The answer is
his balances with it bought, so a read pass can hold one such purchase
(:meth:`app.services.balance_at.BalanceContext.build`) and every balance it gives counts it.
Nothing is written: the purchase is a value the pass holds, gone when the page is drawn.

**It is money spent on its own day.**  Bought today, it is gone today.  An unpaid row is not:
it is money still to go, which leaves tomorrow at the earliest, so a balance that is short
today would have read as fine.  So it is no row, saved or not, and each reader of a plan is
told what it is (:data:`app.services.balance_at._cash_plan._PlanItem`).

**On a card it is a purchase nobody has seen post**, which no balance typed for the card is
taken to hold (ruling#5060).

**It is not filed anywhere.**  It has no category, no due date and no row the books could
name.  So what adds up recorded money alone
(:func:`app.services.balance_at.expenses_paid_from`) leaves it out, since nobody has spent it,
and what files each amount under its row (the Budget grid's columns) fails on it.  A pass that
holds one is asked for balances, card payments and what is set aside, which is all
:mod:`app.services.purchase_answer` asks it.

Boundary discipline (``CLAUDE.md`` Architecture): no Flask import, no write and no clock: what
day it is comes from the read pass.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import TYPE_CHECKING, ClassVar

from app import ref_cache
from app.enums import AcctTypeEnum, OneTimeAnswerEnum
from app.models.account import Account
from app.services.account_projection import is_revolving
from app.services.one_time_answer import terms_as_picked, terms_when_added

if TYPE_CHECKING:
    # Type-only: the read pass holds this value, so its module imports this one.
    from app.services.balance_at import BalanceContext


@dataclass(frozen=True)
class TriedPurchase:
    """One purchase an owner is trying, as a read pass holds it.

    Built by :func:`tried_purchase`, which works out what it comes out of.

    Attributes:
        account: The checking account or the card it would be bought from.
        amount: What it costs, above zero.
        day: The day it would be bought.
        comes_out_of: The saved paycheck whose Unplanned money it comes out of, or ``None``
            where it is on top of that money.  Set whether or not anything is set aside
            there, as a saved expense's answer is.
    """

    #: What a list that shows it calls it.
    name: ClassVar[str] = "The purchase you're trying"
    #: Money out, as every purchase is.
    is_income: ClassVar[bool] = False

    account: Account
    amount: Decimal
    day: date
    comes_out_of: int | None

    def __post_init__(self) -> None:
        """Refuse an account nobody tries a purchase from.

        One is bought from checking or on a card (step#7085's decision of 2026-12-30).  On a
        loan it would be counted nowhere, since no fold of a plan reads a loan, and so read
        as affordable.

        Raises:
            ValueError: The account is neither.
        """
        if not is_bought_from(self.account):
            raise ValueError(
                f"A purchase can be tried from checking or on a card, and account "
                f"{self.account.id} is neither."
            )


def is_bought_from(account: Account) -> bool:
    """Return whether a purchase can be tried from *account*: it is checking, or a card."""
    return is_revolving(account) or (
        account.account_type_id == ref_cache.acct_type_id(AcctTypeEnum.CHECKING)
    )


def tried_purchase(
    account: Account, amount: Decimal, day: date, ctx: BalanceContext,
    picked: OneTimeAnswerEnum | None = None,
) -> TriedPurchase:
    """Return a purchase as a read pass holds it, on the side adding it for real would put it.

    An expense added to the running paycheck comes out of its Unplanned money, and one added
    to a paycheck that has not begun is on top of it
    (:func:`~app.services.one_time_answer.terms_when_added`), unless its owner says otherwise.

    Args:
        account: The checking account or the card it would be bought from.
        amount: What it costs, above zero, which the form that takes it checks.
        day: The day it would be bought.
        ctx: The owner's read pass without it, which has his paychecks and says what day it is.
        picked: Whether he says it comes out of Unplanned money, or ``None`` where he has left
            that as adding it would have it.

    Returns:
        The :class:`TriedPurchase`, for a second pass opened with it.

    Raises:
        ValueError: None of the owner's saved paychecks covers *day*.  Balances past the last
            of them are an estimate from what repeats, which holds no single purchase, so it
            would be counted nowhere and read as affordable.
    """
    period = ctx.calendar().period_containing(day)
    if period is None:
        raise ValueError(
            f"No saved paycheck covers {day}, so a purchase tried then cannot be counted. "
            f"Ask for a day inside the owner's saved paychecks."
        )
    terms = terms_as_picked(
        terms_when_added(is_income=False, payday=period.start_date, today=ctx.as_of), picked,
    )
    comes_out = terms.answer is OneTimeAnswerEnum.COMES_OUT
    return TriedPurchase(account, amount, day, period.period_id if comes_out else None)


__all__ = ["TriedPurchase", "is_bought_from", "tried_purchase"]
