"""What one shape states, and the rule and the spec built from it.

The shape itself, and the unsaved rule and the authored spec each built from the same shape.
The cadences a shape names are :mod:`tests._cadences`.
"""

from dataclasses import dataclass
from datetime import date

from app.models.recurrence_rule import RecurrenceRule
from app.services.pay_calendar import PayCalendar
from app.services.recurrence import RecurrenceSpec, build_transient_rule, end_bound_from_columns

from tests._cadences import ShapeCadence

from ._schedules import SCHEDULE_START, SHAPE_USER_ID


@dataclass(frozen=True)
class RuleShape:
    """One rule configuration to freeze the engine's answer for.

    A shape is the rule's column values plus a stable label.  It is NOT a
    :class:`~app.models.recurrence_rule.RecurrenceRule`; the rule is built from
    it by :func:`build_shape_rule` at capture time, so the shape can be
    declared without an app context while the rule cannot.

    **The shape's own vocabulary moved at plan step R7c-b**, and every
    captured line survived it.  A shape stated ``(day_of_month, month_of_year,
    start_date)`` until then, three fields the resolver RECONSTRUCTED a first
    occurrence from on every read; ruling R-R16 made that date the authored
    value, so each shape states it directly.  The translation was computed on
    the pre-cutover tree by driving ``resolve`` over all 434 shapes, and the
    blob is what proves it landed: a shape that now means something else moves
    its own lines, and none did.

    Attributes:
        label: Stable, sortable identity for this shape in the blob.  Encodes
            every field that differs from the defaults, so a reader diffing the
            snapshot can reconstruct the rule without consulting this package.
            **Unchanged across the vocabulary move**, deliberately: a label
            keyed on ``moy11.dom01`` still names the shape it always named, and
            re-keying them would have made the diff unreadable at exactly the
            step whose whole evidence is that the diff is empty.
        cadence: What the rule's cadence columns hold, as one of the seven
            :class:`ShapeCadence` constants above.  Still keyed under the closed
            set's own names because every case here was hand-checked under one.
        interval_n: ``EVERY_N_PERIODS`` interval; 1 elsewhere.
        starts_on: The rule's FIRST OCCURRENCE (ruling R-R16) -- for a
            paycheck-space cadence a date anywhere in the paycheck it bills in,
            which the write door normalises onto that paycheck's payday.
        nominal_day: The day the rule MEANS when *starts_on*'s own month was
            too short to hold it, and ``None`` otherwise.
        end_date: The rule's closing validity bound.
        long_cadence: Capture this shape against the 90-day schedule instead
            of the biweekly one (the D3 shapes).
    """

    label: str
    cadence: ShapeCadence
    starts_on: date = SCHEDULE_START
    interval_n: int = 1
    nominal_day: int | None = None
    end_date: date | None = None
    long_cadence: bool = False


def build_shape_rule(
    shape: RuleShape, calendar: PayCalendar,
) -> RecurrenceRule:
    """Return a real, unsaved rule for *shape*.

    Requires an app context: ``unit_id``, ``placement_id`` and ``shift_id``
    resolve through ``ref_cache``, the same lookup production uses, so a
    shape can never name a cadence axis the database does not carry.  It
    said ``pattern_id`` until plan step R9, four steps after the column it
    named was dropped.

    ``interval_n`` is passed explicitly because SQLAlchemy applies
    ``default=`` at INSERT and this row is never inserted -- an unflushed rule
    would otherwise carry ``None`` where production has 1, and the resolver
    would be exercised on a shape production never sees.  ``offset_periods``
    was passed for the same reason until plan step R7b-4; plan step R7c-c
    dropped the column.

    **The rule carries an unsaved OWNER from plan step R-F6**, built inside
    ``build_transient_rule`` from the spec's own ``user_id``: a recurrence rule
    belongs to exactly one definition, and ``RecurrenceRule.user_id`` reads
    through to it.  Nothing is added to a session, so the blob is still
    captured without touching the database -- and it stayed byte-identical
    across the step, which is what says the ownership move changed no
    occurrence and no due date.

    Args:
        shape: The configuration to build.
        calendar: The schedule the shape resolves against.

    Returns:
        An unsaved :class:`~app.models.recurrence_rule.RecurrenceRule`.
    """
    return build_transient_rule(build_shape_spec(shape), calendar)


def build_shape_spec(shape: "RuleShape") -> RecurrenceSpec:
    """Return the authored spec for *shape*.

    The two-axis sibling of :func:`build_shape_rule`: that one builds what the
    OLD engine reads (a :class:`~app.models.recurrence_rule.RecurrenceRule`),
    this one builds what the new engine's producer reads (a
    :class:`~app.services.recurrence.RecurrenceSpec`, which
    ``app.services.recurrence.resolve`` turns into the two-axis meaning).
    Both are built from the SAME shape, which is the whole point: a parallel
    run that fed the two engines differently would prove nothing.

    **A ``start_period_id`` was deliberately left unset here** until plan
    step R7b-4 deleted the field: the baseline captures with no lower window
    bound (``capture_shape``) and ``resolve`` reaches the schedule's opening
    through ``PayCalendar.opening_bound()``, so a start period would have added
    a bound the captured answers were never measured under.  ``starts_on`` IS
    set, on every shape since plan step R7c-b, and it is the same reasoning
    read forward: it is the rule's own first occurrence (ruling R-R16) rather
    than a window laid over it.

    **The shape's CADENCE is read off its own axes** (plan step R7b): the
    spec speaks the two-axis vocabulary now, and a shape is a set of stored
    COLUMN values.  Reading them here is what keeps the two builders on this
    page two views of one shape -- ``build_shape_rule`` writes the columns and
    this reads them back through the same seam the read door uses, so a shape
    cannot mean one thing to the engine and another to the resolver.

    Requires an app context: the cadence axes resolve through ``ref_cache``.

    Args:
        shape: The configuration to build.

    Returns:
        The :class:`~app.services.recurrence.RecurrenceSpec`.
    """
    return RecurrenceSpec(
        user_id=SHAPE_USER_ID,
        unit=shape.cadence.unit,
        starts_on=shape.starts_on,
        interval_n=(
            shape.interval_n if shape.cadence.interval_n is None
            else shape.cadence.interval_n
        ),
        placement=shape.cadence.placement,
        nominal_day=shape.nominal_day,
        # Read through the same column-to-bound seam the READ DOOR uses
        # (plan step R7b-3), for the reason the cadence is read off the
        # axes: a shape is a set of stored COLUMN values, so building the
        # spec's bound any other way would let a shape mean one thing to the
        # engine and another to the resolver.
        end_bound=end_bound_from_columns(shape.end_date, None),
    )
