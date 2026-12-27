"""
Shekel Budget App -- The recurrence write door

Every recurrence rule in the application is written here.  Before this module
there were nine places that could write one: six that constructed a rule and
three that mutated one in place (the edit form's update path,
``loan_recurrence_sync._sync_loan_cadence``, and
``pay_period_admin``'s schedule-rebuild re-pointer, itself deleted at plan
step R7b-4), each setting the columns it
happened to care about.

The shape that leaves nothing for a writer to get half-right:

* a caller states what it AUTHORS
  (:class:`~app.services.recurrence.RecurrenceSpec` -- a cadence since plan
  step R7b, never a closed-set pattern id, and never a column);
* :func:`_author` writes that whole spec, and nothing outside this module assigns a
  column of ``budget.recurrence_rules`` or of ``budget.recurrence_stretches``;
* every value derived on write is taken from the same
  :func:`~app.services.recurrence.resolve` call that validates the spec --
  never from the payload, which is what closes defect D1.

**A write starts at a place and leaves every earlier one alone** (step#5218,
**ruling#5374**).  The spec's ``starts_at_place`` is the first occurrence its terms govern;
the terms before it stay stored, so a bill planned under them can be worked out again with
no row to say when it was due.  Until ``budget.recurrence_stretches`` there was one set of
terms a rule, and each write lost the one before.

**A change outside the schedule writes every set it re-dates** (:func:`restate_line`): new
paydays or a card's corrected terms move a bill planned under older terms as they move the
next one, and start no terms of their own.

**Since plan step R7c-c there is ONE representation and this function writes
it.**  The rule states its recurrence in ``interval_n`` / ``unit_id`` /
``placement_id`` / ``shift_id`` / ``starts_on`` / ``nominal_day`` (with
``max_per_month`` since plan step salary:R15-a and ``weekday_reading`` since
plan step recurrence:R8-c), and that is
the whole of its terms apart from the unit's
carried day-of-month flag (``due_day_of_month`` was the other exception until
plan step recurrence:R5-a dropped it, ruling **R-R96**).  The closed set's storage
encoding -- ``pattern_id``,
``day_of_month``, ``month_of_year``, ``start_date``, ``start_period_id``,
``offset_periods``, and ``interval_n``'s encoded value -- was derived here and
is dropped; two representations with one producer became one representation
with no producer to keep honest.

**``interval_n`` says what the cadence says from that step**, which it did not
before: ``encode_cadence`` wrote ``1`` for every pattern whose interval was
baked into its NAME, so a Quarterly rule stored ``(interval_n = 1, unit_id =
month)`` -- MONTHLY at face value, 12 occurrences a year where 4 were owed --
and the read door had to recover the ``3`` through the pattern.  R7c-c's
migration re-points the column on the four live rules that carried the
encoding.

**The stored first occurrence no longer LAGS anything, which is what changed at
this step.**  While ``starts_on`` was derived from the closed-set columns plus
the owner's schedule, a schedule rebuilt with no rule written moved the
derivation and left the column -- so R7c-b re-ran the backfill before switching
the readers.  From here the column is AUTHORED: the form collects it, the loan
sync writes it from the loan's own contract, and neither has an input left to
lag.  The one derivation that remains is the pay-period NORMALISATION, and it
runs on every write.

**A partial change is expressed as a whole one.**  The two in-place writers do
not set a field; they read the rule's authored state back with
:func:`~app.services.recurrence.recurrence_spec` -- the READ door's, in
``_reading`` -- change the one fact they own with ``dataclasses.replace``, and
re-author.  So "the loan's payment day moved" is stated as a new spec, and every
encoded column is re-derived from it in the same call rather than left holding
what a previous cadence implied.

Flask-isolated (plain values in, no ``request`` / ``session`` reads) and it
never commits: writes flush into the caller's transaction, which owns the
boundary.
"""
from app import ref_cache
from app.extensions import db
from app.models.paycheck_line import PaycheckLine
from app.models.recurrence_rule import RecurrenceRule
from app.models.recurrence_stretch import RecurrenceStretch
from app.models.transaction_template import TransactionTemplate
from app.models.transfer_template import TransferTemplate
from app.services.pay_calendar import PayCalendar
from app.services.recurrence._frequency import (
    RecurrenceResolutionError,
    has_day_of_month_coordinate,
)
from app.services.recurrence._bounds import NEVER_ENDS
from app.services.recurrence._resolution import resolve
from app.services.recurrence._stored import kept_terms
from app.services.recurrence._stretch import ResolvedStretch, terms_in_force
from app.services.recurrence._spec import AuthoredLine, RecurrenceSpec
from app.services.recurrence._window import ends_before_its_first
from app.services.template_amount_service import FIRST_SERIES


class EmptyAuthoredWindowError(RecurrenceResolutionError):
    """The spec's date stop precedes the first occurrence of all, as the write door stores it.

    **The one refusal that lives at the WRITE door rather than in ``resolve``**
    (plan step R7d-g), and where it lives is the point.  ``_author`` stores
    ``resolve(spec).starts_on`` -- the NORMALISED first occurrence, which for a
    paycheck-space cadence is the payday of the paycheck that hosts the
    authored date, lifted to the owner's FIRST payday when the authored date
    precedes every paycheck -- beside the RAW closing bound the spec states.
    Both authoring doors grade the stop against the AUTHORED start, so an
    every-paycheck rule authored entirely before the schedule opens passes
    them (``2025-06-01`` to ``2025-12-01`` on a schedule opening ``2026-01-02``)
    and would reach the table as ``[2026-01-02, 2025-12-01]``: the inverted
    pair, a schedule that never happens.  Refusing HERE, off the value that would be
    stored, is one comparison at the one writer, and the doors translate this into their
    own sentence (``end_bound_before_start_message``, worded off the same two dates).  No
    CHECK stands behind it since step#5218: the end is the line's and the start is its first
    terms', which are two tables.

    **Of a line whose current dates begin at its first place** (step#5216's
    task#6411, :func:`~._window.ends_before_its_first`): one whose dates have moved
    may stop before the day they begin, and keeps the bills before.

    NOT in ``resolve``, deliberately: readers resolve stored rules on every
    pass, and a stored pair this door admitted can re-normalise past its
    stop after a pay-schedule rebuild moves the opening payday (plan ledger
    row **D39**'s shape) -- an EMPTY window the walk answers with zero
    occurrences, which a refusal on read would turn into a 500 on every
    surface.  A write is where a user can be told; a read is not.

    Attributes:
        starts_on: The first occurrence the row would have stored.
        end_date: The stop the spec states, which precedes it.
    """

    def __init__(self, *, starts_on, end_date):
        self.starts_on = starts_on
        self.end_date = end_date
        super().__init__(
            f"recurrence stops on {end_date} before its first occurrence "
            f"{starts_on}, so it would never happen"
        )


#: What a recurrence rule may belong to: the two recurring-definition kinds
#: and, since plan step salary:R15-b (ruling **R-SAL32**), a payroll
#: deduction -- the three arms of ``budget.recurrence_rules``' owning arc.
#: Named rather than spelled inline because :func:`author_rule` is the one
#: door that binds an owner; the third kind was exactly the edit this comment
#: promised: one line here plus the column and the arm it needs.
RecurrenceOwner = TransactionTemplate | TransferTemplate | PaycheckLine


def _terms_from(rule: RecurrenceRule, resolved: ResolvedStretch) -> RecurrenceStretch:
    """Return the stretch of *rule* that will hold *resolved*'s terms, written.

    The one *rule* has at that place already, or a new one.  Changed in place where there is
    one, because the session writes a new row before it deletes an old one, and two at one
    place are refused (``uq_recurrence_stretches_rule_id_from_place``).

    Args:
        rule: The rule as it stands, before the write.
        resolved: What its occurrences from ``resolved.from_place`` on will mean.

    Returns:
        The :class:`~app.models.recurrence_stretch.RecurrenceStretch`, every column of it set
        but how far it goes (:func:`_hold`), and not yet *rule*'s own where it is new.  Its
        prices are the ones *rule*'s next occurrences read already; a change of how often
        opens others afterwards (:func:`read_prices_from`).
    """
    prices = rule.newest.series_number if rule.stretches else FIRST_SERIES
    terms = next(
        (
            stretch for stretch in rule.stretches
            if stretch.from_place == resolved.from_place
        ),
        None,
    )
    if terms is None:
        terms = RecurrenceStretch()
    terms.series_number = prices
    _write_terms(terms, resolved)
    return terms


def _write_terms(terms: RecurrenceStretch, resolved: ResolvedStretch) -> None:
    """Write *resolved* onto *terms*: every column but the prices they read and how far they go.

    Args:
        terms: The stored set, new or existing.
        resolved: What it is to mean, from the place it is to start at.
    """
    terms.from_place = resolved.from_place
    terms.interval_n = resolved.interval_n
    terms.unit_id = ref_cache.recurrence_unit_id(resolved.unit)
    # The unit's flag, carried so the row's CHECKs can read it
    # (step#2302, ruling#2748): off the same resolved unit, because
    # ``fk_recurrence_stretches_unit_day_of_month`` refuses a pair that disagrees.
    terms.unit_has_day_of_month = has_day_of_month_coordinate(resolved.unit)
    terms.placement_id = ref_cache.period_placement_id(resolved.placement)
    terms.shift_id = ref_cache.business_day_shift_id(resolved.shift)
    # ``resolved``'s rather than the spec's: a caller may author any date for a
    # paycheck-space cadence and ``resolve`` answers the payday of the paycheck that hosts
    # it, so what reaches the column is always a real occurrence (ruling **R-R16**).
    terms.starts_on = resolved.starts_on
    terms.nominal_day = resolved.nominal_day
    # How ``starts_on`` is read (plan step recurrence:R8-c): the member's
    # value, the literal ``ck_recurrence_stretches_weekday_reading`` names, and
    # ``None`` for terms read by their day of the month.
    terms.weekday_reading = (
        None if resolved.weekday_reading is None
        else resolved.weekday_reading.value
    )
    # The cadence's third value (plan step salary:R15-a, ruling R-SAL29).
    terms.max_per_month = resolved.max_per_month


def _author(
    rule: RecurrenceRule, spec: RecurrenceSpec, calendar: PayCalendar,
) -> None:
    """Write *spec* onto *rule*: its terms from the place it starts at, and when it ends.

    **The terms before that place stay as they are, and every one from it on is replaced**
    (step#5218, ruling#5374).  Rent on the 25th from Jan 25 whose third is re-dated to
    Mar 10 keeps the 25th for its first two.  An edit that starts at the newest terms' own
    place writes over those alone.  Which are kept, and how far, is
    :func:`~._stored.kept_terms`' answer, the one every preview of this write shows; the
    last place of one is stored only where the next set's first does not say it.  A spec
    that goes on over a break is a set of terms for each run of its places
    (:class:`~._spec.LineBreak`), as every reader of it has it.

    **Resolved BEFORE the write, and ONE call does every job.**  A recurrence
    that cannot be resolved must not reach the table, and ``resolve`` is where
    every such refusal already lives -- an owner mismatch, a non-positive
    interval, a due day outside its column's domain, a first occurrence outside
    the calendar this application reaches, a pay-period cadence against an empty
    schedule.  Re-checking those here would be a second copy of one judgement.
    Taking the normalised date, the canonical cadence and the nominal day from
    that one result rather than deriving each again is the other half: several
    calls could not disagree today, but they would be several producers of one
    value.

    **A day-less LOAN PAYMENT is the one value still measured against the
    schedule**, and it is narrow.  Its date is the loan's first contractual
    installment; when the rule bills by PAYCHECK rather than on a day of the
    month, the stored value is the payday of the paycheck that installment falls
    in, so a schedule rebuilt under it moves what the column would be re-derived
    as -- and the installment date is not recoverable from the row, which can
    put the rule's opening bound up to a pay period before the loan exists.
    Both of the developer's live loan payments fire on a day of the month,
    where the installment IS the occurrence and the value is contract-derived.
    Plan ledger row **D39** tracks the day-less shape.

    **The owner is NOT written here, since plan step R-F6**: a rule's owner is the
    definition holding it, and ``RecurrenceRule.user_id`` reads through to that
    definition's.  ``spec.user_id`` states which owner the caller BELIEVES it is authoring
    for, and its whole job is the pairing check in ``resolve`` -- a spec resolved against
    somebody else's pay calendar produces a plausible wrong date rather than an error.

    Args:
        rule: The rule to write, new or existing.
        spec: Its complete authored state.
        calendar: The owner's pay-period schedule.

    Raises:
        RecurrenceResolutionError: When *spec* cannot be resolved against
            *calendar* -- see :func:`~app.services.recurrence.resolve`.
        EmptyAuthoredWindowError: The stop *spec* states precedes the line's
            first occurrence, which this call would store (a subclass of the
            above, so a caller catching the base catches it too).  Nothing is
            written.
    """
    stated = resolve(spec, calendar).stretches
    first = stated[0]
    # The pair this call would STORE, graded before the first assignment
    # below so a refusal leaves the row exactly as it was: see
    # :class:`EmptyAuthoredWindowError` for why this is the one comparison and
    # why it is here and not in ``resolve``.
    stop = spec.end_bound.columns().end_date
    if ends_before_its_first(
        stop, starts_on=first.starts_on, starts_at_place=first.from_place,
    ):
        raise EmptyAuthoredWindowError(starts_on=first.starts_on, end_date=stop)

    kept = kept_terms(rule, spec)
    _hold(
        rule,
        [
            *(terms for terms, _ in kept),
            *[_terms_from(rule, resolved) for resolved in stated],
        ],
        [
            *(through_place for _, through_place in kept),
            *(resolved.through_place for resolved in stated[:-1]),
        ],
    )
    _write_end(rule, spec)


def _hold(
    rule: RecurrenceRule, stretches: list[RecurrenceStretch], last_places: list[int],
) -> None:
    """Make *stretches* the whole of *rule*'s terms, and say how far each of them goes.

    Args:
        rule: The rule.
        stretches: Its sets of terms, written, in the order of the places they govern.  One
            it holds that is not among them is deleted.
        last_places: The last place of each but the newest, which runs on: only the line's
            end stops it.  Stored only where the next set's first does not say it.
    """
    rule.stretches = stretches
    for terms, following, last_place in zip(
        stretches[:-1], stretches[1:], last_places, strict=True,
    ):
        terms.until_place = (
            None if last_place == following.from_place - 1 else last_place
        )
    stretches[-1].until_place = None


def _write_end(rule: RecurrenceRule, spec: RecurrenceSpec) -> None:
    """Write when *rule*'s line stops, which *spec* states."""
    # The closing bound is ONE authored value and TWO columns under an
    # exclusive arc (``ck_recurrence_rules_single_end_bound``), so it is split
    # here and rejoined at the read door -- the only two places the pair is
    # ever seen apart.  Assigning them from one ``columns()`` call rather than
    # from two accessors is what makes "never both" a property of this line
    # rather than of the value's two readers agreeing (plan step R7b-3).
    end_columns = spec.end_bound.columns()
    rule.end_date = end_columns.end_date
    rule.max_occurrences = end_columns.max_occurrences
    # The first place that end may stop, stored with an end and with nothing else
    # (``ck_recurrence_rules_end_from_place_with_an_end``).
    rule.end_from_place = None if spec.end_bound == NEVER_ENDS else spec.end_from_place


def read_prices_from(rule: RecurrenceRule, series_number: int) -> None:
    """Have *rule*'s newest terms read their prices from the series *series_number*.

    For the one act that opens a series, a line that begins
    (:func:`app.services.line_start.begin_the_line`): a price belongs to one way of
    repeating (**ruling#4960**), and the series is opened once the rule is written, from
    what the definition is then.

    Args:
        rule: The rule, its new terms written.
        series_number: The number its occurrences from those terms on read.
    """
    rule.newest.series_number = series_number


def build_transient_rule(
    spec: RecurrenceSpec, calendar: PayCalendar,
) -> RecurrenceRule:
    """Build a resolved rule on an UNSAVED owner, adding neither to the session.

    For the read-only caller that needs a real rule OBJECT -- one carrying the
    columns a saved rule would -- without writing a row.

    **Its production caller left at plan step R-F6 and its remaining callers
    are all tests.**  The recurrence PREVIEW was the production one and no
    longer builds a row at all: it resolves the submitted spec directly, which
    is the spec-to-row-to-spec round-trip that step removed.  What still needs
    a rule OBJECT is the frozen baseline oracle
    (``tests/oracles/recurrence_baseline``), because
    ``recurrence.compute_due_date`` takes one, plus the test helpers
    and route-helper cases that hand a resolved rule to a producer without
    persisting it.  Plan step **R5-b** re-examines this entry point with
    ``compute_due_date``'s last caller rather than removing it ahead of it.

    **It BUILDS the owner rather than taking one, and an adversarial review of
    this step is why.**  A rule belongs to exactly one definition -- the schema
    says so for a ROW (``ck_recurrence_rules_one_owner``) and this says so for
    an OBJECT, so :attr:`RecurrenceRule.user_id`, which reads through to the
    owner, has an answer for every rule the application constructs.  The first
    shape took the owner as an ARGUMENT, and that was measured writing a row:
    handed an already-flushed template, ``owner.recurrence_rule = rule`` puts
    the "transient" rule inside the ``save-update`` cascade and the next flush
    INSERTs it -- something the pre-R-F6 version could not do under any
    argument.  Constructing the owner here is what makes "adds nothing to the
    session" a property of the function rather than of its callers: the
    template is created unsaved, referenced by nothing else, and discarded with
    the rule.

    The TRANSACTION arm is used because a transient rule's arm is read by
    nothing -- ``user_id`` is the only thing anyone asks an unsaved rule, and
    both arms answer it identically.  A caller that needed a specific kind
    would need a saved one.

    Args:
        spec: What to author.  Its ``user_id`` is the owner the built
            definition names, and therefore what ``rule.user_id`` reports.
        calendar: The owner's pay-period schedule.

    Returns:
        The unsaved, fully authored :class:`RecurrenceRule`.

    Raises:
        RecurrenceResolutionError: When the spec cannot be resolved -- see
            :func:`~app.services.recurrence.resolve`.
    """
    rule = RecurrenceRule()
    _author(rule, spec, calendar)
    TransactionTemplate(user_id=spec.user_id).recurrence_rule = rule
    return rule


def author_rule(
    spec: RecurrenceSpec, calendar: PayCalendar, owner: RecurrenceOwner,
) -> RecurrenceRule:
    """Create a recurrence rule ON its definition, and flush it.

    **The owner is an ARGUMENT since plan step R-F6, and that is the whole of
    what changed.**  A rule used to be authored free-standing and flushed for
    its id, which the caller then wrote onto the definition's
    ``recurrence_rule_id`` -- so the link was the CALLER'S job, and a caller
    that forgot it (or a route that deleted the definition afterwards) left a
    rule belonging to nothing.  Finding **F-6** is three such rows.  The link
    is made here now, and the schema refuses a rule without one
    (``ck_recurrence_rules_one_owner``), so there is no order of operations
    left for a caller to get wrong.

    Assigned through ``owner.recurrence_rule`` rather than by picking the arc's
    arm here: both definition kinds spell the relationship that way, so this
    stays kind-agnostic and SQLAlchemy writes whichever FK column the owner's
    own mapper names.  Same reason
    :func:`app.services.template_amount_service.set_amount` takes the template
    rather than a column for the other satellite of these two parents.

    **The OWNER decides whose rule this is, and the spec's own ``user_id`` is
    CHECKED against it rather than overwritten.**  Overwriting was the first
    shape and it was measured wrong the same day, by
    ``TestTheAuthoredSurfaceIsWholeAndClosed::test_every_spec_field_reaches_the_row``
    (``tests/test_services/test_recurrence_authoring/test_the_authored_surface.py``):
    a field a caller may state and the door silently discards is a field that
    lies about what it does, which is exactly the property that census exists
    to refuse.  So the pairing is stated in three places and all three must
    agree -- the spec, the calendar and the definition -- and the two
    comparisons that close the triangle are this one and ``resolve``'s own
    ``_require_owner_match``.

    It is not a fence standing in for a constraint, which is what plan step
    R-F6 removes elsewhere: no schema can hold it.  The rule's owner IS the
    definition (``ck_recurrence_rules_one_owner`` makes that structural), and
    what this refuses is the caller having RESOLVED the cadence against a
    different owner's paydays -- a fact about a computation that has already
    happened by the time any row exists.

    Still flushed, and now for a different reason: not to hand the caller an
    id, but so that a spec the database refuses -- a cadence past a CHECK, a
    definition that already carries a rule -- surfaces inside the caller's own
    request rather than at an unrelated commit later.

    Args:
        spec: What to author.  Its ``user_id`` must name *owner*'s owner.
        calendar: The owner's pay-period schedule.  Refused by ``resolve`` when
            it is not the OWNER'S -- a pay-period cadence's first occurrence
            and its phase are both measured against it, so the mismatched pair
            would produce a plausible wrong date rather than an error.
        owner: The ``TransactionTemplate``, ``TransferTemplate`` or (since
            plan step salary:R15-b) ``PaycheckLine`` this rule belongs
            to.  Mutated: its ``recurrence_rule`` is set to the new rule.  It
            need not be flushed -- SQLAlchemy orders the parent's INSERT
            before the rule's.

    Returns:
        The flushed :class:`RecurrenceRule`.

    Raises:
        RecurrenceResolutionError: When *spec* names a different owner than
            *owner* does, or when it cannot be resolved against *owner*'s
            schedule -- see :func:`~app.services.recurrence.resolve`.
    """
    if spec.user_id != owner.user_id:
        raise RecurrenceResolutionError(
            f"a recurrence authored for user {spec.user_id} cannot be written "
            f"onto a definition owned by user {owner.user_id}.  The rule would "
            f"belong to the definition's owner while its first occurrence and "
            f"phase were resolved against the other's paydays, which is a "
            f"plausible wrong date rather than an error."
        )
    rule = RecurrenceRule()
    _author(rule, spec, calendar)
    owner.recurrence_rule = rule
    db.session.add(rule)
    db.session.flush()
    return rule


def reauthor_rule(
    rule: RecurrenceRule, spec: RecurrenceSpec, calendar: PayCalendar,
) -> None:
    """Replace an existing rule's entire authored state, in place.

    The rule keeps its primary key and its owning arc -- and therefore every
    generated row's lineage -- while its terms from the place *spec* starts at are
    re-derived from it; the terms before that place stay (:func:`_author`).  It cannot
    change owner: the arc is not part of the authored state
    and nothing in a spec names a definition.

    Args:
        rule: The rule to re-author.
        spec: Its complete new authored state.
        calendar: The owner's pay-period schedule.

    Raises:
        RecurrenceResolutionError: When the spec cannot be resolved -- see
            :func:`~app.services.recurrence.resolve`.
    """
    _author(rule, spec, calendar)


def restate_line(
    rule: RecurrenceRule, line: AuthoredLine, calendar: PayCalendar,
) -> None:
    """Write *line*, which is *rule*'s own said another way, over the whole of its terms.

    **For what re-dates a schedule from outside it**: new paydays
    (:mod:`app.services.pay_period_lines`), a card's corrected terms
    (:mod:`app.services.card_payment_lines`) and a payment moved off its card
    (:mod:`app.services.card_line_left`).  Each set is written over the one that governs
    its first place, and one *line* no longer has, every paycheck of it removed, is deleted.
    **One set said as two keeps the first where it is and adds the other**, for the same
    places and at the same prices: no bill's amount is about how its day is worked out.

    Args:
        rule: The rule.
        line: Its line (:func:`~._stored.authored_line`) with its terms restated, and
            its end, moved.  No set starts before a place an older one governs.
        calendar: The owner's pay-period schedule.

    Raises:
        RecurrenceResolutionError: When a spec cannot be resolved -- see
            :func:`~app.services.recurrence.resolve`.
    """
    stored = sorted(rule.stretches, key=lambda stretch: stretch.from_place)
    # Every answer first: writing a set's first place changes which governs one.
    answers = [
        (terms_in_force(stored, spec.starts_at_place), resolve(spec, calendar).newest)
        for spec in line.specs
    ]
    written: list[RecurrenceStretch] = []
    for governs, resolved in answers:
        terms = (
            governs if governs not in written
            else RecurrenceStretch(series_number=governs.series_number)
        )
        _write_terms(terms, resolved)
        written.append(terms)
    _hold(rule, written, [terms.through_place for terms in line.earlier])
    _write_end(rule, line.newest)
