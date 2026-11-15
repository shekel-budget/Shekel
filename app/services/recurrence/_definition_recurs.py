"""
Shekel Budget App -- Recurrence: WHETHER a definition names any occurrence

:func:`definition_recurs`, the one predicate for "does this definition
recur", and nothing else.

**It moved here from ``recurrence_engine._plan`` at plan step
``pay_calendar:C9``** (task plan#4154), for the reason
:func:`~app.services.recurrence.compute_due_date` moved here at R16-b-2
(ruling **R-R69**).  Three places need it: the engine, the balance seam's cash
estimate, and :mod:`app.services.recurring_transfer_query`.  The seam cannot
import the engine, because both engines import the seam
(``recurrence_engine._conflicts``, ``transfer_recurrence``).  The transfer
query sits below the cash ledger, which imports it.  So the seam's loader and
the transfer query each spelled the predicate a second time, in SQL
(``is_active IS TRUE`` and an ``EXISTS`` over the rule), which ruling **R-IZ**
names as a second body of one rule.  The placement was the root cause
(``CLAUDE.md`` rule 14), so the predicate moved to a package that reaches none
of the three.  Each reader now loads the definitions and asks.

Boundary discipline: no Flask, no session, no query; it reads two attributes
of a definition already loaded.
"""


def definition_recurs(template) -> bool:
    """Return whether *template* names ANY occurrence: active, and carrying a rule.

    **The ONE predicate for "does this definition recur"**, read where a
    definition's plan is resolved
    (:func:`app.services.recurrence_engine.resolve_generation_plan`, so a
    definition that does not recur names no occurrence and the maintain pass
    considers every row it holds for retirement), where the
    recurrence-conflict chooser asks whether an edit will regenerate rows at
    the new amount (``routes/_recurrence_conflict_chooser``), and since plan
    step ``pay_calendar:C9`` by the two loaders of the definitions a generate
    pass writes from: the active recurring transfers
    (``recurring_transfer_query._recurring_transfers``) and the balance seam's
    recurring transaction templates on an account
    (``balance_at._cash_estimate._recurring_transaction_templates``).  Those
    two load the owner's definitions on the account and keep the ones this
    admits, rather than restating it in SQL (ruling **R-IZ**).

    Two arms.  A definition with NO rule does not recur, the one way it has
    said so since plan step R2e-3 retired the ``Once`` pattern.  **An
    ARCHIVED definition does not recur either, since plan step R7d-g-3**
    (plan ledger row **REC-524**): the archive door soft-deletes every
    projected row and takes the definition out of every active set, and
    until this arm existed nothing on the regeneration path read the flag
    -- the update doors reach an archived template by URL.  A soft-deleted
    row still CLAIMS its occurrence
    (:class:`~app.services._recurrence_common.OccurrenceClaims`), so what a
    rename regenerated was a live row for every occurrence NO row answered:
    a definition archived before it generated (``0 -> 6`` rows measured), and
    every pay period populated AFTER the archive, since period population
    skips an archived template and leaves its later occurrences unclaimed --
    the Recurring surface still listing the template as archived.  Reading
    the flag HERE rather than at a door makes the defect unrepresentable: no
    pass, for either template kind, can write a row for a definition the
    owner has stopped.  The unarchive door flips the flag before its pass
    runs, so the restored definition recurs again by the same rule.  Two
    more readers inherit the same answer, by the same rule: the
    carry-forward's prediction (``_generate.rows_to_generate_in_period``)
    says an archived envelope's definition would generate nothing, so a leftover is
    CREATED as its own row rather than generated from a stopped definition;
    and a salary regeneration (``salary_regeneration``) over a profile whose
    template was archived writes nothing where it revived rows.

    Args:
        template: A ``TransactionTemplate`` or ``TransferTemplate``.  Every
            production door flushes before it regenerates, so ``is_active``
            has been given its column default by the time this reads it; a
            fixture asking about an UNFLUSHED template reads ``None`` there,
            which is the default's value-to-be and not an archive, so it is
            read as active rather than answered "does not recur" silently.
            A loaded definition reads its stored flag, which is ``NOT
            NULL``.

    Returns:
        ``True`` iff the definition is not archived and carries a recurrence
        rule.
    """
    return template.is_active is not False and template.recurs


__all__ = ["definition_recurs"]
