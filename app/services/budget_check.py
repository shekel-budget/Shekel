"""
Shekel Budget App -- what each budget has really come to, beside the amount planned now

An amount stays as its owner typed it, whatever he has really paid since, so a budget that is
too low keeps every later balance too high until he notices (step#7650).  This puts an item's
finished rounds (:mod:`app.services.budget_rounds`) beside **the amount its next one will use**.
Never beside each round's own: he types the real bill over the row, so a row always agrees with
itself.

**Which rounds count** is a matter of what the figure depends on:

* bought things (groceries): those of the last 12 months, since what they cost says what they
  will cost, whatever was planned then;
* a bill: those since its amount was last set, and of the last 12 months, since an old price says
  nothing of the new one;
* **money topped up every round** (it carries over, and comes six or more times a year): those
  given the amount planned now.

**What a round came to is what was spent on it, and for money topped up every round what was
saved too.**  ``$20.00`` of ``$50.00`` spent and the rest kept is ``$50.00``: saving some of it is
what it is for.  That makes it mostly what the round was given, so a year of ``$50.00`` rounds
would call a new ``$75.00`` too high the day it was typed, which is why only those given the
amount planned now count, and why it is off only when it runs over.  Anywhere else, money kept is
money not spent: clothes at ``$300.00`` twice a year with ``$80.00`` spent each time are too high,
wherever the rest went.

**What comes less than six times a year, and not once in the last 12 months, says its last time**,
whenever that was: a birthday's leaves those months about when the next one comes, which is when
it is wanted.

**Off** is 5% or more from the amount planned now.  **A bill charged the same twice running has a
price, and is off where its amount is any other**: its average holds older prices, so it would
call a bill put right last month too high.  **Cancelled** is a repeating expense or
transfer whose last two rounds were skipped.

**The money set aside for one-time expenses is a line too** (ruling#7921), whose rounds are the
finished paychecks and what was bought once in each.  Every figure of it is
:mod:`app.services.one_time_average`'s, the one its own form shows.

Nothing is stored, and nothing here is offered: :mod:`app.services.budget_offer` does that.

Boundary discipline (``CLAUDE.md`` Architecture): plain data out, no Flask import, no write.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import date, timedelta
from decimal import Decimal
from enum import Enum
from typing import NamedTuple

from sqlalchemy.orm import selectinload

from app import ref_cache
from app.enums import LeftoverAnswerEnum
from app.extensions import db
from app.models.transaction import Transaction
from app.models.transaction_template import TransactionTemplate
from app.models.transfer_template import TransferTemplate
from app.services.balance_at import BalanceContext
from app.services.budget_rounds import (
    Round,
    RoundsAsked,
    RoundState,
    is_of_a_round,
    rounds_by_item,
    skipped_in_a_row,
    transfers_skipped_in_a_row,
)
from app.services.cash_ledger import is_card_payment_definition, load_definition_inputs
from app.services.definition_price import RecurringTemplate, todays_price
from app.services.finished_paychecks import (
    PaychecksOnRecord,
    began_in_the_last_year,
    paychecks_on_record,
)
from app.services.money_moved import recorded_load, spent_on
from app.services.obligations_aggregator import template_rule
from app.services.one_time_average import average_over
from app.services.own_day_bills import due_on_their_own_day, without_the_ones_done
from app.services.pay_calendar import DerivedPeriod
from app.services.recurrence import cadence_of
from app.services.recurring_definition import read_definition
from app.services.recurring_view import described, next_placement
from app.services.template_amount_service import (
    current_series,
    owns_its_amount,
    version_in_effect,
)
from app.utils.money import ZERO, average_money

#: How far from its amount a budget is before it is called off, as a share of the amount.
_OFF_BY = Decimal("0.05")

#: How many times a year money that carries over comes round before each round tops it up.
_TOPPED_UP_FROM = 6

#: How many rounds in a row are skipped before an item is named for it.
_SKIPPED_AGAIN = 2

#: How many of a bill's charges in a row are the same before that is its price.
_SAME_AGAIN = 2

#: How few rounds cannot say that one of them alone is what puts the item off.
_TOO_FEW_TO_LEAVE_ONE_OUT = 2


class BudgetKind(Enum):
    """What an item's rounds are worth comparing with (module docstring)."""

    BOUGHT = "bought"
    TOPPED_UP = "topped-up"
    BILL = "bill"
    ONE_TIME = "one-time"


class Came(NamedTuple):
    """What one counted round came to, and the day it was due."""

    day: date
    amount: Decimal


class SameName(NamedTuple):
    """How many one-time items have exactly a repeating one's name, and what they came to."""

    items: int
    spent: Decimal


class Skips(NamedTuple):
    """The rounds nothing came of: how many of the last year, and those in a row up to now.

    With whether something has come of any other, counted yet or not.
    """

    in_the_year: int
    in_a_row: tuple[RoundState, ...]
    has_come: bool


@dataclass(frozen=True)
class NextRound:
    """What an item's next round will use, and when.

    Attributes:
        amount: The amount planned.
        due: The first day after today it is due.
        set_on: The day that amount started, or ``None`` for the one it began with.
        schedule: How often it repeats, in words.
        a_year: How many times a year it comes round.
    """

    amount: Decimal
    due: date
    set_on: date | None
    schedule: str
    a_year: Decimal


@dataclass(frozen=True)
class BudgetLine:
    """One repeating expense, and what it has really come to.

    Attributes:
        item: The item.
        kind: What its rounds are compared as.
        planned: What its next round will use.
        came: What each counted round came to, oldest first.
        price: What a bill was charged both of its last two times since its amount was set,
            where the two are the same to the cent.
        skips: The rounds nothing came of, which :attr:`average` leaves out.
        same_name: One-time items of the last year that say they are the same thing, if there
            are any.  Nothing of theirs is in the average: no record says which round they
            belong to.
    """

    item: TransactionTemplate
    kind: BudgetKind
    planned: NextRound
    came: tuple[Came, ...]
    price: Decimal | None
    skips: Skips
    same_name: SameName | None

    @property
    def average(self) -> Decimal | None:
        """What a counted round came to on average, to the cent; ``None`` of none."""
        return average_money([one.amount for one in self.came])

    @property
    def comes_to(self) -> Decimal | None:
        """What it comes to now: a bill's price where it has one, else the average."""
        return self.average if self.price is None else self.price

    @property
    def gap(self) -> Decimal:
        """How far what it comes to is past the amount planned now, below zero under it."""
        return ZERO if self.comes_to is None else self.comes_to - self.planned.amount

    @property
    def is_over(self) -> bool:
        """Whether it runs over the amount planned now."""
        return self.gap > ZERO

    @property
    def same_side(self) -> int:
        """How many counted rounds were on the side of the amount that it comes to."""
        return sum(
            one.amount > self.planned.amount if self.is_over
            else one.amount < self.planned.amount
            for one in self.came
        )

    @property
    def is_off(self) -> bool:
        """Whether its amount is not what it comes to (module docstring)."""
        if self.price is not None:
            return self.gap != ZERO
        if self.comes_to is None or (self.kind is BudgetKind.TOPPED_UP and not self.is_over):
            return False
        return is_far_from(self.comes_to, self.planned.amount)

    @property
    def effect_in_a_year(self) -> Decimal:
        """What the gap comes to over a year of rounds."""
        return abs(self.gap) * self.planned.a_year

    @property
    def alone(self) -> Came | None:
        """The one round that puts it off, where the others would not; else ``None``."""
        if not self.is_off or len(self.came) <= _TOO_FEW_TO_LEAVE_ONE_OUT:
            return None
        furthest = max(self.came, key=lambda one: abs(one.amount - self.average))
        others = replace(
            self, came=tuple(one for one in self.came if one is not furthest),
        )
        if others.is_off and others.is_over == self.is_over:
            return None
        return furthest


@dataclass(frozen=True)
class Cancelled:
    """A repeating expense or transfer its owner keeps cancelling.

    Attributes:
        item: The item.
        schedule: How often it repeats, in words.
        amount: What each round is planned at.
        in_a_row: Its last rounds, each cancelled or closed with nothing bought.
        same_name: As :attr:`BudgetLine.same_name`; ``None`` for a transfer.
    """

    item: RecurringTemplate
    schedule: str
    amount: Decimal
    in_a_row: tuple[RoundState, ...]
    same_name: SameName | None


@dataclass(frozen=True)
class BudgetCheck:
    """Every budget beside what it has come to.

    Attributes:
        off: Those whose amount is not what they come to, the largest effect in a year first.
        cancelled: Those cancelled again and again, by name.
        rest: The others, in the order of *off*.
        counted_through: The last day of the last finished paycheck, or ``None`` before one
            has finished.
    """

    off: tuple[BudgetLine, ...]
    cancelled: tuple[Cancelled, ...]
    rest: tuple[BudgetLine, ...]
    counted_through: date | None


@dataclass(frozen=True)
class _Paychecks:
    """The ids of one account's paychecks (:class:`PaychecksOnRecord`), and of the last year's."""

    held: Collection[int]
    finished: Collection[int]
    of_the_year: Collection[int]


@dataclass(frozen=True)
class _Schedule:
    """How often an item comes round, and the first day after today it is due."""

    words: str
    next_due: date
    a_year: Decimal


def is_far_from(comes_to: Decimal, figure: Decimal) -> bool:
    """Return whether what something comes to is 5% of *figure* or more away from it."""
    return comes_to != figure and abs(comes_to - figure) >= _OFF_BY * figure


def budget_check(ctx: BalanceContext) -> BudgetCheck:
    """Return every live budget of the pass's owner beside what it has really come to.

    Args:
        ctx: The read pass, whose day is the owner's today.

    Returns:
        The :class:`BudgetCheck`.  An item with no round to come is not in it, and nor is one
        whose amount is worked out for it: neither has an amount to change.  Nor is one that
        has never come round, which has nothing to say.
    """
    expenses = _live(TransactionTemplate, ctx)
    load_definition_inputs(expenses)
    schedules = _schedules(
        [item for item in expenses if not item.is_income and owns_its_amount(item)], ctx,
    )
    records = {
        account.id: paychecks_on_record(account, ctx)
        for account in {item.newest_account for item in schedules}
    }
    repeating = {
        item: schedule for item, schedule in schedules.items()
        if not item.takes_one_time_expenses
    }
    lines = [
        *_lines(repeating, records, ctx),
        *(
            _one_time_line(item, schedule, records[item.newest_account_id], ctx)
            for item, schedule in schedules.items() if item.takes_one_time_expenses
        ),
    ]
    lines.sort(key=lambda line: (-line.effect_in_a_year, line.item.name))
    still_coming = [line for line in lines if len(line.skips.in_a_row) < _SKIPPED_AGAIN]
    return BudgetCheck(
        off=tuple(line for line in still_coming if line.is_off),
        cancelled=tuple(sorted(
            [
                *(
                    Cancelled(
                        line.item, line.planned.schedule, line.planned.amount,
                        line.skips.in_a_row, line.same_name,
                    )
                    for line in lines if len(line.skips.in_a_row) >= _SKIPPED_AGAIN
                ),
                *_cancelled_transfers(ctx),
            ],
            key=lambda one: one.item.name,
        )),
        rest=tuple(line for line in still_coming if not line.is_off),
        counted_through=min(
            (record.finished[-1].end_date for record in records.values() if record.finished),
            default=None,
        ),
    )


def _live[Item: (TransactionTemplate, TransferTemplate)](
    kind: type[Item], ctx: BalanceContext,
) -> list[Item]:
    """Return the owner's items of *kind* that repeat and are not archived, by name."""
    return [
        item for item in db.session.query(kind)
        .filter(kind.user_id == ctx.user_id, kind.is_active)
        .order_by(kind.name, kind.id)
        if item.recurs
    ]


def _schedules[Item: (TransactionTemplate, TransferTemplate)](
    items: Iterable[Item], ctx: BalanceContext,
) -> dict[Item, _Schedule]:
    """Return how each of *items* repeats, leaving out one with no round after today."""
    readings = without_the_ones_done(
        {item: read_definition(item, ctx) for item in items}, ctx,
    )
    own_days = due_on_their_own_day(readings, ctx)
    found = {}
    for item, reading in readings.items():
        rule = template_rule(item)
        due = next_placement(
            rule, reading, own_days.get(item), ctx.as_of + timedelta(days=1),
        )
        if due is not None:
            found[item] = _Schedule(
                described(rule, reading.resolved).cadence, due,
                _times_a_year(item, ctx),
            )
    return found


def _lines(
    schedules: Mapping[TransactionTemplate, _Schedule],
    records: Mapping[int, PaychecksOnRecord], ctx: BalanceContext,
) -> list[BudgetLine]:
    """Return the line of each repeating expense.

    Args:
        schedules: The items, each with how it repeats.
        records: The paychecks, by the account an item is on.
        ctx: The read pass.
    """
    asked = _asked(schedules, ctx)
    paychecks = {
        account_id: _Paychecks(_ids(record.held), _ids(record.finished), asked.paycheck_ids)
        for account_id, record in records.items()
    }
    rounds = rounds_by_item(asked, ctx)
    same_names = _one_time_items_named(
        {item.name for item in schedules}, asked.paycheck_ids, ctx,
    )
    return [
        _line_of(
            item, schedule, rounds[item.id], paychecks[item.newest_account_id],
            same_names.get(item.name),
        )
        for item, schedule in schedules.items() if item.id in rounds
    ]


def _line_of(
    item: TransactionTemplate, schedule: _Schedule, rounds: Sequence[Round],
    paychecks: _Paychecks, same_name: SameName | None,
) -> BudgetLine:
    """Return the line of a repeating expense.

    Args:
        item: The expense.
        schedule: How it repeats.
        rounds: Its rounds, oldest first; at least one.
        paychecks: Its account's.
        same_name: The one-time items of its name, if there are any.
    """
    planned, kind = _next_round(item, schedule), _kind_of(item, schedule)
    ended = paychecks.held if kind is BudgetKind.BILL else paychecks.finished
    said = [
        one for one in rounds
        if one.state is RoundState.CAME and _says_something_of(one, item, planned, kind)
    ]
    return BudgetLine(
        item=item, kind=kind, planned=planned,
        came=tuple(
            Came(one.day, _came_to(one, kind)) for one in _the_years_or_the_last(
                [one for one in said if one.last_paycheck_id in ended], paychecks.of_the_year,
            )
        ),
        price=_same_again(said) if kind is BudgetKind.BILL else None,
        skips=Skips(
            in_the_year=sum(
                one.state.is_skipped and one.last_paycheck_id in paychecks.of_the_year
                for one in rounds
            ),
            in_a_row=skipped_in_a_row([one.state for one in rounds]),
            has_come=any(
                one.state in (RoundState.CAME, RoundState.UNDERWAY) for one in rounds
            ),
        ),
        same_name=same_name,
    )


def _the_years_or_the_last(
    rounds: Sequence[Round], of_the_year: Collection[int],
) -> Sequence[Round]:
    """Return those of *rounds* in the last year, or the last of them where none is.

    Only what comes seldom has one from before the year (:func:`_asked`).

    Args:
        rounds: Rounds that count, oldest first.
        of_the_year: The paychecks of the last year.
    """
    return [one for one in rounds if one.last_paycheck_id in of_the_year] or rounds[-1:]


def _ids(paychecks: Iterable[DerivedPeriod]) -> set[int]:
    """Return the id of each of *paychecks*."""
    return {paycheck.period_id for paycheck in paychecks}


def _asked(items: Collection[RecurringTemplate], ctx: BalanceContext) -> RoundsAsked:
    """Return the rounds to read of *items*: a year's, and all of those that come seldom."""
    return RoundsAsked(
        item_ids=[item.id for item in items],
        paycheck_ids=_ids(began_in_the_last_year(ctx.calendar().saved(), ctx)),
        whole_ids=[item.id for item in items if _times_a_year(item, ctx) < _TOPPED_UP_FROM],
    )


def _times_a_year(item: RecurringTemplate, ctx: BalanceContext) -> Decimal:
    """Return how many times a year *item* comes round."""
    return cadence_of(template_rule(item)).occurrences_per_year(ctx.calendar().cadence)


def _next_round(item: TransactionTemplate, schedule: _Schedule) -> NextRound:
    """Return what *item*'s next round will use."""
    version = version_in_effect(item, schedule.next_due)
    return NextRound(
        version.amount, schedule.next_due, version.effective_date, schedule.words,
        schedule.a_year,
    )


def _kind_of(item: TransactionTemplate, schedule: _Schedule) -> BudgetKind:
    """Return what *item*'s rounds are compared as, by what its next one does with money left."""
    answer = ref_cache.leftover_answer_member(
        item.leftover_setting.answer_on(schedule.next_due),
    )
    if answer is LeftoverAnswerEnum.UNPAID_UNTIL_PAID:
        return BudgetKind.BILL
    if answer is LeftoverAnswerEnum.CARRIES_OVER and schedule.a_year >= _TOPPED_UP_FROM:
        return BudgetKind.TOPPED_UP
    return BudgetKind.BOUGHT


def _says_something_of(
    one: Round, item: TransactionTemplate, planned: NextRound, kind: BudgetKind,
) -> bool:
    """Return whether a round says anything of the amount planned now (module docstring)."""
    if kind is BudgetKind.BILL:
        return one.series_number == current_series(item) and (
            planned.set_on is None or one.day >= planned.set_on
        )
    return kind is not BudgetKind.TOPPED_UP or one.given == planned.amount


def _came_to(one: Round, kind: BudgetKind) -> Decimal:
    """Return what a round came to: spent, and of money topped up saved too (module docstring)."""
    return one.spent + one.saved if kind is BudgetKind.TOPPED_UP else one.spent


def _same_again(charges: Sequence[Round]) -> Decimal | None:
    """Return what the last two of a bill's *charges* were, or ``None`` where they differ.

    However long ago the earlier one was: a yearly bill's are a year apart.
    """
    newest = [one.spent for one in charges[-_SAME_AGAIN:]]
    if len(newest) < _SAME_AGAIN or len(set(newest)) > 1:
        return None
    return newest[0]


def _one_time_line(
    item: TransactionTemplate, schedule: _Schedule, record: PaychecksOnRecord,
    ctx: BalanceContext,
) -> BudgetLine:
    """Return the line of the money set aside for one-time expenses, on its form's figures."""
    average = average_over(
        began_in_the_last_year(record.finished, ctx), item.newest_account, ctx,
    )
    return BudgetLine(
        item=item, kind=BudgetKind.ONE_TIME, planned=_next_round(item, schedule),
        came=tuple(
            Came(paycheck.start_date, total) for paycheck, total in average.by_paycheck
        ),
        price=None,
        skips=Skips(0, (), has_come=True),
        same_name=None,
    )


def _one_time_items_named(
    names: Collection[str], paycheck_ids: Collection[int], ctx: BalanceContext,
) -> dict[str, SameName]:
    """Return what one-time items of exactly each of *names* came to in some paychecks.

    Each row is an item, whatever it was bought again under: one added by itself to the
    repeating item's own row too (:func:`~app.services.budget_rounds.is_of_a_round`).
    """
    rows = (
        db.session.query(Transaction)
        .join(TransactionTemplate, Transaction.template)
        .options(
            recorded_load(), selectinload(Transaction.template),
            selectinload(Transaction.carried_from),
        )
        .filter(
            Transaction.user_id == ctx.user_id,
            Transaction.scenario_id == ctx.scenario_id,
            Transaction.is_deleted.is_(False),
            Transaction.pay_period_id.in_(paycheck_ids),
            TransactionTemplate.name.in_(names),
        )
    )
    spent: dict[str, list[Decimal]] = defaultdict(list)
    for row in rows:
        is_one_time = not (row.template.recurs and is_of_a_round(row))
        if is_one_time and not row.is_income and spent_on(row) != ZERO:
            spent[row.template.name].append(spent_on(row))
    return {name: SameName(len(each), sum(each, ZERO)) for name, each in spent.items()}


def _cancelled_transfers(ctx: BalanceContext) -> list[Cancelled]:
    """Return the repeating transfers cancelled again and again.

    Not a card's worked-out payment: what it asks is the card's to say, and one cancelled is
    asked again with the next.
    """
    transfers = _live(TransferTemplate, ctx)
    load_definition_inputs(transfers)
    his = [item for item in transfers if not is_card_payment_definition(item)]
    skipped = transfers_skipped_in_a_row(_asked(his, ctx), ctx)
    schedules = _schedules(
        [item for item in his if len(skipped.get(item.id, ())) >= _SKIPPED_AGAIN], ctx,
    )
    prices = todays_price(schedules, ctx)
    return [
        Cancelled(item, schedule.words, prices[item].amount, skipped[item.id], None)
        for item, schedule in schedules.items()
    ]


__all__ = [
    "BudgetCheck",
    "BudgetKind",
    "BudgetLine",
    "Came",
    "Cancelled",
    "NextRound",
    "SameName",
    "Skips",
    "budget_check",
    "is_far_from",
]
