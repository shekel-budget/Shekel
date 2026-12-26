"""Which day a row of the plan is due: pure functions the models and the services share.

Pure: no Flask, no ORM, no clock.  They sit here because a model asks them too
(:class:`~app.models._due_date.DueDatedMixin`), and a model imports no service.
"""

from __future__ import annotations

from datetime import date


def day_on_a_card(day: date, since: date | None) -> date:
    """Return the day a row due on *day* is dated, on a card since *since*.

    **A card counts a bill from its date** (ruling#2926) and a true-up holds the bills
    dated on or before it, so a bill dated before it came onto the card is one a true-up
    made in between takes for money already in the card's balance, and it is never paid.
    A row, bill or payment, is therefore dated no earlier than the day it came on
    (**ruling#2965**, **ruling#4836**).  A $100 bill set up on Jan 22 in Jan 16's
    paycheck, the card trued up to $0 on Jan 20: dated Jan 16 the true-up holds it and
    Jan 30 pays $0.00; dated Jan 22 Jan 30 pays $100.00.  An extra payment takes the same
    day: no true-up holds one until it is marked paid
    (``balance_at._cash_plan.own_day_on_a_card``), and its date is then the day the card
    counts it from.

    **The day of a true-up is inside it.**  A true-up closes its own day, so a bill that
    comes on the day of one is held by it, as a bill dated any earlier day is.

    Args:
        day: The day it would be due off a card: its paycheck's first day, or the one
            its rule gives it.
        since: The day it came onto the card, or ``None`` for a row no card counts from
            its date.

    Returns:
        The later of the two, or *day* where *since* is ``None``.
    """
    return day if since is None else max(day, since)


def day_before_its_card(
    due: date, *, given: date | None, on_card_from: date | None,
) -> date:
    """Return the day a row with a due day would have with no card dating it later.

    The day its repeat gave it, where the day it is due is that one or the later one it
    came onto its card (:func:`day_on_a_card`).  Any other was given by its owner, or by a
    change of its schedule since, and is itself the answer.

    Args:
        due: The day it is due.
        given: The day the repeat that wrote it gave it, or ``None``.
        on_card_from: The day it came onto its card, or ``None`` off one.

    Returns:
        *given* or *due*.
    """
    if given is not None and due == day_on_a_card(given, on_card_from):
        return given
    return due


def day_a_row_shows(
    stated: date | None, payday: date, on_card_from: date | None,
) -> date:
    """Return the day a row of a definition is due, whether or not anybody gave it one.

    **The one statement of it** (step#6536): what a page shows and a card counts from, for a
    row as it stands (``row.due_date``, which spells it once more for a query) and for one a
    save is about to place or move.  Its price is read on ``row.priced_on``.

    Args:
        stated: The day the owner, the bank or a schedule gave, or ``None``.
        payday: The first day of the paycheck the row is in.
        on_card_from: The day it came onto its card, or ``None`` off one.

    Returns:
        *stated*; else *payday*, or *on_card_from* where that is later
        (:func:`day_on_a_card`).
    """
    return day_on_a_card(payday, on_card_from) if stated is None else stated


__all__ = ["day_a_row_shows", "day_before_its_card", "day_on_a_card"]
