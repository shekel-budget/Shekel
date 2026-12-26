"""a schedule's earlier terms are kept, each from the first occurrence it governs

Revision ID: b3e7d14a9c52
Revises: 7e2f9b04c5a8
Create Date: 2026-12-25

Step#5218, task#7043 (**ruling#5374**, and the card's Decision that every set of a
schedule's terms lives in one table)::

    budget.recurrence_stretches   NEW, audited: a set of terms, from one place on
    budget.recurrence_rules       + end_from_place
                                  - the nine columns of the terms
                                  - starts_at_place, rhythm_starts_at_place

**Why.**  A schedule held one set of terms, so a change of its day, or of how often it
repeats, wrote over the last.  After that only an older unpaid bill's own row said when it
was due: remove its paychecks and add them again, and rent due Feb 25 was planned nowhere,
or on the new day.  Each set is a row here, keyed by the first occurrence it governs, and
``budget.recurrence_rules`` is left as the line those occurrences are in: whose it is, and
when it ends.

**No bill, date, paycheck or amount moves** where a schedule has had one set of terms, which
is every one in production.

What it does
------------

1. Creates the table, its keys, its CHECKs (the rule's own, renamed) and its audit trigger.
2. Writes each rule's terms as one row: ``from_place`` its ``starts_at_place``, and
   ``series_number`` the number of the price series its owner states its price in now, the
   highest it has, or 1 for one with no price of its own.
3. **Of a rule whose dates have moved since ``6b51949c2c1b``, writes the terms before the
   move too**, from the audit log, where every set the rule has held since then is (the
   sets are folded as the write door does it: one that starts at a place replaces every set
   from that place on).  Without them a bill still unpaid from before a change of day would
   read as another repeat's, and the next date typed would owe it twice.  Its
   ``series_number`` steps back one for each change of how often, and its ``until_place`` is
   the last place a bill of the item holds under it: one past that was given up or removed
   while the terms were forgotten, and must not be planned again.  A set no bill is under is
   not written.  **Where the log no longer reaches, only the newest is written**: what the
   earlier terms were is then in the bills' own rows alone, as it is before this revision.
4. Drops the columns.  ``ck_recurrence_rules_valid_window`` goes for good: it compared an
   end with a start, which are two tables now.  ``recurrence._authoring._author``, the one
   writer of both, refuses the pair before it writes.
5. Gives each stored end the first place it may stop (``end_from_place``): where the newest
   terms start, since no pass asked the end of a bill from before them.

The 2026-12-25 production dump holds 59 rules, every one at place 1, so each is one row.

Downgrade
---------

Puts the newest row's terms back on the rule, with where its repeat began read off the
rows, and drops the table.  **The earlier terms are forgotten**, which is how the code
below this revision stands: it holds one set, and the bills' own rows say the rest.

**DESTRUCTIVE** under the migration rules, both ways (columns and CHECKs dropped).

Review: Josh, 2026-12-26 -- APPROVED (ruling#7138): it copies the terms into the new table
and then removes their columns, and its undo keeps each item's newest terms alone.
"""
from datetime import date

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision = "b3e7d14a9c52"
down_revision = "7e2f9b04c5a8"
branch_labels = None
depends_on = None

_RULES = "recurrence_rules"
_STRETCHES = "recurrence_stretches"

#: The columns that say how often and when: moved whole, by name.
_TERMS = (
    "interval_n", "unit_id", "unit_has_day_of_month", "max_per_month", "placement_id",
    "shift_id", "starts_on", "nominal_day", "weekday_reading",
)

#: The ones that say HOW OFTEN: a set that differs from the one before it in any is another
#: repeat (``recurrence._stored.where_its_repeat_began``).
_HOW_OFTEN = ("interval_n", "unit_id", "max_per_month")

#: ``{what each CHECK is called after its table: what it says}``, the same on either table.
_CHECKS = {
    "positive_interval": "interval_n > 0",
    "positive_max_per_month": "max_per_month IS NULL OR max_per_month > 0",
    "max_per_month_unit": "max_per_month IS NULL OR NOT unit_has_day_of_month",
    "nominal_day": (
        "nominal_day IS NULL OR (nominal_day BETWEEN 29 AND 31 "
        "AND nominal_day > EXTRACT(day FROM starts_on) "
        "AND EXTRACT(day FROM starts_on) = LEAST(nominal_day, EXTRACT(day FROM "
        "(date_trunc('month', starts_on::timestamp) + INTERVAL '1 month - 1 day'))))"
    ),
    "nominal_day_unit": "nominal_day IS NULL OR unit_has_day_of_month",
    "weekday_reading": (
        "weekday_reading IS NULL "
        "OR (weekday_reading = 'from_start' AND EXTRACT(day FROM starts_on) <= 28) "
        "OR (weekday_reading = 'from_end' AND EXTRACT(day FROM starts_on) + 7 > "
        "EXTRACT(day FROM (date_trunc('month', starts_on::timestamp) "
        "+ INTERVAL '1 month - 1 day')))"
    ),
    "weekday_reading_unit": "weekday_reading IS NULL OR unit_has_day_of_month",
    "one_month_reading": "weekday_reading IS NULL OR nominal_day IS NULL",
    "starts_on_range": "starts_on BETWEEN DATE '2000-01-01' AND DATE '2100-12-31'",
}

#: What the place an end may stop from is held to.
_END_CHECKS = {
    "end_from_place_with_an_end": (
        "(end_from_place IS NULL) = (end_date IS NULL AND max_occurrences IS NULL)"
    ),
    "positive_end_from_place": "end_from_place IS NULL OR end_from_place >= 1",
}

#: Each rule with its terms, its owner's highest price series (1 where it states no price),
#: and the line's two places.
_STORED = f"""
    SELECT r.id AS rule_id, r.starts_at_place, {", ".join(f"r.{name}" for name in _TERMS)},
           coalesce((
               SELECT max(v.series_number) FROM budget.template_amount_versions v
               WHERE v.transaction_template_id = r.transaction_template_id
                  OR v.transfer_template_id = r.transfer_template_id
           ), 1) AS series_number
    FROM budget.recurrence_rules r
    ORDER BY r.id
"""

#: Every place a bill of one rule's owner holds, in any state and any scenario.
_HELD_PLACES = """
    SELECT x.place_in_line
    FROM budget.recurrence_rules r JOIN budget.transactions x
      ON x.template_id = r.transaction_template_id
    WHERE r.id = :rule_id AND x.place_in_line IS NOT NULL
    UNION
    SELECT x.place_in_line
    FROM budget.recurrence_rules r JOIN budget.transfers x
      ON x.transfer_template_id = r.transfer_template_id
    WHERE r.id = :rule_id AND x.place_in_line IS NOT NULL
"""

#: Every state one rule has held since it could hold a place, oldest first.  The first
#: change's OLD side is where it stood before any.  A state whose place is NULL is the
#: downgrade below putting the terms back.
_HELD = """
    SELECT held.terms
    FROM (
        SELECT a.id, 1 AS side, a.new_data AS terms
        FROM system.audit_log a
        WHERE a.table_schema = 'budget' AND a.table_name = 'recurrence_rules'
          AND a.row_id = :rule_id AND a.operation IN ('INSERT', 'UPDATE')
        UNION ALL
        SELECT a.id, 0, a.old_data
        FROM system.audit_log a
        WHERE a.table_schema = 'budget' AND a.table_name = 'recurrence_rules'
          AND a.row_id = :rule_id AND a.operation = 'UPDATE'
    ) held
    WHERE held.terms ? 'starts_at_place'
    ORDER BY held.id, held.side
"""


def _stretches_table() -> sa.Table:
    """Return the new table's columns, for the inserts below."""
    return sa.table(
        _STRETCHES,
        *(sa.column(name) for name in (
            "rule_id", "from_place", "until_place", "series_number", *_TERMS,
        )),
        schema="budget",
    )


def _create_stretches() -> None:
    """Create ``budget.recurrence_stretches`` with its keys, its CHECKs and its audit trigger."""
    op.create_table(
        _STRETCHES,
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("rule_id", sa.Integer(), nullable=False),
        sa.Column("from_place", sa.Integer(), nullable=False),
        # NULL is a set that runs up to the next one, or the newest.
        sa.Column("until_place", sa.Integer(), nullable=True),
        sa.Column("series_number", sa.Integer(), nullable=False),
        sa.Column("unit_id", sa.Integer(), nullable=False),
        sa.Column("unit_has_day_of_month", sa.Boolean(), nullable=False),
        sa.Column("placement_id", sa.Integer(), nullable=False),
        sa.Column("shift_id", sa.Integer(), nullable=False),
        sa.Column("starts_on", sa.Date(), nullable=False),
        # Set only where the first date's month was too short for the day it means.
        sa.Column("nominal_day", sa.SmallInteger(), nullable=True),
        # NULL is a schedule read by its day of the month.
        sa.Column("weekday_reading", sa.String(length=10), nullable=True),
        sa.Column("interval_n", sa.Integer(), nullable=False, server_default=sa.text("1")),
        # NULL is no limit.
        sa.Column("max_per_month", sa.SmallInteger(), nullable=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True),
            server_default=sa.text("now()"), nullable=False,
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "rule_id", "from_place", name="uq_recurrence_stretches_rule_id_from_place",
        ),
        sa.CheckConstraint(
            "from_place >= 1", name="ck_recurrence_stretches_positive_from_place",
        ),
        sa.CheckConstraint(
            "until_place IS NULL OR until_place >= from_place",
            name="ck_recurrence_stretches_until_place_range",
        ),
        sa.CheckConstraint(
            "series_number >= 1", name="ck_recurrence_stretches_positive_series_number",
        ),
        *(
            sa.CheckConstraint(says, name=f"ck_{_STRETCHES}_{name}")
            for name, says in _CHECKS.items()
        ),
        sa.ForeignKeyConstraint(
            ["rule_id"], ["budget.recurrence_rules.id"],
            name="fk_recurrence_stretches_rule_id", ondelete="CASCADE",
        ),
        *(
            sa.ForeignKeyConstraint(
                columns, target, name=f"fk_{_STRETCHES}_{name}", ondelete="RESTRICT",
            )
            for name, columns, target in _term_keys()
        ),
        schema="budget",
    )
    # ``audit_<table>``, the name the entrypoint's trigger count enumerates.
    op.execute(f"DROP TRIGGER IF EXISTS audit_{_STRETCHES} ON budget.{_STRETCHES}")
    op.execute(
        f"CREATE TRIGGER audit_{_STRETCHES} "
        f"AFTER INSERT OR UPDATE OR DELETE ON budget.{_STRETCHES} "
        f"FOR EACH ROW EXECUTE FUNCTION system.audit_trigger_func()"
    )


def _term_keys() -> tuple[tuple[str, list[str], list[str]], ...]:
    """Return each foreign key of the terms: its name after its table, columns and target."""
    return (
        ("unit_id", ["unit_id"], ["ref.recurrence_units.id"]),
        ("placement_id", ["placement_id"], ["ref.period_placements.id"]),
        ("shift_id", ["shift_id"], ["ref.business_day_shifts.id"]),
        (
            "unit_day_of_month", ["unit_id", "unit_has_day_of_month"],
            ["ref.recurrence_units.id", "ref.recurrence_units.has_day_of_month"],
        ),
    )


def _is_another_repeat(before: dict, after: dict) -> bool:
    """Whether *after*'s terms repeat at another rhythm than *before*'s."""
    return any(before[name] != after[name] for name in _HOW_OFTEN)


def _as_logged(terms: dict) -> dict:
    """Return *terms* with its start as a date, which the audit log's JSON holds as text."""
    return {
        name: date.fromisoformat(terms[name])
        if name == "starts_on" and isinstance(terms[name], str) else terms[name]
        for name in _TERMS
    }


def _earlier_sets(held: list[dict], newest: dict) -> list[dict]:
    """Return the sets of terms a rule's line keeps before its newest, oldest first.

    Args:
        held: Every state the rule has held, oldest first (:data:`_HELD`).
        newest: The rule's row as it is now (:data:`_STORED`).

    Returns:
        One mapping for each earlier set: its ``from_place``, its ``series_number`` and its
        terms.  Empty where the log does not lead to the row as it is, so nothing is guessed:
        it has been cleaned since the first move, or the schedule moved while this revision
        was up and it has been taken down since.
    """
    kept: list[dict] = []
    repeats = 0
    for state in held:
        if state["starts_at_place"] is None:
            kept = []
            continue
        terms = _as_logged(state)
        if kept and _is_another_repeat(kept[-1], terms):
            repeats += 1
        place = state["starts_at_place"]
        kept = [
            *(earlier for earlier in kept if earlier["from_place"] < place),
            {"from_place": place, "repeat": repeats, **terms},
        ]
    if not kept or any(
        kept[-1][name] != newest[at] for name, at in (
            ("from_place", "starts_at_place"), *zip(_TERMS, _TERMS),
        )
    ):
        return []
    return [
        {
            "from_place": earlier["from_place"],
            "series_number": max(
                1, newest["series_number"] - (repeats - earlier["repeat"]),
            ),
            **{name: earlier[name] for name in _TERMS},
        }
        for earlier in kept[:-1]
    ]


def _as_far_as_held(earlier: list[dict], newest_from: int, held: set[int]) -> list[dict]:
    """Return *earlier*'s sets, each to the last place a bill holds under it.

    Args:
        earlier: The sets before the newest, oldest first (:func:`_earlier_sets`).
        newest_from: The first place the newest governs.
        held: The places the owner's bills hold (:data:`_HELD_PLACES`).

    Returns:
        Those a bill is under, each with its ``until_place``: ``None`` where a bill holds the
        very last place before the next set.
    """
    starts = [*(terms["from_place"] for terms in earlier), newest_from]
    kept = []
    for terms, following in zip(earlier, starts[1:], strict=True):
        under = [place for place in held if terms["from_place"] <= place < following]
        if under:
            last = max(under)
            kept.append({
                **terms, "until_place": None if last == following - 1 else last,
            })
    return kept


def _give_each_end_its_first_place() -> None:
    """Add ``end_from_place``: the place the newest terms start at, on every line with an end."""
    op.add_column(
        # NULL is a line with no end.
        _RULES, sa.Column("end_from_place", sa.Integer(), nullable=True), schema="budget",
    )
    op.execute(
        "UPDATE budget.recurrence_rules SET end_from_place = starts_at_place "
        "WHERE end_date IS NOT NULL OR max_occurrences IS NOT NULL"
    )
    for name, says in _END_CHECKS.items():
        op.create_check_constraint(f"ck_{_RULES}_{name}", _RULES, says, schema="budget")


def upgrade():
    """Write each rule's terms, and those its dates have moved from, then drop the columns.

    Raises:
        RuntimeError: A rule is left with no terms, naming each and the statement that lists
            them.
    """
    bind = op.get_bind()
    _create_stretches()
    stretches = _stretches_table()
    for stored in bind.execute(sa.text(_STORED)).mappings().all():
        newest = dict(stored)
        held = [] if newest["starts_at_place"] == 1 else [
            row.terms for row in bind.execute(
                sa.text(_HELD), {"rule_id": newest["rule_id"]},
            )
        ]
        earlier = _earlier_sets(held, newest)
        if earlier:
            earlier = _as_far_as_held(earlier, newest["starts_at_place"], set(
                bind.execute(
                    sa.text(_HELD_PLACES), {"rule_id": newest["rule_id"]},
                ).scalars(),
            ))
        for terms in (
            *earlier,
            {
                "from_place": newest["starts_at_place"],
                "series_number": newest["series_number"],
                **{name: newest[name] for name in _TERMS},
            },
        ):
            bind.execute(sa.insert(stretches).values(rule_id=newest["rule_id"], **terms))
    missing = (
        "SELECT r.id FROM budget.recurrence_rules r WHERE NOT EXISTS "
        "(SELECT 1 FROM budget.recurrence_stretches s WHERE s.rule_id = r.id)"
    )
    left = bind.execute(sa.text(missing)).scalars().all()
    if left:
        raise RuntimeError(
            f"b3e7d14a9c52: rules {left} were given no terms, so their columns cannot be "
            f"dropped.  List them with: {missing}"
        )
    _give_each_end_its_first_place()
    for name in (
        "valid_window", "rhythm_starts_at_place_range", "positive_starts_at_place", *_CHECKS,
    ):
        op.drop_constraint(f"ck_{_RULES}_{name}", _RULES, schema="budget", type_="check")
    for name, _columns, _target in _term_keys():
        op.drop_constraint(f"fk_{_RULES}_{name}", _RULES, schema="budget", type_="foreignkey")
    for name in (*_TERMS, "starts_at_place", "rhythm_starts_at_place"):
        op.drop_column(_RULES, name, schema="budget")


def _where_its_repeat_began(sets: list[dict]) -> int:
    """Return the first place of the run of *sets*, oldest first, that repeat as the last does."""
    newest = sets[-1]
    began = newest["from_place"]
    for earlier in reversed(sets[:-1]):
        if (
            earlier["series_number"] != newest["series_number"]
            or _is_another_repeat(earlier, newest)
        ):
            break
        began = earlier["from_place"]
    return began


def downgrade():
    """Put each rule's newest terms back on it, and drop the table.

    Raises:
        RuntimeError: A rule holds no terms to put back, naming each and the statement that
            lists them.
    """
    bind = op.get_bind()
    for name, kind in (
        ("interval_n", sa.Integer()), ("unit_id", sa.Integer()),
        ("unit_has_day_of_month", sa.Boolean()), ("max_per_month", sa.SmallInteger()),
        ("placement_id", sa.Integer()), ("shift_id", sa.Integer()), ("starts_on", sa.Date()),
        ("nominal_day", sa.SmallInteger()), ("weekday_reading", sa.String(length=10)),
        ("starts_at_place", sa.Integer()), ("rhythm_starts_at_place", sa.Integer()),
    ):
        op.add_column(_RULES, sa.Column(name, kind, nullable=True), schema="budget")
    by_rule: dict[int, list[dict]] = {}
    for row in bind.execute(sa.text(
        "SELECT * FROM budget.recurrence_stretches ORDER BY rule_id, from_place"
    )).mappings():
        by_rule.setdefault(row["rule_id"], []).append(dict(row))
    rules = sa.table(
        _RULES,
        *(sa.column(name) for name in (
            "id", *_TERMS, "starts_at_place", "rhythm_starts_at_place",
        )),
        schema="budget",
    )
    for rule_id, sets in by_rule.items():
        bind.execute(sa.update(rules).where(rules.c.id == rule_id).values(
            starts_at_place=sets[-1]["from_place"],
            rhythm_starts_at_place=_where_its_repeat_began(sets),
            **{name: sets[-1][name] for name in _TERMS},
        ))
    empty = "SELECT id FROM budget.recurrence_rules WHERE starts_on IS NULL"
    left = bind.execute(sa.text(empty)).scalars().all()
    if left:
        raise RuntimeError(
            f"b3e7d14a9c52: rules {left} hold no terms to put back.  List them with: {empty}"
        )
    for name in (*_TERMS, "starts_at_place", "rhythm_starts_at_place"):
        if name in ("max_per_month", "nominal_day", "weekday_reading"):
            continue
        op.alter_column(
            _RULES, name, nullable=False, schema="budget",
            server_default=(
                sa.text("1")
                if name in ("interval_n", "starts_at_place", "rhythm_starts_at_place")
                else None
            ),
        )
    for name, says in {
        **_CHECKS,
        "positive_starts_at_place": "starts_at_place >= 1",
        "rhythm_starts_at_place_range": "rhythm_starts_at_place BETWEEN 1 AND starts_at_place",
        "valid_window": "end_date IS NULL OR end_date >= starts_on OR starts_at_place > 1",
    }.items():
        op.create_check_constraint(f"ck_{_RULES}_{name}", _RULES, says, schema="budget")
    for name, columns, target in _term_keys():
        table, *_ = target[0].rsplit(".", 1)
        op.create_foreign_key(
            f"fk_{_RULES}_{name}", _RULES, table.split(".")[1], columns,
            [column.rsplit(".", 1)[1] for column in target],
            source_schema="budget", referent_schema="ref", ondelete="RESTRICT",
        )
    op.drop_table(_STRETCHES, schema="budget")
    for name in _END_CHECKS:
        op.drop_constraint(f"ck_{_RULES}_{name}", _RULES, schema="budget", type_="check")
    op.drop_column(_RULES, "end_from_place", schema="budget")
