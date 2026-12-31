"""The PLACEMENT half of the occurrence model: an occurrence DATE onto a pay PERIOD.

**Split out of** :mod:`._occurrence` **at plan step salary:R15-a** as a PURE
MOVE, when the per-month ceiling took that module past pylint's 1000-line
ceiling; every definition below is byte-for-byte what it held, graded by AST
in the same commit.  That module's docstring still carries the whole model --
why generation is stated forward, what an occurrence IS per unit, why
placement is inert under the ``PERIOD`` unit, the one answer ``period=None``
gives, and why several occurrences in one paycheck are reported rather than
collapsed -- and it is not restated here.  ``_occurrence`` keeps the WALK
(:func:`~._occurrence.occurrences`); this leaf keeps what carries each date
it yields onto the period a row lives in: the searches a placement names
(:func:`_searches`), :func:`place`, and the two compositions every reader of
rows takes (:func:`occurrence_placements` over the SAVED schedule,
:func:`projected_occurrence_placements` over the owner's projected rhythm),
beside the saved walk split by the definition's books
(:func:`occurrence_walk`, plan step ``pay_calendar:C18-a``).  Payroll writes no
row, so it asks for the PAYDAYS a rule is taken on instead
(:func:`paydays_taken`, step#1084).

**The dependency runs ONE way**: this module imports the walk and nothing in
:mod:`._occurrence` imports this.

Pure: no Flask, no ORM, no clock, no database.
"""
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from datetime import date
from typing import NamedTuple

from app.enums import PeriodPlacementEnum
from app.services.pay_calendar import (
    DerivedPeriod,
    PayCalendar,
    payday_covering,
    payday_on_or_after,
    previous_payday,
    span_starting_on_or_after,
)
from app.services.recurrence._occurrence import (
    Occurrence,
    RecurrenceGenerationError,
    _require_generable,
    occurrences,
)
from app.services.recurrence._resolution import ResolvedRecurrence
from app.services.recurrence._row_day import placing_day
from app.utils.books_boundary import books_hold
from app.utils.business_days import last_closed_day_after
from app.utils.dates import CALENDAR_DATE_MAX


@dataclass(frozen=True)
class OccurrencePlacement:
    """One occurrence of a rule, and the pay period it lands in.

    **No field says why a period is absent, because there is one fact to
    state.**  This carried a ``PlacementOutcome`` until plan step C2-b2,
    naming WHICH of two "no period" answers a ``None`` was, with a
    ``__post_init__`` refusing a value whose two fields disagreed.  The
    derived calendar tiles its covered span, so the SCHEDULE GAP half of that
    distinction stopped being constructible and the remaining member said
    only what :attr:`period` already said.  A fact stated twice needs a
    reconciler; a fact stated once does not, so the check went with the field
    rather than being kept passing.

    **The occurrence's place in its schedule's line rides beside its date
    since step#5216** (ruling#5682): the walk's
    :class:`~._occurrence.Occurrence` laid flat, because a placement's
    readers read the date, and the place is the occurrence's identity, what
    the owner's acts on it belong to.

    Attributes:
        occurrence: The date the cadence names.  For the ``PERIOD`` unit this
            is the paycheck's own payday, or the day typed for the first; see
            the module docstring.
        place_in_line: Its place in the schedule's line, 1st, 2nd, 3rd...
            (:attr:`~._occurrence.Occurrence.place_in_line`).
        period: The pay period the row lives in, or ``None`` when the SAVED
            schedule does not reach this occurrence, on either side.  ``None`` is a real
            answer, not an error, and it is ORDINARY -- see the module
            docstring for why it is no longer an operator signal.
    """

    occurrence: date
    place_in_line: int
    period: DerivedPeriod | None


def is_reached(occurrence: date, paycheck: DerivedPeriod | None, through: date) -> bool:
    """Return whether a list of a recurrence's occurrences through *through* holds this one.

    **Due by then, or in a paycheck that has ended by then.**  A bill due the day after a
    paycheck ends can be paid out of it (:func:`~._row_day.placing_day`), so the paycheck's
    list is short without it.  Both are facts of the occurrence, whatever day was asked about,
    so a list through a later day holds all of a list through an earlier one.

    Args:
        occurrence: Its date.
        paycheck: The one it is in, saved or projected, or ``None`` for none.
        through: The last day asked about.
    """
    return occurrence <= through or (
        paycheck is not None and paycheck.end_date <= through
    )


@dataclass(frozen=True)
class BooksWalk:
    """One saved walk of a recurrence, split by what becomes a row and why the rest does not.

    **The books decide which occurrences become rows, never when the rule
    ends** (plan step ``pay_calendar:C18-a``, ruling **R-PC94**).  The walk
    spends a count bound on every occurrence it names, one on or before the
    books included, because that occurrence HAPPENED -- its money is inside
    the opening balance.  So a closing judged on :attr:`kept` alone never saw
    an "after N times" rule finish once the books dropped one of its N, and
    the rule stayed in the monthly totals for good.  The closing reads both
    halves (:meth:`~._reading.RuleReading.bound_reading`), which together
    are every occurrence the rule names through the horizon under its
    closing -- for an AUTHORED closing, the set it read before the books
    bound existed.  A loan payment's DERIVED stop is its loan's payoff,
    which the loan estimate computes over the same floored walk (ruling
    **R-PC85**), so where the books drop an occurrence that estimate would
    otherwise count, the stop -- and with it the set -- can differ (reasoned
    by the C18-a round-3 review's L6; not measured).

    Attributes:
        kept: The occurrences whose rows land where the app keeps books,
            what :func:`occurrence_placements` answers.
        below_the_books: The ones the books drop, what
            :func:`placements_below_the_books` answers.
        deleted: The ones its owner deleted
            (:attr:`~._resolution.ResolvedRecurrence.deleted`, step#5217), wherever the books
            open.  Nothing is owed for one, and the closing still counts its place: with
            December's deleted, "after 12 times" has ended once November's is paid.

    The three are disjoint, each ascending by date.
    """

    kept: tuple[OccurrencePlacement, ...]
    below_the_books: tuple[OccurrencePlacement, ...]
    deleted: tuple[OccurrencePlacement, ...] = ()


class _Searches(NamedTuple):
    """The searches one placement rule names, each bound to an owner's calendar.

    Attributes:
        saved: The schedule's own, answering ``None`` past the horizon: what
            generation writes against.
        projecting: Its TOTAL twin past the horizon, at the owner's cadence:
            what the balance seam's estimate places on.
        payday: The payday, of every one the calendar KNOWS, that a payroll
            line is taken on.  It answers a day and not a period because it
            reaches below the record, where there is no period to answer with.
    """

    saved: "Callable[[date], DerivedPeriod | None]"
    projecting: "Callable[[date], DerivedPeriod | None]"
    payday: "Callable[[date], date | None]"


def _searches(calendar: PayCalendar, placement: PeriodPlacementEnum) -> _Searches:
    """Return the searches *placement* names, refusing an unknown one.

    ONE table from placement to search, since plan step R16-b-2's adversarial
    review found two -- a saved one and a projecting one -- that a placement
    added to one and not the other would have split.

    Resolved ONCE per composition rather than per occurrence, which is also
    what makes an unrecognised placement an eager refusal instead of one that
    waits for an occurrence to exist.

    Args:
        calendar: The owner's pay-period schedule, which owns both searches.
        placement: Which placement rule the recurrence uses.

    Returns:
        The :class:`_Searches`.

    Raises:
        RecurrenceGenerationError: When *placement* is not a member this
            engine has a rule for.
    """
    if placement is PeriodPlacementEnum.CONTAINING_DATE:
        return _Searches(
            saved=calendar.period_containing,
            projecting=calendar.span_containing,
            payday=lambda day: payday_covering(calendar, day),
        )
    if placement is PeriodPlacementEnum.PERIOD_STARTING_ON_OR_AFTER:
        return _Searches(
            saved=_funded_from_the_record(calendar, calendar.period_starting_on_or_after),
            projecting=_funded_from_the_record(
                calendar, lambda day: span_starting_on_or_after(calendar, day),
            ),
            payday=lambda day: payday_on_or_after(calendar, day),
        )
    raise RecurrenceGenerationError(
        f"period placement {placement!r} has no rule.  Every member of "
        f"PeriodPlacementEnum must map an occurrence onto a period; "
        f"answering None instead would read as a schedule that cannot host "
        f"the row."
    )


def _seated_by_terms[Found](
    resolved: ResolvedRecurrence, calendar: PayCalendar,
    kind: Callable[[_Searches], Callable[[date], Found | None]],
) -> Callable[[int, date], Found | None]:
    """Return the search for an occurrence of *resolved*, by the terms of its place.

    **An occurrence is placed as its own terms say** (step#5218): one planned under the
    paycheck its date falls in stays there after the line's newest terms are made the
    payday on or after it.

    Args:
        resolved: The line.
        calendar: The owner's pay-period schedule.
        kind: Which of a placement's :class:`_Searches` to ask.

    Returns:
        A function of an occurrence's place and its date, answering what *kind*'s search
        does.

    Raises:
        RecurrenceGenerationError: See :func:`_searches`, before anything is searched for.
    """
    by_first_place = {
        terms.from_place: kind(_searches(calendar, terms.placement))
        for terms in resolved.stretches
    }
    return lambda place_in_line, day: by_first_place[
        resolved.terms_at(place_in_line).from_place
    ](day)


def _seated_by_its_money(
    resolved: ResolvedRecurrence, calendar: PayCalendar,
    kind: Callable[[_Searches], Callable[[date], DerivedPeriod | None]],
) -> Callable[[int, date], DerivedPeriod | None]:
    """Return the search for the paycheck a row of *resolved* is in.

    :func:`_seated_by_terms` asked of the day its money moves
    (:func:`~._row_day.placing_day`): the one seating every row has, planned or written.

    Args:
        resolved: The line.
        calendar: The owner's pay-period schedule.
        kind: Which of the two searches for a paycheck to ask, saved or projecting.

    Returns:
        A function of an occurrence's place and its date.

    Raises:
        RecurrenceGenerationError: See :func:`_searches`.
    """
    seat = _seated_by_terms(resolved, calendar, kind)
    return lambda place_in_line, day: seat(
        place_in_line, leaving_day(resolved, calendar, Occurrence(place_in_line, day)),
    )


def leaving_day(
    resolved: ResolvedRecurrence, calendar: PayCalendar, occurrence: Occurrence,
) -> date:
    """Return the day the money of *occurrence* leaves, which says the paycheck it is in.

    :func:`~._row_day.placing_day` by what *resolved* says of the place.

    Args:
        resolved: The recurrence.
        calendar: The owner's pay-period schedule.
        occurrence: One of the dates *resolved* names, with its place.
    """
    return placing_day(
        occurrence.day, calendar,
        closed_days=resolved.closed_days, envelopes=resolved.envelopes,
        dated_by_a_payday=resolved.terms_at(occurrence.place_in_line).dated_by_a_payday,
    )


def _funded_from_the_record(
    calendar: PayCalendar, search: "Callable[[date], DerivedPeriod | None]",
) -> "Callable[[date], DerivedPeriod | None]":
    """Return *search*, answering ``None`` for a date an earlier paycheck funds.

    **The first recorded paycheck is not the first one the owner was paid**
    (finding#1507, step#1084).  A forward search answers it for any earlier
    day, however old, so a bill repeating since 2019 wrote one row for every
    month since then into one paycheck.  A paycheck funds the days after the
    payday before it, through its own: so a date on or before the payday the
    owner's rhythm puts just below the record is not the first recorded
    paycheck's to fund, and lands on none, and one after it lands on that
    paycheck.

    **The same for an owner whose paychecks began with the record**, who was
    never paid on the day below it.  What was due by then was due before their
    pay was, so no paycheck here pays it; handed to the first, it is the
    pile-up again.

    The payday is the day it was PAID, not the day it was scheduled: with
    paydays moved ahead of holidays and a record opening 2026-01-15, that is
    2025-12-31, so a bill dated 2026-01-01 is the record's.  It is the day "Add
    earlier paychecks" would record (:func:`~app.services.pay_calendar
    .previous_payday`), so adding them files each date where this left room for
    it and moves none.  It is read for every owner, one who has not said when
    their paychecks began included: it counts no paycheck, it says which days
    the first recorded one does not fund.

    Laid over both of a placement's searches for rows, so generation and the
    balance seam's estimate cannot part.  Payroll does not ask it
    (:func:`paydays_taken`), and neither do the calendar's own searches, whose
    other readers mean "which saved paycheck opens next".

    Args:
        calendar: The owner's pay-period schedule.
        search: A forward search over it.

    Returns:
        The bounded search; *search* itself for a schedule with no payday,
        which answers ``None`` for every day already.
    """
    opening = calendar.opening_bound()
    if opening is None:
        return search
    before = previous_payday(calendar, opening)
    return lambda day: None if day <= before else search(day)


def place(
    day: date,
    calendar: PayCalendar,
    placement: PeriodPlacementEnum,
) -> DerivedPeriod | None:
    """Return the pay period *placement* finds for *day*.

    The placement half of the model: an occurrence is a calendar DATE and a
    Shekel row lives in a pay PERIOD, and this is the rule that carries one to
    the other.  Both branches bisect the schedule
    (:class:`~app.services.pay_calendar.PayCalendar`), which owns the search
    because "which period covers this day" is a question about the schedule.
    **Which day carries an occurrence is** :func:`~._row_day.placing_day`'s, for a caller with
    no walk to ask: every other takes the paycheck off its placement.

    Args:
        day: The day to look up.
        calendar: The owner's pay-period schedule.
        placement: Which placement rule the recurrence uses.

    Returns:
        The :class:`~app.services.pay_calendar.DerivedPeriod` the row lives in,
        or ``None`` when the SAVED schedule holds no such period -- a date an
        earlier paycheck funds, or one past its horizon.  Since plan step C2-b2 a date in
        a HOLE is not a third case: derived periods tile their covered span.

    Raises:
        RecurrenceGenerationError: When *placement* is a value this engine has
            no rule for.
    """
    return _searches(calendar, placement).saved(day)


def occurrence_placements(
    resolved: ResolvedRecurrence,
    calendar: PayCalendar,
    *,
    through: date | None = None,
) -> tuple[OccurrencePlacement, ...]:
    """Return every occurrence in the window, paired with its pay period.

    The composition every reader of the table answers from, through
    :func:`~app.services.recurrence.rule_occurrences`: one forward walk, one
    placement per occurrence, and the pairs reported as generated.  Plan step
    R4a routed period selection here; plan step R4b-2 moved generation itself
    onto the pairs.  Materialised rather than lazy because every caller reads
    the result more than once.

    **Duplicated periods are reported, not collapsed.**  At a cadence longer
    than a month several occurrences legitimately land in one paycheck, and
    which row the user then owes is a generation decision -- see the module
    docstring.

    **An unplaced occurrence needs no reason field, since plan step C2-b2.**
    This paired every placement with a ``PlacementOutcome`` while ``None`` was
    two answers -- a schedule HOLE against "the schedule has not got there yet"
    -- and derived periods tile their covered span, so the first is
    unconstructible and the second is what ``period is None`` means.  The
    branch that told them apart, and the enum it wrote into, went with the
    state they described.

    Args:
        resolved: The recurrence's two-axis meaning.
        calendar: The owner's pay-period schedule.
        through: The last day to generate through (:func:`is_reached`).  ``None`` (the
            default) means the schedule's horizon; pass a later date to see the occurrences
            beyond it, each carrying ``period=None``.

    Returns:
        One :class:`OccurrencePlacement` per occurrence, ascending by date --
        less any whose row would land on or before the definition's books
        (:func:`_lands_inside_the_books`, plan step ``pay_calendar:C18-a``).
        Empty for a schedule with no periods, where nothing can be placed and
        no window can be stated.

    Raises:
        RecurrenceGenerationError: See :func:`_require_generable` and
            :func:`_searches`.  Both run BEFORE the empty-schedule
            short-circuit, so this function refuses exactly what
            :func:`occurrences` and :func:`place` refuse rather than answering
            ``()`` over a value they would reject.
    """
    return _placements(
        resolved, calendar,
        _seated_by_its_money(resolved, calendar, lambda searches: searches.saved),
        through=through,
    )


def placed(
    resolved: ResolvedRecurrence, calendar: PayCalendar, occurrence: Occurrence,
) -> OccurrencePlacement:
    """Return *occurrence* in the paycheck that funds it, saved or projected.

    Args:
        resolved: The recurrence.
        calendar: The owner's pay-period schedule.
        occurrence: One of the dates *resolved* names, with its place.
    """
    return _one_placed(
        occurrence,
        _seated_by_its_money(resolved, calendar, lambda searches: searches.projecting),
    )


def placed_if_saved(
    resolved: ResolvedRecurrence, calendar: PayCalendar, occurrence: Occurrence,
) -> OccurrencePlacement:
    """Return *occurrence* in the SAVED paycheck that funds it, where one does.

    :func:`placed` for a reader of what a pass can write: ``period`` is ``None`` too for one a
    later extension of the paychecks will hold.

    Args:
        resolved: The recurrence.
        calendar: The owner's pay-period schedule.
        occurrence: One of the dates *resolved* names, with its place.
    """
    return _one_placed(
        occurrence, _seated_by_its_money(resolved, calendar, lambda searches: searches.saved),
    )


def _one_placed(
    occurrence: Occurrence, seat: Callable[[int, date], DerivedPeriod | None],
) -> OccurrencePlacement:
    """Return *occurrence* in the paycheck *seat* finds for it."""
    return OccurrencePlacement(
        occurrence=occurrence.day,
        place_in_line=occurrence.place_in_line,
        period=seat(occurrence.place_in_line, occurrence.day),
    )


def books_admit(
    resolved: ResolvedRecurrence, calendar: PayCalendar, occurrence: Occurrence,
) -> bool:
    """Return whether *occurrence*'s row would land where the app keeps books.

    :func:`projected_occurrence_placements`' test asked of one date, for a reader looking
    for the first date a definition can pay (``loan_payment_line``) rather than for its rows.

    Args:
        resolved: The recurrence, carrying its books floor.
        calendar: The owner's pay-period schedule.
        occurrence: One of the dates *resolved* names, with its place.

    Returns:
        ``True`` when both walks keep it: its row falls after the books open, or no
        paycheck holds it (:func:`_lands_inside_the_books`).
    """
    return _lands_inside_the_books(resolved, placed(resolved, calendar, occurrence))


def _placements(
    resolved: ResolvedRecurrence,
    calendar: PayCalendar,
    seat: "Callable[[int, date], DerivedPeriod | None]",
    *,
    through: date | None,
) -> tuple[OccurrencePlacement, ...]:
    """Walk *resolved* through *through*, place each occurrence, keep the books' half.

    The one composition behind :func:`occurrence_placements` and
    :func:`projected_occurrence_placements`, which differ only in the seating
    they hand in: :func:`_sorted_out`'s ``kept`` half of :func:`_walk`, so
    the two walks -- the saved one generation and the screens read, the
    projected one the loan estimate prices -- cannot disagree about which
    occurrences precede the books.

    Args:
        resolved: The recurrence's two-axis meaning.
        calendar: The owner's pay-period schedule.
        seat: The paycheck an occurrence is in, by its place and date, saved or
            projecting (:func:`_seated_by_its_money`).
        through: The last day to generate through; ``None`` means the saved
            schedule's horizon.

    Returns:
        One :class:`OccurrencePlacement` per occurrence the books admit and its
        owner has not deleted, ascending by date.
    """
    return _sorted_out(
        resolved, _walk(resolved, calendar, seat, through=through),
    ).kept


def _walk(
    resolved: ResolvedRecurrence,
    calendar: PayCalendar,
    seat: "Callable[[int, date], DerivedPeriod | None]",
    *,
    through: date | None,
) -> tuple[OccurrencePlacement, ...]:
    """Return every occurrence *resolved* NAMES through *through*, placed by *seat*.

    Before the books: the closing and a count bound are applied by
    :func:`occurrences`, the books by :func:`_sorted_out` over this.  One past the
    stop of an account the definition has left is not named, as one past the closing is
    not (:meth:`~._resolution.ResolvedRecurrence.is_owed_there`).
    Refuses before the empty-schedule short-circuit, so every caller refuses
    exactly what :func:`occurrences` and :func:`place` refuse.

    Args:
        resolved: The recurrence's two-axis meaning.
        calendar: The owner's pay-period schedule.
        seat: The paycheck an occurrence is in, by its place and date, saved or
            projecting (:func:`_seated_by_its_money`).
        through: The last day to generate through; ``None`` means the saved
            schedule's horizon.  The dates are walked to the end of any closed days straight
            after it, for the ones paid out of a paycheck that ends by then
            (:func:`is_reached`).

    Returns:
        One :class:`OccurrencePlacement` per named occurrence, ascending by
        date, then by place where two fall on one day; empty for a schedule with no
        periods.  **By date, though the walk names them by place**: every reader here
        asks which comes next, and a bill still unpaid from before a change of day can
        be due after the one that follows it in the line (step#5218).
    """
    _require_generable(resolved)
    horizon = calendar.horizon()
    if horizon is None:
        return ()
    window_end = horizon if through is None else through
    named = sorted(
        occurrences(resolved, calendar, through=last_closed_day_after(window_end)),
        key=lambda occurrence: (occurrence.day, occurrence.place_in_line),
    )
    return tuple(
        one for one in (_one_placed(occurrence, seat) for occurrence in named)
        if is_reached(one.occurrence, one.period, window_end) and resolved.is_owed_there(one)
    )


def _sorted_out(
    resolved: ResolvedRecurrence, named: tuple[OccurrencePlacement, ...],
) -> BooksWalk:
    """Split *named* by what its owner deleted, and the rest by :func:`_lands_inside_the_books`.

    **The books bound is applied HERE and only here** (plan step
    ``pay_calendar:C18-a``, ruling **R-PC85**), and so is a deletion (step#5217): every walk
    that keeps rows and every question about what is dropped is one of these parts.

    Args:
        resolved: The recurrence, carrying its books floor and what was deleted.
        named: Every occurrence it names, placed (:func:`_walk`).

    Returns:
        The :class:`BooksWalk`, each part in *named*'s order.
    """
    kept = []
    below_the_books = []
    deleted = []
    for placement in named:
        if placement.place_in_line in resolved.deleted:
            deleted.append(placement)
        elif _lands_inside_the_books(resolved, placement):
            kept.append(placement)
        else:
            below_the_books.append(placement)
    return BooksWalk(
        kept=tuple(kept), below_the_books=tuple(below_the_books), deleted=tuple(deleted),
    )


def _lands_inside_the_books(
    resolved: ResolvedRecurrence, placement: OccurrencePlacement,
) -> bool:
    """Return whether *placement*'s row would land where the app keeps books.

    **The books bound, applied by :func:`_sorted_out` alone** (plan step
    ``pay_calendar:C18-a``, rulings **R-PC85** and **R-PC86**).  A rule says
    when it fires; the ACCOUNT says where the app keeps books, and money on
    or before an account's opening day is already inside its opening equity
    (ruling **R-HG**).  So an occurrence whose row would land on or before
    :meth:`~._resolution.ResolvedRecurrence.books_floor` -- the latest
    opening across every account the definition moves money in -- is not a
    ROW the app models, and neither walk keeps it: generation cannot write
    it, the loan estimate cannot price it, and a screen cannot list it.  The
    rule's CLOSING still counts it (ruling **R-PC94**, :class:`BooksWalk`):
    it happened.  Until this bound, the owner's first payday stood in for it,
    because an occurrence with no paycheck is skipped; a paycheck recorded
    below the books let the rules fill it, measured on a production clone as
    a loan payment and a birthday expense dated before Checking's opening.

    **The day compared is a ROW's, not the occurrence's**, and which of the
    row's days is :meth:`~._resolution.ResolvedRecurrence.books_day`'s one
    answer (:func:`~app.utils.books_boundary.row_books_day`): for a bill its
    cash day (R-PC86), :meth:`~._resolution.ResolvedRecurrence.row_date`, the
    day ``compute_due_date`` gives the occurrence, or the day the row came onto
    its card where that is later (ruling#4836 and ruling#4837) -- so a bill
    scheduled before the books but due after them is kept, and one due ON the
    opening day is not; for an ENVELOPE its paycheck's last day (ruling
    **R-PC89**),
    because its money is spent across the paycheck, so the envelope of the
    paycheck the books open inside is kept.  Compared through the one strict
    :func:`~app.utils.books_boundary.books_hold`.  The doors that refuse to
    strand a still-projected row below the books
    (``app.services.planned_rows_books``) read the other half of the same
    split, :func:`occurrence_walk`'s ``below_the_books``
    (``definition_unarchive.dropped_by_the_books``) -- so each refuses exactly the
    occurrences this stops keeping.

    **An UNPLACED occurrence is kept**, because it has no row day to compare
    and no row: ``period`` is ``None`` only for a date a paycheck before the
    record funds or one past the saved horizon, and no reader writes
    or estimates such an occurrence (ruling **R-R64**), though the rule's
    CLOSING counts it, as it counts every occurrence the rule names (ruling
    **R-PC94**) -- keeping it is the walk's answer before this bound,
    unchanged.  A value with no floor
    (``None``: the pure resolver's, or a definition moving money in no
    account) is unbounded, as it always was.

    Args:
        resolved: The recurrence, carrying its books floor.
        placement: One occurrence and the period it lands in.

    Returns:
        ``True`` when the placement stays in the walk.
    """
    if placement.period is None:
        return True
    floor = resolved.books_floor(placement)
    if floor is None:
        return True
    return books_hold(
        floor, resolved.books_day(placement).day,
    )


def placements_below_the_books(
    resolved: ResolvedRecurrence,
    calendar: PayCalendar,
) -> tuple[OccurrencePlacement, ...]:
    """Return the occurrences the books drop from *resolved*'s saved walk.

    **What the books bound removes, asked of the walk itself** (plan step
    ``pay_calendar:C18-a``, rulings **R-PC88**, **R-PC90** and **R-PC91**):
    :func:`occurrence_walk`'s ``below_the_books`` half, so these are exactly
    the occurrences the rule still names that the walk stops keeping because
    of the books -- ONE walk, ONE comparison, and no second spelling of
    either.  The maintain pass matches a row to the occurrence it answers
    (``occurs_on``), so a live row answering one of these is a row the next
    pass to reach it retires.  The doors that refuse to strand an unpaid row
    read the same half off :func:`occurrence_walk` itself
    (``definition_unarchive.dropped_by_the_books``, one walk per check since plan
    step ``pay_calendar:C18-a``'s ruling **R-PC98**) rather than the row's
    stored due day, which the save's regeneration re-dates by the NEW rule
    (funding a bill from the paycheck containing its date moves its cash day
    back onto its scheduled day, inside the books); this function states the
    half on its own.

    The closing is kept as *resolved* carries it, so an occurrence the
    closing stops is named by neither half and never reported here.

    Args:
        resolved: The recurrence, carrying its books floor
            (:attr:`~._resolution.ResolvedRecurrence.books_opened`) --
            the floor the save being graded would leave.
        calendar: The owner's pay-period schedule.

    Returns:
        One :class:`OccurrencePlacement` per dropped occurrence, ascending by
        date, each on the saved period its row would live in (an unplaced
        occurrence is never dropped); empty when *resolved* has no floor.

    Raises:
        RecurrenceGenerationError: See :func:`occurrence_placements`.
    """
    if not resolved.has_a_books_floor:
        return ()
    return occurrence_walk(resolved, calendar).below_the_books


def occurrence_walk(
    resolved: ResolvedRecurrence, calendar: PayCalendar,
) -> BooksWalk:
    """Return *resolved*'s SAVED walk through the horizon, split as :class:`BooksWalk` says.

    One walk for a reader that needs every part: the read pass's memo
    (``BalanceContext.placements_of``), whose rule reading keeps the rows'
    half and hands the closing all of it (ruling **R-PC94**, :class:`BooksWalk`).
    Its ``kept`` half is :func:`occurrence_placements`' answer for the same
    inputs, and its ``below_the_books`` half
    :func:`placements_below_the_books`'.

    Args:
        resolved: The recurrence, carrying its books floor and what was deleted.
        calendar: The owner's pay-period schedule.

    Returns:
        The :class:`BooksWalk`; every part empty for a schedule with no
        periods.

    Raises:
        RecurrenceGenerationError: See :func:`occurrence_placements`.
    """
    return _sorted_out(
        resolved,
        _walk(
            resolved, calendar,
            _seated_by_its_money(resolved, calendar, lambda searches: searches.saved),
            through=None,
        ),
    )


def projected_occurrence_placements(
    resolved: ResolvedRecurrence,
    calendar: PayCalendar,
    *,
    through: date,
) -> tuple[OccurrencePlacement, ...]:
    """Return every occurrence through *through*, placed on a SAVED OR PROJECTED paycheck.

    :func:`occurrence_placements` for a reader that needs to know where a row
    WOULD live rather than where one can be written: the balance seam's
    ESTIMATED loan tier (plan step **R16-b-2**), which prices every occurrence
    a definition names that no row answers, and dates it exactly as the row
    would be dated (:func:`~app.services.recurrence.compute_due_date` over the
    placed occurrence, ruling **R-R69**) -- so the loan's payoff cannot move when
    generation later writes that row.  Past the horizon the saved search
    answers ``None`` and generation stops; this keeps placing at the owner's
    cadence (:meth:`~app.services.pay_calendar.PayCalendar.span_containing`,
    :func:`~app.services.pay_calendar.span_starting_on_or_after`), and a
    projected period carries ``period_id = None`` so nothing can write against
    it by mistake.

    ``period`` is ``None`` for exactly one reason here: a paycheck BEFORE the
    owner's first recorded one funds the occurrence, and no period is
    projected backwards (the 2026-08-10 ruling).  That is the boundary ruling
    **R-R64** carries: an occurrence the schedule cannot place is neither
    generated nor estimated.  Under ``CONTAINING_DATE`` that is every one whose
    money moves before the record; under ``PERIOD_STARTING_ON_OR_AFTER`` it is every date
    through the payday just below it (:func:`_funded_from_the_record`), and
    the days between the two are the first recorded paycheck's, in generation
    and here alike.

    *through* is required, and deliberately has no default: the saved horizon
    is a materialisation boundary, and a caller projecting past it must say
    how far.

    Args:
        resolved: The recurrence's two-axis meaning.
        calendar: The owner's pay-period schedule.
        through: The last day to generate through (:func:`is_reached`).

    Returns:
        One :class:`OccurrencePlacement` per occurrence, ascending by date,
        each placed on a saved or projected paycheck (``None`` only where a
        paycheck before the record funds it) -- less any whose row would
        land on or before the definition's books, the bound the saved walk
        applies through the same composition (plan step
        ``pay_calendar:C18-a``).  Empty for a schedule with no periods.

    Raises:
        RecurrenceGenerationError: See :func:`occurrence_placements`.
    """
    return _placements(
        resolved, calendar,
        _seated_by_its_money(resolved, calendar, lambda searches: searches.projecting),
        through=through,
    )


def paydays_taken(
    resolved: ResolvedRecurrence, calendar: PayCalendar,
) -> Iterator[date]:
    """Yield the paydays a rule that writes no row is taken on, ascending.

    A payroll line holds one set of terms (the card's Decision on step#5218: a change of
    when it is taken replaces them), so its dates rise with their places.

    A payroll line's question (step#1084, finding#1491): a line takes money
    from a PAYCHECK, so what its rule answers is a yes or no per payday, asked
    of every payday the calendar may count for this owner.  A row asks which
    SAVED paycheck it is filed in, which no payday below the record can answer;
    the engine prices those paydays for an owner who has stated a history, so a
    line's rule has to reach them.

    The two agree from the first recorded payday on.  Below it an occurrence is
    taken on the payday covering it, or the first known one on or after it, as
    the rule's placement says; one dated below every payday the calendar knows
    is taken on none under ``CONTAINING_DATE`` and on the first known one under
    ``PERIOD_STARTING_ON_OR_AFTER`` (ruling#591's worked year).

    **By the line's own date, on a day the banks are closed too**: a deduction comes out of a
    paycheck and no bank takes it, so nothing moves it off its day
    (:func:`_seated_by_its_money` is a row's).

    Args:
        resolved: The recurrence's two-axis meaning.
        calendar: The owner's calendar.

    Returns:
        A lazy iterator through :data:`~app.utils.dates.CALENDAR_DATE_MAX`, so
        a caller pays for what it reads.  A payday comes once per occurrence
        taken on it, and nothing comes for a calendar holding no payday.

    Raises:
        RecurrenceGenerationError: See :func:`occurrence_placements`.  Raised
            here rather than on the first payday read.
    """
    taken_on = _seated_by_terms(resolved, calendar, lambda searches: searches.payday)
    taken = (
        taken_on(occurrence.place_in_line, occurrence.day)
        for occurrence in occurrences(resolved, calendar, through=CALENDAR_DATE_MAX)
    )
    return (payday for payday in taken if payday is not None)


__all__ = [
    "BooksWalk",
    "OccurrencePlacement",
    "books_admit",
    "is_reached",
    "occurrence_placements",
    "occurrence_walk",
    "paydays_taken",
    "place",
    "placed",
    "placed_if_saved",
    "placements_below_the_books",
    "projected_occurrence_placements",
]
