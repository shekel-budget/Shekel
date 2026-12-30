"""
Shekel Budget App -- the item an owner sets aside for spending nobody has planned

His Unplanned money (ruling#7565, ruling#7566): one recurring expense, in every paycheck,
that his one-time expenses come out of
(``TransactionTemplate.takes_one_time_expenses``, step#6129).  This module says what such an
item must be, for each door that makes one or saves a change to it.  What a one-time expense
says of the money is :mod:`app.services.one_time_answer`'s.

Boundary discipline (``CLAUDE.md`` Architecture): no Flask import; each answer is the
sentence its door shows, and nothing is written here.
"""

from __future__ import annotations

from app import ref_cache
from app.enums import AcctTypeEnum, RecurrenceUnitEnum
from app.extensions import db
from app.models.account import Account
from app.models.transaction_template import TransactionTemplate
from app.models.user import UserSettings
from app.services.account_resolver import resolve_grid_account
from app.services.recurrence import recurrence_spec

#: What each refusal opens with, said with the item's name.
_IS_FOR = "'{name}' is the money you set aside for one-time expenses, so "


def refusal_of(definition: TransactionTemplate) -> str | None:
    """Return why *definition* may not be what a save leaves it, or ``None``.

    Asked of the item with the whole save written on it and not yet committed, an archived
    one too.  An item that takes no one-time expenses may be anything.  That it is the only
    one is asked where one is made or brought back (:func:`another_is_live`): no other save
    can make a second.

    **An expense, never "Unpaid until paid"**, now or from a later paycheck: a bill has no
    money left to take from, and Paid would record its whole amount as spent.  **In every
    paycheck**, as its owner asked and as the average shown beside its amount is counted.
    **On a checking account**, where the balance it protects is: its newest, since each
    earlier one was that when it was saved.

    Args:
        definition: The item, flushed.

    Returns:
        The sentence, or ``None`` where it may stand.
    """
    if not definition.takes_one_time_expenses:
        return None
    says = _IS_FOR.format(name=definition.name)
    if definition.is_income:
        return says + "it has to be an expense."
    setting = definition.leftover_setting
    answers = [setting.first, *(change.answer_id for change in setting.changes)]
    if not all(ref_cache.leftover_answer_is_pooled(answer) for answer in answers):
        return says + (
            "money left over has to go back to checking or carry over. It can't be unpaid "
            "until paid."
        )
    if not _repeats_every_paycheck(definition):
        return says + "it has to repeat every paycheck."
    account = db.session.get(Account, definition.newest_account_id)
    if account.account_type_id != ref_cache.acct_type_id(AcctTypeEnum.CHECKING):
        return says + "it has to be on a checking account."
    return None


def live_item(owner_id: int) -> TransactionTemplate | None:
    """Return the item *owner_id* sets money aside on now, or ``None`` where there is none.

    There is one at most (``uq_transaction_templates_one_takes_one_time_expenses``), and an
    archived one is not it.
    """
    return (
        db.session.query(TransactionTemplate)
        .filter(
            TransactionTemplate.user_id == owner_id,
            TransactionTemplate.takes_one_time_expenses.is_(True),
            TransactionTemplate.is_active,
        )
        .one_or_none()
    )


def account_of(owner_id: int, settings: UserSettings | None) -> Account | None:
    """Return the account *owner_id* sets money aside on, or would.

    The live item's; with none, the account his Budget grid opens on, which the form that
    makes one puts it on.  ``None`` for an owner with no account a grid can open on.

    Args:
        owner_id: The owner.
        settings: His settings, which say what the grid opens on.
    """
    live = live_item(owner_id)
    return resolve_grid_account(owner_id, settings) if live is None else live.newest_account


def another_is_live(owner_id: int) -> str | None:
    """Return why *owner_id* may not set money aside on one more item, or ``None``.

    One at a time (ruling#7566): a one-time expense says only that it comes out of the money
    set aside, so with two nothing would say which.  The database refuses a second; this
    says so first, so a door asks it before it adds the item or brings it back.

    Args:
        owner_id: The owner.

    Returns:
        The sentence naming the one there is, or ``None`` where there is none.
    """
    live = live_item(owner_id)
    if live is None:
        return None
    return (
        f"You already set money aside for one-time expenses, as '{live.name}', and there "
        f"can be only one at a time. Archive '{live.name}' first."
    )


def _repeats_every_paycheck(definition: TransactionTemplate) -> bool:
    """Whether *definition*'s schedule leaves out no paycheck between its start and its end.

    An end is no part of the question: giving it one is how its owner stops setting money
    aside.  A ceiling on a month's occurrences leaves out the third paycheck of a long month.
    """
    if not definition.recurs:
        return False
    spec = recurrence_spec(definition.recurrence_rule)
    return (
        spec.unit is RecurrenceUnitEnum.PERIOD
        and spec.interval_n == 1
        and spec.max_per_month is None
    )


__all__ = ["account_of", "another_is_live", "live_item", "refusal_of"]
