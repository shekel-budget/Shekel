"""
Shekel Budget App -- the Budgets tab's lines, as its template draws them

Turns :func:`app.services.budget_check.budget_check`'s answer into words, figures and a small
chart for each budget, so the template says "over in 10 of 19" and works nothing out (step#7650,
ruling#7920).

Route-tier: no query and no write.  The one ``float`` is at each chart's bars, where money is
drawn and never added up again.
"""

from datetime import date
from decimal import Decimal
from typing import NamedTuple

from app.models.transaction_template import TransactionTemplate
from app.models.transfer_template import TransferTemplate
from app.services.bank_file_coverage import LONGEST_TO_POST
from app.services.budget_check import (
    BudgetCheck,
    BudgetKind,
    BudgetLine,
    Came,
    Cancelled,
    SameName,
)
from app.services.budget_offer import suggested, was_turned_down
from app.services.budget_rounds import RoundState
from app.utils.dates import MONTHS_PER_YEAR
from app.utils.money import ZERO, money_text

#: The chart's size, where the line of the amount planned crosses it, and how tall its tallest
#: bar is from that line.  Its bars share the width, none so wide that two look like a block.
_WIDE, _HIGH = 184, 44
_MIDDLE = 22
_TALLEST = 20
_WIDEST_STEP = 16

#: The room between two bars, and the least a bar is drawn: one on the line still shows.
_APART = 2
_THINNEST = 2
_SHORTEST = 1.5


class Bar(NamedTuple):
    """One round in a budget's chart: up from the line where it ran over, down where under.

    Attributes:
        slot: Where its own strip of the chart starts, which a pointer finds it by.
        left: Where the bar starts.
        top: How far down it starts.
        high: How tall it is.
        is_over: Whether it ran over.
        says: Its day and what it came to.
    """

    slot: float
    left: float
    top: float
    high: float
    is_over: bool
    says: str


class Chart(NamedTuple):
    """Every counted round of a budget beside the amount planned.

    Attributes:
        bars: The rounds, oldest first.
        step: How wide each one's strip is.
        bar_wide: How wide a bar is.
        wide: How wide the chart is.
        high: How high it is.
        middle: How far down the line of the amount planned is.
        reach: Where that line ends.
        says: What it shows, for who cannot see it.
    """

    bars: tuple[Bar, ...]
    step: float
    bar_wide: float
    wide: int
    high: int
    middle: int
    reach: float
    says: str


class Line(NamedTuple):
    """One budget to look at.

    Attributes:
        item: The item.
        caption: How often it repeats, or what it is set aside for.
        figure: What it comes to.
        unit: What that is of: "a paycheck", or which time it was.
        planned_word: How its amount is said: "planned", or "set aside".
        planned: The amount.
        side: ``"over"`` or ``"under"``, which colours the count; ``None`` for the money set
            aside, where running over is no fault.
        counts: How often it ran over or under, or by how much the one time.
        notes: What else explains it, a sentence each.
        chart: Its rounds, where there are two or more.
        use: The amount suggested, or ``None``.
        starts_on: The day an amount used starts.
        was_left: Whether its owner turned down what it says.
        is_one_time: Whether it is the money for one-time expenses, whose form says what the
            figure is made of.
    """

    item: TransactionTemplate
    caption: str
    figure: Decimal
    unit: str
    planned_word: str
    planned: Decimal
    side: str | None
    counts: str
    notes: tuple[str, ...]
    chart: Chart | None
    use: Decimal | None
    starts_on: date
    was_left: bool
    is_one_time: bool


class CancelledLine(NamedTuple):
    """One item its owner keeps cancelling.

    Attributes:
        item: The expense or transfer.
        is_transfer: Which of the two, and so whose form and whose archive.
        caption: How often it repeats.
        planned: What each round is still planned at.
        counts: How many times in a row nothing came of it.
        notes: As :attr:`Line.notes`.
    """

    item: TransactionTemplate | TransferTemplate
    is_transfer: bool
    caption: str
    planned: Decimal
    counts: str
    notes: tuple[str, ...]


class RestLine(NamedTuple):
    """One budget close to its amount, or with nothing to say yet.

    Attributes:
        item: The item.
        counts: As :attr:`Line.counts`, or why there is none.
        figure: What it comes to, or ``None``.
        planned: The amount.
        notes: As :attr:`Line.notes`.
    """

    item: TransactionTemplate
    counts: str
    figure: Decimal | None
    planned: Decimal
    notes: tuple[str, ...]


class BudgetsShown(NamedTuple):
    """Everything the tab draws.

    Attributes:
        off: The budgets to look at.
        cancelled: The items cancelled again and again.
        nothing_to_look_at: What is said where there are none of either, else ``None``.
        rest: The others.
        rest_says: What opens them.
        counted_through: The last day counted, or ``None`` before a paycheck has finished.
        days_to_post: How many days past a paycheck's end the bank files must reach.
    """

    off: tuple[Line, ...]
    cancelled: tuple[CancelledLine, ...]
    nothing_to_look_at: str | None
    rest: tuple[RestLine, ...]
    rest_says: str
    counted_through: str | None
    days_to_post: int


def budgets_shown(check: BudgetCheck, paychecks_a_year: Decimal) -> BudgetsShown:
    """Return the Budgets tab's lines for *check* as its template draws them.

    Args:
        check: Every budget beside what it has come to.
        paychecks_a_year: How many paychecks its owner has in a year.
    """
    through = check.counted_through
    return BudgetsShown(
        off=tuple(_line(line, paychecks_a_year) for line in check.off),
        cancelled=tuple(_cancelled_line(one) for one in check.cancelled),
        nothing_to_look_at=_nothing_to_look_at(check),
        rest=tuple(_rest_line(line) for line in check.rest),
        rest_says=_rest_says(check),
        counted_through=None if through is None else _day(through),
        days_to_post=LONGEST_TO_POST.days,
    )


def line_on_recurring(check: BudgetCheck) -> str | None:
    """Return what the line on Recurring says of *check*: ``None`` with nothing to look at.

    How many amounts there are to use, which is something to do, before how many budgets
    there are to look at.
    """
    to_use = sum(suggested(line) is not None for line in check.off)
    if to_use:
        return f"{to_use} new amount{'' if to_use == 1 else 's'} to use"
    to_look_at = len(check.off) + len(check.cancelled)
    if to_look_at:
        return f"{to_look_at} budget{'' if to_look_at == 1 else 's'} to look at"
    return None


def _nothing_to_look_at(check: BudgetCheck) -> str | None:
    """Return what the tab says with no budget to look at, or ``None`` where there is one."""
    if check.off or check.cancelled:
        return None
    if check.rest:
        return "Nothing to look at: no budget is far from what it really comes to."
    return (
        "Nothing here yet. Once an expense on Recurring has come round, you'll see here what "
        "it really came to."
    )


def _rest_says(check: BudgetCheck) -> str:
    """Return what opens the budgets there is nothing to look at in."""
    if len(check.rest) == 1:
        return "1 other: close to its amount, or too soon to say"
    the = "The other" if check.off or check.cancelled else "All"
    return f"{the} {len(check.rest)}: close to their amount, or too soon to say"


def _day(day: date) -> str:
    """Return *day* as the tab names one of the last year: ``Dec 16``."""
    return f"{day:%b} {day.day}"


def _last_time(line: BudgetLine) -> str:
    """Return which time the only one *line* counts was: ``last time, Dec 16, 2026``.

    With its year: what comes once a year can have come last over a year ago.
    """
    return ", ".join(
        ["last time", *(f"{_day(one.day)}, {one.day.year}" for one in line.came[-1:])],
    )


def _times(count: int) -> str:
    """Return a count of times as a sentence has it: ``time``, ``2 times``."""
    return "time" if count == 1 else f"{count} times"


def _line(line: BudgetLine, paychecks_a_year: Decimal) -> Line:
    """Return *line*, one of those to look at, as it is drawn."""
    is_one_time = line.kind is BudgetKind.ONE_TIME
    return Line(
        item=line.item,
        caption="one-time expenses" if is_one_time else _as_caption(line.planned.schedule),
        figure=line.comes_to,
        unit=_unit(line, paychecks_a_year),
        planned_word="set aside" if is_one_time else "planned",
        planned=line.planned.amount,
        side=None if is_one_time else _side(line),
        counts=_counts(line),
        notes=_notes(line),
        chart=_chart(line) if len(line.came) > 1 else None,
        use=suggested(line),
        starts_on=line.planned.due,
        was_left=was_turned_down(line),
        is_one_time=is_one_time,
    )


def _cancelled_line(one: Cancelled) -> CancelledLine:
    """Return an item cancelled again and again as it is drawn."""
    was_cancelled = all(state is RoundState.CANCELLED for state in one.in_a_row)
    return CancelledLine(
        item=one.item,
        is_transfer=isinstance(one.item, TransferTemplate),
        caption=_as_caption(one.schedule),
        planned=one.amount,
        counts=(
            f"{'Cancelled' if was_cancelled else 'Nothing bought'} "
            f"the last {_times(len(one.in_a_row))}"
        ),
        notes=_same_name_note(one.same_name),
    )


def _rest_line(line: BudgetLine) -> RestLine:
    """Return a budget close to its amount, or with nothing to say yet, as it is drawn.

    **Money topped up that came to less shows no figure**: saving some of it is what it is for,
    and a figure under the amount would read as one that could be cut.
    """
    saves = line.kind is BudgetKind.TOPPED_UP and line.gap < ZERO
    return RestLine(
        item=line.item,
        counts=(
            _why_nothing_counts(line) if line.comes_to is None
            else _counts(line, says_when=True)
        ),
        figure=None if saves else line.comes_to,
        planned=line.planned.amount,
        notes=_same_name_note(line.same_name),
    )


def _as_caption(schedule: str) -> str:
    """Return how often an item repeats, as it reads under its name: ``every paycheck``."""
    return schedule[:1].lower() + schedule[1:]


def _side(line: BudgetLine) -> str:
    """Return which side of its amount *line* is on."""
    return "over" if line.is_over else "under"


def _unit(line: BudgetLine, paychecks_a_year: Decimal) -> str:
    """Return what *line*'s figure is of."""
    if line.planned.a_year == paychecks_a_year:
        return "a paycheck"
    if line.planned.a_year == MONTHS_PER_YEAR:
        return "a month"
    if len(line.came) == 1 and line.price is None:
        return _last_time(line)
    return "each time" if line.price is not None else "on average"


def _counts(line: BudgetLine, *, says_when: bool = False) -> str:
    """Return how often *line* ran over or under, with the times nothing came of it.

    Args:
        line: The budget.
        says_when: Whether the only time counted says its day here: a line on top has it beside
            its figure.
    """
    skipped = line.skips.in_the_year
    return _how_often(line, says_when) + (f", {skipped} skipped" if skipped else "")


def _how_often(line: BudgetLine, says_when: bool) -> str:
    """Return how many of *line*'s rounds were past its amount, or how far the only one was."""
    rounds = len(line.came)
    if line.gap == ZERO:
        if line.price is not None and any(
            one.amount != line.planned.amount for one in line.came
        ):
            return "as planned the last 2 times"
        if rounds > 1 and len({one.amount for one in line.came}) > 1:
            return "as planned on average"
        return f"as planned {'every time' if rounds > 1 else _last_time(line)}"
    if rounds <= 1:
        past = f"{money_text(abs(line.gap))} {_side(line)}"
        return f"{past} {_last_time(line)}" if says_when else past
    if line.kind is BudgetKind.ONE_TIME:
        side = "more" if line.is_over else "less"
        return f"{side} than that in {line.same_side} of {rounds}"
    return f"{_side(line)} in {line.same_side} of {rounds}"


def _why_nothing_counts(line: BudgetLine) -> str:
    """Return why no round of *line* counts yet.

    "Nothing bought yet" only where nothing ever was: what was bought waits for its paycheck to
    finish, and a bill paid on the schedule it had before says nothing of the one it has now.
    """
    is_bill = line.kind is BudgetKind.BILL
    if line.skips.in_a_row == (RoundState.CANCELLED,):
        return "Cancelled last time"
    if line.skips.in_a_row == (RoundState.UNUSED,):
        return "Nothing bought last time"
    if not line.skips.has_come:
        return "Not paid yet" if is_bill else "Nothing bought yet"
    if line.planned.set_on is not None and is_bill:
        return "Not paid since you changed it"
    if line.planned.set_on is not None and line.kind is BudgetKind.TOPPED_UP:
        return "Nothing counted since you changed it"
    return "Too soon to say"


def _notes(line: BudgetLine) -> tuple[str, ...]:
    """Return what else explains *line*: one time alone, a new price, others of its name."""
    notes = []
    if line.alone is not None:
        notes.append(f"One time did it: {_said(line.alone)}")
    if line.price is not None:
        notes.append(f"Charged {money_text(line.price)} the last 2 times")
    return (*notes, *_same_name_note(line.same_name))


def _said(one: Came) -> str:
    """Return a round as a note names it: ``$80.00 on Aug 3``."""
    return f"{money_text(one.amount)} on {_day(one.day)}"


def _same_name_note(same_name: SameName | None) -> tuple[str, ...]:
    """Return what one-time items of a budget's name came to, as a note; none without any."""
    if same_name is None:
        return ()
    items = "1 one-time item" if same_name.items == 1 else f"{same_name.items} one-time items"
    return (f"{money_text(same_name.spent)} more on {items} of the same name",)


def _chart(line: BudgetLine) -> Chart:
    """Return *line*'s rounds as bars, each as tall as it was far from the amount planned."""
    planned, came = line.planned.amount, line.came
    step = min(_WIDE / len(came), _WIDEST_STEP)
    furthest = max(abs(one.amount - planned) for one in came)
    bars = []
    for at, one in enumerate(came):
        # Money leaves Decimal here for the bars' drawing, and is only drawn from here on.
        high = max(float(abs(one.amount - planned) / furthest) * _TALLEST, _SHORTEST)
        is_over = one.amount > planned
        bars.append(Bar(
            slot=round(at * step, 2), left=round(at * step + _APART / 2, 2),
            top=round(_MIDDLE - high if is_over else _MIDDLE, 2), high=round(high, 2),
            is_over=is_over, says=f"{_day(one.day)}: {money_text(one.amount)}",
        ))
    return Chart(
        bars=tuple(bars), step=round(step, 2), bar_wide=round(max(step - _APART, _THINNEST), 2),
        wide=_WIDE, high=_HIGH, middle=_MIDDLE, reach=round(step * len(came), 2),
        says=(
            f"{line.item.name}, each time beside {money_text(planned)}: "
            + ", ".join(each.says for each in bars)
        ),
    )


__all__ = ["BudgetsShown", "budgets_shown", "line_on_recurring"]
