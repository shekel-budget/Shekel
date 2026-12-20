"""
Shekel Budget App -- One change to an owner's payday set

The value every door of :mod:`app.services.pay_period_write` composes and its
``_apply`` carries out: what is retired, what is recorded, and the one era
write that goes with them.  It is a module of its own because the writer passed
1,000 lines (plan task **plan#3993**); it holds no query and no write, so
``pay_period_write`` is still the one module that constructs or deletes a pay
period.
"""

from dataclasses import dataclass
from datetime import date

from app.services import pay_era_write, pay_rhythm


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
    """

    user_id: int
    retiring: list[int]
    recording: list[date]
    era: pay_rhythm.Era | pay_era_write.EarliestRephase | None
    eras_standing: tuple[date, ...]
