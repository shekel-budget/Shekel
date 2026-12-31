"""
Shekel Budget App -- Resolving an authored recurrence into its two-axis view

One pure function, :func:`resolve`, turns what a caller AUTHORS
(:class:`RecurrenceSpec` -- a cadence, a first occurrence and the bounds) into
what the recurrence MEANS (:class:`ResolvedRecurrence` -- an interval, a unit, a
first occurrence, a placement, the bounds, the 0-or-1 nominal day and
the 0-or-1 weekday reading).

**Since plan step R7c-b the FIRST OCCURRENCE is authored rather than derived**
(ruling **R-R16**, plan ledger row **D28**).  A caller states ``starts_on``; the
row stores it; this module reads it.  What used to live here was a set of
DERIVATIONS that reconstructed that date on every read from
``(start_date, day_of_month, month_of_year)`` plus the owner's schedule -- an
effective-start maximum, a month-ordinal residue walk, and a scan of the
schedule's own months for ``Monthly First``.  All three are deleted, and with
them three ledger rows:

* **D10** -- ``_first_of_month_anchor``'s fallback was HORIZON-DEPENDENT, so
  extending the schedule could move a ``Monthly First`` rule's first occurrence
  a month earlier.  A stored date does not move.
* **D21** / **D24** -- the ``PERIOD`` unit's cycle phase was read from the
  ``offset_periods`` COLUMN on one path and derived from the rule's start period
  on another.  Plan step R7c-c dropped the column and step#1084 the derived
  value: ``starts_on`` is the phase, and ``_occurrence``'s paycheck walk counts
  from it.

**``starts_on`` has ONE meaning for every unit**, which is the whole content of
the ruling: the day the first occurrence is due.  The asymmetry plan ledger row
**D6** records -- ``anchor_date`` meaning an occurrence for three units and an
opening BOUND for the fourth -- is gone with the field's old name.  For a
pay-period cadence that day is a payday, unless its owner typed another day of
the same paycheck as the day it is next due (:class:`~._spec.DueOn`,
**ruling#6630**, which departs from the ruling's "the payday of the first
paycheck" in that one case).  A caller may author any other date for one and
:func:`_first_occurrence` NORMALISES it onto the paycheck that hosts it, so the
value this module returns is a real occurrence by construction rather than by a
second function agreeing with the walk.

**The card's due dates are the one unit whose ``starts_on`` is a BOUND**
(plan step credit_card:CC-6, ruling#2671): the first day the repeat
covers, stored as authored, its first occurrence the first due date on or after
it and worked out on every read.  Not the first due date itself, because that
is a day worked out from terms the owner can restate, so storing it would be
"remembering a day" (the ruling's own words) and a stale copy with no
reconciler (``CLAUDE.md`` rule 14).  Measured on a due-day correction (terms
typed with due day 25, corrected to 15, the payment set up in the paycheck
that began Dec 4): reading on from a stored Dec 25 after the correction
skipped the statement due Dec 15, and reading on from Dec 4 kept it.  What
R-R16 exists for still holds: nothing is generated before ``starts_on``.

**The closed set owns nothing here from plan step R7c-c.**  ``interval_n`` was
the last value this module took through the storage encoding -- the write door
stored ``1`` for every pattern whose interval was baked into its NAME, so a
Quarterly rule's ``3`` was recovered from the pattern and never from the column
-- and migration ``d9f5c1a48b73`` re-points the column and deletes the encode /
decode pair.  What this module reads is what a caller authored.

**Every cadence this resolves NAMES A REAL RHYTHM, and a consumer may rely on
that.**  ``Once`` used to be the exception -- it meant "does not recur", so no
honest cadence existed for it, and it resolved to the same inert value as
"every paycheck" while four separate guards elsewhere did the real suppressing.
Plan step R2e-3 deleted it: "does not recur" is NO RULE naming the definition,
on either template kind, which never reaches this module at all.

No Flask, no ORM, no clock, and no database read: what a unit's reference row
states comes from the reference cache, loaded once per process
(ruling#2748).  Its two inputs are the
authored spec and the owner's
:class:`~app.services.pay_calendar.PayCalendar`, so every derivation below can
be exercised at exact dates.

The one derivation that is left
-------------------------------

**The first occurrence** (:func:`_first_occurrence`).  For a calendar cadence it
IS ``spec.starts_on``: the caller named a date the cadence fires on, and nothing
about the owner's schedule can move it.  For the ``PERIOD`` unit the occurrences
are PAYDAYS, so an authored date is normalised onto the payday of the first
paycheck that has not ENDED before it, which is the first payday of the very
sequence :func:`app.services.recurrence._occurrence._period_walk` walks.  A date
meant as the very day (:class:`~._spec.DueOn`) is kept, and only the first
occurrence is due on it.

``end_date >= starts_on`` is NOT validated here.  It is a two-field comparison
over values the FORM collects, so it belongs to the submission's validator
(``schemas/validation/_helpers``) and to the CHECK of the same name that plan
step R7c-b puts on the table.  This module refuses what a CALLER states that
its own derivations cannot survive, which since that step is one column domain
(:func:`_require_authored_domains`) and three structural pairs
(:func:`~._nominal_day._require_nominal_day_pair`, which moved with the whole
nominal-day leaf to :mod:`._nominal_day` at plan step salary:R15-a,
:func:`~._month_coordinate._require_weekday_reading_pair`, born in its own
leaf at plan step recurrence:R8-c, and :func:`~._spec._require_month_ceiling_pair`).
:class:`RecurrenceSpec` and that last pair live in :mod:`._spec` since a merge
of ``dev`` took this module past pylint's 1,000-line ceiling, a pure move.

**The bound's own shape needs no validation at all, since plan step R7b-3.**
"At most one closing bound" and "a count names at least one occurrence" are
carried by :class:`~app.services.recurrence.EndBound`, which cannot express
either violation, so this module holds no refusal for them and neither does
anything else.
"""
from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import date
from typing import TYPE_CHECKING

from app.enums import RecurrenceUnitEnum
from app.services.card_statement import DueDateSchedule
from app.services.pay_calendar import PayCalendar, paydays_from
from app.services.recurrence._closing import Closing, DerivedStop
from app.services.recurrence._frequency import (
    RecurrenceResolutionError,
    canonical_cadence,
)
from app.services.recurrence._offer import (
    follows_card_due_dates,
    require_authorable_cadence,
)
from app.services.recurrence._card_days import CardDays
from app.services.recurrence._spec import AuthoredLine, DueOn, RecurrenceSpec
from app.services.recurrence._stretch import ResolvedStretch, terms_in_force
from app.utils.books_boundary import BooksDay, BooksFloor, HeldByBooks, row_books_day
from app.utils.by_day import ByDay
from app.utils.dates import CALENDAR_DATE_MAX, CALENDAR_DATE_MIN
from app.utils.due_days import day_on_a_card
from app.utils.leftover import EnvelopePaychecks
from app.utils.money_day import ClosedDays

if TYPE_CHECKING:  # pragma: no cover -- typing only: _placement imports this module
    from app.services.recurrence._placement import OccurrencePlacement

#: The floor ``ck_recurrence_stretches_positive_max_per_month`` bounds its column
#: to (plan step salary:R15-a).  A ceiling of zero would be a rule that never
#: fires spelled as a cadence, which is the ``Once`` shape plan step R2e-3
#: deleted; "no ceiling" is ``NULL`` and nothing else.
_MAX_PER_MONTH_MIN = 1

#: The window ``ck_recurrence_stretches_starts_on_range`` bounds its column to, and
#: the one both template schemas bound their ``starts_on`` field with.  Read
#: from the application's own calendar vocabulary rather than restated, so the
#: door, the schemas and the CHECK cannot come to disagree about how far the
#: calendar reaches.  See :func:`_require_authored_start_window`.
_STARTS_ON_MIN = CALENDAR_DATE_MIN
_STARTS_ON_MAX = CALENDAR_DATE_MAX


@dataclass(frozen=True)
class ResolvedRecurrence:  # pylint: disable=too-many-instance-attributes
    """What a recurrence MEANS, on the two axes, against one schedule: the whole line.

    Pylint: ``too-many-instance-attributes`` (9/7) -- each is one thing a walk of the line
    asks, read from a home of its own: the rule, its accounts, its card, its rows and the
    months deleted from it.  No two are asked together, so a value grouping some would be
    opened wherever one is read.

    A computed value, never a row: it is what the forward occurrence
    engine consumes and what the display describer words.  Since plan step
    R7c-b the columns behind it are AUTHORED rather than derived, so this value
    is mostly a typed reading of them -- the one thing it still computes is
    the pay-period normalisation, stated in the module docstring.

    **Its terms are held by the places they govern** (step#5218, ruling#5374): one
    :class:`~._stretch.ResolvedStretch` for each set the line has had, so an occurrence
    planned before a change of day is still named, on its own day.  No attribute here says
    "the unit" or "the day": a reader says whose it means, the newest terms'
    (:attr:`newest`, what the form shows and the describer words) or one place's
    (:meth:`terms_at`, what a bill is dated and placed by).

    Attributes:
        stretches: Each set of terms, in the order of the places they govern, none
            overlapping.  At least one; the last is the newest and alone runs on.
        closing: EVERYTHING that stops this definition -- the bound the owner
            authored, and any stop DERIVED from outside the rule, held as one
            value that answers for both (:class:`~app.services.recurrence.
            Closing`, plan step R7d-d).  It was the authored bound alone until
            that step, which is why a loan payment's derived payoff had to be
            CACHED into the authored bound's own column to reach the walk at
            all -- one column holding two facts, ``CLAUDE.md`` rule 14's
            stored-and-derived case.

            The authored half is still ONE value with three shapes, so "at
            most one closing bound"
            (``ck_recurrence_rules_single_end_bound``) is a state the type
            cannot express rather than one anything has to check; see
            :mod:`app.services.recurrence._bounds`.  The derived half is a
            separate closed set for the reason that module states -- nothing
            offers, posts or stores it -- and lives in
            :mod:`app.services.recurrence._closing`.

            **:func:`resolve` fills the authored half and leaves the derived
            one empty**, because deciding it means folding a destination's
            balance and this module is pure.  The composed read door
            (``recurring_definition.resolved_definition``) is what attaches it.
            A consumer never has to know which of the two it holds: the walk
            asks :meth:`~app.services.recurrence.Closing.admits` and the
            describer words the whole value.
        books_opened: The latest day the books start across every
            account an occurrence moves money in, or ``None`` for no
            floor (ruling **R-PC85**, plan step ``pay_calendar:C18-a``), by the day
            that occurrence is due off a card (:meth:`day_off_a_card`): an item
            moved from Mar 1 is bounded by the books of the account it left until
            then (step#5218).  **The
            opening end's mirror of :attr:`closing`**: the rule says when it
            fires and the ACCOUNT says where the app keeps books, so the walk
            names no occurrence whose row would land on or before this day
            (ruling **R-PC86**: the row's CASH day, :meth:`row_date`, under
            :func:`~app.utils.books_boundary.books_hold`'s strict reading --
            an opening is the CLOSE of its day, ruling R-HG).  Until that step
            nothing stated the bound at all: the owner's first payday stood in
            for it, because an occurrence with no paycheck to land in is
            skipped, and a paycheck recorded below the books let the rule fill
            it -- a Van Payment and a birthday dated before Checking's books,
            measured on a production clone.

            **:func:`resolve` leaves it ``None``**, for the reason it leaves
            the closing's derived half empty: it is pure, and the day is a
            fact about ACCOUNTS read from the database.  ONE composition
            attaches it (``balance_at.resolved_with_books``), with two
            callers: the read pass's memo (``BalanceContext.resolved_for``),
            which every reader of a STORED or unsaved definition's
            occurrences takes it from -- row creation, the forecast's loan
            estimate, the Recurring screens and the form's live preview --
            and the opening restatement's refusal, which asks it of books no
            account has yet (``planned_rows_books``).  **It is not a copy of
            the rule's start
            and must not become one**: an opening is restated (the owner's
            Van Loan moved 05-21 -> 04-22 on the data this was measured on),
            and a stored copy would need a reconciler (``CLAUDE.md`` rule 14).
        loans_began: The latest day a LOAN among those accounts began, or ``None`` for no
            loan, by the same day: a payment due by then is none of its installments, whenever
            the bank takes it (:class:`~app.utils.books_boundary.BooksFloor`, step#1253).
            Attached with :attr:`books_opened`, and for its reasons.
        envelopes: For each paycheck, whether the row there is an ENVELOPE -- a
            spending budget whose row takes purchases -- by what the definition
            says happens to money left over
            (:class:`~app.utils.leftover.EnvelopePaychecks`, step#6530), so the
            walk compares
            that paycheck's LAST day with the books rather than the due day
            (ruling **R-PC89**, plan step ``pay_calendar:C18-a``;
            :meth:`books_day`).  Attached beside :attr:`books_opened` by the
            same composition (``balance_at.resolved_with_books``) and for the
            same reason :func:`resolve` leaves it unset: it is a fact about the
            DEFINITION, not the rule.  A transfer's is never one.
        due_dates: The :class:`~app.services.card_statement.DueDateSchedule` of the card
            a repeat on each statement's due date pays, which
            the walk yields from (plan step credit_card:CC-6,
            ruling#2671), by the day it pays it (step#5218); ``None`` for the days it is on
            no card, and all through for every other unit.  **:func:`resolve`
            leaves it ``None``** for the reason it leaves the books floor:
            the dates are the card's terms, read from the database
            (``balance_at.definition_due_dates``) and attached beside the
            books floor by the same composition
            (``balance_at.resolved_with_books``, task#2787), so the pure
            package never loads them.  A due-date repeat walked without them
            is refused by the walk (``_occurrence``) rather than answered
            with no dates, which would read as a payment that never falls
            due.
        card_days: The days the definition's rows came onto the card it is
            on (:class:`~app.services.recurrence.CardDays`, task#4849), by the
            same day as :attr:`books_opened`,
            which :meth:`row_date` dates a row no earlier than; ``None``
            where no card counts its rows from their dates (off a card, an
            envelope, the card's own worked-out payment) and where no books
            bound it.  **:func:`resolve` leaves it ``None``**: the days are
            the ROWS', read from the database
            (``balance_at.definition_card_days``) and attached by the same
            composition.
        earlier_stops: When each loan the definition paid before it moved was paid off,
            by the same day (step#5218): one due while it still paid that loan stops where
            the loan did.  The account it pays now stops it through :attr:`closing`.
            **:func:`resolve` leaves it empty**: a payoff is a fold of the loan's balance,
            attached where the closing's derived half is
            (``recurring_definition.resolved_definition``).
        deleted: The places of the months its owner deleted
            (:class:`~app.models.deleted_occurrence.DeletedOccurrence`, step#5217), which every
            walk that keeps rows leaves out.  **The line still counts one**: it takes a date when
            those around it move, and "after 12 times" ends with the 12th whether or not that
            one is deleted.  **:func:`resolve` leaves it empty**: they are the definition's,
            attached by the same composition as the books.
        closed_days: What the definition says of a due day its bank is closed
            (:class:`~app.utils.money_day.ClosedDays`, step#1253), which :meth:`money_day`
            asks.  **:func:`resolve` leaves it at a bank account's "after"**: which way an
            item goes and what accounts it is on are the definition's, attached by the same
            composition as the books.
    """

    stretches: tuple[ResolvedStretch, ...]
    closing: Closing
    books_opened: ByDay[date | None] = ByDay(None)
    loans_began: ByDay[date | None] = ByDay(None)
    envelopes: EnvelopePaychecks = EnvelopePaychecks()
    due_dates: ByDay[DueDateSchedule | None] = ByDay(None)
    card_days: ByDay[CardDays | None] = ByDay(None)
    earlier_stops: ByDay[DerivedStop | None] = ByDay(None)
    deleted: frozenset[int] = frozenset()
    closed_days: ClosedDays = ClosedDays()

    def __post_init__(self) -> None:
        """Refuse a line its walk could not follow.

        Each set of terms holds its own invariants
        (:meth:`~._stretch.ResolvedStretch.__post_init__`).  This holds the ones between
        them: a line with no terms names nothing, and terms that overlap would name a place
        twice.

        **And the ``(unit, due_dates)`` pair** (plan step credit_card:CC-6): a
        card's due dates beside terms none of which walk them are dates no
        reader asks, so they are unconstructible here.  Their ABSENCE beside
        the due-date unit is constructible, because :func:`resolve` is pure
        and the read pass attaches them; the walk refuses it.

        Raises:
            RecurrenceResolutionError: No terms; an earlier set with no last place, or one
                at or past the next set's first; the newest with a last place; or
                *due_dates* where no terms follow a card's due dates.
        """
        if not self.stretches:
            raise RecurrenceResolutionError(
                "a resolved recurrence holds no terms, so it names no occurrence at all: "
                "a stored rule always holds one set, written with it."
            )
        *earlier, newest = self.stretches
        overlapping = [
            (stretch.from_place, stretch.through_place, following.from_place)
            for stretch, following in zip(earlier, self.stretches[1:], strict=True)
            if stretch.through_place is None
            or stretch.through_place >= following.from_place
        ]
        if overlapping or newest.through_place is not None:
            raise RecurrenceResolutionError(
                f"a resolved recurrence's terms must each stop before the next begin and "
                f"the newest run on.  These do not, as (from, through, next from): "
                f"{overlapping}; the newest, from place {newest.from_place}, stops at "
                f"{newest.through_place}."
            )
        has_due_dates = any(schedule is not None for schedule in self.due_dates.answers)
        if has_due_dates and not any(
            follows_card_due_dates(stretch.unit) for stretch in self.stretches
        ):
            raise RecurrenceResolutionError(
                f"a {newest.unit!r} recurrence cannot carry a card's due dates: "
                f"only a repeat on each statement's due date walks them, so "
                f"on any other unit they would be dates no reader asks."
            )

    @property
    def newest(self) -> ResolvedStretch:
        """Return the terms the line's next occurrences are planned under."""
        return self.stretches[-1]

    def terms_at(self, place_in_line: int) -> ResolvedStretch:
        """Return the terms the occurrence at *place_in_line* was planned under.

        **Answered for every place, one no terms name any more included**: a bill paid ahead
        stays planned under the terms it was given though the rest of them were given up.
        Whether the line still names a place is :meth:`~._stretch.ResolvedStretch.names`'s
        question.

        Args:
            place_in_line: The occurrence's place.

        Returns:
            The last set that begins at or before it; the first for a place before them
            all, whose paychecks were removed.
        """
        return terms_in_force(self.stretches, place_in_line)

    def names(self, place_in_line: int) -> bool:
        """Return whether some terms of the line name *place_in_line*, its end not asked.

        Args:
            place_in_line: The place.

        Returns:
            ``False`` for one no terms govern: before the line's first, or given up between
            two sets of them (:attr:`~._spec.RecurrenceSpec.kept_through`).  Its row alone
            says when it is due.
        """
        return self.terms_at(place_in_line).names(place_in_line)

    def day_off_a_card(self, placement: OccurrencePlacement) -> date:
        """Return the day its terms give the row for *placement*, before any card dates it later.

        :func:`~app.services.recurrence.compute_due_date`'s answer, for a line no rule
        stores yet.

        Args:
            placement: The occurrence and the pay period it is seated in, saved or
                projected, never one with no period.

        Returns:
            The day.
        """
        return self.terms_at(placement.place_in_line).day_off_a_card(
            placement.occurrence, placement.period,
        )

    def money_day(self, placement: OccurrencePlacement) -> date:
        """Return the day the money of the row for *placement* moves.

        :func:`~app.utils.money_day.money_day`'s answer for a row nothing has saved, whose
        definition says which way it goes (:attr:`closed_days`).

        Args:
            placement: The occurrence and the pay period it is seated in, as
                :meth:`day_off_a_card` takes it.

        Returns:
            The day.
        """
        return self.money_day_of_one_due(
            self.day_off_a_card(placement), self.terms_at(placement.place_in_line),
            payday=placement.period.start_date,
        )

    def money_day_of_one_due(
        self, due: date, terms: ResolvedStretch, *, payday: date,
    ) -> date:
        """Return the day the money of one due on *due* moves.

        :meth:`money_day`, for a reader that holds the day already: an edit page's list,
        of a row that keeps its day (:mod:`app.services._edit_once_saved`).

        Args:
            due: The day its terms give it, before any card dates it later.
            terms: The ones it was planned under.
            payday: The first day of the paycheck it is in, which says whether it is an
                envelope there.

        Returns:
            :func:`~app.utils.money_day.money_day`'s answer.
        """
        return self.closed_days.money_day(
            due, is_envelope=self.envelopes.on(payday),
            dated_by_a_payday=terms.dated_by_a_payday,
        )

    def row_date(self, placement: OccurrencePlacement) -> date:
        """Return the day the row for *placement* is due, as the books compare it.

        **Two steps, each the one the writers take.**  The repeat's own day is
        :func:`~app.services.recurrence._row_day.date_row`'s, the body
        :func:`~app.services.recurrence.compute_due_date` also hands the
        placed occurrence and its own terms' unit and placement (plan step
        ``pay_calendar:C18-a``, ruling **R-PC86**): the occurrence for a
        calendar cadence funded by the paycheck containing it, the funding
        payday for every other (plan steps recurrence:R5-a and R8-b, rulings
        **R-R94** / **R-R95**).  Then, on a card, no earlier than the day the
        row came onto it (:func:`~app.utils.due_days.day_on_a_card` over
        :attr:`card_days`), as ``card_row_dates.RowDating`` dates the row it
        writes (task#4849; until then this read the first step alone, and
        finding#4848 is the rows that dropped).

        **Asked for the books' comparison and nothing else**
        (:meth:`books_day`): :attr:`card_days` holds no row answering an
        occurrence after the books open, so for one of those a card's row can
        be due later than this says.  What day a STORED row is due is its own
        ``due_date``.

        Args:
            placement: The occurrence and the pay period it is seated in, saved
                or projected, never one with no period.

        Returns:
            The due day.
        """
        return self._once_on_its_card(placement, self.day_off_a_card(placement))

    def _once_on_its_card(self, placement: OccurrencePlacement, day: date) -> date:
        """Return *day*, or the later day the row for *placement* came onto its card.

        Args:
            placement: As :meth:`books_day` takes it.
            day: A day of the row, before any card dates it later.

        Returns:
            *day* itself off a card.
        """
        card_days = self.card_days.on(self.day_off_a_card(placement))
        return day_on_a_card(
            day, None if card_days is None else card_days.since(placement),
        )

    def is_owed_there(self, placement: OccurrencePlacement) -> bool:
        """Whether the account *placement* pays, one its definition has left, still takes it.

        Args:
            placement: As :meth:`books_day` takes it.

        Returns:
            ``False`` for one past the stop of an account left since
            (:attr:`earlier_stops`); the account the definition pays now is asked by
            :attr:`closing`.
        """
        if not self.earlier_stops.ended:
            return True
        stop = self.earlier_stops.on(self.day_off_a_card(placement))
        return stop is None or stop.admits(placement.occurrence)

    @property
    def has_a_books_floor(self) -> bool:
        """Whether the books of any account bound this at all."""
        return any(day is not None for day in self.books_opened.answers)

    def held_by_the_books(self, placement: OccurrencePlacement) -> HeldByBooks | None:
        """Return the day and the start of an account's books that hold *placement*'s row.

        Args:
            placement: As :meth:`books_day` takes it.

        Returns:
            :meth:`~app.utils.books_boundary.BooksFloor.holding`'s answer over the accounts
            it moves money in on the day its row is due off a card, or ``None`` where it
            falls after they all start.
        """
        if not self.has_a_books_floor:
            return None
        due = self.day_off_a_card(placement)
        return BooksFloor(
            self.books_opened.on(due), self.loans_began.on(due),
        ).holding(self.books_day(placement))

    def books_day(self, placement: OccurrencePlacement) -> BooksDay:
        """Return the day of the row for *placement* that the books are compared with.

        :func:`~app.utils.books_boundary.row_books_day` over this value's own
        row date, the day its money moves and its paycheck's last day (plan step
        ``pay_calendar:C18-a``): the money's day for a bill (ruling **R-PC86**,
        step#1253), the paycheck's last day for an envelope (ruling **R-PC89**).
        **Whether it is on a card is asked of the day its terms give it**
        (:meth:`money_day`), as every reader of its account asks, and never of the
        later day a card dates it.  The picker lives in that pure
        leaf beside :class:`~app.utils.books_boundary.BooksFloor`, the one
        comparison it feeds; the doors refusing to strand a planned row
        (``app.services.planned_rows_books``) reach both only through the
        walk that asks this.

        Args:
            placement: The occurrence and the pay period it is seated in, saved
                or projected, never one with no period.

        Returns:
            The :class:`~app.utils.books_boundary.BooksDay` :meth:`held_by_the_books`
            compares.
        """
        return row_books_day(
            self.row_date(placement),
            self._once_on_its_card(placement, self.money_day(placement)),
            placement.period.end_date,
            is_envelope=self.envelopes.on(placement.period.start_date),
        )

    def as_envelopes_in(
        self, envelopes: EnvelopePaychecks, calendar: PayCalendar,
    ) -> ResolvedRecurrence:
        """Return this recurrence for a definition that is an envelope in *envelopes*' paychecks.

        **An envelope that repeats by paycheck is due on its payday** (**ruling#6630**), so
        where the first is one it starts there, whatever day its owner typed: $100.00 due
        Feb 11, in Feb 6's paycheck, is due Feb 6 as an envelope.  The rule goes on storing
        Feb 11, which is due again if the item is made a bill.  Worked out here, beside the
        setting it follows from, so no door that changes the setting or the paydays has a
        date to put right.

        Args:
            envelopes: See :attr:`envelopes`.
            calendar: The calendar this was resolved on.

        Returns:
            The recurrence, :attr:`envelopes` set.
        """
        return replace(self, envelopes=envelopes, stretches=tuple(
            stretch.as_envelopes_in(envelopes, calendar) for stretch in self.stretches
        ))


def _require_owner(spec: RecurrenceSpec, calendar: PayCalendar) -> None:
    """Refuse a spec resolved against somebody else's schedule.

    A pay-period cadence's first occurrence is normalised against a schedule
    and its phase is read off one, so pairing a rule with the wrong owner's
    calendar produces values that are silently WRONG rather than an error --
    and a call site could derive the calendar's owner from a different
    object than the rule's: ``loan_recurrence_sync.sync_recurring_payment_bounds``
    used ``account.user_id`` against a spec read from the rule until plan
    step R7d-g deleted it (its successor reads ``rule.user_id``).  Nothing
    else enforces the pairing, so checking it here makes the assumption a
    fact rather than a property of today's callers.

    Args:
        spec: The authored recurrence.
        calendar: The schedule it is being resolved against.

    Raises:
        RecurrenceResolutionError: When the two name different users.
    """
    if calendar.user_id != spec.user_id:
        raise RecurrenceResolutionError(
            f"recurrence for user {spec.user_id} cannot be resolved against "
            f"user {calendar.user_id}'s pay-period schedule.  A pay-period "
            f"cadence's first occurrence and its phase are both measured "
            f"against the OWNER's schedule, so the mismatched pair would "
            f"produce a plausible wrong date rather than an error."
        )


def _require_authored_domains(spec: RecurrenceSpec) -> None:
    """Refuse an authored value outside the domain its own column allows.

    ``app.services.recurrence._authoring._author`` writes an authored value
    verbatim into a column whose CHECK mirrors its domain, so an
    out-of-domain value reaches the flush as an unhandled ``IntegrityError``
    naming neither the field nor the value.  Refusing at the door names both.

    **The due day LEFT this function at plan step recurrence:R5-a** (ruling
    **R-R96**), by its column being dropped: a rule's own day is the day its
    rows are due, so there is no second day left to author.

    **Two domains LEFT this function at plan step R7c-b**, and they left by
    their columns ceasing to be authored rather than by the refusal being
    dropped.  ``day_of_month`` and ``month_of_year`` are now ENCODED by the
    write door from the resolved first occurrence (the same relationship
    ``pattern_id`` has had to the cadence since plan step R7b), so no caller
    states a value for a mirror to refuse.  ``ck_recurrence_rules_valid_offset``
    left one step earlier, the same way.  All three CHECKs stay on the table,
    where a restore or a hand edit can still reach them.

    **``starts_on`` JOINED it at plan step R7c-b**, and it is the same kind of
    refusal for the same kind of reason: a value the door writes verbatim into
    a column whose CHECK mirrors this bound.  See
    :func:`_require_authored_start_window`, which states why the window is the
    one it is.

    **``max_per_month`` JOINED it at plan step salary:R15-a**, the same kind
    of refusal for the same kind of reason: the door writes it verbatim into a
    column carrying ``ck_recurrence_stretches_positive_max_per_month``, and a
    ceiling of zero would reach the flush as an ``IntegrityError`` -- or,
    unguarded, be a rule that never fires spelled as a cadence.

    Args:
        spec: The authored recurrence.

    Raises:
        RecurrenceResolutionError: When a STATED per-month ceiling is below
            one, or the first occurrence falls outside the calendar window the
            application reaches.  A ``None`` ceiling states nothing and
            passes.
    """
    _require_authored_start_window(spec)
    ceiling = spec.max_per_month
    if ceiling is not None and ceiling < _MAX_PER_MONTH_MIN:
        raise RecurrenceResolutionError(
            f"recurrence max_per_month must be NULL or at least "
            f"{_MAX_PER_MONTH_MIN}, got {ceiling} for a {spec.unit!r} "
            f"recurrence (user {spec.user_id}).  It is written to a column "
            f"carrying ck_recurrence_stretches_positive_max_per_month, so letting "
            f"it through would raise an unhandled IntegrityError at the "
            f"flush; and a ceiling of zero would be a rule that never fires "
            f"spelled as a cadence, which is the Once shape plan step R2e-3 "
            f"deleted.  No ceiling is NULL."
        )


def _require_authored_start_window(spec: RecurrenceSpec) -> None:
    """Refuse a first occurrence outside the window this application reaches.

    **The bound plan step R7b-4's ``_MAX_START_DATE_YEAR`` used to carry, minus
    its retired rationale.**  That constant was derived from the anchor walk's
    month probes, and R7c-b deleted that walk -- but the hazard it named
    outlived it by a different route.  Measured on the preview endpoint, which
    reads this value straight from ``request.args``::

        GET /templates/preview-recurrence?recurrence_unit=<PERIOD>&starts_on=9999-12-31
        OverflowError: date value out of range
          app/services/pay_calendar/_calendar.py:998 in _projected_after

    Past the saved horizon the calendar PROJECTS the covering paycheck, and
    building its end adds ``cadence_days`` to a start already at
    ``date.max`` -- an exception from outside this package's hierarchy, so the
    endpoint's own handler does not catch it and any signed-in user gets a 500.

    **The window is the one the application already states**, not a new opinion
    invented here: :data:`~app.schemas.validation._helpers.EFFECTIVE_DATE_MIN`
    and ``_MAX`` bound how far its calendar reaches, the two template schemas
    bound ``starts_on`` with them, and
    ``ck_recurrence_stretches_starts_on_range`` mirrors them on the column for a
    writer that never sees a schema.  Stating it HERE as well is what closes
    the door the schema does not stand in front of -- the preview reads query
    args, and its docstring's rule is that every bound lives on the column and
    its mirror in this module rather than a third time on the endpoint.

    Args:
        spec: The authored recurrence.

    Raises:
        RecurrenceResolutionError: The first occurrence lies outside
            ``[EFFECTIVE_DATE_MIN, EFFECTIVE_DATE_MAX]``.
    """
    if _STARTS_ON_MIN <= spec.stated_day <= _STARTS_ON_MAX:
        return
    raise RecurrenceResolutionError(
        f"recurrence starts_on must fall between {_STARTS_ON_MIN} and "
        f"{_STARTS_ON_MAX}, got {spec.stated_day} for a {spec.unit!r} "
        f"recurrence (user {spec.user_id}).  It is written to a column "
        f"carrying ck_recurrence_stretches_starts_on_range, and a date near the "
        f"end of the representable range overflows the pay calendar's forward "
        f"projection -- an OverflowError from outside this package's error "
        f"hierarchy rather than a refusal naming the field."
    )


def _first_occurrence(spec: RecurrenceSpec, calendar: PayCalendar) -> date:
    """Return the date this recurrence FIRST fires on, for any unit.

    **The value ``budget.recurrence_stretches.starts_on`` holds** (ruling
    **R-R16**), and for every unit but the paycheck it is simply what the
    caller authored: a calendar cadence names its own dates, so the first one
    is a fact about the rule rather than about the owner's schedule.  For the
    card's due dates it is the first day the repeat covers, also as authored
    (plan step credit_card:CC-6; the module docstring says why the first due
    date is not stored).

    **The ``PERIOD`` unit is the one that normalises, and that is what removes
    plan ledger row D6's asymmetry rather than restating it.**  Its occurrences
    are PAYDAYS, so an authored date that is not one names an occurrence only
    where it is meant as the day the first is due (:class:`~._spec.DueOn`,
    **ruling#6630**).  The paycheck the rule bills in is the first one that
    has not ENDED before that date -- which is exactly
    :func:`app.services.recurrence._occurrence._period_walk`'s own admission
    test, so this is the first payday of the sequence that walk reads
    (:func:`~app.services.pay_calendar.paydays_from`) rather than a second
    opinion about it.

    **A date below the owner's first RECORDED payday names a paycheck there
    when they have stated a history that reaches it** (ruling#446, step#1084),
    so "every 2 paychecks from 2026-01-20" keeps the paycheck of 01-15.  Below
    every payday the calendar knows it names the first one, however it is
    meant, because there is no earlier paycheck to bill in: the record's first
    for an owner who has stated nothing.

    **What the normalisation does NOT keep is the authored date itself, and
    that is plan ledger row D39** (opened at plan step R7c-c, owned by R5).
    For a loan payment billed by PAYCHECK the authored date is the first
    CONTRACTUAL INSTALLMENT, and what this stores is the payday of the paycheck
    hosting it -- which selects the same paycheck and generates identically,
    but leaves the rule's opening bound up to a pay period BEFORE the loan
    exists, and leaves the installment date unrecoverable from the row.
    Narrow: both live loan payments fire on a day of the month, where the
    branch above returns the authored date untouched.  It is a different fact
    from the asymmetry this function removed, which is why it carries an id of
    its own rather than reopening **D6**.

    The sequence projects past the materialised horizon, so the answer is
    TOTAL: an authored date there has no SAVED paycheck to take a payday from,
    and a ``NOT NULL`` column has no shape for the ``None`` that would leave.
    It is the payday the schedule will hold once it extends.

    Args:
        spec: The authored recurrence.
        calendar: The owner's pay-period schedule.  Read only by the ``PERIOD``
            unit; a calendar-space cadence names its own first date.

    Returns:
        The first occurrence date.

    Raises:
        RecurrenceResolutionError: When the owner's schedule is empty, so a
            pay-period cadence has no paycheck to name.  Registration
            bootstraps a schedule (``registration_service.register_user``), so an empty
            one is a broken invariant rather than a state to paper over.
    """
    if spec.unit is not RecurrenceUnitEnum.PERIOD:
        return spec.stated_day
    first = next(paydays_from(calendar, spec.stated_day), None)
    if first is None:
        raise RecurrenceResolutionError(
            f"user {spec.user_id} has no pay periods, so a pay-period "
            f"recurrence has no first paycheck to name.  Registration "
            f"bootstraps a schedule (registration_service.register_user), so an empty "
            f"schedule here is a broken invariant rather than a state to "
            f"paper over."
        )
    if isinstance(spec.starts_on, DueOn):
        return max(first, spec.stated_day)
    return first


def resolve(spec: RecurrenceSpec, calendar: PayCalendar) -> ResolvedRecurrence:
    """Resolve one repeat alone, as a line of its own terms and no others.

    For a caller asking how something would repeat, or what the write door stores: the bills
    of an item a rule stores are its whole line's (:func:`resolve_line`).

    Args:
        spec: What the caller authored.
        calendar: The owner's pay-period schedule.

    Returns:
        :func:`resolve_line`'s answer for *spec* with nothing before it.

    Raises:
        RecurrenceResolutionError: See :func:`resolve_line`.
    """
    return resolve_line(AuthoredLine(spec), calendar)


def resolve_line(line: AuthoredLine, calendar: PayCalendar) -> ResolvedRecurrence:
    """Resolve an authored line into its two-axis meaning.

    The single producer of that value.  Nothing persists what it returns --
    the columns behind it are authored, and this reads them back as one typed
    value -- so calling it twice for the same ``(line, calendar)`` is the only
    way two readers could disagree, and it is a pure function, so they cannot.

    Args:
        line: What its owner authored: the newest terms with the line's end, and the sets
            kept from before them.
        calendar: The owner's pay-period schedule, which a pay-period cadence's
            first occurrence is normalised against.

    Returns:
        The complete, internally-consistent :class:`ResolvedRecurrence`.

    Raises:
        RecurrenceResolutionError: When *line* and *calendar* name different
            users, when the cadence is not one this application can AUTHOR
            (``interval_n`` not positive, or a ``(unit, placement)`` pair the
            form does not offer -- see
            :func:`~app.services.recurrence._offer.require_authorable_cadence`),
            when ``max_per_month`` or ``starts_on`` is
            outside its column's domain, or when a pay-period cadence is
            resolved against an owner with no pay periods.  All are broken
            invariants: a recurrence read with a fabricated cadence is worse
            than a refused read.  The ``(starts_on, nominal_day)`` and
            ``(unit, max_per_month)`` pairs and the weekday reading are
            refused by :class:`RecurrenceSpec` itself, before this function is
            reached.

            **The cadence refusal ARRIVED at plan step R7c-c**, and it arrived
            because one left.  ``_authoring._author`` called ``encode_cadence``
            before this function, which refused a cadence the closed pattern
            set could not name -- so every caller of the write door, the
            recurrence PREVIEW included, inherited a completeness check.
            Deleting the encoder took it with it, and the preview began listing
            dates for cadences the schema refuses.  Asking it HERE puts it in
            front of every consumer of a resolved value rather than only the
            ones that write.
    """
    return ResolvedRecurrence(
        stretches=(
            *(
                _stretch(terms.spec, calendar, terms.through_place)
                for terms in line.earlier
            ),
            _stretch(line.newest, calendar),
        ),
        # The AUTHORED half only: this function is pure, and deciding whether
        # anything outside the rule stops it means folding a destination's
        # balance.  The composed door
        # (:func:`app.services.recurring_definition.resolved_definition`)
        # replaces this field with the same authored bound beside the derived
        # stop it resolved, so every consumer reads ONE field either way.
        closing=Closing(
            authored=line.newest.end_bound, stops_from=line.newest.end_from_place,
        ),
        # ``books_opened`` and ``card_days`` answer ``None`` for every day and
        # ``envelopes`` is unset:
        # facts about the DEFINITION, its ACCOUNTS and its ROWS, read by the
        # read pass that attaches them (``BalanceContext.resolved_for``), for the
        # reason the closing's derived half is left empty above.
    )


def _stretch(
    spec: RecurrenceSpec, calendar: PayCalendar, through_place: int | None = None,
) -> ResolvedStretch:
    """Resolve one set of terms.

    Args:
        spec: The terms, their first place its ``starts_at_place``.
        calendar: The owner's pay-period schedule.
        through_place: The last place they name, ``None`` for the newest.

    Returns:
        The :class:`~._stretch.ResolvedStretch`.

    Raises:
        RecurrenceResolutionError: See :func:`resolve_line`.
    """
    _require_owner(spec, calendar)
    require_authorable_cadence(
        spec.interval_n, spec.unit, spec.placement,
        f"a {spec.unit!r} recurrence (user {spec.user_id})",
    )
    _require_authored_domains(spec)

    # ONE spelling per rhythm, before anything is derived from the pair
    # (ruling **R-R17**, plan step R7c-c).  Freeing the interval made
    # ``(12, MONTH)`` authorable, and it is ``(1, YEAR)``: same month stride,
    # same day-of-month coordinate, same yearly count.  Canonicalising HERE
    # rather than in the write door alone is what keeps the form's live
    # preview, the Recurring cell and the stored row from wording one rhythm
    # three ways -- the write door writes what this returns, so the ruling's
    # "at the write door" is satisfied by the one call every reader already
    # makes.  It takes no PLACEMENT from plan step R8-a: the guard that needed
    # one existed because a year-scale deferred cadence was unauthorable, and
    # that refusal was a fossil of a derivation R7c-b deleted.
    cadence = canonical_cadence(
        spec.interval_n, spec.unit, spec.max_per_month,
    )

    return ResolvedStretch(
        # VERBATIM: where a set of terms begins is the line's own stored fact
        # (ruling#5685), read back by ``recurrence_spec`` and written by the one write
        # door from this value, so resolving derives nothing from it.
        from_place=spec.starts_at_place,
        through_place=through_place,
        interval_n=cadence.interval_n,
        unit=cadence.unit,
        starts_on=_first_occurrence(spec, calendar),
        placement=spec.placement,
        nominal_day=spec.nominal_day,
        # Off the canonical cadence rather than the spec, for the reason the
        # interval and unit are: one pair of values feeds the walk and the
        # count, and the ceiling is the third of them (plan step salary:R15-a).
        max_per_month=cadence.max_per_month,
        # VERBATIM, canonicalisation included: ``(12, MONTH)`` becomes
        # ``(1, YEAR)`` above and both units have a month coordinate, so a
        # fourth-Thursday rule every 12 months walks 2026-11-26, 2027-11-25,
        # 2028-11-23 under either spelling (plan step recurrence:R8-c).
        weekday_reading=spec.weekday_reading,
    )
