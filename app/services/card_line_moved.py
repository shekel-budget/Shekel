"""
Shekel Budget App -- Where a payment's dates begin once it is sent to another card

A payment that repeats on each statement's due date takes its dates from the card it is sent
to.  Sent to another card and counted again from the day it first started, it would skip one
the new card has: $200.00 on the Visa's 27th since Jan 27, sent on Feb 1 to an Amex due the
10th, would be next due Mar 10.  **So the new card's dates begin at the first payment not yet
due** (a Decision on step#5218): it is due Feb 10, and every payment before it keeps the day it
had (:mod:`app.services.card_line_left`).

**With a date typed they begin at the first payment due from that day on** (**ruling#5374**):
"from Apr 1", February's and March's are still the Visa's, on the 27th, and the Amex's first is
Apr 10.

**Asked by a save that types no "Next due" date.**  One typed says where the dates begin
itself (:mod:`app.services.next_due`), and so does a change of how often the payment repeats.

Services-boundary discipline (``CLAUDE.md`` Architecture): the line, the submission and what
the save leaves in, a submission out; no Flask symbol and no write.
"""

from dataclasses import replace
from datetime import date, timedelta
from operator import attrgetter

from app.services._line_dates import has_passed
from app.services.card_statement import due_dates_of_each_card
from app.services.definition_accounts import accounts_of
from app.services.line_places import DefinitionLine, LinePlace
from app.services.recurrence import (
    NEVER_ENDS,
    AuthoredLine,
    MonthReading,
    RecurrenceSubmission,
    SettledPlaces,
    follows_card_due_dates,
    occurrences,
)
from app.services.recurring_definition import UnsavedDefinition
from app.utils.dates import CALENDAR_DATE_MAX

_ONE_DAY = timedelta(days=1)


def on_the_new_card(
    line: DefinitionLine, submission: RecurrenceSubmission, definition: UnsavedDefinition,
) -> RecurrenceSubmission:
    """Return *submission* with the new card's dates begun at the first payment they reach.

    Args:
        line: The payment's line as it stands.
        submission: What the form stated, a cadence among it that is the line's own, and no
            start.
        definition: What the save leaves the payment on, its accounts owner-checked.

    Returns:
        *submission* stating that payment's place and its new day; itself where the payment
        repeats another way, or goes on being sent where it is.
    """
    spec = submission.applied_to(line.template.recurrence_rule)
    sent_to = attrgetter("to_account_id")
    before, after = (
        accounts_of(one).map(sent_to) for one in (line.template, definition)
    )
    if not follows_card_due_dates(spec.unit) or before.newest == after.newest:
        return submission
    reaches = max((
        line.today, *(until_day + _ONE_DAY for until_day, _sent_to in after.ended),
    ))
    first = next(
        (
            place for place in line.of_this_rhythm(line.places())
            if place.is_unpaid and place.day >= reaches
            and before.on(place.day) != after.newest
        ),
        None,
    )
    if first is None:
        return submission
    dates = line.ctx.resolved_for(
        AuthoredLine(replace(
            spec, starts_on=max(reaches, _may_be_due_from(line, first)),
            starts_at_place=first.number, end_bound=NEVER_ENDS,
        )),
        definition,
    )
    day = next(
        (
            one.day for one in occurrences(
                dates, line.ctx.calendar(), through=CALENDAR_DATE_MAX,
            )
            if not has_passed(dates, line.ctx.calendar(), one, line.today)
        ),
        None,
    )
    if day is None:
        return submission
    return replace(
        submission, starts_on=day, reading=MonthReading(),
        places=SettledPlaces(starts_at=first.number),
    )


def _may_be_due_from(line: DefinitionLine, first: LinePlace) -> date:
    """Return the earliest day *first* may be due once it takes another card's dates.

    Args:
        line: The payment's line as it stands.
        first: The first of its payments the move reaches.

    Returns:
        The day after the payment before it.  Where its owner had left dates out between the
        two, and for the first payment of all, the day they had it start from: put off from
        Mar 27 to Apr 27, it is not due Mar 10 because it goes to another card.
    """
    starts_on = line.resolved.terms_at(first.number).starts_on
    before = [
        place.day for place in line.of_this_rhythm(line.places_through(first.day))
        if place.number < first.number
    ]
    if not before:
        return starts_on
    follows = before[-1] + _ONE_DAY
    would_be = next(due_dates_of_each_card(line.resolved.due_dates, follows), starts_on)
    return follows if would_be >= starts_on else starts_on


__all__ = ["on_the_new_card"]
