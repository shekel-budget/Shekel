"""
Shekel Budget App -- One change to an owner's payday set

The value every door of :mod:`app.services.pay_period_write` composes and its
``_apply`` carries out: what is retired, what is recorded, the one payday put on
another day, and the one era write that goes with them.  It is a module of its own
because the writer passed 1,000 lines (**task#3993**); it writes nothing, so
``pay_period_write`` is still the one module that constructs, moves or deletes a pay
period.  What a change is composed FROM is read here too (:func:`owner_paydays`).
:func:`with_its_lines` adds what the change does to the owner's bills, worked out by
:mod:`app.services.pay_period_lines`.
"""

from dataclasses import dataclass, field, replace
from datetime import date

from app.extensions import db
from app.models.pay_period import PayPeriod
from app.services import pay_era_write, pay_rhythm
from app.services.pay_calendar import (
    PayCalendar,
    PayCalendarError,
    planned_payday,
    schedule_for,
    scheduled_payday,
)
from app.services.pay_period_lines import LinesPlan, planned
from app.services.pay_schedule_service import ScheduleFacts
from app.services.payday_bounds import days_open_to
from app.services.payday_move import PaydayMove


@dataclass(frozen=True)
class PaydayBatch:
    """The paydays a door states: where they start, how many, and the rhythm between them.

    Attributes:
        first_payday: The first of them, as a day on the owner's nominal grid.
        num_periods: How many, those already recorded included.
        rhythm: How often the owner is paid and what payroll does on a closed day.
    """

    first_payday: date
    num_periods: int
    rhythm: pay_rhythm.Rhythm


@dataclass(frozen=True)
class OnePayday:
    """One saved payday put on another day (step#7747).

    Attributes:
        period_id: The ``budget.pay_periods.id`` of its paycheck.
        was: The day it is saved on.
        now: The day it came.
    """

    period_id: int
    was: date
    now: date


@dataclass(frozen=True)
class PaydayChange:
    """One change to an owner's payday set, applied as ONE operation.

    **Every door that writes composes into this, and an adversarial review of
    plan step C3-b is why it exists.**  ``retire_paydays`` and
    ``record_paydays`` used to apply their halves separately, so regenerate --
    which retires a tail and records a new one -- judged its refusals against an
    interval that existed for one statement and was then widened again by the
    rebuild that is the whole point of the door.

    A claim about the final state has to be evaluated against the final state,
    so the two halves arrive together and every refusal is asked of the payday
    set the operation actually leaves behind.  *The rule whose false refusals
    measured this is gone (the coverage rule, deleted 2026-08-11), and its
    second reason went at plan step C4-c: while the derived columns were stored,
    two calls also re-materialised the calendar twice per rebuild and the first
    pass logged a phantom repair the second undid.  What is left is the
    refusals, and they are enough.*

    Attributes:
        user_id: The owning user.
        retiring: The ``budget.pay_periods.id`` values to DELETE.  Already
            intersected with what the owner actually holds by the caller's
            :func:`owner_paydays` read, so the OWNER scoping is
            structural rather than a property of the two callers.
        recording: The paydays to create, already filtered of any that exist.
        era: The batch's ONE era write, or ``None`` for none.  An
            :class:`~app.services.pay_rhythm.Era` is one this batch MINTS
            (:func:`~app.services.pay_era_write.era_to_mint`; ``None`` when it
            records nothing or continues the era covering its first payday
            on that era's own grid): one value, because a row written
            through two statements passes through a state neither means, and
            its ``effective_from`` is the batch's own ``first_payday``, a
            point on the grid the batch is written on -- always STATED by a
            door since plan step ``C17-c-2b``, where the continue path
            stopped computing one.  An
            :class:`~app.services.pay_era_write.EarliestRephase` MOVES the
            earliest era's phase in place, its rhythm untouched: down when
            :func:`~app.services.pay_period_write.prepend_paydays` records
            below the record (ruling **R-PC105**), up when
            :func:`~app.services.pay_period_write.retire_paydays` takes the
            record's first paydays (ruling **R-PC110**) -- the one era write a
            change that records nothing can carry.  One field rather than two,
            so a batch that mints cannot also move (review 2 of plan step
            ``pay_calendar:C18-b``).
        eras_standing: The ``effective_from`` of every era the batch leaves
            standing -- those with a surviving payday, and the earliest
            whenever any payday survives
            (:func:`~app.services.pay_era_write.eras_describing`); every
            other era is retired before the mint, all of them for an empty
            tuple (``reset``'s shape).  Derived by
            :func:`~app.services.pay_period_write.record_paydays` from the
            payday sets it computed, so no door can claim a wipe it did not
            perform; :func:`~app.services.pay_period_write.continue_paydays`
            and :func:`~app.services.pay_period_write.prepend_paydays` name
            every era.  Read only when the change RECORDS: a removal retires no
            era, so :func:`~app.services.pay_period_write.retire_paydays`
            passes an empty tuple that nothing reads.
        moving: The one saved payday put on another day, or ``None``.  A change that has
            one records and retires nothing, and writes no era.
        lines: What the change does to the owner's recurring definitions, worked out
            from the paydays either side of it before anything is written.
    """

    user_id: int
    retiring: list[int]
    recording: list[date]
    era: pay_rhythm.Era | pay_era_write.EarliestRephase | None
    eras_standing: tuple[date, ...]
    moving: OnePayday | None = None
    lines: LinesPlan = field(default_factory=LinesPlan)

    def keeps_a_paycheck(self, current: "list[tuple[int, date]]") -> bool:
        """Whether any of *current*, the owner's ``(id, payday)`` pairs, stands afterwards."""
        return any(period_id not in self.retiring for period_id, _payday in current)

    def paydays_after(self, current: "list[tuple[int, date]]") -> "list[tuple[int, date]]":
        """Return the owner's saved paydays once the change is applied.

        A payday not saved yet is a paycheck the bills can go to, so it answers with an id;
        below zero, no saved one can be mistaken for it, nor for the one it replaces
        (:attr:`~app.services.payday_move.PaydayMove.kept`).

        Args:
            current: Their ``(id, payday)`` pairs as they stand.

        Returns:
            The pairs it keeps, each on its day afterwards, then the ones it records.
        """
        moved = {} if self.moving is None else {self.moving.period_id: self.moving.now}
        return [
            *((period_id, moved.get(period_id, payday)) for period_id, payday in current
              if period_id not in self.retiring),
            *((-n, payday) for n, payday in enumerate(self.recording, start=1)),
        ]

    def eras_after(
        self, stored: "tuple[pay_rhythm.Era, ...]",
    ) -> "tuple[pay_rhythm.Era, ...]":
        """Return the owner's eras once this change is applied.

        Args:
            stored: Their eras as they stand.

        Returns:
            The earliest re-phased where the change moves it, the ones left standing and
            the one minted where it records paydays, and *stored* for a plain removal.
        """
        if isinstance(self.era, pay_era_write.EarliestRephase):
            earliest, *later = stored
            return (replace(earliest, effective_from=self.era.phase), *later)
        if not self.recording:
            return stored
        standing = tuple(
            era for era in stored if era.effective_from in self.eras_standing
        )
        return standing if self.era is None else (*standing, self.era)


def with_days_given(
    change: PaydayChange, current: "list[tuple[int, date]]", facts: ScheduleFacts,
) -> PaydayChange:
    """Return *change* with each paycheck its owner had put on another day on that day still.

    A rebuild states the days payroll SCHEDULED, and the day one of them really comes is
    another fact (a Decision on step#7747): Dec 30, 2027's paycheck, put on Dec 29, is on Dec
    29 when the paydays after it are built again.  It holds where the new schedule has the
    paycheck of the same scheduled day, and the day given is one it can be put on
    (:func:`~app.services.payday_bounds.days_open_to`); any other goes where the schedule puts
    it.

    Args:
        change: The rebuild, which every refusal of its paydays has passed.
        current: The owner's ``(id, payday)`` pairs as they stand.
        facts: Their schedule as it stands.

    Returns:
        The change, its paydays recorded still ascending.
    """
    before = _calendar(change.user_id, facts, current, facts.eras)
    given = {
        scheduled_payday(before, payday): payday for period_id, payday in current
        if period_id in change.retiring and payday != planned_payday(before, payday)
    }
    if not given:
        return change
    after = _calendar(
        change.user_id, facts, change.paydays_after(current), change.eras_after(facts.eras),
    )

    def _day_of(payday: date) -> date:
        """Return the day given for the paycheck planned on *payday*, or *payday*."""
        day = given.get(scheduled_payday(after, payday), payday)
        return day if day in days_open_to(after, payday) else payday

    return replace(change, recording=[_day_of(payday) for payday in change.recording])


def with_its_lines(
    change: PaydayChange, current: "list[tuple[int, date]]",
    facts: "ScheduleFacts | None", *, keeps_bills: bool = False,
) -> PaydayChange:
    """Return *change* with what it does to the owner's recurring definitions.

    Read-only, and asked once every refusal of the paydays themselves has passed.

    Args:
        change: The change, its paydays and era decided.
        current: The owner's ``(id, payday)`` pairs as they stand.
        facts: Their eras and the day their paychecks started, as they stand, or ``None`` for
            an owner with no schedule yet.  Both calendars are of that day, which no change
            of the paydays moves: a monthly limit counts the paydays from it on.
        keeps_bills: Whether the bills of the retired paychecks are kept.

    Returns:
        The change to apply.  One that leaves no payday moves no line: there is no payday
        for it to start on.

    Raises:
        PayCalendarError: A change that keeps a paycheck or its bills, of a schedule the
            application cannot derive.
    """
    paydays = change.paydays_after(current)
    if not paydays:
        return change
    eras = () if facts is None else facts.eras
    try:
        before = (
            _calendar(change.user_id, facts, current, eras) if current else None
        )
    except PayCalendarError:
        if change.keeps_a_paycheck(current) or keeps_bills:
            raise
        # A reset repairs a schedule the app cannot derive
        # (:func:`owner_period_ids`), and goes on without its old paydays.
        before = None
    return replace(change, lines=planned(
        change.user_id,
        PaydayMove(
            before=before,
            after=_calendar(change.user_id, facts, paydays, change.eras_after(eras)),
        ),
        rebuilt=change.retiring if keeps_bills else (),
    ))


def _calendar(
    user_id: int, facts: "ScheduleFacts | None", paydays: "list[tuple[int, date]]",
    eras: "tuple[pay_rhythm.Era, ...]",
) -> PayCalendar:
    """Return the calendar of *paydays* planned on *eras*, its paychecks started as *facts* say."""
    return PayCalendar.from_paydays(
        paydays=paydays, eras=eras, user_id=user_id,
        history_opens_on=None if facts is None else facts.history_opens_on,
    )


def one_payday_moved(user_id: int, period_id: int, now: date) -> PaydayChange:
    """Return the change that puts the paycheck *period_id* names on *now*.

    Read-only: the window that shows what would move asks this, and so does the act.

    Args:
        user_id: The owning user's id.
        period_id: One of their pay periods' ids.
        now: The day it came, one it can be put on
            (:func:`~app.services.payday_bounds.reject_day_out_of_reach`).

    Returns:
        The change, with what it does to the owner's bills.

    Raises:
        ValidationError: Two of a job's pay stubs, or two of its changes of pay, would be on
            one day (:func:`~app.services.starts_on_new_paydays.starts_moved`).
    """
    current = owner_paydays(user_id)
    return with_its_lines(
        PaydayChange(
            user_id=user_id, retiring=[], recording=[], era=None, eras_standing=(),
            moving=OnePayday(period_id, was=dict(current)[period_id], now=now),
        ),
        current, schedule_for(user_id),
    )


def owner_period_ids(user_id: int) -> "set[int]":
    """Return every ``budget.pay_periods.id`` *user_id* holds.

    **The door for a caller that means "the whole schedule"** -- today
    ``pay_period_admin.reset_pay_periods``, which retires every period and
    rebuilds from a corrected start.  It lives HERE, beside what a write is
    composed from: a read whose only purpose is to name rows for a write
    belongs with it.

    **It is deliberately not a calendar read** (adversarial review of plan step
    C2-f3b).  A first cut spelled this ``calendar_for(user_id).saved()``, which
    made the door that REPAIRS a broken schedule depend on the schedule being
    derivable: an owner with no ``budget.pay_schedule`` row whose last period
    spans more than a year resolved a cadence outside 1..365, and
    ``derive_periods`` refuses it -- so reset, which used to succeed there
    (it retires everything and records a fresh batch), became an unhandled 500.
    *That particular owner is unstorable since plan
    step C4-b-2 (ledger rows **P8** / **P35**), so the example no longer
    reproduces; the RULE it was an example of is what this door is built on and
    is not weakened by losing it.*  The identity of a row is not a derived value
    and must not be reached through one -- a repair door that asks the
    derivation for the ids it is about to fix can only repair schedules that
    were not broken.

    Args:
        user_id: The owning user's id.

    Returns:
        The ids, empty for an owner who has never generated a schedule.
    """
    return {period_id for period_id, _payday in owner_paydays(user_id)}


def owner_paydays(user_id: int) -> "list[tuple[int, date]]":
    """Return every one of *user_id*'s pay periods as ``(id, payday)``, ascending.

    Two columns rather than the ORM row, because two columns are the whole of
    what a write needs to know about what is already there: which rows a delete
    set actually names, and which paydays a batch would duplicate.  Hydrating a
    row to read an id and a date would put every other column of the table in
    the session for no reader -- the shape ``pay_calendar._loader`` already
    takes for the same reason.

    Ordered by ``start_date``, and that is the normalization rather than a
    preference: the payday is the fact, and until plan step C4-c the ordinal was
    a stored column this module had to recompute, so reading in ordinal order
    would have sorted by the answer.  There is no ordinal to sort by now.

    Args:
        user_id: The owning user's id.

    Returns:
        ``(budget.pay_periods.id, start_date)`` per period, payday ascending.
        Empty for an owner who has never generated a schedule.
    """
    return [
        (row.id, row.start_date)
        for row in db.session.query(PayPeriod.id, PayPeriod.start_date)
        .filter(PayPeriod.user_id == user_id)
        .order_by(PayPeriod.start_date)
        .all()
    ]
