"""
Shekel Budget App -- the items whose money is a tax return's

A refund, or the tax owed, federal and state apart: four recurring items at most, each naming
the return its money comes from (``TransactionTemplate.tax_return_kind_id``, step#7648).  Its
rows are priced by the Taxes tab's own figure for the year before each one's date
(``AmountRule.TAX_RETURN``), so this module says what such an item must be for that date to
say one tax year and no other, for each door that saves a change to it or brings it back, and
which of the four an owner has (:func:`live_items`).

Boundary discipline (``CLAUDE.md`` Architecture): no Flask import; each answer is the
sentence its door shows, and nothing is written here.
"""

from __future__ import annotations

from collections import Counter
from itertools import takewhile

from app import ref_cache
from app.enums import RecurrenceUnitEnum, TaxReturnKindEnum
from app.extensions import db
from app.models.transaction_template import TransactionTemplate
from app.services._line_dates import endless
from app.services.balance_at import BalanceContext
from app.services.recurrence import occurrences, recurrence_spec
from app.services.template_amount_service import is_tax_return_template
from app.utils.dates import CALENDAR_DATE_MAX

#: What each refusal opens with, said with the item's name.
_FOLLOWS = "'{name}' follows your Taxes tab, so "


def refusal_of(definition: TransactionTemplate, ctx: BalanceContext) -> str | None:
    """Return why *definition* may not be what a save leaves it, or ``None``.

    Asked of the item with the whole save written on it and not yet committed, an archived one
    too.  An item of no tax return may be anything.

    **Once a year, and no two dates in one calendar year.**  A tax year is settled in the next
    calendar year, so the date says which one a row is
    (:func:`~app.services.tax_refund.tax_year_settled_on`), and two dates in one year would
    count one refund twice.  A year with none is its owner's to leave out.

    **Tax owed stays unpaid until it is paid.**  Its amount is one tax year's, so there is no
    money left over to carry to another paycheck, which no tax year would price.

    Args:
        definition: The item, flushed.
        ctx: The save's read pass, for the owner's paychecks.

    Returns:
        The sentence, or ``None`` where it may stand.
    """
    if not is_tax_return_template(definition):
        return None
    says = _FOLLOWS.format(name=definition.name)
    if not _repeats_once_a_year(definition):
        return says + "it has to repeat once a year."
    year = _year_with_two(definition, ctx)
    if year is not None:
        return says + (
            f"it can come only once in a calendar year. These dates would put two in {year}."
        )
    if not definition.is_income and _has_money_left_over(definition):
        return says + "it has to stay unpaid until you pay it."
    return None


def refuses_the_type(definition: TransactionTemplate) -> str | None:
    """Return why *definition* may not turn from income to an expense, or back, or ``None``.

    Its type says which half of the return's figure it is, what comes back or what is owed, and
    the other half has an item of its own.  Asked before the change is written.
    """
    if not is_tax_return_template(definition):
        return None
    return _FOLLOWS.format(name=definition.name) + (
        "it can't be changed between income and expense."
    )


def live_items(user_id: int) -> dict[tuple[TaxReturnKindEnum, bool], TransactionTemplate]:
    """Return the items *user_id*'s plan counts their returns by, none of them archived.

    Args:
        user_id: The owner.

    Returns:
        ``{(the return, whether it is the refund): item}``, four at most.
    """
    items = (
        db.session.query(TransactionTemplate)
        .filter(
            TransactionTemplate.user_id == user_id,
            TransactionTemplate.tax_return_kind_id.is_not(None),
            TransactionTemplate.is_active,
        )
    )
    return {
        (ref_cache.tax_return_kind_member(item.tax_return_kind_id), item.is_income): item
        for item in items
    }


def another_is_live(definition: TransactionTemplate) -> str | None:
    """Return why *definition* may not be added or brought back, or ``None``.

    A return has one refund and one amount owed, so a second live item of either would count
    each year's money twice.  The database refuses one
    (``uq_transaction_templates_one_live_item_of_a_tax_return``); this says so first.

    Args:
        definition: The item, archived or not added yet.  One of no tax return is never refused.

    Returns:
        The sentence naming the one there is, or ``None`` where there is none.
    """
    if not is_tax_return_template(definition):
        return None
    kind = ref_cache.tax_return_kind_member(definition.tax_return_kind_id)
    live = live_items(definition.user_id).get((kind, definition.is_income))
    if live is None:
        return None
    return (
        f"Your plan already counts this, as '{live.name}', and there can be only one at a "
        f"time. Archive '{live.name}' first."
    )


def _repeats_once_a_year(definition: TransactionTemplate) -> bool:
    """Whether *definition*'s schedule, as it stands now, is every one year.

    It always has one: a bill's or an income's form refuses to take it away.
    """
    spec = recurrence_spec(definition.recurrence_rule)
    return spec.unit is RecurrenceUnitEnum.YEAR and spec.interval_n == 1


def _year_with_two(definition: TransactionTemplate, ctx: BalanceContext) -> int | None:
    """Return the first calendar year *definition*'s dates fall in twice, or ``None``.

    From its first date to the second of its current ones: each later one is a year after the
    one before it.  Its end is left out of the question, since it can be moved later.
    """
    resolved = ctx.resolved_recurrence_of(definition.recurrence_rule)
    if resolved is None:
        return None
    last = resolved.newest.from_place + 1
    years = Counter(
        one.day.year for one in takewhile(
            lambda one: one.place_in_line <= last,
            occurrences(endless(resolved), ctx.calendar(), through=CALENDAR_DATE_MAX),
        )
    )
    return min((year for year, dates in years.items() if dates > 1), default=None)


def _has_money_left_over(definition: TransactionTemplate) -> bool:
    """Whether *definition* is an expense money is left over from, now or from a later paycheck."""
    setting = definition.leftover_setting
    return any(
        ref_cache.leftover_answer_is_pooled(answer)
        for answer in (setting.first, *(change.answer_id for change in setting.changes))
    )


__all__ = ["another_is_live", "live_items", "refusal_of", "refuses_the_type"]
