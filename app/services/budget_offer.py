"""
Shekel Budget App -- the amount to use instead, where what a budget comes to clearly says one

:mod:`app.services.budget_check` says which budgets are off.  This suggests an amount for those
whose own rounds say which, and keeps one its owner turned down (step#7650):

* **a bill**: its price, charged twice running.  One that varies, such as electricity, is
  suggested nothing: an average is no month's bill;
* **anything bought**: the average in whole dollars, after 8 rounds, where it is further from the
  amount than chance explains, 3 standard errors.  What comes once or twice a year never has 8,
  so its line says what the last one came to and suggests nothing;
* **the money set aside for one-time expenses** (ruling#7921): the same, past 1.5 standard errors,
  since spending that swings so much never passes 3.

    past chance = the gap is more than k times (the standard deviation / the root of the rounds)

**One turned down is suggested again only when it says something new**: what the item comes to has
gone clearly past it, or is now on the other side of the amount kept.  For a bill, another price.
It stands only while the item still has the amount its owner kept.

Nothing here sets an amount: using one is the item form's own save.

Boundary discipline (``CLAUDE.md`` Architecture): plain data in and out, no Flask import.  The
caller commits.
"""

from __future__ import annotations

from decimal import Decimal
from statistics import variance

from app.exceptions import ValidationError
from app.services.budget_check import BudgetKind, BudgetLine, is_far_from
from app.utils.money import ZERO, round_money_to_dollar

#: How many rounds an average is of before it says an amount.
_ENOUGH_ROUNDS = 8

#: How many standard errors off an average is before chance does not explain it.
_PAST_CHANCE = Decimal("3")

#: The same for one-time expenses, which swing from nothing to a month's pay (module docstring).
_PAST_CHANCE_ONE_TIME = Decimal("1.5")


def suggested(line: BudgetLine) -> Decimal | None:
    """Return the amount to use instead of *line*'s, or ``None`` where none is suggested.

    Args:
        line: The budget and what it has come to.

    Returns:
        The amount, never the one planned now: a bill's to the cent, any other in whole dollars.
    """
    amount = _what_it_says(line)
    return None if amount is None or _was_turned_down(line) else amount


def turn_down(line: BudgetLine, amount: Decimal) -> None:
    """Keep *amount* as one *line*'s owner turned down for the amount it has now.

    Args:
        line: The budget, as it stands now.
        amount: The amount he was shown.

    Raises:
        ValidationError: It is no longer what is suggested, so he turned down another figure.
    """
    if suggested(line) != amount:
        raise ValidationError(
            f"What Shekel suggests for {line.item.name} has changed since this page was drawn. "
            "Look at it again."
        )
    line.item.amount_turned_down = amount
    line.item.amount_kept = line.planned.amount


def _what_it_says(line: BudgetLine) -> Decimal | None:
    """Return the amount *line*'s rounds say, whether or not it was turned down."""
    if not line.is_off:
        return None
    if line.kind is BudgetKind.BILL:
        return line.price
    if len(line.came) < _ENOUGH_ROUNDS or not _is_clearly_past(line, line.planned.amount):
        return None
    amount = round_money_to_dollar(line.comes_to)
    # Refunds alone can take an average below zero, which is no amount to set aside.
    return None if amount < ZERO or amount == line.planned.amount else amount


def _is_clearly_past(line: BudgetLine, figure: Decimal) -> bool:
    """Return whether *line*'s average is further from *figure* than chance explains."""
    errors = _PAST_CHANCE_ONE_TIME if line.kind is BudgetKind.ONE_TIME else _PAST_CHANCE
    spread = variance(one.amount for one in line.came)
    return is_far_from(line.comes_to, figure) and (
        (line.comes_to - figure) ** 2 * len(line.came) > errors ** 2 * spread
    )


def _was_turned_down(line: BudgetLine) -> bool:
    """Return whether its owner has said no to what *line* says now (module docstring)."""
    refused, kept = line.item.amount_turned_down, line.item.amount_kept
    if refused is None or kept != line.planned.amount:
        return False
    if line.kind is BudgetKind.BILL:
        return line.price == refused
    if (refused > kept) is not line.is_over:
        return False
    has_gone_past = abs(line.gap) > abs(refused - kept)
    return not (has_gone_past and _is_clearly_past(line, refused))


__all__ = ["suggested", "turn_down"]
