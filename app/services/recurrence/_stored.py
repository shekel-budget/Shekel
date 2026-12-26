"""
Shekel Budget App -- What a stored recurrence rule says

The columns of a rule and of its stretches, back out as the values that authored them,
with no schedule involved: its cadence (:func:`stored_cadence`, :func:`cadence_of`), the
day of the month it schedules on, its whole authored state (:func:`recurrence_spec`), and
where the way it repeats now began (:func:`where_its_repeat_began`).  What a rule MEANS
against its owner's schedule, and the occurrences it names, are :mod:`._reading`'s, which
this module was part of until step#5218.

**Read of the newest terms, unless a function says otherwise.**  A rule holds one
:class:`~app.models.recurrence_stretch.RecurrenceStretch` for each set of terms its line
has had, and an edit form shows, and a write goes on from, the last.  The earlier ones are
:func:`authored_line`'s, and which set one place was planned under is :func:`terms_at`'s.

The write door's partial-change idiom is built on :func:`recurrence_spec`: read the spec,
replace one fact with ``dataclasses.replace``, re-author the whole value.  It lives here
and not in :mod:`._authoring` because reading is not writing, and that module alone
carries the session.

Flask-isolated and read-only: no query is issued here.
"""
from dataclasses import replace
from itertools import zip_longest

from app.enums import PeriodPlacementEnum, RecurrenceUnitEnum
from app.models.recurrence_rule import RecurrenceRule
from app.models.recurrence_stretch import RecurrenceStretch
from app.services.recurrence._bounds import NEVER_ENDS, end_bound_from_columns
from app.services.recurrence._frequency import (
    Cadence,
    CadenceReading,
    placement_member,
    takes_a_monthly_limit,
    unit_member,
)
from app.services.recurrence._month_coordinate import (
    offerable_weekday_readings,
    weekday_reading_of,
)
from app.services.recurrence._nominal_day import is_offerable_nominal_day
from app.services.recurrence._offer import follows_card_due_dates
from app.services.recurrence._row_day import cadence_scheduled_day
from app.services.recurrence._spec import (
    FIRST_PLACE_IN_LINE,
    AuthoredLine,
    DueOn,
    EarlierTerms,
    RecurrenceSpec,
)
from app.services.recurrence._stretch import terms_in_force
from app.services.recurrence._vocabulary import (
    modelled_placement,
    modelled_unit,
)

#: How an earlier due date is said once its payment has left the card it was on
#: (:func:`_is_one_repeat`).
_EACH_MONTH = Cadence(interval_n=1, unit=RecurrenceUnitEnum.MONTH)


def stored_cadence(rule: RecurrenceRule) -> CadenceReading | None:
    """Return what a stored rule says on both authored axes, or ``None``.

    **The non-raising twin of the two lookups :func:`recurrence_spec` makes**,
    for the callers that must DISPOSE of an unreadable cadence rather than fail
    on it -- the same split
    :func:`~app.services.recurrence.is_authorable` records against the write
    door's cadence refusal and
    :func:`~app.services.recurrence.is_offerable_nominal_day` against its
    nominal-day one.  Built on the same ``modelled_*`` lookups, so the door
    that raises and the form that renders unset can never disagree about which
    rules this application can read.

    **Two callers, and them asking ONE question is the point** (plan step
    R7c-b): ``_recurrence_form_render.edit_form_cadence`` renders the cadence
    controls UNSET when the answer is ``None``, and
    ``_recurrence_form_helpers.resolve_recurrence_rule_for_update`` REFUSES the
    empty submission that unset state produces.  Rendering unset is what makes
    the repair reachable; refusing the empty save is what stops the repair
    deleting the rule it came to fix (see
    :data:`~app.routes._recurrence_form_refusals.UNREPAIRED_CADENCE_CANNOT_BE_CLEARED`).
    While the two asked different questions -- the form derived unit AND
    placement from ``pattern_id`` while the refusal asked only about the
    pattern -- a rule readable on one and not the other would have rendered
    unset and then been deleted by an unchanged save.

    **All THREE values come off the row's own columns since plan step R7c-c.**
    The interval was the last one that did not: ``encode_cadence`` wrote ``1``
    for every pattern whose interval was baked into its NAME, so a Quarterly
    rule stored ``interval_n = 1`` and the reader had to recover the ``3``
    through ``stored_interval``.  That leaf re-points the column in the same
    migration that drops ``pattern_id``, so the column says what the cadence
    says and the pattern arm of this function goes with it.

    Args:
        rule: The rule to read.

    Returns:
        The :class:`~app.services.recurrence.CadenceReading`, or ``None`` when
        the row names a unit or a placement this application does not model --
        a ``ref`` row the enums have diverged from, a hand edit, or a partial
        restore.
    """
    return _cadence_in(rule.newest)


def _cadence_in(terms: RecurrenceStretch) -> CadenceReading | None:
    """Return what one of a rule's sets of terms says of how often, or ``None``.

    Args:
        terms: The stretch, the newest or an earlier one.

    Returns:
        See :func:`stored_cadence`.
    """
    unit = modelled_unit(terms.unit_id)
    placement = modelled_placement(terms.placement_id)
    if unit is None or placement is None:
        return None
    return CadenceReading(
        cadence=Cadence(
            interval_n=terms.interval_n, unit=unit,
            max_per_month=terms.max_per_month,
        ),
        placement=placement,
    )


def cadence_of(rule: RecurrenceRule) -> Cadence:
    """Return how often a stored rule fires, with NO schedule involved.

    The projection of :func:`recurrence_spec` taken by the two consumers that
    ask "how often" and never "when" or "which paycheck":
    ``obligations_aggregator``'s monthly equivalent and
    ``calendar_infrequency``'s infrequent-transaction badge, neither of which
    holds a :class:`~app.services.pay_calendar.PayCalendar`.  That absence is
    exactly why both read ``pattern_id`` through a hand-written switch until
    plan step R7a-2b.

    **It took ``(pattern_id, interval_n)`` and lived in ``_frequency`` until
    plan step R7c-c**, which is the move rather than an implementation detail.
    A cadence used to be recoverable from two integers with no row in hand, so
    the function belonged in the pure module; it is now two of the row's own
    columns, so it belongs at the READ DOOR beside every other question asked
    of a rule -- and both callers already held the rule.

    Args:
        rule: The stored recurrence rule.

    Returns:
        The :class:`~app.services.recurrence.Cadence`.

    Raises:
        RecurrenceResolutionError: When the row names a unit this application
            does not model.  Raised rather than answered for the reason
            :func:`~app.services.recurrence._frequency.unit_member` raises: a
            cadence read from a fabricated unit contributes a silently wrong
            figure to the emergency-fund baseline and mis-badges a bill's
            frequency.  A caller that must DISPOSE of an unreadable rule asks
            :func:`stored_cadence`.
    """
    return _cadence_from(rule.newest)


def cadence_at(rule: RecurrenceRule, place_in_line: int | None) -> Cadence:
    """Return how often *rule* repeated where its occurrence at *place_in_line* was planned.

    :func:`cadence_of` for one bill or payment rather than for its definition (step#5218): a
    card payment made each payday since March has February's still on its statement's due
    date, which is a deadline and no payday.

    Args:
        rule: The rule.
        place_in_line: The occurrence's place, or ``None`` for a row no line has taken in,
            which is read by the newest terms (:func:`terms_at`).

    Returns:
        The :class:`~app.services.recurrence.Cadence`.

    Raises:
        RecurrenceResolutionError: As :func:`cadence_of`.
    """
    return _cadence_from(terms_at(rule, place_in_line))


def _cadence_from(terms: RecurrenceStretch) -> Cadence:
    """Return how often one of a rule's sets of *terms* repeats, refusing an unknown unit."""
    return Cadence(
        interval_n=terms.interval_n, unit=unit_member(terms.unit_id),
        # The third value of "how often" (plan step salary:R15-a): a reader
        # asking the yearly count or the monthly equivalent of a ceilinged
        # rule reads 24 a year and not 26, and it reads it from the value
        # rather than from a second look at the row.
        max_per_month=terms.max_per_month,
    )


def scheduling_day_of_month(rule: RecurrenceRule) -> int | None:
    """Return the day of the month a rule's generated rows are SCHEDULED on.

    **What ``budget.recurrence_rules.day_of_month`` HELD, derived from the
    columns that survive** (plan step R7c-c, developer ruling 2026-08-16 on
    plan ledger row **D37**).  ``recurrence.compute_due_date`` dated every
    generated row from that day until plan step recurrence:R5-a, which dates a
    row from its OCCURRENCE and read this only for whether it was ``None``;
    plan step **R8-b** stopped that too, dating a row from the cadence's unit
    and placement (``_row_day.date_row``), so no generated row's date reads
    this any more.  R7c-c dropped the column ahead of both, so the reader
    reads the derivation the write door was encoding the column FROM rather
    than a column that is gone.

    It is ``_authoring._author``'s own expression, moved rather than restated:
    the day the cadence fires on
    (:attr:`~app.services.recurrence.ResolvedRecurrence.day_of_month`, the join
    of ``starts_on``'s day with ``nominal_day``, and no day for a rule read by
    its weekday), gated on the ``(unit, placement)`` PAIR rather than on the
    unit alone.  Measured on a 2026-08-16
    production clone: 0 of
    46 live rules disagree with the stored column, and the migration that drops
    it asserts the same equality in SQL before the ``ALTER TABLE``.

    **The gate is ``fires_on_day_of_month`` and NOT
    ``has_day_of_month_coordinate``, and the difference moved dates.**  The two
    answer differently for exactly one cadence: a MONTH-unit rule funded from a
    month's FIRST paycheck fires on days of the month, so the second predicate
    says yes -- but the column has always been NULL for it, and NULL is what
    made ``compute_due_date`` date the row from its PAYCHECK.  Answering the
    day here would have been plan ledger row **D26**'s fix arriving in the
    wrong step, measured there at 11 rows.  See
    :func:`~app.services.recurrence.has_day_of_month_coordinate` for the two
    wrong-money defects that came of reaching for the other predicate.

    Reads no calendar, because none of its inputs needs one.

    **``None`` means "no day of the month", and no longer "date this row from
    its PAYCHECK"** (plan step R8-b).  A weekly rule answers ``None`` and its
    rows are dated on their occurrences.  From plan step R8-a until R8-b this
    function REFUSED the ``WEEK`` unit instead
    (``_offer.require_row_date_coordinate``), because ``compute_due_date``
    read ``None`` as "date from the paycheck" and would have dated every
    weekly row on its funding payday; R8-b moved the dating onto the unit and
    placement and deleted the refusal.

    Args:
        rule: The stored (or transient) recurrence rule.

    Returns:
        The day 1-31 the rule's rows are scheduled on, or ``None`` for a
        cadence that schedules on no day of the month -- a pay-period or
        weekly cadence, a calendar one funded from a later paycheck, or one
        read by its weekday, whose day moves from month to month.

    Raises:
        RecurrenceResolutionError: When the row names a unit or a placement
            this application does not model (see :func:`cadence_of`).
    """
    terms = rule.newest
    unit = unit_member(terms.unit_id)
    placement = placement_member(terms.placement_id)
    # The gate and the join live in the pure leaf the occurrence walk asks
    # too (plan step pay_calendar:C18-a): one statement of "which day a
    # cadence schedules its rows on", from a rule here and from a resolved
    # value there.  A rule read by its weekday answers ``None``: its day moves
    # from month to month (plan step recurrence:R8-c).
    return cadence_scheduled_day(
        unit, placement, terms.starts_on, terms.nominal_day,
        weekday_reading=weekday_reading_of(terms.weekday_reading),
    )


def recurrence_spec(rule: RecurrenceRule) -> RecurrenceSpec:
    """Read a rule's authored state back out as a spec: its newest terms, and its end.

    The inverse of authoring, and what makes a partial change expressible
    without a partial write: a caller that owns ONE fact about a rule reads
    the spec, replaces that fact, and re-authors the whole value.

    **All THREE cadence values come off the row's own columns since plan step
    R7c-c.**  The unit and the placement became authored columns at R7c-b and
    are read through
    :func:`~app.services.recurrence._frequency.unit_member` /
    :func:`~app.services.recurrence._frequency.placement_member`, which refuse a
    stored id this application does not model.  The INTERVAL was the last value
    that still belonged to the closed pattern set -- ``encode_cadence`` wrote
    ``1`` for every pattern whose interval was in its NAME, so the four live
    Quarterly and Semi-Annual rules stored ``(interval_n = 1, unit_id = month)``
    and a reader taking the column at face value would have read them as MONTHLY,
    12 occurrences a year where 4 or 2 are owed.  R7c-c's migration re-points
    the column onto the two-axis interval, so the face value IS the cadence and
    ``stored_interval`` has nothing left to name.

    Args:
        rule: The rule to read.

    Returns:
        The :class:`~app.services.recurrence.RecurrenceSpec` that authored it.
        **Round-trips exactly**, and ``test_recurrence_frequency`` proves the
        cadence half over every authorable cadence rather than by argument.

    Raises:
        RecurrenceResolutionError: When the row names a unit or a placement
            this application does not model, or when it carries both
            closing-bound columns (see :func:`recurrence_spec_with_cadence`).
            A caller that is REPLACING the cadence must take
            :func:`recurrence_spec_with_cadence` instead, which reads no stored
            cadence and therefore cannot fail on one; a caller that must
            DISPOSE of an unreadable rule rather than fail on it asks
            :func:`stored_cadence`.
    """
    terms = rule.newest
    return recurrence_spec_with_cadence(
        rule,
        interval_n=terms.interval_n,
        unit=unit_member(terms.unit_id),
        placement=placement_member(terms.placement_id),
        max_per_month=terms.max_per_month,
    )


def recurrence_spec_with_cadence(
    rule: RecurrenceRule,
    *,
    interval_n: int,
    unit: RecurrenceUnitEnum,
    placement: PeriodPlacementEnum,
    max_per_month: int | None,
) -> RecurrenceSpec:
    """Read a rule's authored state with a STATED cadence in place of its own.

    The read door for the one caller that OWNS the cadence: the edit form,
    whose whole job is to state one.  :func:`recurrence_spec` is this function
    plus a decode, so "everything about a rule except how often it repeats" has
    one implementation rather than two that agree.

    **Its existence is a defect the two-axis swap would otherwise have
    introduced, measured against ``origin/dev``.**  An edit form meeting a
    stored pattern the application no longer models tells the user to choose a
    cadence before saving (``UNREADABLE_CADENCE_MESSAGE``) -- so choosing one
    IS the documented repair.  Routing that repair through
    :func:`recurrence_spec` made it read the broken cadence on the way to
    replacing it, and the read raised: the one action the surface tells the
    user to take became a 500.  Reading no cadence is what makes the repair
    structural rather than excepted.  (Plan step R7b-2 changed HOW the form
    meets that state -- the controls render unset rather than keeping the
    stored pattern as a trailing option -- and left this function's job
    unchanged.)

    **``starts_on`` is the whole of when the rule fires** (ruling **R-R16**): its
    day is the cycle's day, its month is the cycle's residue class, and it is
    the cycle's phase.  ``nominal_day`` rides beside it for the one
    shape a short month loses, and the pair is refused at construction if the
    two disagree.

    Args:
        rule: The rule to read.  Its ``interval_n`` is NOT consulted -- the
            caller states the cadence, which is the whole point of this
            function.
        interval_n: The cadence interval to state.
        unit: The cadence unit to state.
        placement: The placement to state.
        max_per_month: The per-month ceiling to state, or ``None`` (plan step
            salary:R15-a).  The cadence's third value, so the caller that owns
            the cadence states it beside the other two rather than having the
            row's own read back under a unit that may not hold it.

    Returns:
        The :class:`~app.services.recurrence.RecurrenceSpec`.  Its
        ``nominal_day`` is the row's own only where the STATED cadence can hold
        it; see the inline comment on that field.  Its ``max_per_month`` is
        the STATED one, DROPPED where the stated unit cannot repeat within a
        month, for the reason the nominal day is, and its
        ``weekday_reading`` the row's own where the stated unit has a month
        coordinate to read (plan step recurrence:R8-c).

    Raises:
        RecurrenceResolutionError: The row carries BOTH closing-bound columns,
            which ``ck_recurrence_rules_single_end_bound`` refuses in the
            table -- see
            :func:`~app.services.recurrence.end_bound_from_columns` for why
            that is refused rather than resolved to one of the two.  The
            ``(starts_on, nominal_day)`` pair cannot raise from here: a day the
            stated cadence cannot hold is dropped rather than carried, which is
            what keeps the edit form's own cadence change off the 500 path.
            The weekday reading is dropped the same way.
    """
    return _spec_of(
        rule, rule.newest,
        Cadence(interval_n=interval_n, unit=unit, max_per_month=max_per_month),
        placement,
    )


def _spec_of(
    rule: RecurrenceRule, terms: RecurrenceStretch, cadence: Cadence,
    placement: PeriodPlacementEnum,
) -> RecurrenceSpec:
    """Read one set of *rule*'s terms as a spec, at a stated cadence.

    The body of :func:`recurrence_spec_with_cadence`, which says why each value is kept or
    dropped, asked of any of the line's terms (:func:`authored_line` asks it of the ones
    before the newest).

    Args:
        rule: The rule, for its owner and its end.
        terms: The set of terms to read.
        cadence: How often it repeats, stated rather than read.
        placement: The placement to state.

    Returns:
        The :class:`~app.services.recurrence.RecurrenceSpec`.

    Raises:
        RecurrenceResolutionError: The rule carries both closing-bound columns.
    """
    unit = cadence.unit
    reading = weekday_reading_of(terms.weekday_reading)
    return RecurrenceSpec(
        user_id=rule.user_id,
        unit=unit,
        # What a repeat by paycheck stores IS the day its first is due (ruling#6630).
        # The start of a rule repeating another way names only a paycheck when a
        # paycheck cadence is stated over it.
        starts_on=(
            DueOn(terms.starts_on)
            if modelled_unit(terms.unit_id) is RecurrenceUnitEnum.PERIOD
            else terms.starts_on
        ),
        interval_n=cadence.interval_n,
        placement=placement,
        # DROPPED when the STATED cadence cannot hold it, which is a different
        # question from whether the STORED one could (plan step R7c-b).  The
        # nominal day records a day ``starts_on``'s month was too short for, so
        # it is a refinement of a DAY-OF-MONTH coordinate: a cadence that has no
        # such coordinate has nothing for it to refine, and carrying it across
        # would be a value contradicting the unit beside it.
        #
        # **It is the edit form's own repair path that reaches this**, and
        # leaving the pair alone made that path a 500: switching a "last day of
        # every month" definition to a paycheck cadence built this spec from the
        # SUBMITTED unit and the STORED ``(starts_on, nominal_day)``, so
        # ``RecurrenceSpec.__post_init__`` refused the pair before the caller's
        # ``replace`` could apply the submitted values -- and on a LOAN payment,
        # whose start control is locked and posts nothing, the final value was
        # contradictory too, not merely the intermediate one.  Dropping rather
        # than refusing is the same disposition ``_author`` already takes for
        # the legacy ``day_of_month`` column and ``loan_cadence_start`` for a
        # day-less loan payment: the coordinate is absent, so the refinement is.
        nominal_day=(
            terms.nominal_day
            if is_offerable_nominal_day(unit, terms.starts_on, terms.nominal_day)
            else None
        ),
        # The exclusive arc rejoined into the one value that authored it --
        # the inverse of ``_authoring._author``'s split, and the only other
        # place the two columns are seen apart (plan step R7b-3).
        end_bound=end_bound_from_columns(
            rule.end_date, rule.max_occurrences,
        ),
        # DROPPED where the STATED unit cannot hold it, exactly as the nominal
        # day above: the edit form's repair path states a calendar-month
        # cadence over a stored paycheck one, and carrying a ceiling across
        # would build the pair ``RecurrenceSpec`` refuses (plan step
        # salary:R15-a).
        max_per_month=(
            cadence.max_per_month if takes_a_monthly_limit(unit) else None
        ),
        # DROPPED where the STATED cadence cannot read the first occurrence
        # that way, as the nominal day above, for the same repair path (plan
        # step recurrence:R8-c): a paycheck cadence has no month coordinate.
        weekday_reading=(
            reading if reading in offerable_weekday_readings(
                unit, terms.starts_on,
            ) else None
        ),
        # CARRIED, whatever cadence is stated: where the line's current dates
        # start is the rule's record of its re-datings (step#5216,
        # ruling#5685), not a reading of its cadence, so re-authoring a rule
        # keeps it unless the caller states a new one.
        starts_at_place=terms.from_place,
        # CARRIED for the same reason: the first place its end may stop is the line's.  A
        # line with no end stores none, and the spec holds the line's first for it.
        end_from_place=(
            FIRST_PLACE_IN_LINE if rule.end_from_place is None else rule.end_from_place
        ),
    )


def terms_at(rule: RecurrenceRule, place_in_line: int | None) -> RecurrenceStretch:
    """Return the terms *rule*'s occurrence at *place_in_line* was planned under.

    Args:
        rule: The rule.
        place_in_line: The occurrence's place, or ``None`` for a row no line has taken in.

    Returns:
        :func:`~._stretch.terms_in_force` over its stored terms; the newest for no place.
    """
    if place_in_line is None:
        return rule.newest
    return terms_in_force(
        sorted(rule.stretches, key=lambda stretch: stretch.from_place), place_in_line,
    )


def price_series_at(rule: RecurrenceRule, place_in_line: int) -> int:
    """Return which of its definition's price series *rule*'s bill at *place_in_line* reads.

    **An older repeat's bill costs what that repeat did** (**ruling#4960**, step#5218): rent
    of $1,000.00 a month made $500.00 every paycheck from Mar 6 has Feb 25's still at
    $1,000.00, planned before the change or after it.

    Args:
        rule: The rule.
        place_in_line: The bill's place.

    Returns:
        The number its terms there hold (:func:`terms_at`), what a row written for that place
        takes.
    """
    return terms_at(rule, place_in_line).series_number


def kept_terms(
    rule: RecurrenceRule, spec: RecurrenceSpec,
) -> tuple[tuple[RecurrenceStretch, int], ...]:
    """Return the terms *rule* keeps beside *spec*'s, each with the last place it governs.

    **The one answer to which older terms a line has** (step#5218), for the write door and
    for every reader and preview (:func:`authored_line`), so a preview shows what its save
    will keep.  Each set that begins before *spec*'s first place stays, up to the next one's
    first, to where its owner gave the rest up, and to
    :attr:`~._spec.RecurrenceSpec.kept_through`, whichever comes first.

    Args:
        rule: The rule as it is stored.
        spec: The newest terms: *rule*'s own (:func:`recurrence_spec`), or the ones a save
            would write.

    Returns:
        ``(terms, last place)``, in the order of the places they govern; none for a line
        that starts at its first place, and none for a rule not written yet.
    """
    stored = sorted(rule.stretches, key=lambda stretch: stretch.from_place)
    kept = []
    for terms, following in zip_longest(stored, stored[1:]):
        stops = [spec.starts_at_place - 1]
        if following is not None:
            stops.append(following.from_place - 1)
        stops.extend(
            place for place in (terms.until_place, spec.kept_through) if place is not None
        )
        if min(stops) >= terms.from_place:
            kept.append((terms, min(stops)))
    return tuple(kept)


def authored_line(
    rule: RecurrenceRule, spec: RecurrenceSpec | None = None,
) -> AuthoredLine:
    """Return what *rule*'s whole line says, as it is stored or as a save would leave it.

    Args:
        rule: The rule as it is stored.
        spec: The newest terms a save would write, for a preview of it; ``None`` for the
            rule's own.

    Returns:
        *spec*, or the rule's own (:func:`recurrence_spec`), with :func:`kept_terms`, each
        read as a spec with no end: the end is the line's.

    Raises:
        RecurrenceResolutionError: Some of its terms name a unit or a placement this
            application does not model, or see :func:`recurrence_spec`.
    """
    newest = recurrence_spec(rule) if spec is None else spec
    return AuthoredLine(newest=newest, earlier=tuple(
        EarlierTerms(
            spec=replace(
                _spec_of(
                    rule, terms,
                    Cadence(
                        interval_n=terms.interval_n, unit=unit_member(terms.unit_id),
                        max_per_month=terms.max_per_month,
                    ),
                    placement_member(terms.placement_id),
                ),
                end_bound=NEVER_ENDS,
            ),
            through_place=through_place,
        )
        for terms, through_place in kept_terms(rule, newest)
    ))


def where_its_repeat_began(rule: RecurrenceRule) -> int:
    """Return the place in its line where the way *rule* repeats now began.

    **Read off the stretches, never stored beside them** (step#5218).  A change of the day
    starts a stretch of the same repeat, so its bills go on as one: a bill still unpaid from
    before the day moved can take the next day typed.  A change of how often starts another
    repeat, whose bills are its own and at its own price (**ruling#5684**,
    **ruling#4960**), and a later date typed reaches none before it.

    Two stretches side by side are one repeat where both are read at one price series and
    say the same of how often: every change of how often of an item with a price opens a
    series (:func:`app.services.line_start.begin_the_line`), so rent made every paycheck and
    then monthly again is three repeats.  An item whose amount is worked out has one series
    for good, so there the same change made and unmade is one (the card's Decision).

    Args:
        rule: The rule.

    Returns:
        The first place of the unbroken run of such stretches up to the newest; the newest's
        own where its unit or placement is one this application does not model.
    """
    newest, *earlier = sorted(
        rule.stretches, key=lambda stretch: stretch.from_place, reverse=True,
    )
    began = newest
    for stretch in earlier:
        if not _is_one_repeat(stretch, newest):
            break
        began = stretch
    return began.from_place


def is_its_own_place(rule: RecurrenceRule, place_in_line: int | None) -> bool:
    """Whether the way *rule* repeats now gives *place_in_line*, or an older way did.

    A change of how often a definition repeats leaves the old repeat's bills at places
    before :func:`where_its_repeat_began`, or takes them out of the line
    (**ruling#5684**), so either is a row this repeat did not write.

    Args:
        rule: The rule.
        place_in_line: A row's place, or ``None`` for one in no line.

    Returns:
        ``True`` for a place at or past the one this repeat began at.
    """
    return place_in_line is not None and place_in_line >= where_its_repeat_began(rule)


def _is_one_repeat(earlier: RecurrenceStretch, newest: RecurrenceStretch) -> bool:
    """Whether *earlier*'s bills and *newest*'s are one repeat: one price series, one rhythm.

    **A payment on a card's due dates keeps the days it had once it is sent to another card**
    (:mod:`app.services.card_line_left`), said as a day of each month: the 27th, before the
    due dates that follow.  It is the same repeat.  A change between the two that its owner
    makes opens a series, and one no series can say, a card's worked-out payment, is never
    monthly: how it repeats is set on its card.

    Args:
        earlier: The stretch before.
        newest: The line's newest.

    Returns:
        ``False`` too where either cannot be read, which nothing can be said to go on from.
    """
    if earlier.series_number != newest.series_number:
        return False
    before, now = _cadence_in(earlier), _cadence_in(newest)
    if before is None or now is None:
        return False
    return before.cadence == now.cadence or (
        follows_card_due_dates(now.cadence.unit) and before.cadence == _EACH_MONTH
    )


__all__ = [
    "authored_line",
    "cadence_of",
    "is_its_own_place",
    "kept_terms",
    "price_series_at",
    "recurrence_spec",
    "recurrence_spec_with_cadence",
    "scheduling_day_of_month",
    "stored_cadence",
    "terms_at",
    "where_its_repeat_began",
]
