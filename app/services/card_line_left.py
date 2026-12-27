"""
Shekel Budget App -- What becomes of a payment's earlier due dates once it leaves their card

A payment that repeats on each statement's due date takes its dates from the card it is sent
to, so where a save moves it off that card its earlier payments would lose their days: $50.00
due on the Visa's 27th, sent to Savings instead, would have no date for January's or
February's.  **No payment's date changes because it is sent somewhere else** (three Decisions
on step#5218):

* the days the card gave are written down as plain dates, "the 27th of each month", for the
  payments the move leaves on no day of their own or on another card's
  (:func:`on_the_days_they_had`);
* a payment due before the date typed is still on the card (**ruling#5374**), so it goes on
  following the card's due dates, a corrected one among them;
* the payments still to come take the new card's due dates, which is the schedule's own start
  and no matter of this module (:mod:`app.services.card_line_moved`).

A card's own terms can have moved the day in between, from the 27th to the 15th: each day is
then a set of dates of its own.

Services-boundary discipline (``CLAUDE.md`` Architecture): plain values in and out; no Flask
symbol.  :func:`write_the_days_they_had` alone writes, to the rule it is handed, and does not
flush.
"""

from collections.abc import Mapping
from dataclasses import replace
from datetime import date
from itertools import count

from app.enums import RecurrenceUnitEnum
from app.models.transfer_template import TransferTemplate
from app.services._moved_line import DatedLine
from app.services.card_statement import DueDateSchedule, due_dates_of_each_card
from app.services.card_terms import due_dates_of_account
from app.services.definition_accounts import MoneyAccounts, accounts_of
from app.services.pay_calendar import PayCalendar
from app.services.recurrence import (
    AuthoredLine,
    EarlierTerms,
    RecurrenceSpec,
    authored_line,
    follows_card_due_dates,
    offerable_nominal_days,
    restate_line,
    stored_cadence,
)
from app.services.recurring_transfer_query import account_paid_into
from app.utils.by_day import ByDay


def on_the_days_they_had(
    line: AuthoredLine, before: ByDay[MoneyAccounts], after: ByDay[MoneyAccounts],
    calendar: PayCalendar, *, begins: int | None,
) -> AuthoredLine:
    """Return *line* with each earlier payment on the day it had before the accounts change.

    Args:
        line: The line the save leaves, its newest terms the ones that go on.
        before: The accounts of the payment as they stand.
        after: Those the save leaves.
        calendar: The owner's pay calendar.
        begins: The place the save's own terms start at, ``None`` where it states none.  A
            set from there on is this save's, on the dates of the card it sends them to: it
            is an earlier one only where a break comes after it (step#5217).

    Returns:
        The line to store: *line* itself where no earlier payment follows a card's due dates,
        or each still follows the same card's.
    """
    if before == after or not any(
        follows_card_due_dates(terms.spec.unit) for terms in line.earlier
    ):
        return line
    had, has = (accounts.map(_due_dates_of) for accounts in (before, after))
    earlier: list[EarlierTerms] = []
    for terms in line.earlier:
        if not follows_card_due_dates(terms.spec.unit) or (
            begins is not None and terms.spec.starts_at_place >= begins
        ):
            earlier.append(terms)
            continue
        days, stays = _days_of(terms, had), _days_of(terms, has)
        moved = next(
            (place for place, day in days.items() if stays.get(place) != day), None,
        )
        if moved is None:
            earlier.append(terms)
            continue
        if moved > terms.spec.starts_at_place:
            earlier.append(replace(terms, through_place=moved - 1))
        earlier.extend(_on_plain_dates(
            terms.spec, {place: day for place, day in days.items() if place >= moved},
            calendar,
        ))
    return replace(line, earlier=tuple(earlier))


def _due_dates_of(accounts: MoneyAccounts) -> DueDateSchedule | None:
    """Return the due dates of the card *accounts* pay, or ``None`` where they pay none."""
    return due_dates_of_account(account_paid_into(accounts))


def _days_of(
    terms: EarlierTerms, due_dates: ByDay[DueDateSchedule | None],
) -> dict[int, date]:
    """Return ``{place: due date}`` of one earlier set of terms, over *due_dates*.

    Args:
        terms: A set that repeats on due dates.
        due_dates: Those of the card it pays, by the day.

    Returns:
        Each place it governs that has one, in order.
    """
    return dict(zip(
        range(terms.spec.starts_at_place, terms.through_place + 1),
        due_dates_of_each_card(due_dates, terms.spec.stated_day),
    ))


def _on_plain_dates(
    spec: RecurrenceSpec, days: Mapping[int, date], calendar: PayCalendar,
) -> list[EarlierTerms]:
    """Return monthly terms that name each of *days* at its place.

    Args:
        spec: The set the days were of, whose every other term the new ones keep.
        days: ``{place: day}`` for consecutive places, ascending.
        calendar: The owner's pay calendar.

    Returns:
        The sets, each as long as it can be: one unless the card's terms changed the day.
    """
    found: list[EarlierTerms] = []
    left = dict(days)
    while left:
        first = min(left)
        monthly = replace(
            spec, unit=RecurrenceUnitEnum.MONTH, interval_n=1,
            starts_on=left[first], starts_at_place=first,
        )
        # A date on the last day of a short month can be the 28th or the 31st: the one that
        # names the most of them is the day it was.
        terms, through = max(
            (
                (one, _names_through(one, left, calendar))
                for one in (monthly, *(
                    replace(monthly, nominal_day=day) for day in offerable_nominal_days(
                        monthly.unit, monthly.stated_day,
                    )
                ))
            ),
            key=lambda answer: answer[1],
        )
        found.append(EarlierTerms(terms, through_place=through))
        left = {place: day for place, day in left.items() if place > through}
    return found


def _names_through(
    monthly: RecurrenceSpec, days: Mapping[int, date], calendar: PayCalendar,
) -> int:
    """Return the last place to which *monthly* names each of *days* without a break.

    Args:
        monthly: Monthly terms from the first of *days*, on that very day.
        days: See :func:`_on_plain_dates`.
        calendar: The owner's pay calendar.

    Returns:
        The place, the first one's own at least.
    """
    named = DatedLine(AuthoredLine(monthly), calendar).days_through(max(days))
    return next(
        place for place in count(monthly.starts_at_place)
        if place + 1 not in days or named.get(place + 1) != days[place + 1]
    )


def write_the_days_they_had(
    template: TransferTemplate, after: ByDay[MoneyAccounts], calendar: PayCalendar, *,
    begins: int | None,
) -> None:
    """Write *template*'s line as :func:`on_the_days_they_had` leaves it.

    Called with the save's schedule written and its accounts not yet, since the days are the
    ones the accounts it leaves gave.

    Args:
        template: The transfer.  Its rule is written through the ORM and not flushed.
        after: The accounts the save leaves it.
        calendar: The owner's pay calendar.
        begins: See :func:`on_the_days_they_had`.
    """
    rule = template.recurrence_rule
    if rule is None or stored_cadence(rule) is None:
        return
    line = authored_line(rule)
    kept = on_the_days_they_had(
        line, accounts_of(template), after, calendar, begins=begins,
    )
    if kept != line:
        restate_line(rule, kept, calendar)


__all__ = ["on_the_days_they_had", "write_the_days_they_had"]
