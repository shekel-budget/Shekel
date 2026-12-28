"""The cadences the suite's fixtures and sweeps name: the seven the frozen recurrence blob was
computed for, and the two weekly ones no sweep holds.

It imports no other test helper, so :mod:`tests._events` and every helper built on it can
use what is here.
"""

from dataclasses import dataclass

from app.enums import PeriodPlacementEnum, RecurrenceUnitEnum


@dataclass(frozen=True)
class ShapeCadence:
    """The cadence one shape states, as ``budget.recurrence_rules`` holds it.

    **A shape stated a closed-set PATTERN until plan step R7c-c**, and the
    seven constants below carry the names those members had, so every call site
    reads as it always did and every LABEL in the blob is untouched.  What
    changed underneath is the vocabulary: ``pattern_id`` is dropped, and a rule
    states its cadence in ``interval_n`` / ``unit_id`` / ``placement_id``.

    That is the same substitution R7c-b made one leaf earlier for the anchor --
    a shape stated ``(day_of_month, month_of_year, start_date)`` and now states
    ``starts_on`` -- and it is made the same way, for the same reason: re-keying
    the labels would make the diff unreadable at exactly the step whose whole
    evidence is that the diff is EMPTY.

    **From plan step R9 this class IS the whole test-side cadence
    vocabulary.**  The suite passed a ``RecurrencePatternEnum`` member or its
    display string until then, resolved through a
    ``CADENCE_BY_LEGACY_NAME`` table here; R9 deletes that enum with
    ``ref.recurrence_patterns``, and the table went with it rather than
    outliving both as a third spelling.  A fixture states the two axes now, so
    a mistyped cadence is a ``NameError`` at import rather than a lookup that
    fails on the first call.

    Attributes:
        interval_n: The interval this cadence fixes, or ``None`` when the SHAPE
            states its own -- true of exactly the paycheck-space cadence the
            ``every_n_periods`` sweep varies.
        unit: The cadence unit.
        placement: Which pay period funds an occurrence.
    """

    interval_n: int | None
    unit: RecurrenceUnitEnum
    placement: PeriodPlacementEnum

    @property
    def label(self) -> str:
        """Return a stable test id for this cadence, derived from its axes.

        The parametrize id for every sweep over :data:`BASELINE_CADENCES`.
        DERIVED rather than written down, so it cannot come to name a cadence
        other than the one it is attached to -- which a second table keyed by
        the same seven names could, and which is the drift that retired
        ``CADENCE_BY_LEGACY_NAME``.  ``every_n_periods`` is the one cadence
        fixing no interval, and it reads ``n`` where the others read a number.

        Returns:
            The id, e.g. ``every-3-month`` or
            ``every-1-month-period_starting_on_or_after``.
        """
        every = "n" if self.interval_n is None else str(self.interval_n)
        placed = (
            "" if self.placement is PeriodPlacementEnum.CONTAINING_DATE
            else f"-{self.placement.value}"
        )
        return f"every-{every}-{self.unit.value}{placed}"


#: The seven cadences the closed pattern set could name, under its own names.
#:
#: Verbatim what ``recurrence._frequency.PATTERN_DERIVATIONS`` held before plan
#: step R7c-c deleted it, which is why the blob does not move: each shape
#: resolves to the reading its pattern always decoded to.
EVERY_PERIOD = ShapeCadence(
    1, RecurrenceUnitEnum.PERIOD, PeriodPlacementEnum.CONTAINING_DATE,
)


EVERY_N_PERIODS = ShapeCadence(
    None, RecurrenceUnitEnum.PERIOD, PeriodPlacementEnum.CONTAINING_DATE,
)


MONTHLY = ShapeCadence(
    1, RecurrenceUnitEnum.MONTH, PeriodPlacementEnum.CONTAINING_DATE,
)


MONTHLY_FIRST = ShapeCadence(
    1, RecurrenceUnitEnum.MONTH,
    PeriodPlacementEnum.PERIOD_STARTING_ON_OR_AFTER,
)


QUARTERLY = ShapeCadence(
    3, RecurrenceUnitEnum.MONTH, PeriodPlacementEnum.CONTAINING_DATE,
)


SEMI_ANNUAL = ShapeCadence(
    6, RecurrenceUnitEnum.MONTH, PeriodPlacementEnum.CONTAINING_DATE,
)


ANNUAL = ShapeCadence(
    1, RecurrenceUnitEnum.YEAR, PeriodPlacementEnum.CONTAINING_DATE,
)


#: The seven above as ONE sweep space, in the order the closed set held them.
#:
#: **What every "each cadence" sweep in the suite parametrizes over**, so a
#: cadence added here is swept by all of them and one added to a list written
#: out in a test file is swept by that file alone.  Its ids come from
#: :attr:`ShapeCadence.label`.
#:
#: **It replaced ``CADENCE_BY_LEGACY_NAME`` at plan step R9**, a dict keyed by
#: the display names ``ref.recurrence_patterns`` carried, which the fixture
#: helpers took as shorthand.  That table was the last place a FIXTURE
#: resolved a closed-set name through, and R9 drops the table and the enum
#: those names came from -- so the sweep space is the cadences themselves now.
#: The names survive in exactly one place, legitimately:
#: ``test_closed_pattern_set_dies_migration.py`` grades
#: ``d9f5c1a48b73._pattern_for``, whose DOWNGRADE must keep speaking them.
#:
#: These seven are NOT the authorable space, which is wider and which
#: ``test_recurrence_frequency.TestTheOfferSetIsWhatTheAppCanHonour`` grades:
#: they are the cadences the frozen blob's hand-checked answers were computed
#: for.
BASELINE_CADENCES: tuple[ShapeCadence, ...] = (
    EVERY_PERIOD,
    EVERY_N_PERIODS,
    MONTHLY,
    MONTHLY_FIRST,
    QUARTERLY,
    SEMI_ANNUAL,
    ANNUAL,
)


#: Every week, funded by the paycheck containing each date, and the same
#: cadence funded from the first paycheck starting on or after it -- the
#: cadence the closed set could never name (plan step R8-b).  Named here
#: because both engines' weekly cases author them, and in NO sweep: the frozen
#: blob holds no answer computed for them, so they stay out of the tuple above.
WEEKLY = ShapeCadence(
    1, RecurrenceUnitEnum.WEEK, PeriodPlacementEnum.CONTAINING_DATE,
)


WEEKLY_FIRST = ShapeCadence(
    1, RecurrenceUnitEnum.WEEK,
    PeriodPlacementEnum.PERIOD_STARTING_ON_OR_AFTER,
)
