"""
Shekel Budget App -- The months deleted from a repeating item

One month deleted from a bill, an income or a transfer is a record on the item (step#5217,
:class:`~app.models.deleted_occurrence.DeletedOccurrence`), and its row goes.  This module is
the one writer of those records, and says what they say:

* **By its place in the item's line** (:func:`places_deleted`).  Every walk that keeps rows leaves
  the place out (:attr:`~app.services.recurrence.ResolvedRecurrence.deleted`), so no save, no new
  paycheck and no return from the archive plans it again.  A change of the due day, the price or
  the account leaves the place, and so the deletion, as it was.
* **By its date, for one the line has no place for** (:func:`dates_deleted`): one the item was
  given apart from its schedule, and every one whose line has ended.

**A line that ends turns its places into the dates they had** (:func:`leave_the_line`), and one
that begins takes a date it names into the place there (:func:`take_into_the_line`), as the rows
do (:mod:`app.services.new_rhythm`, :mod:`app.services.line_start`): the 4th month of rent once a
month is no one paycheck of rent every paycheck, and Mar 10 deleted is Mar 10 deleted when the
rent is monthly again.

Services-boundary discipline (``CLAUDE.md`` Architecture): a definition or a row in, plain values
out; no Flask symbol.  The writers change the session alone, and never commit.
"""

from collections.abc import Mapping
from datetime import date

from app.extensions import db
from app.models.deleted_occurrence import DeletedOccurrence
from app.models.transaction import Transaction
from app.models.transaction_template import TransactionTemplate
from app.models.transfer import Transfer
from app.models.transfer_template import TransferTemplate
from app.services.definition_accounts import accounts_on


def places_deleted(definition: object) -> frozenset[int]:
    """Return the places in *definition*'s line of the months deleted from it.

    Args:
        definition: A bill, an income or a transfer; or what a walk is asked of beside those, a
            payroll line's rule or a definition not saved yet, which has none to delete and is
            asked by name.

    Returns:
        The places.
    """
    return frozenset(
        month.place_in_line for month in getattr(definition, "deleted_occurrences", ())
        if month.place_in_line is not None
    )


def dates_deleted(template: TransactionTemplate | TransferTemplate) -> frozenset[date]:
    """Return the dates of the months deleted from *template* that its line has no place for."""
    return frozenset(
        month.occurs_on for month in template.deleted_occurrences
        if month.occurs_on is not None
    )


def cards_they_were_on(definition: object) -> dict[int, tuple[int | None, date | None]]:
    """Return, for each deleted month at a place, the card its row was on and since what day.

    Args:
        definition: As :func:`places_deleted` takes it.

    Returns:
        ``{place: (the card, the day it came onto it)}``, both ``None`` for one no card dated.
    """
    return {
        month.place_in_line: (month.on_card_id, month.on_card_from)
        for month in getattr(definition, "deleted_occurrences", ())
        if month.place_in_line is not None
    }


def remember(row: Transaction | Transfer) -> None:
    """Record on *row*'s item that its owner deleted the month *row* is.

    Written beside the row's own removal (:func:`~app.services.transaction_service
    .delete_transaction`, :func:`~app.services.transfer_service.delete_a_month`).  A row that
    answers no date is no month of its item, and leaves nothing to record.

    Args:
        row: A row of a repeating item, about to be removed.
    """
    template = row.template
    if row.place_in_line is not None:
        if row.place_in_line in places_deleted(template):
            return
        month = DeletedOccurrence(place_in_line=row.place_in_line)
    elif row.occurs_on is not None and row.occurs_on not in dates_deleted(template):
        month = DeletedOccurrence(occurs_on=row.occurs_on)
    else:
        return
    if row.on_card_from is not None:
        month.on_card_id = accounts_on(row).destination_id
        month.on_card_from = row.on_card_from
    template.deleted_occurrences.append(month)


def leave_the_line(
    template: TransactionTemplate | TransferTemplate, leaving: Mapping[int, date | None],
) -> None:
    """Know each deleted month at a place in *leaving* by the date it had there.

    Args:
        template: The item whose line ends, at some of its places or all.
        leaving: The places, and the date the line gave each before this save.  ``None`` for one
            it gave none, a month the item owed nothing for already, which is forgotten: the
            place is another month's from now on.
    """
    known = set(dates_deleted(template))
    for month in list(template.deleted_occurrences):
        if month.place_in_line not in leaving:
            continue
        day = leaving[month.place_in_line]
        if day is None or day in known:
            template.deleted_occurrences.remove(month)
            continue
        month.place_in_line, month.occurs_on = None, day
        known.add(day)


def take_into_the_line(
    template: TransactionTemplate | TransferTemplate, taken: Mapping[date, int],
) -> None:
    """Know each deleted month on a date in *taken* by the place a line that begins has there.

    Args:
        template: The item whose line begins.
        taken: The dates, and the place of each (:func:`~app.services.line_start.begin_the_line`
            says which).
    """
    # Every place the old line had is a date by now, and the database is told so first: written
    # together, one record could take a place another has not left yet, which its index refuses.
    db.session.flush()
    for month in template.deleted_occurrences:
        if month.occurs_on in taken:
            month.place_in_line, month.occurs_on = taken[month.occurs_on], None


__all__ = [
    "cards_they_were_on",
    "dates_deleted",
    "leave_the_line",
    "places_deleted",
    "remember",
    "take_into_the_line",
]
