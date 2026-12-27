"""
Shekel Budget App -- The dates a loan gives its own payment when its edit form is saved

A loan sets the dates of its own payment (**R-R81**), so that payment's edit form has no
date to settle and :mod:`app.services.next_due` is not asked.  :func:`settle_on_its_loan` is
what is asked instead, in the same words: the start the save leaves, the place in the line
that takes it, or why the save is refused.

**One that repeats as often as it did** is only re-dated
(:func:`~app.services.loan_payment_line.contract_start_in_line`).  The edit page's list reads
that here; the save leaves the writing of it to
:func:`~app.services.loan_recurrence_sync.sync_loan_payment_start`, which every other door
where a loan's dates can move calls too.

**A change of how often it repeats ends its line and starts another** (**ruling#5684**), as a
bill's does (:mod:`app.services.new_rhythm`), so it is settled before the save writes
anything: the save then ends the old line, opens the new one's prices and states the amount
in the one order they can go in.  Where the new one starts (:func:`_takes_over`):

* **a payment that has begun** pays up to the end of the stretch its latest paid or due one
  covers.  Monthly with Mar 1 paid, made every paycheck on Mar 20: April's days are the first
  not paid for, so it starts on Apr 10, the first payday from Apr 1;
* **one that has not begun, and one the save moves onto the loan**, has paid the loan
  nothing, so no day is covered and it starts on the loan's next installment;
* **neither starts before the transfer pays the loan** (step#5218): what goes to another
  account until then repeats as it did.

Services-boundary discipline (``CLAUDE.md`` Architecture): a line, a submission and the
accounts the save leaves in, plain values out; no Flask symbol, no write, and today is the
line's.
"""

from dataclasses import replace
from datetime import date

from app.services import loan_loaders
from app.services.definition_accounts import pays_its_account_from
from app.services.line_places import DefinitionLine, reading_on
from app.services.loan_payment_line import LoanInstallments, contract_start_in_line
from app.services.loan_recurrence_sync import loan_cadence_spec
from app.services.new_rhythm import NewRhythm, is_a_new_rhythm
from app.services.next_due import SettledNextDue, with_its_places
from app.services.recurrence import (
    UNSET,
    EndBound,
    MonthReading,
    RecurrenceSpec,
    RecurrenceSubmission,
    SettledPlaces,
)
from app.services.recurring_definition import UnsavedDefinition

#: Its "Ends" box is locked, so neither names a later end as the way on.
_STARTS_AFTER_THE_END = (
    "This stops repeating on {end}, before the new schedule's first date, {day}. "
    "Archive it, or set it up again with no end date."
)
_STARTS_AFTER_THE_LAST = (
    "This repeats {count} times, and none are left to be due on {day}. "
    "Archive it, or set it up again with no end."
)


def settle_on_its_loan(
    line: DefinitionLine, submission: RecurrenceSubmission, definition: UnsavedDefinition,
) -> SettledNextDue:
    """Return what saving *submission* does to the line of a payment its loan dates.

    Args:
        line: The transfer's line as it stands, before any write.
        submission: What the edit form stated, a cadence among it and no start: the
            transfer's owner has none to state.
        definition: The accounts the save leaves it moving money between, owner-checked by
            the caller.  It pays into a configured loan.

    Returns:
        The :class:`~app.services.next_due.SettledNextDue`: *submission* with the loan's date
        and its place stated, or as given where the stored dates stay.

    Raises:
        EmptyAuthoredWindowError: See
            :func:`~app.services.loan_payment_line.contract_start_in_line`.
    """
    contract = loan_cadence_spec(
        submission.applied_to(line.template.recurrence_rule),
        loan_loaders.load_loan_params(definition.newest_to_account_id),
    )
    if not is_a_new_rhythm(line, contract):
        re_dated = contract_start_in_line(line, contract, definition)
        return with_its_places(line, SettledNextDue(submission if re_dated is None else replace(
            submission,
            starts_on=re_dated.stated_day,
            places=SettledPlaces(starts_at=re_dated.starts_at_place),
            reading=MonthReading(nominal_day=re_dated.nominal_day),
        )), definition)
    day, reading, place = _takes_over(line, contract, definition)
    return with_its_places(line, SettledNextDue(
        replace(
            submission, starts_on=day, reading=reading,
            places=SettledPlaces(starts_at=place), taken_by=UNSET,
        ),
        refusal=_refusal_of(day, place, contract.end_bound),
        starts_a_new_rhythm=True,
    ), definition)


def _takes_over(
    line: DefinitionLine, contract: RecurrenceSpec, definition: UnsavedDefinition,
) -> tuple[date, MonthReading, int]:
    """Return where *contract*, repeating at another rhythm than *line*, takes it over.

    Args:
        line: The line as it stands.
        contract: The new repeat, starting at the loan's first installment and read by the
            loan's payment day.
        definition: See :func:`settle_on_its_loan`.

    Returns:
        ``(its first date, how the repeat reads it, the place it takes)``.  The date is one
        of the loan's installments the payment can pay.  **The place is never one already
        behind**: a payment just set up on an older loan has places from before it that no
        row answered, and starting at one of those would read as a payment that has not
        begun, which the loan's next change would re-date
        (:func:`~app.services.loan_payment_line.contract_start_in_line`).
    """
    rhythm = NewRhythm(
        line=line, spec=contract, definition=definition, phase_is_stated=True,
    )
    installments = LoanInstallments(
        contract=rhythm.resolved, calendar=line.ctx.calendar(),
    )
    is_moved = line.template.newest_to_account_id != definition.newest_to_account_id
    pays_from = pays_its_account_from(definition, line.today)
    if is_moved or not rhythm.has_begun():
        day = installments[installments.first_payable(pays_from)]
        place = rhythm.first_open_from(pays_from).number
    else:
        opens = max(rhythm.opens_on(), pays_from)
        day = installments[installments.first_payable(opens)]
        place = max(rhythm.taking(day).number, rhythm.first_open_from(opens).number)
    return day, reading_on(rhythm.resolved.newest, day), place


def _refusal_of(day: date, place: int, end: EndBound) -> str | None:
    """Return why a payment that ends at *end* cannot start on *day* at *place*, or ``None``.

    Args:
        day: The new schedule's first date.
        place: The place it takes.
        end: The payment's own end, one its owner set before it was the loan's payment
            (**R-R82**).

    Returns:
        The sentence its owner reads: the new schedule would have no date at all.
    """
    if end.admits(place_in_line=place, occurrence=day):
        return None
    worded = f"{day:%b %-d, %Y}"
    if end.end_date is not None:
        return _STARTS_AFTER_THE_END.format(
            end=f"{end.end_date:%b %-d, %Y}", day=worded,
        )
    return _STARTS_AFTER_THE_LAST.format(count=end.max_occurrences, day=worded)


__all__ = ["settle_on_its_loan"]
