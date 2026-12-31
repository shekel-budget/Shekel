"""
Shekel Budget App -- Why nothing can be due on the date an owner typed

The reasons a settled "Next due" date is refused, in the words its owner reads: an opening
balance counts the day already (:func:`counted_already`), and another bill is due that day
or an end comes before it (:func:`why_refused`).  :mod:`app.services.next_due` settles which
bill takes the date and asks both, so the edit page's list and the save give one answer.

Split out of ``next_due`` at step#5216's task#6738, which left it over 1,000 lines.

Services-boundary discipline (``CLAUDE.md`` Architecture): a line, a date and its place in, a
sentence out; no Flask symbol and no write.
"""

from datetime import date

from app.services.definition_accounts import accounts_of
from app.services.definition_unarchive import books_named
from app.services.line_places import DefinitionLine, LinePlace
from app.services.recurrence import (
    EndBound,
    Occurrence,
    ResolvedRecurrence,
    books_admit,
    placed,
)
from app.services.recurring_definition import UnsavedDefinition

_A_DATE_ALREADY_TAKEN = (
    "There is already one of these on {day}, so the next one can't be due that day "
    "too. Choose another date."
)
_COUNTED_ALREADY = (
    "This can't be due {day}. That day is already counted in an opening balance: {books} "
    "books open {opened}. Choose a later date."
)
_ITS_MONEY_COUNTED = (
    "This can't be due {day}. Its money moves {moves}, a day already counted in an opening "
    "balance: {books} books open {opened}. Choose a later date."
)
_DUE_AFTER_THE_END = (
    "This stops repeating on {end}, before its next due date, {day}. "
    "Choose an earlier due date or a later end date."
)
_DUE_AFTER_THE_LAST = (
    "This repeats {count} times, and none are left to be due on {day}. "
    "Raise the number of times, or leave the date as it was."
)


def counted_already(
    line: DefinitionLine, repeat: ResolvedRecurrence, day: date,
    definition: UnsavedDefinition,
) -> str | None:
    """Return why nothing can be due *day*, one an opening balance counts, or ``None``.

    Only near the day an account opens, since a date gone by is never the day a bill is due:
    on it, or in the days after it that a closed bank takes the money before (step#1253).
    The list and the save both read it here (a Decision on step#5216, task#6738): asked at
    the save alone, of the bills it would move, a change of how often it repeats passed it,
    and the bill the date was typed for was gone with no word.

    Args:
        line: The line as it stands.
        repeat: What the save leaves, its accounts' openings attached.
        day: The settled date.
        definition: The accounts the save leaves, one of which the sentence names.

    Returns:
        The sentence its owner reads.
    """
    calendar, due = line.ctx.calendar(), Occurrence(repeat.newest.from_place, day)
    if books_admit(repeat, calendar, due):
        return None
    placement = placed(repeat, calendar, due)
    held = repeat.held_by_the_books(placement)
    accounts = accounts_of(definition).on(repeat.day_off_a_card(placement))
    sentence = _COUNTED_ALREADY if held.compared.due_on is None else _ITS_MONEY_COUNTED
    return sentence.format(
        day=worded(day), moves=worded(held.compared.day),
        books=books_named(accounts.ids, held.opened_on), opened=worded(held.opened_on),
    )


def why_refused(
    day: date, taking: LinePlace, places: tuple[LinePlace, ...], end: EndBound,
) -> str | None:
    """Return why *day*, today or later, cannot be when *taking* is due, or ``None``.

    Args:
        day: The settled date.
        taking: The place that takes it.
        places: The line's places, an older rhythm's among them.
        end: The end the save leaves.

    Returns:
        The sentence its owner reads.  Two live rows of one definition due one day would
        count the money twice for what is likelier a slip than a second bill, and a date past
        the end is one the schedule never reaches.
    """
    if any(
        place.due == day and place.is_held and _keeps_its_day(place, taking)
        for place in places
    ):
        return _A_DATE_ALREADY_TAKEN.format(day=worded(day))
    if end.admits(place_in_line=taking.number, occurrence=day):
        return None
    columns = end.columns()
    if columns.end_date is not None:
        return _DUE_AFTER_THE_END.format(
            end=worded(columns.end_date), day=worded(day),
        )
    return _DUE_AFTER_THE_LAST.format(count=columns.max_occurrences, day=worded(day))


def _keeps_its_day(place: LinePlace, taking: LinePlace) -> bool:
    """Whether *place* is still due the day it is once *taking* takes a date ahead.

    Args:
        place: A place of the line.
        taking: The one that takes the date typed.

    Returns:
        ``True`` for one before *taking*, one paid or deleted, and one its owner put where
        it is.  Every other follows *taking*: with January and February unpaid and Feb 1
        typed for January's, February's is due Mar 1, so Feb 1 is free.
    """
    if place.number == taking.number:
        return False
    return place.number < taking.number or not place.is_unpaid or place.is_by_hand


def worded(day: date) -> str:
    """Return *day* as the app's sentences write a date (``Jan 5, 2027``)."""
    return f"{day:%b %-d, %Y}"


__all__ = ["counted_already", "why_refused", "worded"]
