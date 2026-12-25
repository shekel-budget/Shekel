"""
Shekel Budget App -- One change to an owner's payday set

The value every door of :mod:`app.services.pay_period_write` composes and its
``_apply`` carries out: what is retired, what is recorded, and the one era
write that goes with them.  It is a module of its own because the writer passed
1,000 lines (**task#3993**); it writes nothing, so ``pay_period_write`` is still the one
module that constructs or deletes a pay period.  :func:`with_its_lines` adds what the
change does to the owner's bills, worked out by :mod:`app.services.pay_period_lines`.
"""

from dataclasses import dataclass, field, replace
from datetime import date

from app.services import pay_era_write, pay_rhythm
from app.services.pay_calendar import PayCalendar, PayCalendarError
from app.services.pay_period_lines import LinesPlan, planned
from app.services.pay_schedule_service import ScheduleFacts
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
            ``pay_period_write._owner_paydays`` read, so the OWNER scoping is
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
        lines: What the change does to the owner's recurring definitions, worked out
            from the paydays either side of it before anything is written.
    """

    user_id: int
    retiring: list[int]
    recording: list[date]
    era: pay_rhythm.Era | pay_era_write.EarliestRephase | None
    eras_standing: tuple[date, ...]
    lines: LinesPlan = field(default_factory=LinesPlan)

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
    surviving = [pair for pair in current if pair[0] not in change.retiring]
    if not surviving and not change.recording:
        return change
    # A payday not saved yet is a paycheck the bills can go to, so it answers with an id;
    # below zero, no saved one can be mistaken for it.
    recording = [(-n, payday) for n, payday in enumerate(change.recording, start=1)]
    eras = () if facts is None else facts.eras

    def _calendar(paydays, of_eras):
        """Return the owner's calendar of *paydays*, planned on *of_eras*."""
        return PayCalendar.from_paydays(
            paydays=paydays, eras=of_eras, user_id=change.user_id,
            history_opens_on=None if facts is None else facts.history_opens_on,
        )

    try:
        before = _calendar(current, eras) if current else None
    except PayCalendarError:
        if surviving or keeps_bills:
            raise
        # A reset repairs a schedule the app cannot derive
        # (``pay_period_write.owner_period_ids``), and goes on without its old paydays.
        before = None
    return replace(change, lines=planned(
        change.user_id,
        PaydayMove(
            before=before,
            after=_calendar([*surviving, *recording], change.eras_after(eras)),
            kept=frozenset(payday for _period_id, payday in surviving),
        ),
        rebuilt=change.retiring if keeps_bills else (),
    ))
