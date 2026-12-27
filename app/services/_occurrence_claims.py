"""
Shekel Budget App -- What a recurring definition's rows already CLAIM.

**The one rule for which occurrences of a definition still need a row, and the
one query that reads it**, for every reader there is: both recurrence engines'
generate loops and their maintain pass's create arm, the engine's read-only
predictor that carry-forward routes on (``rows_to_generate_in_period``), and the
balance seam's definition walk, which estimates the rows generation has not
written (``balance_at._definition_walk``).  Four pieces:

  - :func:`answer_key` and :func:`occurrence_keys`, the one statement of which
    key a row holds and which of them answer an occurrence (:class:`AnswersBy`:
    its place in its schedule's line, or with no date its paycheck, step#5216),
    which the maintain pass's question of which rows the rule still names reads
    too;
  - :class:`OccurrenceClaims`, the one statement of what a row claims;
  - :func:`rows_claiming_each`, the one query that reads the rows claiming
    MANY definitions' occurrences at once, and :func:`rows_claiming`, its
    batch of one;
  - :func:`occurrences_to_write_each`, the generate DECISION over many
    definitions, and :func:`occurrences_to_write`, its batch of one.

**Why a module of its own** (plan step ``balance`` step#4524): these lived in
``_recurrence_common``, which stood at pylint's 1,000-line ceiling when this
step added the batch form, and they are the one part of it every reader shares
-- the regenerate pass's own decision
(``_recurrence_maintain.classify_maintain_work``, split from
``_recurrence_common`` at plan step credit_card:CC-6 for the same ceiling)
reads its claims from here.  Moved, not changed: the rule, and the query's
meaning for one definition, are what they were.

**Why the batch form** (step#4524, ruling#4626 and ruling#4623).  Past the
owner's last saved paycheck a balance read estimates every recurring definition
the owner has, and asking each definition's claims in a statement of its own
made a page's cost grow with the owner's budget: measured 2026-12-15 on a
production copy (task#4271), 39 of the 58 statements the savings Horizon added
were this query, one per definition.  The batch asks them all in one statement
per table, and every definition's answer is read through the same
:class:`OccurrenceClaims` the one-definition form reads, so a prediction and a
write cannot be given two different rules.

Services-boundary discipline (``CLAUDE.md``): no Flask symbol, no writes.
"""

from decimal import Decimal
from enum import Enum
from typing import NamedTuple

from sqlalchemy import (
    Integer,
    and_,
    any_,
    func,
    literal,
    or_,
    select,
    tuple_,
)
from sqlalchemy.dialects.postgresql import ARRAY

from app.extensions import db


class AnswersBy(Enum):
    """Which of three keys a row holds (step#5216).

    Two of them answer an occurrence, and one says the row answers none:

    * ``PLACE`` -- a row with a place in its schedule's line answers that place
      (ruling#5682, ``idx_transactions_template_scenario_place``), whatever date
      it falls due on, so a change of when the bills fall due re-dates the line
      and an occurrence keeps the row the owner paid, deleted or re-priced;
    * ``DATE`` -- a dated row with no place is off every schedule and blocks no
      write: a one-off's row, a cleared schedule's, or one a change of rhythm
      left out.  Its date is what it is known by (rulings **R-BAL25**,
      **R-BAL94**), and a line that begins later takes it in by that date
      (:func:`app.services.line_start.begin_the_line`, task#6406), once, by
      writing the place onto it;
    * ``PAYCHECK`` -- a row with no date answers no occurrence and holds its
      paycheck whole (finding **REC-516**, ``..._undated``).

    So a rule whose dates did not change names the same rows by place it named
    by date, and the migration that gave each row its place moved no figure.
    """

    PLACE = "place"
    DATE = "date"
    PAYCHECK = "paycheck"


def answer_key(row) -> "tuple[AnswersBy, object]":
    """Return the key *row* holds (:class:`AnswersBy`).

    **The one statement of it**, read by the claims (:class:`OccurrenceClaims`) and by
    the maintain pass's question of which rows the rule still names
    (``recurrence_engine._pass._named_by``), so what blocks a write and what keeps a
    row are asked of the same key.  Carry-forward tells one paycheck's rows apart by
    it (``carry_forward_service._context``).

    Args:
        row: A Transaction or Transfer of a recurring definition, in any state.

    Returns:
        ``(AnswersBy.PLACE, its place)`` when it holds one, else
        ``(AnswersBy.DATE, its occurs_on)`` when it is dated, else
        ``(AnswersBy.PAYCHECK, its pay_period_id)``.
    """
    if row.place_in_line is not None:
        return (AnswersBy.PLACE, row.place_in_line)
    if row.occurs_on is not None:
        return (AnswersBy.DATE, row.occurs_on)
    return (AnswersBy.PAYCHECK, row.pay_period_id)


def occurrence_keys(placement) -> "tuple[tuple[AnswersBy, object], ...]":
    """Return every key a row answering *placement* could hold.

    Its place, and the paycheck it is placed in where that paycheck is saved: a row
    holding either answers it (:func:`answer_key`).  **Never its date**: a dated row
    with no place is off the schedule, though a later re-dating puts an occurrence on
    its day, and the two are two bills (task#6406).  A projected paycheck (no
    ``period_id``) and a date the saved schedule cannot place (no ``period``) hold no
    saved row, so they name no paycheck key.

    Args:
        placement: A ``recurrence_engine.PlannedOccurrence`` or a
            ``recurrence.OccurrencePlacement`` -- duck-typed on ``.place_in_line``
            and ``.period``, because importing either type here would close a cycle
            (the ``recurrence_engine`` package that defines the first imports this
            module).

    Returns:
        The keys, place first.
    """
    keys = ((AnswersBy.PLACE, placement.place_in_line),)
    if placement.period is None or placement.period.period_id is None:
        return keys
    return (*keys, (AnswersBy.PAYCHECK, placement.period.period_id))


def plans_nothing(row) -> bool:
    """Whether *row* only holds money carried into it, and plans none of its own.

    It is a repeating item's, answers no occurrence and states `$0.00` as its own
    amount: the row ``carry_forward_service`` makes for an envelope's money left over to
    wait on (step#6530's Decisions).  So it stands in for no row of its definition's
    rule, and the definition has no price to give it.

    **A one-time item's row is never one.**  It answers no occurrence whenever nobody
    gave it a day (step#6536), and it is the item's own row in its paycheck, whatever it
    states: an envelope placed at `$0.00` to take money left over is that paycheck's
    envelope.

    Args:
        row: The Transaction or Transfer.

    Returns:
        ``True`` when all three hold.
    """
    return (
        row.occurs_on is None
        and row.recurs
        and row.amount_ownership.figure == Decimal("0")
    )


class OccurrenceClaims(NamedTuple):
    """WHICH of a template's occurrences its existing rows already answer.

    **The one statement of what blocks a write, for every reader**, and the
    whole of plan step **R17**'s second leaf.  The generate decision
    (:func:`occurrences_to_write_each`: both engines' generate loops, the
    engine's read-only predictor and the balance seam's definition walk) and
    the maintain pass's create arm ask the identical question -- "is this
    occurrence already answered?" -- and until this type the engines each asked
    a DIFFERENT one, about the pay PERIOD.  That is ledger row **D57**: a
    generated row the owner moves to a neighbouring paycheck vacates the period
    its occurrence names, so the next whole-schedule pass writes a second row
    for an occurrence that is already answered.  Measured on a production clone
    (2026-08-28): 8 rows, ``$1,482.93``, six of them duplicating a due date a
    ``Paid`` row already covered.

    **Each row claims by the key it holds** (:class:`AnswersBy`, step#5216): a
    row with a place claims its place, a row with no date its PAY PERIOD, and a
    dated row with no place claims nothing.  The second is not a fallback or a fence
    -- it is the honest reading of a column whose NULL means "this row answers
    no occurrence" (see ``Transaction.occurs_on``).  Such a row cannot be
    compared against an occurrence at all, so the only claim it can make is
    the pre-R17 one: it holds the paycheck it sits in.  A one-time item given no
    date writes one (step#6536), and its row takes the day it shows once the item
    repeats (``one_off.state_the_days_shown``), so that it claims a place and not
    a paycheck.  The backfill deliberately left NULL every row no occurrence
    claims.

    **One such row claims nothing: the one that states** `$0.00` **of its own**
    (:func:`plans_nothing`, step#6530's Decision).  Read as holding the
    paycheck, it lost the bill beside it: with `$47.90` waiting beside a
    `$100.00` bill, moving the bill from the 5th to the 8th took the old row out
    and refused the new one.

    **Letting a NULL row claim NOTHING was measured, and it moves money.**  The
    unarchive door restores a template's soft-deleted rows and then generates.
    On the developer's own archived ``Emergency Fund`` transfer template (51
    soft-deleted rows, all NULL because the backfill does not walk archived
    templates), a NULL-claims-nothing rule creates **52 rows / ``$26,000``**
    where today's period rule creates 11 / ``$5,500`` -- 41 phantom transfers
    worth ``$20,500``, every one of them beside a row the archive had hidden.
    Claiming the period creates exactly the 11, which is today's answer.

    Attributes:
        keys: The :func:`answer_key` of every row read that plans money of its
            own, each an ``(AnswersBy, value)`` pair.
    """

    keys: frozenset

    @classmethod
    def over(cls, rows) -> "OccurrenceClaims":
        """Read what *rows* claim, in one pass over them.

        Args:
            rows: The (Transaction|Transfer) rows to read.  EVERY state counts
                -- immutable, overridden and hidden alike -- which is the
                long-standing rule ``_recurrence_maintain.owner_hold_on`` states
                for the maintain pass and which this predicate has always
                applied on the generate path: a row an archive hid comes back,
                and a row its owner overrode stays, so neither may be written
                beside.  A month its owner deleted has no row: the walk leaves
                it out (:mod:`app.services.deleted_occurrences`).

        Returns:
            The claims those rows make.
        """
        return cls(keys=frozenset(
            answer_key(row) for row in rows if not plans_nothing(row)
        ))

    def blocks(self, placement) -> bool:
        """Return True when *placement* is already answered and must be skipped.

        Args:
            placement: A ``recurrence_engine.PlannedOccurrence`` or a
                ``recurrence.OccurrencePlacement`` (:func:`occurrence_keys`).

        Returns:
            True when some existing row holds its place, or plans money in its
            paycheck without answering any occurrence.
        """
        return not self.keys.isdisjoint(occurrence_keys(placement))


class ClaimAsk(NamedTuple):
    """One definition's claims question: its rows, and the occurrences asked about.

    Attributes:
        selector: The definition's
            :class:`~app.services._recurrence_common.TemplateRowSelector` --
            which table its rows are in, its template, and the scenario they
            must match.
        placements: The occurrences asked about -- ``PlannedOccurrence`` or
            ``OccurrencePlacement`` values, duck-typed on ``.place_in_line``
            and ``.period.period_id`` (:func:`occurrence_keys`), one per
            occurrence, whose ``period`` may repeat.
    """

    selector: object
    placements: tuple


def rows_claiming_each(asks: "list[ClaimAsk]") -> "list[list]":
    """Read what already answers each ask's occurrences, in ONE query per table.

    **The generate path's whole read, for every definition a caller asks about
    at once** (step#4524, ruling#4623).  It replaced the generate path's
    two period-scoped fetches at plan step **R17**'s second leaf, and the change
    was not a reshaping of the same fetch: those selected on the PLAN's pay
    periods, and the row that answers an occurrence is not necessarily in the
    period the plan names for it.  That is ledger row **D57** in one sentence --
    the owner MOVES a generated row to a neighbouring paycheck, so the row that
    already answers the occurrence sits in a period this pass may never look
    at.  Measured on the developer's own data (2026-08-28): row 2447 answers
    ``2026-04-21`` and sits in period 3, while the plan names period 2 for that
    occurrence.  A period-scoped fetch cannot see it, so no predicate built on
    top of one could have closed D57 however it was keyed.

    **The query IS the claim rule** (:class:`OccurrenceClaims`), rather than a
    wider fetch the caller then filters, and it stays exact for many
    definitions: a row counts for its OWN definition when the key it holds
    (:class:`AnswersBy`) is one of that definition's occurrences' -- its place,
    or with no date one of the paychecks that definition would write into.  So
    each pair names a definition beside its own place or paycheck --
    ``(template, place_in_line)`` and ``(template, pay_period_id)`` -- and a row
    is never returned for a key only ANOTHER definition names.  A dated row with
    no place is never returned: it claims nothing.

    **It names the asked definitions alone as well** (``template = ANY(<their
    ids>)``, task#4802), because neither arm's row comparison states the
    template column by itself, and the planner reaches a table's template
    index only through a condition that does.  Without it the read took every
    row of the owner's scenario (EXPLAIN, 2026-12-18: ``Index Cond`` on
    ``scenario_id`` alone), where the one-definition read it replaced had used
    ``idx_transactions_template``.  With it a transaction read is bounded by
    that index, which is what the carry-forward hot path needs:
    ``rows_to_generate_in_period`` runs once per envelope row being rolled
    forward, and a read growing with the owner's whole schedule would pay that
    at every one of those calls.  The transfer table holds no index on its
    template column alone, so a transfer's read scans the scenario's
    transfers, as its one-definition read always did (card step#4821).

    **The pairs travel as two ARRAY parameters, zipped by ``unnest``**
    (ruling#4623).  A list of pairs binds two parameters a pair, and PostgreSQL
    takes at most 65,535 in one statement: a read pass estimating every
    definition the owner has out to the Horizon's last year names tens of
    thousands of occurrences, so that list fails at about 32,767 of them.  Two
    arrays are two parameters however many pairs they hold, and the asked
    definitions' ids are one more.  Two arms are four arrays and one list of
    ids, five parameters.

    A pay period id is ``None`` on a PROJECTED paycheck, which holds no saved
    row, so no undated row can hold one: such a placement adds no undated pair,
    as ``IN (NULL)`` matched nothing before the batch.

    Args:
        asks: One :class:`ClaimAsk` per definition, each definition at most
            once -- the rows of one definition cannot be told apart by which
            of two asks named the date, so a second ask for it would be handed
            the first's rows too.  Asks of either table and any scenario may
            be mixed; each table and scenario is one statement.

    Returns:
        One list per ask, in the order given: every row that claims one of that
        ask's occurrences, and an undated one that plans nothing, which claims
        none -- to be read through :meth:`OccurrenceClaims.over`,
        which is the one statement of what a claim IS.  **Rows rather than the
        claims themselves**, because the maintain pass subtracts what it is
        about to retire before reading them, and subtracting a claim is not
        well defined where two rows could make the same one.  Since finding
        **REC-516** that subtraction removes nothing -- an undated row is
        retained rather than retired, so the two sets are disjoint -- and the
        return type is now shaped by the forward guard rather than by a live
        need; ``_recurrence_maintain.classify_maintain_work`` states why the
        guard is kept.  An ask with no placements is answered ``[]``, and a
        table and scenario none of whose asks names an occurrence issues no
        statement.

    Raises:
        ValueError: When two asks name one definition.
    """
    groups: "dict[tuple, list[ClaimAsk]]" = {}
    for ask in asks:
        selector = ask.selector
        groups.setdefault(
            (selector.model, selector.template_fk_col.key, selector.scenario_id),
            [],
        ).append(ask)
    found: "dict[tuple, list]" = {}
    for (model, fk_key, scenario_id), group in groups.items():
        found.update(_rows_claiming_one_table(model, fk_key, scenario_id, group))
    return [
        found.get(_definition_key(ask.selector), [])
        for ask in asks
    ]


def _definition_key(selector) -> tuple:
    """Return the key one definition's rows are filed under in a batch.

    Args:
        selector: The definition's ``TemplateRowSelector``.

    Returns:
        ``(its table's class, its template id, its scenario id)``: an id is
        unique within one table only.
    """
    return (selector.model, selector.template.id, selector.scenario_id)


def _rows_claiming_one_table(model, fk_key, scenario_id, group) -> "dict[tuple, list]":
    """Read the rows of one table and scenario that claim *group*'s occurrences.

    Args:
        model: The mapped class every ask in *group* reads.
        fk_key: That class's template foreign-key attribute name.
        scenario_id: The scenario every row must match.
        group: The :class:`ClaimAsk` values naming that table and scenario.

    Returns:
        ``{definition key: rows}`` for each definition at least one row
        claims (:func:`_definition_key`); ``{}``, with no statement, when no
        ask in *group* names an occurrence.

    Raises:
        ValueError: When two asks in *group* name one definition.
    """
    pairs = _pairs_by_key(model, group)
    placed = pairs[AnswersBy.PLACE]
    if not placed:
        return {}
    fk_col = getattr(model, fk_key)
    rows = (
        db.session.query(model)
        .filter(
            model.scenario_id == scenario_id,
            # The asked definitions named alone, so the planner can read
            # their rows through the table's template index: no arm's row
            # comparison states the column by itself (task#4802).
            fk_col == any_(literal(
                sorted({template_id for template_id, _ in placed}),
                ARRAY(Integer),
            )),
            # The two arms are :func:`occurrence_keys`' two keys, each asked
            # only of the rows that hold it, so the query returns exactly the
            # rows :class:`OccurrenceClaims` reads a claim from.  A NULL place
            # matches no pair, so the place arm needs no guard of its own.
            or_(
                tuple_(fk_col, model.place_in_line).in_(
                    _pairs(placed, Integer, "place_in_line"),
                ),
                and_(
                    model.occurs_on.is_(None),
                    tuple_(fk_col, model.pay_period_id).in_(
                        _pairs(
                            pairs[AnswersBy.PAYCHECK], Integer, "pay_period_id",
                        ),
                    ),
                ),
            ),
        )
        .all()
    )
    found: "dict[tuple, list]" = {}
    for row in rows:
        found.setdefault(
            (model, getattr(row, fk_key), scenario_id), [],
        ).append(row)
    return found


def _pairs_by_key(model, group) -> "dict[AnswersBy, list[tuple[int, object]]]":
    """Return the ``(template id, value)`` pairs *group*'s occurrences name, by key.

    Read off :func:`occurrence_keys`, the one statement of which keys answer an
    occurrence, so the query asks each table exactly what a claim is.

    Args:
        model: The mapped class every ask in *group* reads, for the refusal.
        group: The :class:`ClaimAsk` values naming one table and scenario.

    Returns:
        One list per :class:`AnswersBy`, every list present and possibly empty;
        no occurrence names a ``DATE`` pair.

    Raises:
        ValueError: When two asks in *group* name one definition.
    """
    pairs: "dict[AnswersBy, list[tuple[int, object]]]" = {
        answers_by: [] for answers_by in AnswersBy
    }
    seen: set[int] = set()
    for ask in group:
        template_id = ask.selector.template.id
        if template_id in seen:
            raise ValueError(
                f"{model.__name__} template {template_id} was asked about "
                f"twice in one claims read: its rows cannot be told apart by "
                f"which ask named the occurrence, so ask once with every "
                f"placement."
            )
        seen.add(template_id)
        for placement in ask.placements:
            for answers_by, value in occurrence_keys(placement):
                pairs[answers_by].append((template_id, value))
    return pairs


def _pairs(pairs, second_type, second_name):
    """Return a select of *pairs* as rows, bound as two ARRAY parameters.

    ``unnest`` over two arrays in a FROM clause zips them element by element
    into rows, so a row comparison ``(a, b) IN (<this>)`` reads every pair
    while the statement carries two parameters whatever their number
    (see :func:`rows_claiming_each`).

    Args:
        pairs: ``(template id, value)`` tuples; empty selects no row.
        second_type: The SQL type of each pair's second value.
        second_name: The column name the second value is selected as.

    Returns:
        A ``SELECT definition_id, <second_name>`` over the pairs.
    """
    template_ids = [template_id for template_id, _ in pairs]
    values = [value for _, value in pairs]
    zipped = func.unnest(
        literal(template_ids, ARRAY(Integer)),
        literal(values, ARRAY(second_type)),
    ).table_valued("definition_id", second_name).render_derived()
    return select(zipped.c.definition_id, zipped.c[second_name])


def rows_claiming(selector, placements) -> list:
    """Read what already answers ONE definition's occurrences.

    The batch of one (:func:`rows_claiming_each`), for the maintain pass's
    create arm (``_recurrence_maintain.classify_maintain_work``), which asks
    about one definition at a time.

    Args:
        selector: The definition's ``TemplateRowSelector``.
        placements: Its ``PlannedOccurrence`` values.  Empty short-circuits
            without a query.

    Returns:
        Every row that claims one of these occurrences.
    """
    return rows_claiming_each([ClaimAsk(selector, tuple(placements))])[0]


def occurrences_to_write_each(asks: "list[ClaimAsk]") -> "list[list]":
    """The occurrences each ask must CREATE a row for, in walk order.

    **The generate path's whole decision, for both engines, for the read-only
    predictor and for the balance seam's estimate**, over every definition a
    caller asks about at once (step#4524).  What is left at each call site is
    the part that is genuinely about one table: constructing a ``Transaction``
    versus routing a ``Transfer`` through ``transfer_service`` for shadow
    atomicity.

    **Sharing it is what makes ``rows_to_generate_in_period`` an exact mirror
    rather than a second opinion**, which plan step R4b paid for once already:
    its predecessor hand-copied the engine's gating until then and it
    DISAGREED -- on a production clone it said the engine would generate in 32
    of 61 periods where the real answer was each month's first paycheck only,
    and because the carry-forward executor acts on the prediction and then
    calls generation, the two agreed with each other and wrote a spurious row.
    A prediction that calls this function cannot drift from what the write
    does, because it is the same answer.

    A row is created for an occurrence NOTHING already answers
    (:class:`OccurrenceClaims`): not a live row, not an overridden one, not one
    an archive hid, and in whatever paycheck that row now sits in.  A
    row that answers no occurrence at all holds its whole paycheck instead,
    unless it states `$0.00` of its own (:class:`OccurrenceClaims`).

    **A pay period may appear more than once in an answer.**  At a pay cadence
    of 30 days or more a monthly bill legitimately falls inside one paycheck
    several times, and since plan step **R17** re-keyed the unique index onto
    ``(template, scenario, occurs_on)`` both rows STORE.  Until then the pass
    was REFUSED outright (plan ledger row D19,
    ``RecurrenceCadenceUnsupported``), because the index held one row per
    paycheck; the refusal and its error handler went with the re-key.

    Args:
        asks: One :class:`ClaimAsk` per definition, each at most once, as
            :func:`rows_claiming_each` takes them.

    Returns:
        One list per ask, in the order given: the subset of its placements to
        write, in the order its walk produced them.

    Raises:
        ValueError: When two asks name one definition.
    """
    return [
        unanswered(ask.placements, rows)
        for ask, rows in zip(asks, rows_claiming_each(asks), strict=True)
    ]


def unanswered(placements, claimants) -> list:
    """Return those of *placements* no row of *claimants* answers, in the order given.

    :func:`occurrences_to_write_each`'s decision for a pass that has read the rows already.

    Args:
        placements: One definition's occurrences.
        claimants: Its rows that claim them (:func:`rows_claiming`).

    Returns:
        The ones the pass writes a row for.
    """
    claims = OccurrenceClaims.over(claimants)
    return [placement for placement in placements if not claims.blocks(placement)]


def occurrences_to_write(selector, placements) -> list:
    """The occurrences ONE definition's pass must create a row for, in walk order.

    The batch of one (:func:`occurrences_to_write_each`), for the callers that
    decide one definition at a time and read none of its rows: the engine's
    read-only predictor (``rows_to_generate_in_period``).  Both engines'
    generate loops ask :func:`unanswered` over the rows they have read
    (``recurrence_engine._pass.fill_the_line``).

    Args:
        selector: The definition's ``TemplateRowSelector``.
        placements: The occurrences the rule names inside this pass's window
            -- ``recurrence_engine.PlannedOccurrence`` values.

    Returns:
        The subset to write, in the order the walk produced them.
    """
    return occurrences_to_write_each([ClaimAsk(selector, tuple(placements))])[0]


__all__ = [
    "AnswersBy",
    "ClaimAsk",
    "OccurrenceClaims",
    "answer_key",
    "occurrence_keys",
    "occurrences_to_write",
    "occurrences_to_write_each",
    "rows_claiming",
    "rows_claiming_each",
    "unanswered",
]
