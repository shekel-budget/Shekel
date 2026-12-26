"""The blob: each shape's captured lines, the committed snapshot's path, and its parser.

The capture asks the engine the two questions production asks of a rule, which pay periods
it fires in and the date each row carries, of every shape against its schedule; the parser
reads a snapshot back into each shape's rows.
"""

import re
from datetime import date
from pathlib import Path

from app.models.pay_period import PayPeriod
from app.services.recurrence import _reading, _row_date

from tests import oracles

from ._schedules import (
    SCHEDULE_START,
    SCHEDULE_CADENCE_DAYS,
    SCHEDULE_PERIOD_COUNT,
    LONG_CADENCE_DAYS,
    LONG_CADENCE_PERIOD_COUNT,
    build_schedule,
    schedule_horizon,
    build_shape_calendar,
)
from ._shape import RuleShape, build_shape_rule
from ._shape_set import build_shapes


#: Parses one captured blob line back into its label, period index and due
#: date.  Written beside :func:`capture_shape`, which produces the format, so
#: the two cannot drift; :func:`parse_baseline_rows` is what plan step R3's
#: parallel run reads the committed snapshot with.
_BLOB_LINE = re.compile(
    r"^(?P<label>\S+) idx=(?P<index>\d+) "
    r"period=\S+ due=(?P<due>\d{4}-\d{2}-\d{2})$"
)


#: Matches the line a shape that fires nowhere emits.
_BLOB_NONE_LINE = re.compile(r"^(?P<label>\S+) \(none\)$")


def parse_baseline_rows(blob: str) -> dict[str, list[tuple[int, date]]]:
    """Return ``{shape label: [(period_index, due date), ...]}`` from a blob.

    The inverse of :func:`capture_shape`, for plan step R3's parallel run: the
    committed snapshot is what the OLD engine answers, and this is how the new
    engine's answer is compared against it.

    **The ``due=`` half is parsed even though R3 does not generate due dates**,
    and it earns its place: for a ``MONTHLY`` shape the due date IS the
    occurrence date, so it is what lets a test check that a row the forward
    engine stops generating was dated outside its own rule's window -- against
    the snapshot rather than against a literal somebody typed.

    A shape that fires nowhere parses to an EMPTY list rather than being
    absent, so "matched nothing" and "was never captured" stay distinguishable
    on this side of the format too.

    Args:
        blob: A baseline snapshot, from the committed file or from
            :func:`capture_baseline`.

    Returns:
        One entry per shape, its matched rows in captured order.

    Raises:
        ValueError: When a non-comment line matches neither form.  A blob this
            cannot read is a format change, and reading it partially would
            silently shrink the comparison.
    """
    parsed: dict[str, list[tuple[int, date]]] = {}
    for line in blob.splitlines():
        if not line or line.startswith("#"):
            continue
        match = _BLOB_LINE.match(line)
        if match is not None:
            parsed.setdefault(match["label"], []).append(
                (int(match["index"]), date.fromisoformat(match["due"])),
            )
            continue
        none_match = _BLOB_NONE_LINE.match(line)
        if none_match is None:
            raise ValueError(
                f"unparseable baseline line {line!r}: it is neither an "
                f"'<label> idx=NNN period=... due=...' occurrence nor a "
                f"'<label> (none)'.  The blob format changed and "
                f"parse_baseline_rows was not updated."
            )
        parsed.setdefault(none_match["label"], [])
    return parsed


def parse_baseline(blob: str) -> dict[str, list[int]]:
    """Return ``{shape label: [period_index, ...]}`` from a captured blob.

    The period-index projection of :func:`parse_baseline_rows`, derived from
    it rather than parsed a second time so the two readings of one format
    cannot disagree.

    Args:
        blob: A baseline snapshot.

    Returns:
        One entry per shape, its matched period indices in captured order.
    """
    return {
        label: [index for index, _due in rows]
        for label, rows in parse_baseline_rows(blob).items()
    }


# This module imports ``_reading`` and ``_row_date`` as MODULES, not as names,
# and the recurrence producer from its DEFINITION site (``_reading``) rather
# than through the package's re-export.  ``from ... import rule_occurrences``
# would bind the function at import time; reaching it through the package
# alias would make the firing control in
# ``tests/test_services/test_recurrence_baseline.py`` prove only that this
# module reads the attribute it reads.  Patching the definition site is what
# makes the control say something -- a harness that cannot SEE the code under
# test is the failure the verification standard's third clause names
# (``docs/plans/verification.md``).  ``_reading`` is package-private to
# ``app/`` (the W9910 checker runs on ``pylint app/``); a test naming it is
# naming the thing it is testing.
#
# **``compute_due_date`` follows the same rule since plan step R10-a**, and it
# had to start doing so at that step: ``recurrence_engine`` was a flat module
# until then, so the package attribute WAS the definition and this module
# already obeyed the paragraph above by accident.  The split made it a
# re-export, which silently turned the due-date firing control into the exact
# thing this comment says to avoid -- a proof that the oracle can read its own
# alias.  Caught by an adversarial review of that step.
def capture_shape(
    shape: RuleShape, periods: list[PayPeriod], cadence_days: int,
) -> list[str]:
    """Return the blob lines for one shape.

    Calls the two public entry points exactly as ``generate_for_template``
    does: :func:`~app.services.recurrence.rule_occurrences` over the whole
    schedule with no lower window bound, then ``compute_due_date`` per placed
    occurrence.

    A shape that matches nothing emits one ``(none)`` line rather than
    disappearing.  A shape that vanished silently would be indistinguishable in
    the diff from a shape that was never captured, which is how a regression
    hides.

    **A period repeated in ``matched`` emits a repeated period**, and since
    plan step R4a that is reachable: at a cadence of 30 days or more several
    occurrences of one monthly bill land in one paycheck.  Until plan step
    R5-a the repeated lines were byte-identical, because ``compute_due_date``
    dated a row from its PERIOD and could not tell them apart -- plan ledger
    row D18 made visible.  It dates a row from its own occurrence now when a
    calendar cadence's occurrence is funded by the paycheck CONTAINING it
    (ruling R-R94), so those repeats differ in their ``due=`` column.  A
    ``Monthly First`` row is dated on its funding paycheck's payday (ruling
    R-R95), so ``long_cadence.monthly_first``'s repeats are still
    byte-identical lines.  The occurrence DATES themselves are pinned
    independently, for each of the four shapes that repeat a period, by
    ``tests/test_services/test_recurrence_occurrence/test_the_parallel_run.py``'s
    day-by-day sweep (``_day_sweep_occurrences``).

    Args:
        shape: The configuration to capture.
        periods: The schedule to capture it against.
        cadence_days: The cadence that schedule was generated at, which the
            calendar reads for the last period's end (plan step C2-b2).

    Returns:
        One line per matched period, or a single ``(none)`` line.
    """
    calendar = build_shape_calendar(periods, cadence_days)
    rule = build_shape_rule(shape, calendar)
    # The whole schedule, as plan step R4b-1 made explicit: the baseline has
    # always captured against the FULL period list, so building the calendar
    # from the same list is the same measurement.  There is no lower window
    # bound -- the anchor's own floor is ``PayCalendar.opening_bound()``, so
    # no walk can emit an occurrence placed before it.
    #
    # **Unplaced occurrences are dropped by the placed filter since plan step
    # R4b-2** (``placed_occurrences`` since R5-a, which keeps the occurrence
    # the row is dated from), where the retired ``match_periods`` adapter dropped them, which
    # is why the blob did not move across that step.  They are NOT rare even on
    # the contiguous schedules this module builds: three shapes have them, six
    # occurrences in all -- ``PERIOD_STARTING_ON_OR_AFTER`` cannot defer an
    # occurrence dated after the last payday onto anything.  A blob keyed on
    # PERIODS cannot record them, so ``_EXPECTED_UNPLACED``, in
    # ``tests/test_services/test_recurrence_occurrence/test_the_parallel_run.py``,
    # names each one exactly and is what gates them.
    matched = _reading.placed_occurrences(
        _reading.rule_occurrences(rule, calendar),
    )
    if not matched:
        return [f"{shape.label} (none)"]
    lines = []
    for placement in matched:
        period = placement.period
        due = _row_date.compute_due_date(
            rule, placement.occurrence, period, place_in_line=placement.place_in_line,
        )
        lines.append(
            f"{shape.label} idx={period.period_index:03d} "
            f"period={period.start_date.isoformat()}..{period.end_date.isoformat()} "
            f"due={due.isoformat()}"
        )
    return lines


#: The committed snapshot :func:`capture_baseline` is compared against, one
#: home for both of its readers: ``tests/test_services/test_recurrence_baseline.py``
#: compares a capture to it (or rewrites it, when asked to) and the parallel run
#: in ``tests/test_services/test_recurrence_occurrence/`` parses it.  Named off
#: the ``tests.oracles`` package rather than off this module's own ``__file__``,
#: so it names the same file wherever in that package the capture is defined.
BASELINE_PATH: Path = Path(oracles.__file__).with_name("recurrence_baseline.txt")


def capture_baseline() -> str:
    """Return the whole baseline blob.

    Requires an app context (``build_shape_rule`` resolves the cadence axes
    through ``ref_cache``).  Deterministic: same shapes, same schedules, same literal
    dates, no clock read anywhere.

    Returns:
        The blob, newline-terminated, with a header stating the schedules and
        the shape count so a reader can tell a truncated file from a shrunk
        one.
    """
    biweekly = build_schedule(
        SCHEDULE_START, SCHEDULE_CADENCE_DAYS, SCHEDULE_PERIOD_COUNT,
    )
    long_cadence = build_schedule(
        SCHEDULE_START, LONG_CADENCE_DAYS, LONG_CADENCE_PERIOD_COUNT,
    )
    shapes = build_shapes()
    lines = [
        "# recurrence engine behaviour baseline (plan step R1)",
        "# REGENERATE: SHEKEL_UPDATE_RECURRENCE_BASELINE=1 ./scripts/test.sh "
        "tests/test_services/test_recurrence_baseline.py",
        f"# biweekly schedule: {SCHEDULE_START.isoformat()} "
        f"cadence={SCHEDULE_CADENCE_DAYS} periods={SCHEDULE_PERIOD_COUNT} "
        f"({biweekly[0].start_date.isoformat()}"
        f"..{schedule_horizon(biweekly, SCHEDULE_CADENCE_DAYS).isoformat()})",
        f"# long schedule:     {SCHEDULE_START.isoformat()} "
        f"cadence={LONG_CADENCE_DAYS} periods={LONG_CADENCE_PERIOD_COUNT} "
        f"({long_cadence[0].start_date.isoformat()}"
        f"..{schedule_horizon(long_cadence, LONG_CADENCE_DAYS).isoformat()})",
        f"# shapes: {len(shapes)}",
    ]
    for shape in shapes:
        lines.extend(
            capture_shape(shape, long_cadence, LONG_CADENCE_DAYS)
            if shape.long_cadence
            else capture_shape(shape, biweekly, SCHEDULE_CADENCE_DAYS)
        )
    return "\n".join(lines) + "\n"
