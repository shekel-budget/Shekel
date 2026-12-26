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

**No new set of dates is started where the ones it has already give those days**
(:func:`without_a_needless_start`, a Decision on step#5218): the payment asks each day's own
card, so "from Apr 1" the dates divide by themselves, and still do when either card's terms
are corrected before then.

**Asked by a save that types no "Next due" date.**  One typed says where the dates begin
itself (:mod:`app.services.next_due`), and so does a change of how often the payment repeats.

Services-boundary discipline (``CLAUDE.md`` Architecture): the line, the submission and what
the save leaves in, a submission out; no Flask symbol and no write.
"""

from dataclasses import replace
from datetime import date, timedelta
from itertools import takewhile
from operator import attrgetter

from app.services._line_dates import endless, has_passed
from app.services.card_statement import due_dates_of_each_card
from app.services.definition_accounts import accounts_of
from app.services.line_places import DefinitionLine, LinePlace
from app.services.recurrence import (
    NEVER_ENDS,
    UNSET,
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


def without_a_needless_start(
    line: DefinitionLine, submission: RecurrenceSubmission, definition: UnsavedDefinition,
) -> RecurrenceSubmission:
    """Return *submission* stating no start where its dates are the line's own without one.

    A start begins a new set of dates at a fixed place, and a card's corrected due day can
    leave one due date more or fewer before that place than there was.  So a payment on due
    dates gets a new set only where it changes a date.

    Args:
        line: The payment's line as it stands.
        submission: What the save's date came to, how often it repeats unchanged.
        definition: What the save leaves the payment on.

    Returns:
        *submission* with neither a start, its reading nor its place where the payments of the
        line's newest terms before that place keep the day they have, and the one there has
        the day stated.  Every later one then follows, on the same card's dates.  Itself where
        the payment repeats another way, where it states no start, and where it says how far
        the older terms are kept (``SettledPlaces.kept_through``).
    """
    rule = line.template.recurrence_rule
    if (
        submission.starts_at_place is UNSET or submission.places.kept_through is not UNSET
        or not follows_card_due_dates(submission.applied_to(rule).unit)
    ):
        return submission
    kept = replace(submission, starts_on=UNSET, reading=UNSET, places=SettledPlaces())
    spec = replace(kept.applied_to(rule), end_bound=NEVER_ENDS)
    had, has = (
        {
            one.place_in_line: one.day for one in takewhile(
                lambda one: one.place_in_line <= submission.starts_at_place,
                occurrences(resolved, line.ctx.calendar(), through=CALENDAR_DATE_MAX),
            ) if one.place_in_line >= spec.starts_at_place
        }
        for resolved in (
            endless(line.resolved), line.ctx.resolved_for(AuthoredLine(spec), definition),
        )
    )
    return kept if has == {
        **had, submission.starts_at_place: submission.starts_on,
    } else submission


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


__all__ = ["on_the_new_card", "without_a_needless_start"]
