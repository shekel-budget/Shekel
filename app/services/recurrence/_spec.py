"""What a caller AUTHORS about a recurrence, and the ceiling pair it is held to.

:class:`RecurrenceSpec` is the input :func:`~._resolution.resolve` reads, and
:func:`_require_month_ceiling_pair` the invariant both it and
:class:`~._resolution.ResolvedRecurrence` hold at construction.  Moved verbatim
out of :mod:`._resolution` when the merge of ``dev`` into plan step
credit_card:CC-6 took that module past pylint's 1,000-line ceiling; the
package re-exports :class:`RecurrenceSpec` as it did.

**The dependency runs ONE way**: :mod:`._resolution` imports this module, and
this module imports nothing of it, as :mod:`._nominal_day` and
:mod:`._month_coordinate` stand.
"""
from dataclasses import dataclass, replace
from datetime import date

from app.enums import PeriodPlacementEnum, RecurrenceUnitEnum
from app.services.recurrence._bounds import NEVER_ENDS, EndBound
from app.services.recurrence._frequency import (
    RecurrenceResolutionError,
    takes_a_monthly_limit,
)
from app.services.recurrence._month_coordinate import (
    WeekdayReading,
    _require_weekday_reading_pair,
)
from app.services.recurrence._nominal_day import _require_nominal_day_pair

#: The place in its schedule's line that a line's first occurrence holds
#: (ruling#5682): the line is counted 1st, 2nd, 3rd... from it, and a count
#: bound of N holds places ``FIRST_PLACE_IN_LINE`` through N.  A new
#: schedule's dates start here, and a re-dating keeps every earlier place
#: where it was and starts the new dates at a later one (ruling#5685), which
#: ``budget.recurrence_stretches.from_place`` records.  Stated in this module
#: because :class:`RecurrenceSpec` defaults to it and :mod:`._resolution`, which
#: refuses a value below it, imports this module rather than the reverse.
#: ``ck_recurrence_stretches_positive_from_place`` and
#: ``ck_transactions_positive_place_in_line`` (and its transfer twin) state the
#: same floor in the table.
FIRST_PLACE_IN_LINE = 1


@dataclass(frozen=True)
class DueOn:
    """A start that is the very day the first occurrence is due (step#5216's task#6624).

    **Said of a repeat by paycheck, where a date alone names a paycheck**: the app starts one
    on a day it worked out (a loan's installment, a form's proposal) and means the payday of
    the paycheck that day falls in.  A date its owner typed as the day it is next due means
    that day (**ruling#6630**): $200.00 every paycheck from Feb 4, paid by Jan 23's, is due
    Feb 4, Feb 6, Feb 20.  A stored rule's own start is read back as one, since the day it
    holds is the day its first is due.

    **Marked where it is meant, so a door that says nothing keeps the payday.**  A flag beside
    the date would outlive a ``replace`` of the date it was said of.

    Attributes:
        day: The day.
    """

    day: date


@dataclass(frozen=True)
class LineBreak:
    """Places a spec's own terms leave out, and where they go on (step#5217).

    **A save that dates a line again from before a break states the break too.**  The terms it
    states take the place of every later set, and what lay between two of those was given up:
    a gym of $50.00 on the 10th, ended Mar 15 with March's unpaid and started again Aug 10,
    owes nothing for April to July.  Next due Aug 25 for March's, it goes on with August's on
    Sep 25, and April to July are given up still (the card's Decision).

    Attributes:
        after_place: The last place before the break.
        goes_on_at: The first after it.
        day: The day that one is due.
        nominal_day: :attr:`RecurrenceSpec.nominal_day`, of *day*.
    """

    after_place: int
    goes_on_at: int
    day: date
    nominal_day: int | None = None


def _require_month_ceiling_pair(
    unit: RecurrenceUnitEnum,
    max_per_month: int | None,
    *,
    where: str,
) -> None:
    """Refuse a ``(unit, max_per_month)`` pair the walk could never read.

    **The one statement of the invariant, held at CONSTRUCTION** exactly as
    :func:`_require_nominal_day_pair` holds its own (plan step salary:R15-a,
    ruling **R-SAL29**).  A per-month ceiling admits a month's first N paydays
    on the owner's calendar, and only the paycheck walk reads it: beside any
    other unit it is a value no walk applies.  Storing it would be the
    closed-set shape this package removes: a column holding a fact no reader
    can act on, which is how a value comes to be maintained by nobody and
    believed by someone.

    The actionable check in front of ``ck_recurrence_stretches_max_per_month_unit``
    (step#2302), which holds a writer of a monthly or yearly rule that never
    reaches this one.

    Membership is :func:`~app.services.recurrence.takes_a_monthly_limit`,
    and not a second list of units: that predicate is what the picker offers
    the control on and what the shared schema refuses against, so the three
    surfaces cannot come to disagree about which units admit a ceiling.

    Args:
        unit: The cadence unit.
        max_per_month: The ceiling, or ``None`` for none.
        where: What to name in the refusal, composed by the caller because only
            the caller knows which value is being built.

    Raises:
        RecurrenceResolutionError: When a ceiling is stated on any unit but
            the paycheck.
    """
    if max_per_month is None or takes_a_monthly_limit(unit):
        return
    raise RecurrenceResolutionError(
        f"recurrence max_per_month {max_per_month} cannot sit on a {unit!r} "
        f"cadence for {where}: a per-month ceiling counts a month's paydays on "
        f"the owner's calendar, so it belongs on a paycheck cadence alone and "
        f"beside any other the value would be stored for no reader; state no "
        f"ceiling here."
    )


@dataclass(frozen=True)
class RecurrenceSpec:  # pylint: disable=too-many-instance-attributes
    """What a caller AUTHORS about a recurrence.

    **The TWO-AXIS vocabulary since plan step R7b, and ONE DATE since plan step
    R7c-b.**  Three fields left at that step and they were one fact between
    them: ``start_date`` was the opening validity bound, ``day_of_month`` the
    cycle's day and ``month_of_year`` its month.  A recurrence's first
    occurrence carries all three -- it is the earliest thing the cadence
    produces, its day is the cycle's day, and its month is the cycle's residue
    class -- so ``starts_on`` is the whole of it and the other three are gone
    (ruling **R-R16**, plan ledger row **D28**).  What made that ruling
    necessary is that a BOUND cannot carry a month residue: measured on a
    production clone, 18 of the 24 live multi-month rules would have fired in
    the wrong months forever under the reading it replaced.

    Pylint: ``too-many-instance-attributes`` (13/7) -- these are the irreducible
    inputs of one authoring request, exactly the fields the recurrence form
    collects, read as a flat unit by the single consumer (:func:`~._resolution.resolve`);
    the eighth, ``max_per_month``, is the cadence's third value since plan
    step salary:R15-a (``due_day_of_month`` left at plan step
    recurrence:R5-a, ruling **R-R96**), and the ninth, ``weekday_reading``,
    is how ``starts_on`` is read since plan step recurrence:R8-c, flat beside
    ``nominal_day`` for the reason :class:`~._stretch.ResolvedStretch` gives that
    pair.  The tenth, ``starts_at_place`` (step#5216), is the place in the
    line ``starts_on``'s occurrence holds, carried so that reading a rule back
    and re-authoring it keeps where its current dates start; the next two
    (step#5218) are the two other places a write can name, each beside the
    fact it is said of, and the last (step#5217) the places its terms leave out.
    Mirrors the ``TransferSpec`` precedent.  Frozen so a
    constructed spec is an immutable record of one request.

    Attributes:
        user_id: The owning user.
        unit: The cadence unit -- what *interval_n* counts.
        starts_on: The rule's FIRST OCCURRENCE.  Required, and that is a money
            decision rather than a typing one: the create routes generate with
            no lower window bound, so an unbounded opening let a ``$2,000.00``
            rent template created today write five backdated rows into pay
            periods that had already closed.  A caller may state any date for
            a pay-period cadence -- :func:`~._resolution.resolve` NORMALISES it onto the
            paycheck that hosts it, so what is stored is always a real
            occurrence; one meant as the very day is a :class:`DueOn`, which every
            other cadence's date is already, so theirs is always held as the plain
            date (:meth:`__post_init__`) and two specs saying one thing are equal.
            Read the day either way from :attr:`stated_day`.  For the card's due
            dates it is the first day the repeat covers (plan step credit_card:CC-6;
            :mod:`._resolution`'s docstring).
        interval_n: How many *unit*\\ s pass between occurrences.  Meaningful
            for EVERY unit since plan step R7b, which is the point: it was
            read only for ``Every N Periods`` while the other three cadences
            baked their interval into a pattern NAME, and that fusion is this
            arc's root cause.
        placement: Which pay period funds an occurrence.  **INERT under the
            ``PERIOD`` unit** -- a pay-period-space rule emits a paycheck's own
            ``start_date`` and both placements carry such a date back to that
            same period (proven in :mod:`._occurrence`) -- so it defaults to
            ``CONTAINING_DATE``, the reading under which the occurrence is
            funded by the paycheck it falls in.
        nominal_day: The day the rule means when *starts_on*'s own month was
            too short to hold it, and ``None`` -- which is every ordinary rule
            -- when the date holds the day.  The form collects it only where
            the chosen date leaves the question open: a date that is its
            month's last day in a month shorter than 31 days could be "the
            28th" or "the last day of the month", and those are different
            cadences from the following month on.
        end_bound: The rule's closing validity bound -- indefinite, a date, or
            a count of occurrences, as ONE value
            (:class:`~app.services.recurrence.EndBound`).  Replacing it is how
            a closing bound CHANGES, which is what makes
            ``replace(spec, end_bound=...)`` safe for the one writer that owns
            a bound it did not author: ``loan_recurrence_sync`` states the
            loan's payoff and the shape it replaces cannot leave a count
            behind.  Defaults to :data:`~app.services.recurrence.NEVER_ENDS`,
            which 41 of the 46 live rules carry.
        max_per_month: The most occurrences any one calendar month admits --
            a month's first N paydays on the owner's calendar for a paycheck
            cadence -- or ``None``, the default and every rule authored before
            plan step salary:R15-a, for no ceiling (ruling **R-SAL29**, amended
            2026-09-13).  "Every paycheck, at most 2 a month" is a payroll
            benefit taken on a month's first two paychecks, the cadence eleven
            of the developer's twelve deductions carry and the one ledger row
            **D59** measured the two-axis vocabulary unable to say.  Refused
            at construction beside any other unit
            (:func:`_require_month_ceiling_pair`, ruling#6631), and below
            one by :func:`~._resolution._require_authored_domains`, mirroring the column's
            CHECK.
        weekday_reading: How *starts_on* is read by its WEEKDAY -- "the
            third Tuesday" from the month's start, "the last Friday" from its
            end -- or ``None``, the default and every rule authored before
            plan step recurrence:R8-c, to read it by its day of the month
            (ruling#2668, ruling#2670).  The week number and the weekday
            come from *starts_on*, so this is the whole of what a caller
            states about them.  Refused at construction beside a
            *nominal_day*, on a unit with no month coordinate, and where the
            date does not fit it
            (:func:`~._month_coordinate._require_weekday_reading_pair`), so
            ``ck_recurrence_stretches_weekday_reading``,
            ``ck_recurrence_stretches_weekday_reading_unit`` and
            ``ck_recurrence_stretches_one_month_reading`` are never what refuses
            one.
        starts_at_place: The place in the schedule's line that *starts_on*'s
            occurrence holds (step#5216, ruling#5685): the line is the
            schedule's occurrences in order, and a re-dating keeps every
            earlier place where it was and starts the new dates at a later
            place.  Defaults to :data:`FIRST_PLACE_IN_LINE`, where a new
            schedule's dates start;
            :func:`~app.services.recurrence.recurrence_spec` reads a stored
            rule's own, so re-authoring a rule keeps it.  Below
            :data:`FIRST_PLACE_IN_LINE` is refused by
            :class:`~._stretch.ResolvedStretch`, the value every reader
            of a spec resolves it into.
        kept_through: The last place the line's earlier terms go on naming, or
            ``None``, the default, for every one before *starts_at_place* (step#5218).
            Stated by the two saves that give occurrences up between the two: one that
            starts an ended line again from a later bill, and one that changes how often
            with a bill paid ahead.  Rent ended Feb 28 and started again May 25, April's
            paid ahead, keeps its older terms through February: March is owed by nobody.
        end_from_place: The first place *end_bound* may stop (step#5218): none before it is
            stopped, whatever its day or its number.  A bill already overdue when its owner
            types an end stays owed.  Says nothing beside a line that never ends, so there
            it is always :data:`FIRST_PLACE_IN_LINE` and two such specs are equal.
        breaks: The breaks its terms go on over, ascending, or none, the default
            (:class:`LineBreak`).  A line that holds the spec holds each run of its places as
            a set of its own (:class:`AuthoredLine`), so a rule read back states none.
    """

    user_id: int
    unit: RecurrenceUnitEnum
    starts_on: date | DueOn
    interval_n: int = 1
    placement: PeriodPlacementEnum = PeriodPlacementEnum.CONTAINING_DATE
    nominal_day: int | None = None
    end_bound: EndBound = NEVER_ENDS
    max_per_month: int | None = None
    weekday_reading: WeekdayReading | None = None
    starts_at_place: int = FIRST_PLACE_IN_LINE
    kept_through: int | None = None
    end_from_place: int = FIRST_PLACE_IN_LINE
    breaks: tuple[LineBreak, ...] = ()

    @property
    def stated_day(self) -> date:
        """The date :attr:`starts_on` states, whichever way it is meant."""
        start = self.starts_on
        return start.day if isinstance(start, DueOn) else start

    def __post_init__(self) -> None:
        """Refuse a spec whose first occurrence and nominal day disagree.

        First the one spelling of a start: only a repeat by paycheck reads a
        :class:`DueOn` differently from its date, so any other holds the date.  And of
        where an end may stop: a line that never ends has none.

        Held at construction rather than inside :func:`~._resolution.resolve` so that no
        caller can build the contradiction and pass it on -- the idiom
        :class:`~app.services.recurrence.EndBound` and
        :class:`~app.services.recurrence.OccurrencePlacement` already use in
        this package.  The ``(unit, max_per_month)`` pair is refused here for
        the same reason (plan step salary:R15-a), and so is the weekday
        reading (plan step recurrence:R8-c), the one invariant
        :class:`~._stretch.ResolvedStretch` holds beside them.

        Raises:
            RecurrenceResolutionError: When *starts_on* is absent, or see
                :func:`_require_nominal_day_pair`,
                :func:`~._month_coordinate._require_weekday_reading_pair` and
                :func:`_require_month_ceiling_pair`.
        """
        # ``starts_on`` is typed ``date`` and the column is ``NOT NULL`` from
        # plan step R7c-b, so the only way to reach a ``None`` here is a rule
        # row written before that migration or a value built by hand.  Named
        # rather than left to fail three frames down in ``month_ordinal`` with a
        # bare ``AttributeError``: this is the field the whole cadence hangs
        # off, and "the rule has no first occurrence" is the actionable
        # sentence.
        if self.starts_on is None:
            raise RecurrenceResolutionError(
                f"a {self.unit!r} recurrence (user {self.user_id}) states no "
                f"starts_on.  It is the rule's FIRST OCCURRENCE and carries "
                f"the cadence's day, its cycle phase and its opening bound "
                f"(ruling R-R16), so there is nothing left to derive one from; "
                f"budget.recurrence_stretches.starts_on is NOT NULL, and the form "
                f"collects it whenever a cadence is chosen."
            )
        if self.unit is not RecurrenceUnitEnum.PERIOD:
            object.__setattr__(self, "starts_on", self.stated_day)
        if self.end_bound == NEVER_ENDS:
            object.__setattr__(self, "end_from_place", FIRST_PLACE_IN_LINE)
        _require_nominal_day_pair(
            self.unit, self.stated_day, self.nominal_day,
            where=f"a {self.unit!r} recurrence (user {self.user_id})",
        )
        _require_weekday_reading_pair(
            self.unit, self.stated_day, self.nominal_day, self.weekday_reading,
            where=f"a {self.unit!r} recurrence (user {self.user_id})",
        )
        _require_month_ceiling_pair(
            self.unit, self.max_per_month,
            where=f"a {self.unit!r} recurrence (user {self.user_id})",
        )


@dataclass(frozen=True)
class EarlierTerms:
    """One set of terms a line keeps from before its newest (step#5218, ruling#5374).

    Attributes:
        spec: The terms, read as a spec that starts at the first place they govern.  Its
            end says nothing: the end is the line's (``Closing``).
        through_place: The last place they govern.
    """

    spec: RecurrenceSpec
    through_place: int


@dataclass(frozen=True)
class AuthoredLine:
    """What a schedule says of its whole line: its newest terms, and the ones before.

    **What a reader hands the resolver, so that each says which it asks about**
    (step#5218): a rule's line as it is stored or as a save would leave it
    (:func:`~._stored.authored_line`), or one repeat alone (``AuthoredLine(spec)``), which
    is a question about how something would repeat and not about the bills of an item.

    Attributes:
        newest: The terms its next occurrences are planned under, and the line's end.
        earlier: The sets it keeps from before *newest*'s first place, in the order of the
            places they govern.
    """

    newest: RecurrenceSpec
    earlier: tuple[EarlierTerms, ...] = ()

    def __post_init__(self) -> None:
        """Hold each run of *newest*'s places as a set of its own (:class:`LineBreak`).

        One form for a line whoever states it, so no reader asks a set whether it has breaks:
        the last run is the newest terms, and each one before it is an earlier set.  Terms
        that state none are held as they were handed in.
        """
        spec = self.newest
        if not spec.breaks:
            return
        runs, terms = [], spec
        for gap in spec.breaks:
            runs.append(EarlierTerms(
                replace(terms, end_bound=NEVER_ENDS, breaks=()), gap.after_place,
            ))
            terms = replace(
                terms, starts_on=DueOn(gap.day), starts_at_place=gap.goes_on_at,
                nominal_day=gap.nominal_day,
            )
        object.__setattr__(self, "newest", replace(terms, breaks=()))
        object.__setattr__(self, "earlier", (*self.earlier, *runs))

    @property
    def specs(self) -> tuple[RecurrenceSpec, ...]:
        """Return each set of its terms, in the order of the places they govern."""
        return (*(terms.spec for terms in self.earlier), self.newest)

    @property
    def units(self) -> frozenset[RecurrenceUnitEnum]:
        """Return every unit any of its terms repeats by."""
        return frozenset(spec.unit for spec in self.specs)
