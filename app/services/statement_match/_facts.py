"""What the Reconcile page did not look at or compare, for its "What is this page?" box.

step#7759.  A page that lists what it could match, and says nothing of what it could not look
at, reads as a clean sweep.  These stood on the page itself until ruling#7757; they are now in
the box its explanation opens, each only while it is true.

Services-boundary discipline (``CLAUDE.md`` Architecture): plain data in, frozen values out, no
Flask import, no query, no clock read.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from app.utils.money import money_text

from ._words import named, text_of

if TYPE_CHECKING:  # pragma: no cover -- annotations only
    from datetime import date

    from ._compared import Comparison
    from ._gaps import ReviewBounds


@dataclass(frozen=True)
class Fact:
    """One thing the page did not look at or compare.

    Attributes:
        text: The sentence.
        is_the_opening: Whether what the account started with is why, so the page can link to
            where that is changed.
    """

    text: str
    is_the_opening: bool = False


def facts(bounds: "ReviewBounds", compared: "Comparison | None") -> "tuple[Fact, ...]":
    """Return what one page did not look at or compare, a sentence each.

    Args:
        bounds: What the review left out.
        compared: The day the bank and Shekel were compared on, or ``None`` for none.

    Returns:
        Only what is true of this page; empty for a page with nothing to say.
    """
    said = (
        _days_not_compared(compared), _before_the_calendar(bounds), _in_the_opening(bounds),
        _crowded(bounds), _unpriceable(bounds), _unpriceable_elsewhere(bounds),
    )
    return tuple(fact for fact in said if fact is not None)


def _day(day: "date") -> str:
    """Return a day as the box says it, with its year."""
    return day.strftime("%b %-d, %Y")


def _lines(count: int) -> str:
    """Return *count* bank lines as a sentence begins with them, and its verb."""
    return "1 bank line" if count == 1 else f"{count} bank lines"


def _days_not_compared(compared: "Comparison | None") -> "Fact | None":
    """Return which later days no statement has reached yet, or ``None``."""
    if compared is None or not compared.later_days:
        return None
    since = (
        "" if compared.records_through is None
        else f" Your records run through {_day(compared.records_through)}."
    )
    return Fact(
        f"Your bank and Shekel are compared through {_day(compared.day)}, the last day a "
        f"statement gives a balance for.{since}"
    )


def _before_the_calendar(bounds: "ReviewBounds") -> "Fact | None":
    """Return the lines older than his first paycheck here, or ``None``."""
    count = bounds.before_calendar_count
    if not count:
        return None
    return Fact(
        f"{_lines(count)} up to {_day(bounds.before_calendar_last_day)} "
        f"{'is' if count == 1 else 'are'} from before your first paycheck in Shekel, so "
        f"nothing here could be {'it' if count == 1 else 'one of them'}."
    )


def _in_the_opening(bounds: "ReviewBounds") -> "Fact | None":
    """Return the lines the account's first balance already counts, or ``None``."""
    books = bounds.books
    if books is None:
        return None
    return Fact(
        f"{_lines(books.count)} up to {_day(books.last_day)} "
        f"{'is' if books.count == 1 else 'are'} already counted in what this account started "
        f"with, {money_text(books.opening_equity)} on {_day(books.opened_on)}.",
        is_the_opening=True,
    )


def _crowded(bounds: "ReviewBounds") -> "Fact | None":
    """Return the days with too many items to look for groups, or ``None``."""
    if not bounds.crowded_days:
        return None
    days = text_of(named(tuple(_day(day) for day in bounds.crowded_days)))
    return Fact(
        f"Too many of your items fall on {days} for Shekel to look for several that add up to "
        f"one bank line."
    )


def _unpriceable(bounds: "ReviewBounds") -> "Fact | None":
    """Return how many of his items have no amount to match by, or ``None``."""
    count = bounds.unpriceable_count
    if not count:
        return None
    return Fact(
        f"Shekel can't work out the amount of {count} of your items, so it suggested "
        f"{'it' if count == 1 else 'none of them'} for {'no' if count == 1 else 'a'} line."
    )


def _unpriceable_elsewhere(bounds: "ReviewBounds") -> "Fact | None":
    """Return how many items on his other accounts have no amount, or ``None``."""
    count = bounds.unpriceable_elsewhere_count
    if not count:
        return None
    return Fact(
        f"Shekel can't work out the amount of {count} of the items on your other accounts, so "
        f"it couldn't check whether a line here is one of them."
    )
