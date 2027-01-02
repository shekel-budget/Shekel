"""A whole reading changed by hand: what a planted change and a step's statement are written with.

A reading is what ``read.py`` writes: each figure's name and its value, a text.  Each function
here but the first two changes the reading it is given, and is told every name it changes.
"""

from datetime import date
from decimal import Decimal

from tests.figures.names import BETWEEN, family_of, figure_text, figures_text


def of_families(figures: "dict[str, str]", *families: str) -> "dict[str, str]":
    """Return a reading of *families* alone, as ``read.py`` writes it: whose figures they are
    (``owner/...``) is in every one."""
    return {
        name: value for name, value in figures.items() if family_of(name) in {"owner", *families}
    }


def last_day_read(figures: "dict[str, str]") -> date:
    """Return the day *figures* were read on: the last day a balance sheet is read for."""
    return date.fromisoformat(
        max(name.split("/")[1] for name in figures if family_of(name) == "sheet")
    )


def payday_before(figures: "dict[str, str]", day: date) -> date:
    """Return the payday of the paycheck *day* is in, by the income statements read: the last on
    or before it, or the first of all where none is."""
    paydays = {
        date.fromisoformat(name.split("/")[1].removeprefix("paycheck-"))
        for name in figures if name.startswith("income/paycheck-")
    }
    return max((payday for payday in paydays if payday <= day), default=min(paydays))


def raise_by(figures: "dict[str, str]", by: Decimal, *names: str) -> None:
    """Add *by* to each figure of *names*, each one amount."""
    for name in names:
        figures[name] = figure_text(Decimal(figures[name]) + by)


def put_amount(figures: "dict[str, str]", name: str, amount: Decimal) -> None:
    """Add *amount* to the counted set *name* is, smallest first, which may not be there yet."""
    held = [Decimal(text) for text in figures[name].split(BETWEEN)] if name in figures else []
    figures[name] = figures_text(sorted([*held, amount]))


def take_amount(figures: "dict[str, str]", name: str, amount: Decimal) -> None:
    """Take one *amount* from the counted set *name* is; the last one takes the figure too."""
    held = [Decimal(text) for text in figures[name].split(BETWEEN)]
    held.remove(amount)
    if held:
        figures[name] = figures_text(held)
    else:
        del figures[name]


def replace_one(
    figures: "dict[str, str]", name: str, old: str, new: str, between: str = BETWEEN,
) -> None:
    """Put *new* where *name*'s text says *old*: one of its amounts, or one of its words where
    *between* is a space.

    Raises:
        ValueError: It says *old* more than once or never, so which one moves cannot be said.
    """
    said = figures[name].split(between)
    if said.count(old) != 1:
        raise ValueError(f"{name} does not say one {old!r}")
    said[said.index(old)] = new
    figures[name] = between.join(said)
