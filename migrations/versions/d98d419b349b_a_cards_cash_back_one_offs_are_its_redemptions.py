"""a card's cash-back one-offs are rows of its Cash back item

Revision ID: d98d419b349b
Revises: b5c8e2d7f914
Create Date: 2026-12-22

step#1038, task#5677; **ruling#5568** ("The card owns one 'Cash back' item,
and every redemption is an entry under it").  It moves data and changes no
schema.

**What it moves.**  Until this step the statement import recorded a line the
card's own statement calls cash back as an income ONE-OFF of its own: a
rule-less definition and its one placed row, matched to the line
(``statement_match._uncategorized.mint_uncategorized``).  Since step#1038 it
records such a line as a row of the card's Cash back item
(``card_cash_back.place_redemption``).  This revision makes every existing
redemption what the import now writes, so one card's redemptions are never
split across the two shapes.  A row moves when all of these hold:

* it is an INCOME row on a credit card (its account type
  ``has_revolving_credit``), and live: the database refuses to hide a row
  that holds a movement (ruling **R-CC92**,
  ``app.deleted_row_infrastructure``), and a matched row holds the movement
  its match names, so no deleted row is ever one;
* it is a one-off: its definition has no repeat, holds no other row, deleted
  rows counted, and is no card's Cash back item already;
* the match its movement belongs to names no other row, and names a bank
  line, every one of which is CASH BACK by the rule the import itself asks
  (``CreationBars.redeems_cash_back`` beside ``is_inflow``): money coming in
  (``amount > 0``, ``statement_match._rules.is_inflow``'s convention), on a
  card, whose merchant -- the one the line's earliest naming sighting states,
  ruling **R-BI16** -- is one some sighting on that card names in its source's
  own cash-back words (``statement_match.SOURCE_WORDS``, read the way
  ``_vocabulary.filed_merchants`` reads it).

**What each row becomes** is what ``place_redemption`` writes: a row of the
card's item, named and filed as the item is (the definition's derived fields,
``recurrence_engine._amounts.unruled_row_fields``), OWNING its figure with
``is_override`` beside it (ruling **R-BAL43**'s shape for one occurrence of a
many-row definition).  The figure is the one the row had: its own where it
owned one, else its definition's version in effect on its due date (the newest
at or before it, else the earliest: ``template_amount_service.amount_as_of``'s
rule, as ``596408fab6f1`` spells it in SQL).  A card with no item is given one
first, as ``card_cash_back.cash_back_item_for`` makes it: named
``CASH_BACK_ITEM_NAME``, no category, not an envelope, not shown to a
companion, one ``NO_PRICE`` version dated on the earliest moved row's due
date (the series is flat before its earliest version, so the day prices
nothing), and its ``card_cash_back_items`` link.  The emptied one-off
definitions are then deleted, as a rule-less definition with no row defines
nothing (ruling **R-BAL27**); their price series go with them by cascade.

**What stays as it was**: the row's id, paycheck, due date and the occurrence
it answers, status, settle day and its basis, its movements, the match and its
members, and the match's record of having CREATED the row.  The row's
``version_id`` is not moved, so that record's ``created_version_id`` still
says nothing has edited the row since its act, and undoing the match takes the
row back whole, as it takes back one the import placed under the item
(``statement_match._release``).  No balance moves: a settled row is worth its
movements, untouched here, and its plan figure is restated to the cent.

**What does not stay**: the one-off's own name (the bank's words, which the
line keeps) and its category.  The item has one category for all its rows,
none when it is made, and the import files a cash-back line under the item
whatever the owner had answered for that merchant (ruling#5675), so a moved
row carries the item's, as a line imported today would.

**It refuses, naming each row and changing nothing**, where moving would merge
or guess money:

* two moved rows, or a moved row and one the card's item already holds, on one
  card, scenario and day: the item holds one row a day
  (``idx_transactions_template_scenario_occurrence``), as ``place_redemption``
  refuses a second;
* a row whose match names a cash-back line and another line or another row
  besides (a group the owner built by hand): the row is in part something
  other than a redemption, or the cash back is in part another row's, and only
  the owner can say how much.  Several cash-back lines on one row are not
  refused: the item's own sentence for a card that redeemed twice in a day is
  to state the two on one row (``place_redemption``).

**It does not reach a cash-back line filed as something other than an income
one-off** (a refund into an envelope, by an envelope answer the owner stored
for that merchant): no such row is an income row of the card.

**The downgrade** moves every row of every Cash back item back to a one-off of
its own, as the import made one before this step: named as its line's merchant
label (the line's merchant, else what the bank calls the line now:
``statement_match.merchant_label``), filed under the category the row carries,
priced by one version of the row's figure dated on its due date, and no longer
an override (ruling **R-BAL28**).  A row whose match names several lines takes
the label of the earliest posted.  It then deletes the emptied items, and their
links with them, so the revision below (``b5c8e2d7f914``) can drop the table.
It REFUSES, naming each and changing nothing, while any item row matches no
bank line (a redemption added by hand, task#5577): such a row has no line to
take a name from, and the shape the downgrade restores held none.  It loses
the item's own name and category, which the restored shape has no place for.

**Imports from ``app``**, where this chain's revisions are often
self-contained: the item's name and price (``app.services.card_cash_back``),
the source words (``app.services.statement_match``) and the two reference
names (``app.enums``).  Each is the value the application holds, so the rows
this revision moves are the ones the import calls cash back, and the item it
makes is the one the producer makes; the construction ``b5c8e2d7f914`` uses
for its trigger's SQL.

**No ``Review:`` line is owed**: no drop, rename, type change or constraint
removal, in either direction (``docs/coding-standards.md``, Migrations).
"""
from alembic import op
import sqlalchemy as sa

from app.enums import AmountSourceEnum, TxnTypeEnum
from app.services.card_cash_back import CASH_BACK_ITEM_NAME, NO_PRICE
from app.services.statement_match import SOURCE_WORDS


# Revision identifiers, used by Alembic.
revision = 'd98d419b349b'
down_revision = 'b5c8e2d7f914'
branch_labels = None
depends_on = None


#: The income type's id, resolved by NAME in the statement that uses it (a
#: migration cannot read ``app.ref_cache``), the construction ``596408fab6f1``
#: uses.
_INCOME_SQL = "(SELECT id FROM ref.transaction_types WHERE name = :income)"

#: The definition-priced declaration's id, the same way.
_TEMPLATE_SOURCE_SQL = "(SELECT id FROM ref.amount_sources WHERE name = :template)"

#: The version of definition ``{definition}`` in effect on ``{day}``: the
#: newest at or before it, else the earliest (``amount_as_of``'s rule).
_IN_EFFECT_SQL = """
    COALESCE(
        (SELECT v.amount FROM budget.template_amount_versions v
          WHERE v.transaction_template_id = {definition}
            AND v.effective_date <= {day}
          ORDER BY v.effective_date DESC, v.id DESC LIMIT 1),
        (SELECT v.amount FROM budget.template_amount_versions v
          WHERE v.transaction_template_id = {definition}
          ORDER BY v.effective_date ASC, v.id ASC LIMIT 1))
"""

#: The figure row ``t`` holds: its own, else its definition's in effect on its
#: due date.
_FIGURE_SQL = (
    "CASE WHEN t.amount_source_id IS NULL THEN t.estimated_amount ELSE "
    + _IN_EFFECT_SQL.format(definition="t.template_id", day="t.due_date")
    + " END"
)

#: Each bank line with the merchant it answers with, the earliest naming
#: sighting's by the act order (ruling R-BI16), and its own figure.  Not
#: narrowed to cards here: a match's lines are on its account
#: (``fk_statement_match_members_line_account``), which is the account of the
#: row whose movement it names, and the rows are narrowed to cards below.
_LINES_SQL = """
    line AS (
        SELECT l.id AS line_id, l.account_id, l.amount,
               (SELECT s.merchant_id
                  FROM budget.statement_line_sightings s
                  JOIN budget.statement_imports i
                    ON i.id = s.import_id AND i.account_id = s.account_id
                  JOIN budget.merchants m
                    ON m.id = s.merchant_id AND m.account_id = s.account_id
                 WHERE s.line_id = l.id AND s.account_id = l.account_id
                 ORDER BY i.created_at, i.id
                 LIMIT 1) AS merchant_id
          FROM budget.bank_statement_lines l
    )
"""

#: Every line the import calls cash back on a card: its merchant is one a
#: sighting on its account names in its source's cash-back words, and the
#: money comes in.
_CASH_BACK_LINES_SQL = f"""
    word AS (
        SELECT src.id AS source_id, w.pattern
          FROM unnest(CAST(:word_sources AS text[]),
                      CAST(:word_patterns AS text[])) AS w(source, pattern)
          JOIN ref.statement_sources src ON src.name = w.source
    ),
    {_LINES_SQL},
    cash_back_merchant AS (
        SELECT DISTINCT cl.account_id, cl.merchant_id
          FROM line cl
          JOIN budget.statement_line_sightings s
            ON s.line_id = cl.line_id AND s.account_id = cl.account_id
          JOIN budget.statement_imports i
            ON i.id = s.import_id AND i.account_id = s.account_id
          JOIN budget.merchants m
            ON m.id = s.merchant_id AND m.account_id = s.account_id
          JOIN word w ON w.source_id = i.source_id AND m.name LIKE w.pattern
         WHERE cl.merchant_id IS NOT NULL
    ),
    cash_back_line AS (
        SELECT cl.line_id
          FROM line cl
          JOIN cash_back_merchant c
            ON c.account_id = cl.account_id AND c.merchant_id = cl.merchant_id
         WHERE cl.amount > 0
    )
"""

#: Each row's bank lines: those the match its movements belong to names.
_ROW_LINES_SQL = """
    row_line AS (
        SELECT DISTINCT e.transaction_id, ml.bank_statement_line_id AS line_id
          FROM budget.transaction_entries e
          JOIN budget.statement_match_members me
            ON me.transaction_entry_id = e.id
          JOIN budget.statement_match_members ml
            ON ml.match_id = me.match_id
           AND ml.bank_statement_line_id IS NOT NULL
         WHERE e.transaction_id IS NOT NULL
    )
"""

#: Every live income one-off on a card whose match names a cash-back line:
#: ``only_cash_back`` says whether every line it names is one, and ``alone``
#: whether it names no movement of another row (or of no row: a transfer's).
_CASH_BACK_ONE_OFFS_SQL = f"""
    WITH {_CASH_BACK_LINES_SQL}, {_ROW_LINES_SQL}
    SELECT t.id, t.account_id, t.scenario_id, t.occurs_on, t.due_date,
           t.template_id,
           bool_and(cb.line_id IS NOT NULL) AS only_cash_back,
           NOT EXISTS (
               SELECT 1
                 FROM budget.transaction_entries e
                 JOIN budget.statement_match_members me
                   ON me.transaction_entry_id = e.id
                 JOIN budget.statement_match_members om
                   ON om.match_id = me.match_id
                  AND om.transaction_entry_id IS NOT NULL
                 JOIN budget.transaction_entries oe
                   ON oe.id = om.transaction_entry_id
                WHERE e.transaction_id = t.id
                  AND oe.transaction_id IS DISTINCT FROM t.id
           ) AS alone
      FROM budget.transactions t
      JOIN budget.accounts a ON a.id = t.account_id
      JOIN ref.account_types k ON k.id = a.account_type_id
      JOIN row_line rl ON rl.transaction_id = t.id
      LEFT JOIN cash_back_line cb ON cb.line_id = rl.line_id
     WHERE k.has_revolving_credit
       AND t.template_id IS NOT NULL
       AND t.transaction_type_id = {_INCOME_SQL}
       AND NOT EXISTS (SELECT 1 FROM budget.recurrence_rules r
                        WHERE r.transaction_template_id = t.template_id)
       AND NOT EXISTS (SELECT 1 FROM budget.transactions o
                        WHERE o.template_id = t.template_id AND o.id <> t.id)
       AND NOT EXISTS (SELECT 1 FROM budget.card_cash_back_items ci
                        WHERE ci.transaction_template_id = t.template_id)
     GROUP BY t.id
    HAVING bool_or(cb.line_id IS NOT NULL)
     ORDER BY t.id
"""

#: The occurrences each card's item already answers: its live dated rows.
_ITEM_OCCURRENCES_SQL = """
    SELECT t.id, ci.card_account_id, t.scenario_id, t.occurs_on
      FROM budget.card_cash_back_items ci
      JOIN budget.transactions t ON t.template_id = ci.transaction_template_id
     WHERE NOT t.is_deleted AND t.occurs_on IS NOT NULL
     ORDER BY t.id
"""

#: The cards in ``:cards`` that hold an item already.
_HELD_ITEMS_SQL = """
    SELECT card_account_id FROM budget.card_cash_back_items
     WHERE card_account_id = ANY(CAST(:cards AS integer[]))
"""

_MAKE_ITEM_SQL = f"""
    INSERT INTO budget.transaction_templates (
        user_id, account_id, category_id, transaction_type_id, name,
        is_envelope, companion_visible, is_active, sort_order, version_id
    )
    SELECT a.user_id, a.id, NULL, {_INCOME_SQL}, :name,
           FALSE, FALSE, TRUE, 0, 1
      FROM budget.accounts a
     WHERE a.id = :card
    RETURNING id, user_id
"""

_PRICE_ITEM_SQL = """
    INSERT INTO budget.template_amount_versions (
        transaction_template_id, effective_date, amount
    ) VALUES (:item, :priced_from, :price)
"""

_LINK_ITEM_SQL = """
    INSERT INTO budget.card_cash_back_items (
        card_account_id, transaction_template_id, user_id
    ) VALUES (:card, :item, :user_id)
"""

#: Each moved row under its card's item, named and filed as the item is,
#: owning the figure it had.  Every expression reads the row as it was, so
#: ``t.template_id`` in the figure is the one-off's.
_REHOME_SQL = f"""
    UPDATE budget.transactions AS t
       SET template_id = d.id,
           name = d.name,
           category_id = d.category_id,
           estimated_amount = {_FIGURE_SQL},
           amount_source_id = NULL,
           is_override = TRUE
      FROM budget.card_cash_back_items ci
      JOIN budget.transaction_templates d ON d.id = ci.transaction_template_id
     WHERE ci.card_account_id = t.account_id
       AND t.id = ANY(CAST(:rows AS integer[]))
"""

_DELETE_DEFINITIONS_SQL = """
    DELETE FROM budget.transaction_templates WHERE id = ANY(CAST(:definitions AS integer[]))
"""

#: Every row of every Cash back item, its figure and the label of the earliest
#: posted line its match names, or NULL where it names none.
_ITEM_ROWS_SQL = f"""
    WITH {_ROW_LINES_SQL}
    SELECT t.id, t.account_id, t.due_date,
           {_FIGURE_SQL} AS figure,
           (SELECT COALESCE(
                       (SELECT m.name
                          FROM budget.statement_line_sightings s
                          JOIN budget.statement_imports i
                            ON i.id = s.import_id AND i.account_id = s.account_id
                          JOIN budget.merchants m
                            ON m.id = s.merchant_id AND m.account_id = s.account_id
                         WHERE s.line_id = l.id AND s.account_id = l.account_id
                         ORDER BY i.created_at, i.id
                         LIMIT 1),
                       (SELECT s.description
                          FROM budget.statement_line_sightings s
                          JOIN budget.statement_imports i
                            ON i.id = s.import_id AND i.account_id = s.account_id
                         WHERE s.line_id = l.id AND s.account_id = l.account_id
                         ORDER BY i.created_at DESC, i.id DESC
                         LIMIT 1))
              FROM row_line rl
              JOIN budget.bank_statement_lines l ON l.id = rl.line_id
             WHERE rl.transaction_id = t.id
             ORDER BY l.posted_on, l.id
             LIMIT 1) AS label
      FROM budget.card_cash_back_items ci
      JOIN budget.transactions t ON t.template_id = ci.transaction_template_id
     ORDER BY t.id
"""

#: A one-off definition for item row ``:row``, as the import made one.
_MAKE_ONE_OFF_SQL = """
    INSERT INTO budget.transaction_templates (
        user_id, account_id, category_id, transaction_type_id, name,
        is_envelope, companion_visible, is_active, sort_order, version_id
    )
    SELECT t.user_id, t.account_id, t.category_id, t.transaction_type_id,
           :name, FALSE, FALSE, TRUE, 0, 1
      FROM budget.transactions t
     WHERE t.id = :row
    RETURNING id
"""

_PRICE_ONE_OFF_SQL = """
    INSERT INTO budget.template_amount_versions (
        transaction_template_id, effective_date, amount
    ) VALUES (:definition, :due, :figure)
"""

#: Item row ``:row`` as the only row of its one-off, priced by it.
_RESTORE_ROW_SQL = f"""
    UPDATE budget.transactions
       SET template_id = :definition,
           name = :name,
           estimated_amount = NULL,
           amount_source_id = {_TEMPLATE_SOURCE_SQL},
           is_override = FALSE
     WHERE id = :row
"""

#: Every Cash back item's definition: its link and its series go with it.
_DELETE_ITEMS_SQL = """
    DELETE FROM budget.transaction_templates d
     USING budget.card_cash_back_items ci
     WHERE ci.transaction_template_id = d.id
"""


def _cash_back_words() -> dict:
    """Return the source words for cash back, as two parallel arrays to bind.

    Each pair is one source's reference name and one ``LIKE`` pattern its own
    words for cash back are (``SOURCE_WORDS``), so a pattern is only ever asked
    of the sightings that source recorded.

    Returns:
        ``{"word_sources": [...], "word_patterns": [...]}``.
    """
    pairs = [
        (source.value, pattern)
        for source, words in SOURCE_WORDS.items()
        for pattern in words.cash_back_names
    ]
    return {
        "word_sources": [source for source, _ in pairs],
        "word_patterns": [pattern for _, pattern in pairs],
    }


def cash_back_one_offs(bind) -> list:
    """Return every live income one-off on a card whose match names a cash-back line.

    Module-level so a test can drive it (the chain's pattern).

    Args:
        bind: A SQLAlchemy connection to read through.

    Returns:
        One row per one-off, ascending by id: ``id``, ``account_id``,
        ``scenario_id``, ``occurs_on``, ``due_date``, ``template_id``,
        ``only_cash_back``, whether every line its match names is cash back,
        and ``alone``, whether its match names no other row's movement.  A
        row moves when both hold.
    """
    return bind.execute(
        sa.text(_CASH_BACK_ONE_OFFS_SQL),
        {"income": TxnTypeEnum.INCOME.value, **_cash_back_words()},
    ).all()


def refusals(bind, one_offs: list) -> list:
    """Return why the upgrade cannot move *one_offs*, one sentence per refusal.

    The two refusals the module docstring names, asked of the database before
    anything is written: a match that names another line or another row beside
    the cash back, and two redemptions on one card, scenario and day, counting
    the rows the card's item already holds.

    Args:
        bind: A SQLAlchemy connection to read through.
        one_offs: :func:`cash_back_one_offs`' rows.

    Returns:
        The sentences, empty when every row can move.
    """
    found = [
        f"transaction {row.id} on card {row.account_id} is matched to a cash "
        f"back line together with another line or another row"
        for row in one_offs if not (row.only_cash_back and row.alone)
    ]
    by_day: dict = {}
    held = bind.execute(sa.text(_ITEM_OCCURRENCES_SQL)).all()
    moving = [
        (row.id, row.account_id, row.scenario_id, row.occurs_on)
        for row in one_offs if row.occurs_on is not None
    ]
    for row_id, card, scenario, day in [*held, *moving]:
        by_day.setdefault((card, scenario, day), []).append(row_id)
    found.extend(
        f"transactions {', '.join(str(row_id) for row_id in row_ids)} are "
        f"cash back on card {card} on {day} (scenario {scenario}), and its "
        f"Cash back item holds one row a day"
        for (card, scenario, day), row_ids in by_day.items()
        if len(row_ids) > 1
    )
    return found


def rehome(bind, one_offs: list) -> tuple:
    """Move *one_offs* under their cards' Cash back items; delete their emptied definitions.

    The writes of the upgrade, module-level so a test can drive them.  A card
    with no item is given one first; the rows then move in one statement, so
    ``ck_transactions_amount_ownership`` sees each whole.

    Args:
        bind: A SQLAlchemy connection to write through.
        one_offs: :func:`cash_back_one_offs`' rows, every one of which
            :func:`refusals` has passed.

    Returns:
        ``(moved, made)``: how many rows moved, and how many items were made.
    """
    priced_from: dict = {}
    for row in one_offs:
        priced_from[row.account_id] = min(
            row.due_date, priced_from.get(row.account_id, row.due_date),
        )
    held = set(bind.execute(
        sa.text(_HELD_ITEMS_SQL), {"cards": sorted(priced_from)},
    ).scalars())
    made = 0
    for card in sorted(set(priced_from) - held):
        item = bind.execute(
            sa.text(_MAKE_ITEM_SQL),
            {
                "income": TxnTypeEnum.INCOME.value,
                "name": CASH_BACK_ITEM_NAME,
                "card": card,
            },
        ).one()
        bind.execute(sa.text(_PRICE_ITEM_SQL), {
            "item": item.id, "priced_from": priced_from[card],
            "price": NO_PRICE,
        })
        bind.execute(sa.text(_LINK_ITEM_SQL), {
            "card": card, "item": item.id, "user_id": item.user_id,
        })
        made += 1
    moved = bind.execute(
        sa.text(_REHOME_SQL), {"rows": [row.id for row in one_offs]},
    ).rowcount
    bind.execute(
        sa.text(_DELETE_DEFINITIONS_SQL),
        {"definitions": [row.template_id for row in one_offs]},
    )
    return moved, made


def restore_one_offs(bind, item_rows: list) -> int:
    """Make each of *item_rows* the only row of a one-off of its own; delete the items.

    The writes of the downgrade, module-level so a test can drive them.

    Args:
        bind: A SQLAlchemy connection to write through.
        item_rows: Every row of every Cash back item (``_ITEM_ROWS_SQL``),
            each naming a line.

    Returns:
        How many items were deleted.
    """
    for row in item_rows:
        definition = bind.execute(
            sa.text(_MAKE_ONE_OFF_SQL), {"row": row.id, "name": row.label},
        ).scalar_one()
        bind.execute(sa.text(_PRICE_ONE_OFF_SQL), {
            "definition": definition, "due": row.due_date,
            "figure": row.figure,
        })
        bind.execute(sa.text(_RESTORE_ROW_SQL), {
            "definition": definition, "name": row.label, "row": row.id,
            "template": AmountSourceEnum.TEMPLATE.value,
        })
    return bind.execute(sa.text(_DELETE_ITEMS_SQL)).rowcount


def upgrade():
    """Move every cash-back one-off on a card under the card's Cash back item.

    Raises:
        RuntimeError: Where :func:`refusals` finds a row it cannot move,
            naming each.  Nothing has been changed.
    """
    bind = op.get_bind()
    one_offs = cash_back_one_offs(bind)
    refused = refusals(bind, one_offs)
    if refused:
        raise RuntimeError(
            f"d98d419b349b: {len(refused)} cash back row(s) cannot be moved "
            f"under their card's Cash back item: {'; '.join(refused)}.  "
            f"Leave each card one row a day, holding every cash back line of "
            f"that day, and each match naming only cash back, then upgrade "
            f"again.  Nothing was changed."
        )
    moved, made = rehome(bind, one_offs)
    print(
        f"d98d419b349b: moved {moved} cash back row(s) under their cards' "
        f"Cash back items, making {made} item(s)."
    )


def downgrade():
    """Move every Cash back item's rows back to one-offs of their own; delete the items.

    Raises:
        RuntimeError: While any item row matches no bank line, naming each.
            Nothing has been changed.
    """
    bind = op.get_bind()
    item_rows = bind.execute(sa.text(_ITEM_ROWS_SQL)).all()
    unmatched = [row for row in item_rows if row.label is None]
    if unmatched:
        named = ", ".join(
            f"transaction {row.id} on card {row.account_id}" for row in unmatched
        )
        raise RuntimeError(
            f"Cannot downgrade past d98d419b349b: {len(unmatched)} cash back "
            f"row(s) match no bank line ({named}), and the shape it restores "
            f"names each one-off for its line.  Match each to its line, or "
            f"delete it, then downgrade again.  Nothing was changed."
        )
    deleted = restore_one_offs(bind, item_rows)
    print(
        f"d98d419b349b: moved {len(item_rows)} cash back row(s) back to "
        f"one-offs of their own, deleting {deleted} Cash back item(s)."
    )
