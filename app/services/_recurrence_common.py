"""
Shekel Budget App -- Shared Recurrence-Engine Helpers

Centralises the logic the transaction recurrence engine
(``app/services/recurrence_engine.py``) and the transfer recurrence
engine (``app/services/transfer_recurrence.py``) ran in byte-identical
form before each generated its own model-specific rows.  The two
engines are deliberate parallels (Transaction vs Transfer), so every
block that does not actually touch the model belongs here, in one
place, where the two cannot drift:

  - the cross-user ownership defense (:func:`check_scenario_ownership`),
  - what a template's rows already CLAIM (:class:`OccurrenceClaims`), the one
    query that reads it (:func:`rows_claiming`) and the generate decision
    both engines and the read-only predictor share
    (:func:`occurrences_to_write`),
  - the cross-user audit ``log_event(...)`` blocks (the ``log_*`` helpers
    below).

**What a regenerate pass DECIDES about the rows already there** -- which are the
rule's to rewrite, which it retires, which it holds back -- is
:mod:`app.services._recurrence_maintain`'s, which both engines share as they share
this module.  It was here until task plan#4809 split a file at pylint's 1,000-line
ceiling (ruling plan#3544).

What both engines TAKE rather than share -- the owner's pay calendar
and the window one pass writes into -- is
:class:`~app.services.generation_schedule.GenerationSchedule`, and it lives in
its own public module because the route layer constructs it too.  This module
is package-private (``shekel-private-module-import``), so a type a route must
name cannot live here.

The model-specific halves -- constructing a ``Transaction`` vs routing
a ``Transfer`` through ``transfer_service`` for shadow atomicity -- stay
in their respective engines.  The occurrence-matching preamble
(``resolve_generation_plan``) lives in ``recurrence_engine`` too, since
hoisting it here would create an import cycle -- the transfer engine imports
that module for it.

Keeping the audit-trail event names, message strings, and keyword
fields in one place is load-bearing for two reasons:

  1. **Forensic coherence.**  The Phase-6 audit's cross-user defense
     evidence trail depends on both engines emitting structurally
     identical events when an IDOR probe is blocked.  Drift between the
     two engines would show up as a missing or differently-shaped
     event in the SOC's alerting pipeline, which is exactly the
     regression class the testing-standards "Zero Tolerance" rule is
     designed to prevent.
  2. **DRY.**  Pylint R0801 flagged the duplicate blocks (one VERBATIM,
     one near-verbatim with only the literal message differing); a
     fix in one copy that forgets the other is the bug class Issue 1 of
     ``shekel-audits/security-2026-04-15/c-38-followups.md`` calls out.

These helpers are deliberately thin wrappers around
``app.utils.log_events.log_event`` -- they exist to lock in the
event constant, category, and keyword shape, not to add behaviour.
"""

import logging
from typing import NamedTuple

from app.extensions import db
from app.models.scenario import Scenario
from app.utils.log_events import (
    ACCESS,
    BUSINESS,
    EVT_ACCESS_DENIED_CROSS_USER,
    EVT_CROSS_USER_BLOCKED,
    log_event,
)


def log_template_cross_user_blocked(
    logger: logging.Logger,
    *,
    message: str,
    template_id: int,
    template_user_id: int,
    scenario_id: int,
) -> None:
    """Emit ``EVT_CROSS_USER_BLOCKED`` for a template/scenario mismatch.

    The transaction and transfer recurrence engines both run a
    defense-in-depth ownership check at the top of ``generate_for_template``
    and ``regenerate_for_template``: the scenario being targeted must
    belong to the same user as the template.  A mismatch indicates a
    route-layer hole or an IDOR probe and is logged at WARNING for
    SOC alerting.

    Each of the four historical call sites (two per engine) shares the
    same keyword shape but used a slightly different human-readable
    message; ``message`` is parameterised so the engines can keep
    distinguishing the *generate* vs *regenerate* paths in log output.

    Args:
        logger: Caller's module-level logger.
        message: Human-readable description.  Pass a literal so the
            ``generate_for_template`` and ``regenerate_for_template``
            paths remain distinguishable in log search.
        template_id: The (Transaction|Transfer)Template primary key
            whose ownership did not match the scenario's owner.
        template_user_id: The template's owning user id (the value
            that should have matched the scenario's user).
        scenario_id: The Scenario primary key whose owner did not
            match the template's owner.
    """
    log_event(
        logger, logging.WARNING, EVT_CROSS_USER_BLOCKED, BUSINESS,
        message,
        template_id=template_id,
        template_user_id=template_user_id,
        scenario_id=scenario_id,
    )


def log_resource_access_denied(
    logger: logging.Logger,
    *,
    user_id: int,
    model: str,
    pk: int,
    owner_id: int,
) -> None:
    """Emit ``EVT_ACCESS_DENIED_CROSS_USER`` for a row ownership violation.

    Used by both recurrence engines' ``resolve_conflicts`` paths when a
    row id arrives whose owner does not match the requesting user.  The
    event is part of the F-144 access-denied evidence trail and is
    expected to be SOC-alertable, so the keyword shape is fixed.

    Args:
        logger: Caller's module-level logger.
        user_id: The requesting user (NOT the row owner).
        model: Display name of the model that was probed -- pass
            ``"Transaction"`` or ``"Transfer"`` so the SOC can group
            events by resource family.
        pk: The primary key of the row whose ownership failed the check.
        owner_id: The actual owner of the row (the user the requester
            tried to access across).
    """
    log_event(
        logger, logging.WARNING,
        EVT_ACCESS_DENIED_CROSS_USER, ACCESS,
        "Cross-user resource access blocked",
        user_id=user_id,
        model=model,
        pk=pk,
        owner_id=owner_id,
    )


def check_scenario_ownership(
    logger: logging.Logger,
    template,
    scenario_id: int,
    *,
    block_message: str,
) -> bool:
    """Verify the target scenario belongs to the template's owner.

    Defense-in-depth ownership check run at the top of both recurrence
    engines' ``generate_for_template`` and ``regenerate_for_template``.
    The route layer already enforces this, but a mismatch here would
    silently write rows into another user's scenario (IDOR).  On a
    mismatch the block is logged at WARNING for SOC alerting via
    :func:`log_template_cross_user_blocked` and the caller aborts.

    Args:
        logger: The calling engine's module logger, so the emitted
            event is attributed to ``app.services.recurrence_engine`` or
            ``app.services.transfer_recurrence`` exactly as before.
        template: The (Transaction|Transfer)Template being generated.
        scenario_id: The scenario primary key to write into.
        block_message: Human-readable description distinguishing the
            generate vs regenerate path in log output.

    Returns:
        True when the scenario exists and is owned by the template's
        user; False (after logging the block) otherwise.
    """
    scenario = db.session.get(Scenario, scenario_id)
    if scenario is None or scenario.user_id != template.user_id:
        log_template_cross_user_blocked(
            logger,
            message=block_message,
            template_id=template.id,
            template_user_id=template.user_id,
            scenario_id=scenario_id,
        )
        return False
    return True


class OccurrenceClaims(NamedTuple):
    """WHICH of a template's occurrences its existing rows already answer.

    **The one statement of what blocks a write, for all three readers**, and
    the whole of plan step **R17**'s second leaf.  Both engines' generate loops
    and the maintain pass's create arm ask the identical question -- "is this
    occurrence already answered?" -- and until this type they each asked a
    DIFFERENT one, about the pay PERIOD.  That is ledger row **D57**: a
    generated row the owner moves to a neighbouring paycheck vacates the period
    its occurrence names, so the next whole-schedule pass writes a second row
    for an occurrence that is already answered.  Measured on a production clone
    (2026-08-28): 8 rows, ``$1,482.93``, six of them duplicating a due date a
    ``Paid`` row already covered.

    **A row claims the occurrence in its ``occurs_on``, and a row whose
    ``occurs_on`` is NULL claims its PAY PERIOD instead.**  The second half is
    not a fallback or a fence -- it is the honest reading of a column whose NULL
    means "this row answers no occurrence" (see ``Transaction.occurs_on``).
    Such a row cannot be compared against an occurrence at all, so the only
    claim it can make is the pre-R17 one: it holds the paycheck it sits in.
    Two live writers create them -- ``carry_forward_service._execute`` rolls an
    unspent envelope forward, and the one-time branch of
    ``routes/transfers/_instances.py`` materialises a transfer whose template
    has no rule -- and the backfill deliberately leaves NULL every row no
    occurrence claims.

    **Letting a NULL row claim NOTHING was measured, and it moves money.**  The
    unarchive door restores a template's soft-deleted rows and then generates.
    On the developer's own archived ``Emergency Fund`` transfer template (51
    soft-deleted rows, all NULL because the backfill does not walk archived
    templates), a NULL-claims-nothing rule creates **52 rows / ``$26,000``**
    where today's period rule creates 11 / ``$5,500`` -- 41 phantom transfers
    worth ``$20,500``, every one of them beside a row the owner had deleted.
    Claiming the period creates exactly the 11, which is today's answer.

    Attributes:
        answered: The ``occurs_on`` values this template's rows already hold.
        held_undated: The ``budget.pay_periods.id`` values held by rows that
            answer no occurrence, which therefore claim their paycheck whole.
    """

    answered: frozenset
    held_undated: frozenset

    @classmethod
    def over(cls, rows) -> "OccurrenceClaims":
        """Read what *rows* claim, in one pass over them.

        Args:
            rows: The (Transaction|Transfer) rows to read.  EVERY state counts
                -- immutable, overridden and soft-deleted alike -- which is the
                long-standing rule ``_recurrence_maintain.owner_hold_on`` states for the
                maintain pass and which this predicate has always applied on
                the generate path: a row the owner removed must not be
                resurrected, and a row they overrode must not be written beside.

        Returns:
            The claims those rows make.
        """
        return cls(
            answered=frozenset(
                row.occurs_on for row in rows if row.occurs_on is not None
            ),
            held_undated=frozenset(
                row.pay_period_id for row in rows if row.occurs_on is None
            ),
        )

    def blocks(self, placement) -> bool:
        """Return True when *placement* is already answered and must be skipped.

        Args:
            placement: A ``recurrence_engine.PlannedOccurrence`` -- duck-typed
                on ``.occurrence`` and ``.period.period_id`` exactly as the rest
                of this module does, because importing that type here would
                close a cycle (``_plan`` imports this module).

        Returns:
            True when some existing row already answers this occurrence, or
            holds its paycheck without answering any occurrence.
        """
        return (
            placement.occurrence in self.answered
            or placement.period.period_id in self.held_undated
        )


class TemplateRowSelector(NamedTuple):
    """WHICH rows a recurrence pass is asking about.

    **The one place the two engines' difference is written down.**  A
    transaction pass and a transfer pass run identical queries against
    different tables, so every shared fetch here took the mapped class and the
    template foreign-key column as a pair of arguments beside the template and
    the scenario -- four parameters repeated at six call sites, and enough of
    them to trip ``too-many-arguments`` the moment a fetch needed one more.
    Naming the four as one value says what they are: this pass's subject.

    Built in ``app/`` by :func:`~app.services._template_rows.row_selector_for` alone,
    the one table from a definition's kind to its rows, so no pass mixes models.

    Attributes:
        model: The mapped class to query (``Transaction`` or ``Transfer``).
        template_fk_col: That model's template foreign-key column object
            (``Transaction.template_id`` or ``Transfer.transfer_template_id``).
        template: The (Transaction|Transfer)Template being generated from.
            The whole row rather than its id: every reader here wants
            ``template.id``, and carrying both the row and the id would be two
            spellings of one fact.  It carried the row for its NAME while the
            D19 refusal existed to put that name in a message; plan step R17
            deleted the refusal and the row is what the callers already hold.
        scenario_id: The scenario primary key every row must match.
    """

    model: type
    template_fk_col: object
    template: object
    scenario_id: int


def rows_claiming(selector, placements) -> list:
    """Read what already answers this pass's occurrences, in ONE query.

    The generate path's whole read, shared by both engines.  It replaced
    the generate path's two period-scoped fetches at plan step **R17**'s
    second leaf, and the change is not a reshaping of the same
    fetch: those selected on the PLAN's pay periods, and the row that answers
    an occurrence is not necessarily in the period the plan names for it.  That
    is ledger row **D57** in one sentence -- the owner MOVES a generated row to
    a neighbouring paycheck, so the row that already answers the occurrence
    sits in a period this pass may never look at.  Measured on the developer's
    own data (2026-08-28): row 2447 answers ``2026-04-21`` and sits in period
    3, while the plan names period 2 for that occurrence.  A period-scoped
    fetch cannot see it, so no predicate built on top of one could have closed
    D57 however it was keyed.

    **The query IS the claim rule** (:class:`OccurrenceClaims`), rather than a
    wider fetch the caller then filters: a row counts when it answers one of
    these occurrences, or when it answers NO occurrence and holds one of the
    paychecks this pass would write into.  Pushing both arms into SQL is what
    keeps this a bounded read on the carry-forward hot path, where
    ``rows_to_generate_in_period`` runs once per envelope row being rolled forward
    -- an unfiltered "every row of this template" fetch would grow with the
    owner's whole schedule at every one of those calls.

    Args:
        selector: This pass's :class:`TemplateRowSelector`.
        placements: This pass's ``recurrence_engine.PlannedOccurrence`` values,
            one per occurrence, whose ``period`` may repeat.  Empty
            short-circuits without a query.

    Returns:
        Every row that claims one of these occurrences -- to be read through
        :meth:`OccurrenceClaims.over`, which is the one statement of what a
        claim IS.  **Rows rather than the claims themselves**, because the
        maintain pass subtracts what it is about to retire before reading them,
        and subtracting a claim is not well defined where two rows could make
        the same one.  Since finding **REC-516** that subtraction removes
        nothing -- an undated row is retained rather than retired, so the two
        sets are disjoint -- and the return type is now shaped by the forward
        guard rather than by a live need;
        ``_recurrence_maintain.classify_maintain_work`` states
        why the guard is kept.
    """
    occurrences = {placement.occurrence for placement in placements}
    period_ids = {placement.period.period_id for placement in placements}
    if not occurrences:
        return []
    model = selector.model
    rows = (
        db.session.query(model)
        .filter(
            selector.template_fk_col == selector.template.id,
            model.scenario_id == selector.scenario_id,
            db.or_(
                model.occurs_on.in_(occurrences),
                db.and_(
                    model.occurs_on.is_(None),
                    model.pay_period_id.in_(period_ids),
                ),
            ),
        )
        .all()
    )
    return rows


def occurrences_to_write(selector, placements) -> list:
    """The occurrences this pass must CREATE a row for, in walk order.

    **The generate path's whole decision, for both engines and for the
    read-only predictor.**  What is left at each call site is the part that is
    genuinely about one table: constructing a ``Transaction`` versus routing a
    ``Transfer`` through ``transfer_service`` for shadow atomicity.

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
    (:class:`OccurrenceClaims`): not a live row, not an overridden one, not a
    soft-deleted tombstone, and in whatever paycheck that row now sits in.  A
    row that answers no occurrence at all holds its whole paycheck instead.

    **A pay period may appear more than once in the answer.**  At a pay cadence
    of 30 days or more a monthly bill legitimately falls inside one paycheck
    several times, and since plan step **R17** re-keyed the unique index onto
    ``(template, scenario, occurs_on)`` both rows STORE.  Until then the pass
    was REFUSED outright (plan ledger row D19,
    ``RecurrenceCadenceUnsupported``), because the index held one row per
    paycheck; the refusal and its error handler went with the re-key.

    Args:
        selector: This pass's :class:`TemplateRowSelector`.
        placements: The occurrences the rule names inside this pass's window --
            ``recurrence_engine.PlannedOccurrence`` values.

    Returns:
        The subset to write, in the order the walk produced them.
    """
    claims = OccurrenceClaims.over(rows_claiming(selector, placements))
    return [
        placement for placement in placements
        if not claims.blocks(placement)
    ]
