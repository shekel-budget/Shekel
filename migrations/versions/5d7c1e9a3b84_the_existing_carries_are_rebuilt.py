"""the carries made before the link are rebuilt from the change log

Task **plan#3995** under plan step **balance:X-ax** (card plan#1103), ruling
**plan#3981**: *the existing carries are rebuilt from the change log, every
changed figure listed for sign-off.*  **MOVES MONEY.**

Review: developer, 2026-11-13 (ruling plan#3981: "rebuild all 11, with a list
of every changed figure for you to check before the release").  Destructive in
the sense that matters: it replaces a stored money figure on every row a carry
landed in.

Until plan#3989 a carry-forward FOLDED an envelope's unspent budget into the
next paycheck's row: it wrote ``own amount + unspent`` as that row's own figure,
set ``is_override``, and recorded neither the envelope nor the amount.  Revision
``0ec92ce1634b`` gives the envelope a link to the row and the amount model
derives what it carries.  A fold left as it stands would be a second kind of
carry for good, still wrong wherever its envelope's purchases changed later.

**How a fold is found** (:data:`_FOLDS_SQL`).  ``system.audit_log`` stamps every
row one database transaction wrote with that transaction's start, so one
carry-forward's rows share one ``executed_at``.  In one such batch, a row that
went from Projected to Paid is the SOURCE, and another row of its definition and
scenario that was given a figure of its own under ``is_override`` is the TARGET.
A row the recurrence engine inserted in some other batch is never one: it states
no figure of its own, or does not hold the flag.

**What the target's own amount was** (:func:`_own_before`), from its image
before its first fold:

  * it declared the relation that prices it, or held a figure without
    ``is_override``: DERIVED.  The second is the stored template copy every
    generated row held until ``c8f3a5d2e714`` emptied them all by this same
    predicate; a fold had already flagged these rows, so it passed them over;
  * it held a figure under ``is_override``: that figure, its OWN;
  * the carry made the row: ``$0.00``, its own, since the row exists only to
    hold what rolled; but DERIVED where the definition's rule generated it, as
    the rule would have in any case.

``is_override`` goes back to the same image's, and stays set on a row the carry
made or one moved to another paycheck since, which the owner's move would have
flagged had the fold not done so already.

**Every rebuild is proved before it is written** (:func:`_figure_trouble`)::

    own amount before + sum(max(0, source's budget - source's purchases)) = what the folds wrote

with the source's budget and purchases as they stood at the carry, read from the
log.  A fold that does not tie, a target whose figure was written again since,
an envelope no longer paid, and one carried into two rows each STOP the revision
naming the rows, with nothing written: the ruling is "never a guess".  A target
deleted from the table since took the carried money with it (ruling
plan#3979), so it has nothing to rebuild, and is printed.

**What the log does not hold is not rebuilt.**  An envelope that had spent its
whole budget wrote no row forward, so nothing records where a link would go; and
a carry older than the log's first entry, or pruned from it after
``AUDIT_RETENTION_DAYS``, leaves a row that owns its figure like any other.

**What moves.**  A rebuilt row's budget follows its envelope, so it changes by
whatever the envelope's purchases changed by since the carry.  On a row still
Projected that moves the projected balances.  The ruling was asked when every
target was Paid or Cancelled; the list put to the developer before the release
says which are not.

**The downgrade folds every carry back** (:func:`folded_totals`): each linked
row's current total becomes its own figure under ``is_override``, and every link
is cleared, those the carry-forward wrote itself included, so ``0ec92ce1634b``'s
downgrade, which refuses while a link stands, can follow it.  It writes today's
total and not the figure this revision replaced, so upgrading again afterwards
stops on each row whose total had moved: go forward again from the
pre-release dump.

Revision ID: 5d7c1e9a3b84
Revises: 0ec92ce1634b
Create Date: 2026-12-19
"""
from decimal import Decimal

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision = "5d7c1e9a3b84"
down_revision = "0ec92ce1634b"
branch_labels = None
depends_on = None


def _price_sql(template: str, day: str) -> str:
    """Return the scalar subquery for what a definition states on a day.

    ``template_amount_service.amount_as_of``'s rule, frozen here because a
    migration reads no app module: the newest version at or before the day,
    and before the first version, the first; NULL where there is none.

    Args:
        template: SQL naming the definition's id.
        day: SQL naming the day, a row's own due date.
    """
    series = (
        "SELECT v.amount FROM budget.template_amount_versions v "
        f"WHERE v.transaction_template_id = {template}"
    )
    return (
        f"COALESCE(({series} AND v.effective_date <= {day} "
        "ORDER BY v.effective_date DESC LIMIT 1), "
        f"({series} ORDER BY v.effective_date LIMIT 1))"
    )


#: Every fold the log holds, one row per (source, target), oldest first.
#:
#: ``written`` is what one database transaction did to one row: its image before
#: (NULL where that transaction inserted it), as first written, and as left.  A
#: source whose own write already names a link was carried by the code that
#: writes links, and is not a fold.
#:
#: ``spent`` is the source's entries as the batch left them: what each entry's
#: next write after the carry found, or the live row where nothing has written
#: it since.  One made since was found by its insert as NULL, and one already
#: gone has neither, so both count nothing.
_FOLDS_SQL = f"""
    WITH written AS (
        SELECT a.executed_at, a.row_id,
               (array_agg(a.old_data ORDER BY a.id))[1] AS before,
               (array_agg(a.new_data ORDER BY a.id))[1] AS first_write,
               (array_agg(a.new_data ORDER BY a.id DESC))[1] AS after
          FROM system.audit_log a
         WHERE a.table_schema = 'budget' AND a.table_name = 'transactions'
         GROUP BY a.executed_at, a.row_id
    ), folds AS (
        SELECT s.executed_at, s.row_id AS source_id, t.row_id AS target_id,
               (s.before->>'template_id')::integer AS template_id,
               (s.before->>'estimated_amount')::numeric(12, 2) AS source_figure,
               (s.before->>'due_date')::date AS source_due,
               t.before IS NULL AS made_by_carry,
               COALESCE(t.before, t.first_write) AS image,
               (t.after->>'estimated_amount')::numeric(12, 2) AS total
          FROM written s
          JOIN written t ON t.executed_at = s.executed_at AND t.row_id <> s.row_id
           AND t.after->>'template_id' = s.after->>'template_id'
           AND t.after->>'scenario_id' = s.after->>'scenario_id'
         WHERE (s.before->>'status_id')::integer
               = (SELECT id FROM ref.statuses WHERE name = 'Projected')
           AND (s.after->>'status_id')::integer
               = (SELECT id FROM ref.statuses WHERE name = 'Paid')
           AND s.after->>'rolled_into_id' IS NULL
           AND (t.after->>'is_override')::boolean
           AND t.before->>'estimated_amount' IS DISTINCT FROM t.after->>'estimated_amount'
    ), entries AS (
        SELECT row_id AS id FROM system.audit_log
         WHERE table_schema = 'budget' AND table_name = 'transaction_entries'
        UNION
        SELECT id FROM budget.transaction_entries
    )
    SELECT f.executed_at, f.source_id, f.target_id, f.made_by_carry, f.total,
           COALESCE(f.source_figure, {_price_sql('f.template_id', 'f.source_due')})
               AS source_budget,
           spent.amount AS source_spent,
           (f.image->>'estimated_amount')::numeric(12, 2) AS image_figure,
           (f.image->>'is_override')::boolean AS image_override,
           {_price_sql('f.template_id', "(f.image->>'due_date')::date")} AS target_price,
           EXISTS (SELECT 1 FROM budget.recurrence_rules r
                    WHERE r.transaction_template_id = f.template_id) AS has_rule,
           EXISTS (SELECT 1 FROM system.audit_log m
                    WHERE m.table_schema = 'budget' AND m.table_name = 'transactions'
                      AND m.row_id = f.target_id AND m.executed_at > f.executed_at
                      AND 'pay_period_id' = ANY (m.changed_fields)) AS moved_since,
           source.settled_on IS NOT NULL AND NOT source.is_deleted AS source_paid,
           target.id IS NOT NULL AS target_stands,
           target.estimated_amount AS figure_today
      FROM folds f
      LEFT JOIN budget.transactions source ON source.id = f.source_id
      LEFT JOIN budget.transactions target ON target.id = f.target_id
     CROSS JOIN LATERAL (
        SELECT COALESCE(sum((stood.entry->>'amount')::numeric(12, 2)), 0) AS amount
          FROM (
            SELECT CASE WHEN next.id IS NOT NULL THEN next.old_data
                        ELSE to_jsonb(live) END AS entry
              FROM entries e
              LEFT JOIN budget.transaction_entries live ON live.id = e.id
              LEFT JOIN LATERAL (
                SELECT a.id, a.old_data FROM system.audit_log a
                 WHERE a.table_schema = 'budget' AND a.table_name = 'transaction_entries'
                   AND a.row_id = e.id AND a.executed_at > f.executed_at
                 ORDER BY a.id LIMIT 1) next ON TRUE
          ) stood
         WHERE (stood.entry->>'transaction_id')::integer = f.source_id
      ) spent
     ORDER BY f.executed_at, f.target_id, f.source_id
"""

#: Give a row the amount it had before anything was carried into it: its own
#: figure, or, where that is NULL, the definition that prices it.  One
#: statement, because ``ck_transactions_amount_ownership`` pairs the two.
_RESTORE_OWN_SQL = """
    UPDATE budget.transactions
       SET estimated_amount = CAST(:figure AS numeric(12, 2)),
           amount_source_id = CASE WHEN CAST(:figure AS numeric(12, 2)) IS NULL
               THEN (SELECT id FROM ref.amount_sources WHERE name = 'template') END,
           is_override = :is_override
     WHERE id = :id
"""

_LINK_SQL = "UPDATE budget.transactions SET rolled_into_id = :target WHERE id = :id"

#: Every row on either end of a link, with its own amount (its figure, or its
#: definition's price) and everything recorded on it.
_LINKED_ROWS_SQL = f"""
    SELECT t.id, t.rolled_into_id,
           COALESCE(t.estimated_amount, {_price_sql('t.template_id', 't.due_date')}) AS own,
           (SELECT COALESCE(sum(e.amount), 0) FROM budget.transaction_entries e
             WHERE e.transaction_id = t.id) AS spent
      FROM budget.transactions t
     WHERE t.rolled_into_id IS NOT NULL
        OR t.id IN (SELECT rolled_into_id FROM budget.transactions)
     ORDER BY t.id
"""


def _unspent(budget: Decimal, spent: Decimal) -> Decimal:
    """Return what an envelope carries: its budget less what it spent, never below zero."""
    return max(budget - spent, Decimal("0"))


def folds_by_target(bind: sa.engine.Connection) -> dict[int, list[sa.engine.Row]]:
    """Return every fold the log holds, by the row it landed in, oldest first.

    Args:
        bind: The connection the revision runs on.

    Returns:
        ``{target id: its folds}`` (:data:`_FOLDS_SQL`'s rows); one target holds
        several where more than one envelope was carried into it.
    """
    targets: dict[int, list[sa.engine.Row]] = {}
    for fold in bind.execute(sa.text(_FOLDS_SQL)):
        targets.setdefault(fold.target_id, []).append(fold)
    return targets


def _own_before(first: sa.engine.Row) -> tuple[Decimal | None, bool]:
    """Return a target's own amount and flag before anything was carried into it.

    The module docstring's three cases.

    Args:
        first: The target's oldest fold.

    Returns:
        ``(figure, is_override)``; the figure is ``None`` where the row's
        definition prices it.
    """
    if first.made_by_carry:
        if first.has_rule and not first.image_override:
            return None, False
        return Decimal("0.00"), True
    if first.image_override:
        return first.image_figure, True
    return None, False


def _envelope_trouble(fold: sa.engine.Row, landings: dict[int, set[int]]) -> str | None:
    """Return why a fold's envelope cannot be linked to its row, or ``None``.

    Args:
        fold: One of :func:`folds_by_target`'s.
        landings: Every source's targets, across the whole log.

    Returns:
        The reason, for the refusal's message.
    """
    if not fold.source_paid:
        return f"envelope {fold.source_id} is no longer paid"
    if len(landings[fold.source_id]) > 1:
        return f"envelope {fold.source_id} was carried into more than one row"
    if fold.source_budget is None:
        return f"envelope {fold.source_id}'s definition states no price"
    return None


def _figure_trouble(folds: list[sa.engine.Row]) -> str | None:
    """Return why a target's own amount cannot be proved, or ``None`` when it ties.

    Args:
        folds: The target's folds, oldest first, each envelope's budget known;
            the target still stands.

    Returns:
        The reason, for the refusal's message.
    """
    written = folds[-1].total
    if folds[-1].figure_today != written:
        return "its figure was written again after the carry"
    figure, _ = _own_before(folds[0])
    own = folds[0].target_price if figure is None else figure
    carried = sum(_unspent(fold.source_budget, fold.source_spent) for fold in folds)
    if own is None or own + carried != written:
        return (
            "its amount before the carry and what its envelopes had left do not "
            "add up to the figure the carry wrote"
        )
    return None


def refuse_what_the_log_cannot_rebuild(targets: dict[int, list[sa.engine.Row]]) -> None:
    """Refuse, naming each, while any standing target cannot be rebuilt exactly.

    Args:
        targets: :func:`folds_by_target`, the deleted targets taken out.

    Raises:
        RuntimeError: Naming every such target, its envelopes and the reason,
            before anything is written.
    """
    landings: dict[int, set[int]] = {}
    for target_id, folds in targets.items():
        for fold in folds:
            landings.setdefault(fold.source_id, set()).add(target_id)
    refused = []
    for target_id, folds in targets.items():
        reason = next(
            filter(None, (_envelope_trouble(fold, landings) for fold in folds)), None,
        ) or _figure_trouble(folds)
        if reason is not None:
            sources = ", ".join(str(fold.source_id) for fold in folds)
            refused.append(f"row {target_id} (carried from {sources}): {reason}")
    if refused:
        raise RuntimeError(
            f"X-ax: {len(refused)} past carry-forward(s) cannot be rebuilt "
            "exactly from the change log, and a rebuilt carry is never a guess "
            "(ruling plan#3981).  Nothing was written.  " + "; ".join(refused)
            + ".  Read each row's history with: SELECT * FROM system.audit_log "
            "WHERE table_schema = 'budget' AND table_name = 'transactions' AND "
            "row_id = <id> ORDER BY id;"
        )


def upgrade():
    """Link each past carry's envelope to its row, and give the row its own amount back.

    Raises:
        RuntimeError: From :func:`refuse_what_the_log_cannot_rebuild`.
    """
    bind = op.get_bind()
    found = folds_by_target(bind)
    targets = {
        target_id: folds for target_id, folds in found.items() if folds[0].target_stands
    }
    refuse_what_the_log_cannot_rebuild(targets)
    for target_id, folds in targets.items():
        figure, is_override = _own_before(folds[0])
        bind.execute(sa.text(_RESTORE_OWN_SQL), {
            "id": target_id, "figure": figure,
            "is_override": is_override or any(fold.moved_since for fold in folds),
        })
        for fold in folds:
            bind.execute(sa.text(_LINK_SQL), {"id": fold.source_id, "target": target_id})
    print(f"X-ax: past carries rebuilt into {len(targets)} row(s): {sorted(targets)}")
    gone = sorted(set(found) - set(targets))
    if gone:
        print(f"X-ax: {len(gone)} carried-into row(s) deleted since, nothing to rebuild: {gone}")


def folded_totals(bind: sa.engine.Connection) -> dict[int, Decimal]:
    """Return what each carried-into row is worth today, its carried money included.

    The amount model's composition (``cash_ledger._amount_source``), frozen
    here: a row's own amount plus what each envelope linked into it left
    unspent, each envelope's budget being this same total, so a chain of carries
    composes.  No chain returns to a row in it, since a carry lands only in a
    row that has not settled.

    Args:
        bind: The connection the revision runs on.

    Returns:
        ``{target id: total}``, one entry per row a link names.

    Raises:
        RuntimeError: A row in a chain whose definition states no price, named.
    """
    rows = {row.id: row for row in bind.execute(sa.text(_LINKED_ROWS_SQL))}
    unpriced = [row_id for row_id, row in rows.items() if row.own is None]
    if unpriced:
        raise RuntimeError(
            f"X-ax: row(s) {unpriced} hold or carry money and their definition "
            "states no price, so their carries cannot be folded back.  Nothing "
            "was written.  SELECT * FROM budget.template_amount_versions WHERE "
            "transaction_template_id IN (SELECT template_id FROM "
            "budget.transactions WHERE id = <id>);"
        )
    sources: dict[int, list[int]] = {}
    for row in rows.values():
        if row.rolled_into_id is not None:
            sources.setdefault(row.rolled_into_id, []).append(row.id)

    def total(row_id: int) -> Decimal:
        """Return one row's own amount plus what its envelopes carry into it."""
        return rows[row_id].own + sum(
            _unspent(total(source), rows[source].spent)
            for source in sources.get(row_id, ())
        )

    return {target_id: total(target_id) for target_id in sources}


def downgrade():
    """Fold every carry back into the row it landed in, and clear every link."""
    bind = op.get_bind()
    totals = folded_totals(bind)
    for target_id, figure in totals.items():
        bind.execute(
            sa.text(_RESTORE_OWN_SQL),
            {"id": target_id, "figure": figure, "is_override": True},
        )
    bind.execute(sa.text(
        "UPDATE budget.transactions SET rolled_into_id = NULL "
        "WHERE rolled_into_id IS NOT NULL"
    ))
    print(f"X-ax: carries folded back into {len(totals)} row(s): {sorted(totals)}")
