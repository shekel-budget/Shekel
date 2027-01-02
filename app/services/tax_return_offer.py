"""
Shekel Budget App -- Counting a tax refund in the balances to come

The Taxes tab offers to count the year's refunds in checking (step#7648): each from a day its
owner may change, and nothing moves until they say yes.  :func:`refund_offer` says what is
offered and what each day picked would count; :func:`count_refunds` is the yes.

**The day says the year.**  A refund is always the one for the tax year before its day
(:func:`~app.services.tax_refund.tax_year_settled_on`), so each refund offered begins with the
next one still to come, and a day whose refund already came is refused, naming it.  A yes after
the item was archived cannot count one year twice.

**A yes makes the pair.**  The plan holds a return by two items, the refund and the tax owed
(:meth:`~app.services.tax_refund.TaxYears.half_of`), so in a year the return turns out the other
way the bill is already there.

**Neither is made where its name is taken** (step#6532): one name is one item, so an item the
owner holds by it, one of these they archived too, is said on the form and the yes refused.

Services-boundary discipline (``CLAUDE.md`` Architecture): no Flask import, and no commit.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, replace
from datetime import date
from decimal import Decimal
from typing import NamedTuple

from app import ref_cache
from app.enums import LeftoverAnswerEnum, RecurrenceUnitEnum, TaxReturnKindEnum, TxnTypeEnum
from app.extensions import db
from app.models.account import Account
from app.models.transaction_template import TransactionTemplate
from app.services import category_service, recurrence_engine
from app.services.balance_at import BalanceContext
from app.services.generation_schedule import GenerationSchedule
from app.services.item_of_a_name import ItemName, name_in_use
from app.services.recurrence import RecurrenceSpec, RowsComeOn, author_rule
from app.services.tax_refund import tax_year_settled_on
from app.services.tax_return_items import live_items
from app.services.tax_return_outlook import recorded_on
from app.services.uncovered_tax_year import UncoveredTaxYear
from app.utils.dates import day_in_words
from app.utils.money import ZERO


class _MonthDay(NamedTuple):
    """A day of any year."""

    month: int
    day: int

    def in_year(self, year: int) -> date:
        """Return it in *year*."""
        return date(year, self.month, self.day)


#: The day each refund is offered for, which its owner may change (step#7648's spec).
_USUAL_DAY = {
    TaxReturnKindEnum.FEDERAL: _MonthDay(3, 15),
    TaxReturnKindEnum.STATE: _MonthDay(4, 15),
}

#: The day the tax owed on either return is due.
_TAX_IS_DUE = _MonthDay(4, 15)



class _Half(NamedTuple):
    """One of the two items a yes makes for a return.

    Attributes:
        called: Its name, after the return's own.
        txn_type: Whether its money comes in or goes out.
        category: Where it is filed, as ``(group, name)``: its owner can move it.
    """

    called: str
    txn_type: TxnTypeEnum
    category: tuple[str, str]

    @property
    def is_refund(self) -> bool:
        """Whether it is what comes back, and not what is owed."""
        return self.txn_type is TxnTypeEnum.INCOME


_HALVES = (
    _Half("tax refund", TxnTypeEnum.INCOME, ("Income", "Tax Refund")),
    _Half("tax owed", TxnTypeEnum.EXPENSE, ("Financial", "Income Tax")),
)


@dataclass(frozen=True)
class RefundChoice:
    """One return's refund as the offer has it: from which day, and what the first is.

    Attributes:
        kind: The return.
        state_code: The state the filer's state return goes to.
        day: The day picked, or ``None`` where none was.
        refund: What the return the day settles comes to, below zero where tax is owed;
            ``None`` where there is no day, one out of reach, or a year that cannot be worked
            out.
        refusal: Why the refund cannot be counted, from that day or from any, or ``None``.
    """

    kind: TaxReturnKindEnum
    state_code: str
    day: date | None
    refund: Decimal | None
    refusal: str | None

    @property
    def year(self) -> int | None:
        """The tax year of the refund that comes on :attr:`day`."""
        return None if self.day is None else tax_year_settled_on(self.day)

    @property
    def tax(self) -> Decimal | None:
        """What is owed where :attr:`refund` is below zero, as an amount; else ``None``."""
        return -self.refund if self.refund is not None and self.refund < ZERO else None

    @property
    def return_name(self) -> str:
        """The return as a sentence says it: ``federal``, or the state's letters."""
        return return_name(self.kind, self.state_code)

    @property
    def title(self) -> str:
        """The return as a name opens with it: ``Federal``, or the state's letters."""
        return self.return_name[0].upper() + self.return_name[1:]

    @property
    def tax_due(self) -> date:
        """The day tax owed on the same return would be due."""
        return _TAX_IS_DUE.in_year(self.day.year)


@dataclass(frozen=True)
class RefundOffer:
    """The refunds an owner can say yes to counting.

    Attributes:
        account: Where they are counted: the account the Budget page is on.
        choices: One for each return whose refund the plan does not count, never empty.
        days: The first and the last day one may be picked for.
    """

    account: Account
    choices: tuple[RefundChoice, ...]
    days: tuple[date, date]

    @property
    def is_refused(self) -> bool:
        """Whether any of :attr:`choices` cannot be counted as it is picked."""
        return any(choice.refusal is not None for choice in self.choices)

    @property
    def year_not_worked_out(self) -> int | None:
        """The first tax year the offer waits for, or ``None`` where it waits for none.

        Asked of an offer on its usual days: a yes would be refused, naming the year.
        """
        return min(
            (choice.year for choice in self.choices if choice.refund is None), default=None,
        )


def return_name(kind: TaxReturnKindEnum, state_code: str) -> str:
    """Return *kind*'s return as a sentence says it: ``federal``, or the state's letters."""
    return {TaxReturnKindEnum.FEDERAL: "federal", TaxReturnKindEnum.STATE: state_code}[kind]


def refund_offer(
    ctx: BalanceContext,
    account: Account | None,
    picked: Mapping[TaxReturnKindEnum, date | None] | None = None,
) -> RefundOffer | None:
    """Return the refunds the plan does not count yet, each from its day.

    Args:
        ctx: The page's read pass.
        account: The account they would be counted in, or ``None`` where the owner has none a
            refund could be paid into.
        picked: The day picked for a return, ``None`` where its box holds no day.  A return
            it does not name is offered on its usual day.

    Returns:
        The :class:`RefundOffer`; ``None`` where there is nothing to offer: every refund is
        counted, no job or paycheck is there to work one out from, or there is no account.

    Raises:
        BaselineMissingError: This pass has no baseline scenario.
    """
    state_code = ctx.amounts().tax_years.state_code
    if account is None or state_code is None or ctx.calendar().opening_bound() is None:
        return None
    live = live_items(ctx.user_id)
    usual = {
        kind: _next_usual_day(kind, ctx)
        for kind in TaxReturnKindEnum if (kind, True) not in live
    }
    if not usual:
        return None
    last = max(ctx.as_of.year + 1, *(day.year for day in usual.values()))
    days = (ctx.as_of, date(last, 12, 31))
    choices = (
        _choice(kind, state_code, day, days, ctx)
        for kind, day in {**usual, **_of_those(usual, picked or {})}.items()
    )
    return RefundOffer(
        account=account, days=days,
        choices=tuple(
            choice if choice.refusal is not None
            else replace(choice, refusal=_name_refusal(choice, account, live))
            for choice in choices
        ),
    )


def count_refunds(offer: RefundOffer, ctx: BalanceContext) -> None:
    """Put each refund of *offer* in the plan from its day, every year, and the tax beside it.

    The tax owed is due April 15 of the same year as the refund's first day, every year.  A
    half the plan has already, its other archived, is left as it is.  Neither has a price: the
    tax year's own figure is what each row is worth.

    Args:
        offer: What the owner said yes to, none of it refused.
        ctx: The request's read pass.  What it has already answered does not hold the new
            items, so the page after the yes is drawn on a new one.

    Raises:
        BaselineMissingError: This pass has no baseline scenario.
    """
    live = live_items(ctx.user_id)
    for choice in offer.choices:
        for half in _HALVES:
            if (choice.kind, half.is_refund) in live:
                continue
            item = TransactionTemplate(
                user_id=ctx.user_id,
                newest_account_id=offer.account.id,
                category_id=category_service.category_named(ctx.user_id, *half.category).id,
                transaction_type_id=ref_cache.txn_type_id(half.txn_type),
                leftover_answer_id=ref_cache.leftover_answer_id(
                    LeftoverAnswerEnum.UNPAID_UNTIL_PAID,
                ),
                name=_name_of(choice, half),
                tax_return_kind_id=ref_cache.tax_return_kind_id(choice.kind),
            )
            _repeat_every_year(item, choice.day if half.is_refund else choice.tax_due, ctx)


def _name_of(choice: RefundChoice, half: _Half) -> str:
    """Return what *half* of *choice*'s return is called."""
    return f"{choice.title} {half.called}"


def _name_refusal(
    choice: RefundChoice, account: Account,
    live: Mapping[tuple[TaxReturnKindEnum, bool], TransactionTemplate],
) -> str | None:
    """Return why *choice*'s items cannot be made on *account*, or ``None``.

    Args:
        choice: The return.
        account: Where they would be counted.
        live: The items the plan has already, which a yes leaves as they are.
    """
    for half in _HALVES:
        category = category_service.held_category(account.user_id, *half.category)
        # A category not made yet files nothing, so no item is in it by any name.
        if (choice.kind, half.is_refund) in live or category is None:
            continue
        refusal = name_in_use(
            ItemName(
                user_id=account.user_id, account_id=account.id,
                transaction_type_id=ref_cache.txn_type_id(half.txn_type),
                category_id=category.id, name=_name_of(choice, half),
            ),
            typed=False,
        )
        if refusal is not None:
            return refusal
    return None


def _repeat_every_year(item: TransactionTemplate, first: date, ctx: BalanceContext) -> None:
    """Save *item*, once a year from *first*, with its rows in the saved paychecks."""
    db.session.add(item)
    db.session.flush()
    author_rule(
        RecurrenceSpec(user_id=ctx.user_id, unit=RecurrenceUnitEnum.YEAR, starts_on=first),
        ctx.calendar(), item,
    )
    recurrence_engine.generate_for_template(
        item, GenerationSchedule.for_pass(ctx, comes_on=RowsComeOn(first)), ctx.scenario_id,
    )


def _of_those(
    offered: Mapping[TaxReturnKindEnum, date],
    picked: Mapping[TaxReturnKindEnum, date | None],
) -> dict[TaxReturnKindEnum, date | None]:
    """Return *picked* for the returns *offered* alone: one counted since is offered no more."""
    return {kind: day for kind, day in picked.items() if kind in offered}


def _next_usual_day(kind: TaxReturnKindEnum, ctx: BalanceContext) -> date:
    """Return *kind*'s first usual day still to come whose refund can still come.

    A later year always answers: the owner's records began in some year, and what is recorded
    ends.
    """
    year = ctx.as_of.year
    while True:
        day = _USUAL_DAY[kind].in_year(year)
        if day >= ctx.as_of and _can_still_come(kind, tax_year_settled_on(day), ctx):
            return day
        year += 1


def _can_still_come(kind: TaxReturnKindEnum, year: int, ctx: BalanceContext) -> bool:
    """Whether *kind*'s refund for *year* is still to be recorded and could ever be worked out.

    A year before the records began never can be
    (:meth:`~app.services.uncovered_tax_year.UncoveredTaxYear.is_before_records`), where one
    that waits for a pay stub can.
    """
    tax_years = ctx.amounts().tax_years
    if tax_years.is_recorded(kind, year):
        return False
    answer = tax_years.of(year)
    return not (isinstance(answer, UncoveredTaxYear) and answer.is_before_records(year))


def _choice(
    kind: TaxReturnKindEnum, state_code: str, day: date | None, days: tuple[date, date],
    ctx: BalanceContext,
) -> RefundChoice:
    """Return *kind*'s refund counted from *day*, with why it cannot be where it cannot."""
    first, last = days
    if day is None or not first <= day <= last:
        return RefundChoice(
            kind=kind, state_code=state_code, day=day, refund=None,
            refusal=(
                f"Pick a day from {day_in_words(first, beside=last)} "
                f"to {day_in_words(last, beside=first)}."
            ),
        )
    return RefundChoice(
        kind=kind, state_code=state_code, day=day,
        refund=ctx.amounts().tax_years.refund_of(kind, tax_year_settled_on(day)),
        refusal=_year_refusal(kind, return_name(kind, state_code), day, ctx),
    )


def _year_refusal(
    kind: TaxReturnKindEnum, name: str, day: date, ctx: BalanceContext,
) -> str | None:
    """Return why the refund of the year *day* settles cannot be counted, or ``None``."""
    year = tax_year_settled_on(day)
    came = recorded_on(kind, ctx, year)
    if came is not None:
        on = day_in_words(came.payments[0].happened.day, beside=ctx.as_of)
        what = (
            f"You paid your {year} {name} tax on {on}." if came.came_to < ZERO
            else f"Your {year} {name} refund came on {on}."
        )
        return f"{what} Pick a day in {day.year + 1}."
    if ctx.amounts().tax_years.refund_of(kind, year) is None:
        return f"Shekel can't work out your {year} {name} refund. Pick a day in another year."
    return None


__all__ = [
    "RefundChoice",
    "RefundOffer",
    "count_refunds",
    "refund_offer",
    "return_name",
]
