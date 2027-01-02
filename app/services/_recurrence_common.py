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
  - the cross-user audit ``log_event(...)`` blocks (the ``log_*`` helpers
    below),
  - whether the owner wrote a note on a row (:func:`holds_a_note`), which the
    pay-period doors ask too before a paycheck goes.

**What a regenerate pass DECIDES about the rows already there** -- which are the
rule's to rewrite, which it retires, which it holds back -- is
:mod:`app.services._recurrence_maintain`'s, which both engines share as they share
this module.  It was here until task#4809 split a file at pylint's 1,000-line
ceiling (ruling#3544).

What a template's rows already CLAIM -- ``OccurrenceClaims``, the one query that
reads it and the generate decision every reader shares -- is
:mod:`app.services._occurrence_claims`, a module of its own since step#4524 added
its batch form with this one at pylint's 1,000-line ceiling.  The maintain pass's
create arm reads its claims from there.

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

The ``log_*`` helpers are deliberately thin wrappers around
``app.utils.log_events.log_event`` -- they exist to lock in the
event constant, category, and keyword shape, not to add behaviour.
"""

import logging
from typing import NamedTuple

from app.extensions import db
from app.models.scenario import Scenario
from app.models.transaction import Transaction
from app.models.transfer import Transfer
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


def holds_a_note(row: Transaction | Transfer) -> bool:
    """Return whether the owner wrote a note on *row*.

    ``notes`` is free text only the owner types: no definition holds one, so a row its
    schedule deletes and writes back comes back without it.

    Args:
        row: A ``Transaction`` or ``Transfer``.

    Returns:
        ``False`` for a note of spaces alone, which is no record worth stopping over.
    """
    return row.notes is not None and bool(row.notes.strip())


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
        its_to_keep: What else a row must be, as SQL, for a pass to keep it in step with
            the schedule (``_recurrence_maintain.rows_this_pass_may_maintain``).  Asked by
            no other read: a row the pass leaves alone is still one of the definition's.
    """

    model: type
    template_fk_col: object
    template: object
    scenario_id: int
    its_to_keep: tuple = ()
