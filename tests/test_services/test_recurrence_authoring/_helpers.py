"""The helpers and constants every part of this package shares: the module-level helpers of
``tests/test_services/test_recurrence_authoring.py``, moved verbatim by ``tools/split``.
"""

from app.enums import BusinessDayShiftEnum, PeriodPlacementEnum, RecurrenceUnitEnum
from app.models.recurrence_rule import RecurrenceRule
from app.services.pay_calendar import calendar_for
from app.services.recurrence import (
    RecurrenceSpec,
    ResolvedRecurrence,
    reauthor_rule,
    recurrence_spec,
    resolve,
)
from tests.oracles.recurrence_baseline import ShapeCadence


#: Every column of a rule and of its newest terms a CALLER states.  Named once so
#: :func:`authored_columns` cannot silently stop covering one that is added,
#: and pinned against the table by
#: :class:`TestTheAuthoredSurfaceIsWholeAndClosed`.
#:
#: **A caller's request decides these and nothing else does**, which is what
#: makes "re-authoring changes nothing" and "a schedule rebuild changes
#: nothing" meaningful assertions about them.
#:
#: **The list SHRANK at plan step R7c-c, and the cadence columns moved to the
#: DERIVED list rather than leaving the table.**  ``interval_n`` and ``unit_id``
#: are what a caller states, but they are not what is necessarily WRITTEN: the
#: door takes both off the ``resolve`` call, which canonicalises a whole number
#: of years authored in months onto the YEAR unit (ruling R-R17).  A column
#: whose stored value can differ from the request is derived, whatever the
#: request looks like -- and filing it here would have made
#: :func:`assert_reauthoring_changes_nothing` assert the wrong thing about it.
#: **``user_id`` LEFT this list at plan step R-F6, with the column.**  A rule's
#: owner is the definition holding it now, and
#: :attr:`~app.models.recurrence_rule.RecurrenceRule.user_id` reads through to
#: that definition's -- so it is neither authored nor derived here; it is not a
#: column at all, and the two owning FKs that replaced it are
#: :data:`_OWNING_ARC_COLUMNS`.
#: **Two tables since step#5218**: the end is the line's (``budget.recurrence_rules``)
#: and the rest is a stretch's (``budget.recurrence_stretches``).
#: ``from_place`` was ``starts_at_place`` (step#5216, ruling#5685): where the line's
#: current dates start, which the door writes off the resolved value, and
#: ``resolve`` carries the spec's across verbatim, so the stored value is the
#: request's and no schedule rebuild moves it.  ``series_number`` is the one
#: name here no caller states: the door goes on from the prices the rule's terms read
#: already.  It is listed for what the assertions built on this list ask, that
#: re-authoring a rule as it stands moves nothing; so is ``until_place``, which the door
#: writes on the older terms alone (:func:`~app.services.recurrence.kept_terms`).
_LINE_COLUMNS = ("end_date", "max_occurrences", "end_from_place")
_AUTHORED_COLUMNS = ("from_place", "until_place", "series_number")


#: The OWNING ARC: which definition this rule belongs to (plan step R-F6).
#:
#: A FOURTH category, and it is a category rather than an exception because
#: these two columns are written by a different function than every other one:
#: :func:`~app.services.recurrence.author_rule` sets them from the ``owner`` it
#: takes, through ``owner.recurrence_rule``, while ``_author`` writes the
#: cadence.  The split is deliberate -- an owner is not part of what a caller
#: AUTHORS about a recurrence, and ``reauthor_rule`` must not be able to move a
#: rule between definitions -- so the assignment census below cannot see them
#: and a behavioural proof stands in its place
#: (:meth:`TestTheAuthoredSurfaceIsWholeAndClosed.test_the_owning_arc_is_written_and_exclusive`).
#:
#: Listing them here rather than loosening an assertion is what keeps the gate
#: strict: a further owning arm, or any other column added and forgotten,
#: still fails the partition because it will not be on this list.  The THIRD
#: arm, ``paycheck_line_id``, arrived at plan step salary:R15-b (ruling
#: R-SAL32) exactly that way -- this line was the census that named it.
_OWNING_ARC_COLUMNS = frozenset({
    "transaction_template_id", "transfer_template_id", "paycheck_line_id",
})


#: Every column the write door DERIVES, from ``resolve`` and the owner's
#: schedule rather than from the request.
#:
#: **They are a separate list because they answer a different question**, and
#: plan step R7c-a is what made the difference observable.  ``starts_on`` is the
#: first occurrence measured against the schedule the owner has NOW, so a full
#: rebuild legitimately moves it -- which ``TestScheduleRebuildRepoint``'s own
#: docstring already said about the anchor, one paragraph before this list
#: forced the two together.
#:
#: The distinction is not bookkeeping.  A derived column that failed to move
#: with its inputs would be the stale cache plan step R2d refused, and
#: :meth:`TestTheAuthoredSurfaceIsWholeAndClosed.test_the_derived_columns_equal_the_resolver`
#: is what says it moves.
#:
#: **``offset_periods`` left at plan step R7c-c** with the column: the phase is
#: derived on every read and stored nowhere.  ``interval_n`` ARRIVED in the same
#: step, from the authored list -- see it for why a canonicalised cadence makes
#: it a derived value even though a caller states it.  ``max_per_month``
#: ARRIVED at plan step salary:R15-a on the same footing: the write door takes
#: it off the canonical cadence ``resolve`` answers, beside the interval and
#: the unit, so the stored ceiling is the resolver's and not the request's.
#: ``weekday_reading`` ARRIVED at plan step recurrence:R8-c on the footing of
#: ``nominal_day`` beside it: the door writes the resolved value's.
#: ``unit_has_day_of_month`` ARRIVED at step#2302, off the same
#: resolved unit.
_DERIVED_COLUMNS = (
    "interval_n", "unit_id", "unit_has_day_of_month", "placement_id", "shift_id",
    "starts_on", "nominal_day", "weekday_reading", "max_per_month",
)


#: The columns the DATABASE or the session assigns, which no caller may author: the
#: surrogate key, the insert timestamp (``columns.CreatedAt``, server default), and which
#: line a stretch is of.
_DB_ASSIGNED_COLUMNS = frozenset({"id", "created_at", "rule_id"})


#: RETIRED columns: on the table, written by nobody, read by nobody, awaiting
#: the migration that drops them.
#:
#: A third category rather than a loosened assertion, and the distinction is
#: the point.  The census below is the gate that catches a column the write
#: door FORGOT -- one that would keep its server default forever while every
#: behavioural test passed, because a value nobody writes also never changes.
#: Naming a retired column here is what keeps that gate STRICT for everything
#: else: a column added and forgotten still fails, because it will not be on
#: this list.
#:
#: **It is EMPTY from plan step R7c-c, which is what the leaf means.**  It held
#: ``start_period_id`` (retired at R7b-4), then ``month_of_year`` and
#: ``start_date`` (retired at R7b-c) -- three columns on the table that nothing
#: wrote and nothing read, kept only because dropping a column belongs with the
#: leaf that drops the rest.  That leaf ran: every column of
#: ``budget.recurrence_rules`` is now authored, derived, or assigned by the
#: database, and there is no fourth category.  This list emptying is the
#: three-leaf expand / migrate / contract (ruling R-R18) finishing, and the
#: paragraph that used to predict it can be read in ``900e761a``.
_RETIRED_COLUMNS: frozenset[str] = frozenset()


def authored_columns(rule: RecurrenceRule) -> dict:
    """Return every authored column of *rule* and its newest terms as a plain dict.

    Args:
        rule: The rule to read.

    Returns:
        ``{column_name: value}`` over :data:`_LINE_COLUMNS` and
        :data:`_AUTHORED_COLUMNS`, with the first places of all its sets of terms, so a
        write that dropped or added one shows.
    """
    return {
        **{name: getattr(rule, name) for name in _LINE_COLUMNS},
        **{name: getattr(rule.newest, name) for name in _AUTHORED_COLUMNS},
        "terms from": sorted(stretch.from_place for stretch in rule.stretches),
    }


def derived_columns(rule: RecurrenceRule) -> dict:
    """Return every DERIVED column of *rule* as a plain dict.

    Args:
        rule: The rule to read.

    Returns:
        ``{column_name: value}`` over :data:`_DERIVED_COLUMNS`.
    """
    return {name: getattr(rule.newest, name) for name in _DERIVED_COLUMNS}


def resolved_for(rule: RecurrenceRule) -> ResolvedRecurrence:
    """Return the two-axis meaning of a persisted rule.

    The rule stores no part of this: it is recomputed from the rule's own
    authored columns and its owner's schedule, which is exactly how every
    reader in the application will obtain it.

    Args:
        rule: The persisted rule to resolve.

    Returns:
        Its :class:`~app.services.recurrence.ResolvedRecurrence`.
    """
    return resolve(recurrence_spec(rule), calendar_for(rule.user_id))


def spec_for(cadence: ShapeCadence, **overrides) -> RecurrenceSpec:
    """Return a spec for *cadence*, with *overrides*.

    The cadence is a SHARED constant for the reason the twin helper in
    ``test_recurrence_resolution.py`` records: every case here was written
    against one of
    :data:`~tests.oracles.recurrence_baseline.BASELINE_CADENCES` and restating
    the axes per case would be a silent opportunity to change what each one
    measures.  Plan step R9 replaced the closed set's display names with the
    constants themselves, when the table those names came from was dropped.

    ``interval_n`` is applied AFTER the cadence, so a case may state an
    interval the constant does not -- which is the whole point of the two-axis
    vocabulary.

    ``starts_on`` defaults to the owner's OPENING PAYDAY, which is what an
    unbounded rule of any cadence resolved to before plan step R7c-b made the
    first occurrence authored.  A case that cares about the date states one;
    the rest are about columns and round trips, and they measure the same
    thing they always did.

    Args:
        cadence: One of the baseline oracle's cadence constants.
        **overrides: Any :class:`~app.services.recurrence.RecurrenceSpec`
            field to set.  ``user_id`` is required, as it is on the spec.

    Returns:
        The spec.
    """
    # TWO for the reason the twin helper in ``test_recurrence_resolution.py``
    # records: at one, ``EVERY_N_PERIODS`` reads identically to
    # ``EVERY_PERIOD`` and drops out of every whole-vocabulary sweep built on
    # this helper.
    interval_override = overrides.pop("interval_n", None)
    stated = 2 if cadence.interval_n is None else cadence.interval_n
    overrides.setdefault(
        "starts_on", calendar_for(overrides["user_id"]).opening_bound(),
    )
    return RecurrenceSpec(
        unit=cadence.unit,
        interval_n=stated if interval_override is None else interval_override,
        placement=cadence.placement,
        **overrides,
    )


def assert_reauthoring_changes_nothing(rule: RecurrenceRule) -> None:
    """Assert re-authoring a rule from its own spec is a no-op.

    Idempotence is what makes the read-modify-re-author idiom safe: a caller
    that owns ONE fact reads the spec, replaces that fact, and writes the
    whole thing back, so every OTHER fact must survive the round trip
    untouched.  A writer that derived something differently on the way out
    than on the way in would move a column here.

    Args:
        rule: The persisted rule to round-trip.
    """
    before = authored_columns(rule)
    before_derived = derived_columns(rule)

    reauthor_rule(rule, recurrence_spec(rule), calendar_for(rule.user_id))

    assert authored_columns(rule) == before
    # The DERIVED columns are stable too, and they are asserted separately
    # because they are stable for a different reason: an authored column
    # survives because nothing rewrote it, a derived one because the same
    # inputs produce the same answer.  A caller that re-authors after the
    # SCHEDULE moved gets a different answer legitimately -- see
    # ``TestScheduleRebuildRepoint``, which is why this helper is not used
    # across a reset.
    assert derived_columns(rule) == before_derived


def assert_resolves_completely(rule: RecurrenceRule) -> None:
    """Assert *rule* resolves to a whole two-axis value.

    The property plan step R7c's NOT NULL columns will rest on: no rule the
    application can author may resolve to a partial value, because at that
    step the partial value becomes an un-migratable row.

    Args:
        rule: The persisted rule to check.
    """
    resolved = resolved_for(rule)

    assert resolved.newest.starts_on is not None
    assert isinstance(resolved.newest.unit, RecurrenceUnitEnum)
    assert isinstance(resolved.newest.placement, PeriodPlacementEnum)
    assert isinstance(resolved.newest.shift, BusinessDayShiftEnum)
    assert resolved.newest.interval_n >= 1
