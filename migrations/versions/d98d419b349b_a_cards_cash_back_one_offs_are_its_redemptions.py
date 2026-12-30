"""a card's cash-back one-offs are redemptions under its Cash back item

Revision ID: d98d419b349b
Revises: b5c8e2d7f914
Create Date: 2026-12-22

step#1038, task#5677 and task#5815; **ruling#5568** ("The card owns one 'Cash
back' item, and every redemption is an entry under it") and **ruling#5812**
("the Cash back item becomes a spending item whose entries are money back").
It moves data and changes no schema.

**What it moves.**  Until step#1038 the statement import recorded a line the
card's own statement calls cash back as an income ONE-OFF of its own: a
rule-less definition and its one placed row, matched to the line
(``statement_match._uncategorized.mint_uncategorized``).  Since step#1038 it
records such a line as an entry below zero under the card's Cash back item
(``card_cash_back.place_redemption``).  This revision makes such a one-off
what the import now writes.  A row moves when all of these hold:

* it is an INCOME row on a credit card (its account type
  ``has_revolving_credit``), and live: the database refuses to hide a row
  that holds a movement (ruling **R-CC92**,
  ``migrations._deleted_row_infrastructure``), and a matched row holds the movement
  its match names, so no deleted row is ever one;
* it is a one-off: its definition has no repeat, and holds no other row,
  deleted rows counted;
* the match its movement belongs to names no other row, and names a bank
  line, every one of which is CASH BACK by the rule the import itself asks
  (``CreationBars.redeems_cash_back`` beside ``is_inflow``): money coming in
  (``amount > 0``, ``statement_match._rules.is_inflow``'s convention), on a
  card, whose merchant -- the one the line's earliest naming sighting states,
  ruling **R-BI16** -- is one some sighting on that card names in its source's
  own cash-back words (``statement_match.SOURCE_WORDS``, read the way
  ``_vocabulary.filed_merchants`` reads it).

**What each becomes** is what ``place_redemption`` writes.  The one-off's
payment BECOMES the redemption: the same movement, its figure below zero (an
income row's movement is money in as it is stored, an expense row's as its
negative: ``cash_ledger.movement_figure_for``), a purchase rather than its
row's settlement record, its figure ``observed``, and named as the one-off
was, for the bank's merchant.  It moves under the item's row for the same
paycheck, made here where the paycheck holds none: named, filed and priced as
the item is, due on the paycheck's first day (``one_off.place_row_of``), Paid,
and closed on the day of the earliest redemption it takes.  A card with no
item is given one first, as ``card_item.card_item_for`` makes it:
named as ``CARD_ITEM_WORDS`` names it, an expense envelope with no category, not shown
to a companion, its first price ``NO_PRICE``, and its ``card_cash_back_items``
link.  A first price has no date (``7c2e9f4b1d60``, step#5313), so neither
direction here writes one.  The emptied one-offs are then deleted, rows and definitions, as a
rule-less definition with no row defines nothing (ruling **R-BAL27**); their
price series go with them by cascade.

**What stays as it was**: the movement's id, account, figure, settle day and
its basis, and the match with its members, which name the movement.  So no
balance moves: the card's money is its movements, and an income row's $15.00
and an expense row's -$15.00 are the same $15.00 onto the card.  What an undo
of the match would take back stays too: the act's record of having CREATED the
one-off becomes its record of having created the redemption, and, on the
earliest redemption of a row made here, the row, exactly as the import now
records them (``statement_match._creations.created_with_its_row``).  A one-off
the owner had edited since its act is one the undo refuses to take
(``statement_match._release``), and its redemption still is: the edit its row's
``version_id`` counted is counted on the movement's.

**What does not stay**: the one-off's category and any note on it.  The item
has one category for all its redemptions, none when it is made, and the import
files a cash-back line under the item whatever the owner had answered for that
merchant (ruling#5675), so a moved redemption carries the item's, as a line
imported today would.

**It refuses, naming each row and changing nothing**, a row whose match names
a cash-back line and another line or another row besides (a group the owner
built by hand): the row is in part something other than a redemption, or the
cash back is in part another row's, and only the owner can say how much.  And
a row the owner set back to Projected with its match standing: the owner says
the money has not come and the matched line says it has, and a redemption
under the item is always one that happened.  Several cash-back lines on one
row are not refused: they are one redemption of their sum, as the owner's
match says.

**What it does not reach, so a card can hold cash back that is not under its
item after it:**

* a cash-back line filed as something other than an income one-off: a refund
  into an envelope, by an envelope answer the owner stored for that merchant,
  or an income row whose definition repeats or holds another row.  It stays as
  the owner filed it, and nothing reads it as a redemption;
* a cash-back line no match names, still waiting on Reconcile: nothing says
  which row records it, or that one does, so nothing is moved.  Added there
  afterwards, it is recorded under the item.

**The downgrade** gives each redemption back a one-off of its own, as the
import made one before this step: an income definition and its one row, named
as its line's merchant label (the line's merchant, else what the bank calls
the line now: ``statement_match.merchant_label``), filed under the category
its item has, its figure for its first price,
due and Received that day, with the same movement as its settlement record.  A
redemption whose match names several lines takes the label of the earliest
posted.  It then deletes the items, their emptied rows and their links, so the
revision below (``b5c8e2d7f914``) can drop the table.  It REFUSES, naming each
and changing nothing, while any entry under an item matches no bank line (a
redemption recorded by hand, task#5577), which has no line to take a name
from, or carries no bank day, which a Received row needs, or is not money back
(cash back the card took back, task#5679, or a figure the owner edited above
zero), which no income row can state.  It
loses the item's own name, and any note on its rows, which the restored shape
has no place for.

**Imports from ``app``**, where this chain's revisions are often
self-contained: the item's name and price (``app.services.card_item``),
the source words (``app.services.statement_match``) and the reference names
(``app.enums``).  Each is the value the application holds, so the rows this
revision moves are the ones the import calls cash back, and the item it makes
is the one the producer makes; the construction ``b5c8e2d7f914`` uses for its
trigger's SQL.

**No ``Review:`` line is owed**: no drop, rename, type change or constraint
removal, in either direction (``docs/coding-standards.md``, Migrations).
"""
from alembic import op
import sqlalchemy as sa

from app.enums import (
    AmountSourceEnum,
    CardItemKindEnum,
    StatusEnum,
    TxnTypeEnum,
)
from app.services.card_item import CARD_ITEM_WORDS, NO_PRICE
from app.services.statement_match import SOURCE_WORDS


# Revision identifiers, used by Alembic.
revision = 'd98d419b349b'
down_revision = 'b5c8e2d7f914'
branch_labels = None
depends_on = None


#: The two ``ref.movement_figure_sources`` this revision writes: a figure the bank showed, and
#: one worked out as the row was paid.  Spelled here since ``e4a91c6d7f38`` drops that table and
#: the application holds no name for its rows.
_OBSERVED = "observed"
_RESOLVED = "resolved"

#: The reference ids this revision writes, resolved by NAME in the statement
#: that uses each (a migration cannot read ``app.ref_cache``), the construction
#: ``596408fab6f1`` uses.  :func:`_names` binds every one.
_INCOME_SQL = "(SELECT id FROM ref.transaction_types WHERE name = :income)"
_EXPENSE_SQL = "(SELECT id FROM ref.transaction_types WHERE name = :expense)"
_PAID_SQL = "(SELECT id FROM ref.statuses WHERE name = :paid)"
_RECEIVED_SQL = "(SELECT id FROM ref.statuses WHERE name = :received)"
_TEMPLATE_SOURCE_SQL = "(SELECT id FROM ref.amount_sources WHERE name = :template)"
_OBSERVED_SQL = "(SELECT id FROM ref.movement_figure_sources WHERE name = :observed)"
_RESOLVED_SQL = "(SELECT id FROM ref.movement_figure_sources WHERE name = :resolved)"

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
    SELECT t.id, t.account_id, t.template_id,
           t.settled_on IS NOT NULL AS settled,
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
       AND t.transaction_type_id = {_INCOME_SQL}
       AND NOT EXISTS (SELECT 1 FROM budget.recurrence_rules r
                        WHERE r.transaction_template_id = t.template_id)
       AND NOT EXISTS (SELECT 1 FROM budget.transactions o
                        WHERE o.template_id = t.template_id AND o.id <> t.id)
     GROUP BY t.id
    HAVING bool_or(cb.line_id IS NOT NULL)
     ORDER BY t.id
"""

#: The cards the one-offs in ``:rows`` are on that hold no item yet.
_CARDS_WITH_NO_ITEM_SQL = """
    SELECT DISTINCT t.account_id
      FROM budget.transactions t
     WHERE t.id = ANY(CAST(:rows AS integer[]))
       AND NOT EXISTS (SELECT 1 FROM budget.card_cash_back_items ci
                        WHERE ci.card_account_id = t.account_id)
     ORDER BY t.account_id
"""

_MAKE_ITEM_SQL = f"""
    INSERT INTO budget.transaction_templates (
        user_id, account_id, category_id, transaction_type_id, name,
        is_envelope, companion_visible, is_active, sort_order, version_id
    )
    SELECT a.user_id, a.id, NULL, {_EXPENSE_SQL}, :name,
           TRUE, FALSE, TRUE, 0, 1
      FROM budget.accounts a
     WHERE a.id = :card
    RETURNING id, user_id
"""

#: A definition's first price, which has no date.
_FIRST_PRICE_SQL = """
    INSERT INTO budget.template_amount_versions (
        transaction_template_id, effective_date, amount
    ) VALUES (:definition, NULL, :amount)
"""

_LINK_ITEM_SQL = """
    INSERT INTO budget.card_cash_back_items (
        card_account_id, transaction_template_id, user_id
    ) VALUES (:card, :item, :user_id)
"""

#: One row of its card's item for each card, scenario and paycheck the one-offs
#: in ``:rows`` are in and the item holds no live row in, closed on the day of
#: the earliest of them.
_PLACE_ROWS_SQL = f"""
    INSERT INTO budget.transactions (
        user_id, account_id, template_id, pay_period_id, scenario_id,
        status_id, name, category_id, transaction_type_id,
        estimated_amount, amount_source_id, due_date, occurs_on,
        settled_on, settled_day_basis_id, is_override, is_deleted, version_id
    )
    SELECT DISTINCT ON (t.account_id, t.scenario_id, t.pay_period_id)
           t.user_id, t.account_id, d.id, t.pay_period_id, t.scenario_id,
           {_PAID_SQL}, d.name, d.category_id, d.transaction_type_id,
           NULL, {_TEMPLATE_SOURCE_SQL}, p.start_date, p.start_date,
           t.settled_on, t.settled_day_basis_id, FALSE, FALSE, 1
      FROM budget.transactions t
      JOIN budget.pay_periods p ON p.id = t.pay_period_id
      JOIN budget.card_cash_back_items ci ON ci.card_account_id = t.account_id
      JOIN budget.transaction_templates d ON d.id = ci.transaction_template_id
     WHERE t.id = ANY(CAST(:rows AS integer[]))
       AND NOT EXISTS (SELECT 1 FROM budget.transactions o
                        WHERE o.template_id = d.id
                          AND o.scenario_id = t.scenario_id
                          AND o.pay_period_id = t.pay_period_id
                          AND NOT o.is_deleted)
     ORDER BY t.account_id, t.scenario_id, t.pay_period_id, t.settled_on, t.id
    RETURNING id
"""

#: Each one-off in ``:rows`` with the item's row for its paycheck, its payment,
#: and whether its act made it and nothing has edited it since.
_MOVES_SQL = """
    SELECT t.id AS one_off, t.name, e.id AS entry, o.id AS item_row,
           c.id AS creation, c.created_version_id = t.version_id AS untouched
      FROM budget.transactions t
      JOIN budget.transaction_entries e ON e.transaction_id = t.id
      JOIN budget.card_cash_back_items ci ON ci.card_account_id = t.account_id
      JOIN budget.transactions o
        ON o.template_id = ci.transaction_template_id
       AND o.scenario_id = t.scenario_id
       AND o.pay_period_id = t.pay_period_id
       AND NOT o.is_deleted
      LEFT JOIN budget.statement_match_creations c ON c.transaction_id = t.id
     WHERE t.id = ANY(CAST(:rows AS integer[]))
     ORDER BY t.settled_on, t.id
"""

#: One one-off's payment as the redemption it is.
_REDEEM_SQL = f"""
    UPDATE budget.transaction_entries
       SET transaction_id = :item_row,
           amount = -amount,
           description = :name,
           covers_settlement = FALSE,
           figure_source_id = {_OBSERVED_SQL}
     WHERE id = :entry
"""

#: The act that made the one-off made the redemption; the counter stands as the
#: act left it.
_RECORD_ENTRY_MADE_SQL = """
    UPDATE budget.statement_match_creations c
       SET transaction_id = NULL,
           transaction_entry_id = e.id,
           created_version_id = e.version_id
      FROM budget.transaction_entries e
     WHERE c.id = :creation AND e.id = :entry
"""

#: ...and the item's row :data:`_PLACE_ROWS_SQL` made for it.
_RECORD_ROW_MADE_SQL = """
    INSERT INTO budget.statement_match_creations (
        match_id, account_id, user_id, transaction_id, created_version_id
    )
    SELECT c.match_id, c.account_id, c.user_id, o.id, o.version_id
      FROM budget.statement_match_creations c
      JOIN budget.transactions o ON o.id = :item_row
     WHERE c.id = :creation
"""

#: The owner's edit of a one-off since its act, counted on its movement.
_COUNT_THE_EDIT_SQL = """
    UPDATE budget.transaction_entries SET version_id = version_id + 1
     WHERE id = :entry
"""

_DELETE_ROWS_SQL = """
    DELETE FROM budget.transactions WHERE id = ANY(CAST(:rows AS integer[]))
"""

_DELETE_DEFINITIONS_SQL = """
    DELETE FROM budget.transaction_templates WHERE id = ANY(CAST(:definitions AS integer[]))
"""

#: Every entry under every Cash back item, what it paid out, and the label of
#: the earliest posted line its match names, or NULL where it names none.
_REDEMPTIONS_SQL = """
    WITH entry_line AS (
        SELECT me.transaction_entry_id AS entry_id,
               ml.bank_statement_line_id AS line_id
          FROM budget.statement_match_members me
          JOIN budget.statement_match_members ml
            ON ml.match_id = me.match_id
           AND ml.bank_statement_line_id IS NOT NULL
         WHERE me.transaction_entry_id IS NOT NULL
    )
    SELECT e.id AS entry, t.id AS item_row, t.account_id AS card,
           -e.amount AS paid_out, e.settled_on,
           c.id AS creation, c.created_version_id = e.version_id AS untouched,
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
              FROM entry_line el
              JOIN budget.bank_statement_lines l ON l.id = el.line_id
             WHERE el.entry_id = e.id
             ORDER BY l.posted_on, l.id
             LIMIT 1) AS label
      FROM budget.card_cash_back_items ci
      JOIN budget.transactions t ON t.template_id = ci.transaction_template_id
      JOIN budget.transaction_entries e ON e.transaction_id = t.id
      LEFT JOIN budget.statement_match_creations c ON c.transaction_entry_id = e.id
     ORDER BY e.id
"""

#: A one-off definition for the redemption under ``:item_row``, as the import
#: made one.
_MAKE_ONE_OFF_SQL = f"""
    INSERT INTO budget.transaction_templates (
        user_id, account_id, category_id, transaction_type_id, name,
        is_envelope, companion_visible, is_active, sort_order, version_id
    )
    SELECT t.user_id, t.account_id, t.category_id, {_INCOME_SQL}, :name,
           FALSE, FALSE, TRUE, 0, 1
      FROM budget.transactions t
     WHERE t.id = :item_row
    RETURNING id
"""

#: ...and its one row, Received on the day redemption ``:entry`` settled.
_PLACE_ONE_OFF_SQL = f"""
    INSERT INTO budget.transactions (
        user_id, account_id, template_id, pay_period_id, scenario_id,
        status_id, name, category_id, transaction_type_id,
        estimated_amount, amount_source_id, due_date, occurs_on,
        settled_on, settled_day_basis_id, is_override, is_deleted, version_id
    )
    SELECT t.user_id, t.account_id, d.id, t.pay_period_id, t.scenario_id,
           {_RECEIVED_SQL}, d.name, d.category_id, d.transaction_type_id,
           NULL, {_TEMPLATE_SOURCE_SQL}, e.settled_on, e.settled_on,
           e.settled_on, e.settled_day_basis_id, FALSE, FALSE, 1
      FROM budget.transactions t
      JOIN budget.transaction_entries e ON e.transaction_id = t.id
      JOIN budget.transaction_templates d ON d.id = :definition
     WHERE e.id = :entry
    RETURNING id
"""

#: Redemption ``:entry`` as its one-off's settlement record.
_UNREDEEM_SQL = f"""
    UPDATE budget.transaction_entries
       SET transaction_id = :one_off,
           amount = -amount,
           description = :name,
           purchased_on = settled_on,
           covers_settlement = TRUE,
           figure_source_id = {_RESOLVED_SQL}
     WHERE id = :entry
"""

#: The act that made the redemption made the one-off, at the counter it was
#: placed with.
_RECORD_ONE_OFF_MADE_SQL = """
    UPDATE budget.statement_match_creations c
       SET transaction_entry_id = NULL,
           transaction_id = o.id,
           created_version_id = o.version_id
      FROM budget.transactions o
     WHERE c.id = :creation AND o.id = :one_off
"""

#: The owner's edit of a redemption since its act, counted on its one-off.
_COUNT_THE_EDIT_ON_THE_ROW_SQL = """
    UPDATE budget.transactions SET version_id = version_id + 1 WHERE id = :one_off
"""

#: Every row of every Cash back item, each emptied by then.
_DELETE_ITEM_ROWS_SQL = """
    DELETE FROM budget.transactions t
     USING budget.card_cash_back_items ci
     WHERE ci.transaction_template_id = t.template_id
"""

#: Every Cash back item's definition: its link and its series go with it.
_DELETE_ITEMS_SQL = """
    DELETE FROM budget.transaction_templates d
     USING budget.card_cash_back_items ci
     WHERE ci.transaction_template_id = d.id
"""


def _names(*wanted: str) -> dict:
    """Return the reference names the statements bind, for those *wanted*.

    Args:
        wanted: The parameter names a statement's ``_..._SQL`` ids take.

    Returns:
        ``{parameter: the reference row's name}``.
    """
    names = {
        "income": TxnTypeEnum.INCOME.value,
        "expense": TxnTypeEnum.EXPENSE.value,
        "paid": StatusEnum.DONE.value,
        "received": StatusEnum.RECEIVED.value,
        "template": AmountSourceEnum.TEMPLATE.value,
        "observed": _OBSERVED,
        "resolved": _RESOLVED,
    }
    return {name: names[name] for name in wanted}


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


def cash_back_one_offs(bind: sa.Connection) -> list:
    """Return every live income one-off on a card whose match names a cash-back line.

    Module-level so a test can drive it (the chain's pattern).

    Args:
        bind: A SQLAlchemy connection to read through.

    Returns:
        One row per one-off, ascending by id: ``id``, ``account_id``,
        ``template_id``, ``settled``, whether it carries its day,
        ``only_cash_back``, whether every line its match names is cash back,
        and ``alone``, whether its match names no other row's movement.  A
        row moves when all three hold.
    """
    return bind.execute(
        sa.text(_CASH_BACK_ONE_OFFS_SQL),
        {**_names("income"), **_cash_back_words()},
    ).all()


def refusals(one_offs: list) -> list:
    """Return why the upgrade cannot move *one_offs*, one sentence per refusal.

    The two refusals the module docstring names, asked before anything is
    written: a match that names another line or another row beside the cash
    back, and a row set back to Projected.

    Args:
        one_offs: :func:`cash_back_one_offs`' rows.

    Returns:
        The sentences, empty when every row can move.
    """
    return [
        f"transaction {row.id} on card {row.account_id} is matched to a cash "
        f"back line together with another line or another row"
        for row in one_offs if not (row.only_cash_back and row.alone)
    ] + [
        f"transaction {row.id} on card {row.account_id} is matched to a cash "
        f"back line and set back to Projected"
        for row in one_offs if not row.settled
    ]


def _make_items(bind: sa.Connection, rows: list) -> int:
    """Give each card the one-offs *rows* are on its Cash back item, where it has none.

    Args:
        bind: A SQLAlchemy connection to write through.
        rows: The one-offs' ids.

    Returns:
        How many items were made.
    """
    cards = bind.execute(
        sa.text(_CARDS_WITH_NO_ITEM_SQL), {"rows": rows},
    ).scalars().all()
    for card in cards:
        item = bind.execute(sa.text(_MAKE_ITEM_SQL), {
            **_names("expense"), "card": card,
            "name": CARD_ITEM_WORDS[CardItemKindEnum.CASH_BACK].name,
        }).one()
        bind.execute(sa.text(_FIRST_PRICE_SQL), {
            "definition": item.id, "amount": NO_PRICE,
        })
        bind.execute(sa.text(_LINK_ITEM_SQL), {
            "card": card, "item": item.id, "user_id": item.user_id,
        })
    return len(cards)


def rehome(bind: sa.Connection, one_offs: list) -> tuple:
    """Make *one_offs* redemptions under their cards' Cash back items; delete them.

    The writes of the upgrade, module-level so a test can drive them.

    Args:
        bind: A SQLAlchemy connection to write through.
        one_offs: :func:`cash_back_one_offs`' rows, every one of which
            :func:`refusals` has passed.

    Returns:
        ``(moved, made)``: how many redemptions there are, and how many items
        were made.
    """
    rows = [row.id for row in one_offs]
    made = _make_items(bind, rows)
    # The rows made here that no act is recorded as having made yet: each
    # earliest redemption's act made it, where an act made that one.
    unclaimed = set(bind.execute(
        sa.text(_PLACE_ROWS_SQL), {**_names("paid", "template"), "rows": rows},
    ).scalars())
    moves = bind.execute(sa.text(_MOVES_SQL), {"rows": rows}).all()
    for move in moves:
        bind.execute(sa.text(_REDEEM_SQL), {
            **_names("observed"), "item_row": move.item_row,
            "name": move.name, "entry": move.entry,
        })
        first_in_its_row = move.item_row in unclaimed
        unclaimed.discard(move.item_row)
        if move.creation is None:
            continue
        ids = {"creation": move.creation, "entry": move.entry}
        bind.execute(sa.text(_RECORD_ENTRY_MADE_SQL), ids)
        if first_in_its_row:
            bind.execute(sa.text(_RECORD_ROW_MADE_SQL), {
                "creation": move.creation, "item_row": move.item_row,
            })
        if not move.untouched:
            bind.execute(sa.text(_COUNT_THE_EDIT_SQL), {"entry": move.entry})
    bind.execute(sa.text(_DELETE_ROWS_SQL), {"rows": rows})
    bind.execute(
        sa.text(_DELETE_DEFINITIONS_SQL),
        {"definitions": [row.template_id for row in one_offs]},
    )
    return len(moves), made


def _unplaceable(redemption: sa.Row) -> "str | None":
    """Return why the downgrade cannot give *redemption* a one-off, or ``None``.

    Args:
        redemption: One of ``_REDEMPTIONS_SQL``'s rows.

    Returns:
        What it lacks of an income row named for its bank line, as the end of
        the sentence that names it.
    """
    if redemption.label is None:
        return "matches no bank line"
    if redemption.settled_on is None:
        return "carries no bank day"
    if redemption.paid_out <= 0:
        return "is not money back"
    return None


def restore_one_offs(bind: sa.Connection, redemptions: list) -> int:
    """Make each of *redemptions* a one-off of its own; delete the items.

    The writes of the downgrade, module-level so a test can drive them.

    Args:
        bind: A SQLAlchemy connection to write through.
        redemptions: Every entry under every Cash back item
            (``_REDEMPTIONS_SQL``), each of which :func:`_unplaceable` has
            passed.

    Returns:
        How many items were deleted.
    """
    for redemption in redemptions:
        definition = bind.execute(sa.text(_MAKE_ONE_OFF_SQL), {
            **_names("income"), "item_row": redemption.item_row,
            "name": redemption.label,
        }).scalar_one()
        bind.execute(sa.text(_FIRST_PRICE_SQL), {
            "definition": definition, "amount": redemption.paid_out,
        })
        one_off = bind.execute(sa.text(_PLACE_ONE_OFF_SQL), {
            **_names("received", "template"), "definition": definition,
            "entry": redemption.entry,
        }).scalar_one()
        bind.execute(sa.text(_UNREDEEM_SQL), {
            **_names("resolved"), "one_off": one_off,
            "name": redemption.label, "entry": redemption.entry,
        })
        if redemption.creation is None:
            continue
        bind.execute(sa.text(_RECORD_ONE_OFF_MADE_SQL), {
            "creation": redemption.creation, "one_off": one_off,
        })
        if not redemption.untouched:
            bind.execute(
                sa.text(_COUNT_THE_EDIT_ON_THE_ROW_SQL), {"one_off": one_off},
            )
    bind.execute(sa.text(_DELETE_ITEM_ROWS_SQL))
    return bind.execute(sa.text(_DELETE_ITEMS_SQL)).rowcount


def upgrade():
    """Make every cash-back one-off on a card a redemption under its Cash back item.

    Raises:
        RuntimeError: Where :func:`refusals` finds a row it cannot move,
            naming each.  Nothing has been changed.
    """
    bind = op.get_bind()
    one_offs = cash_back_one_offs(bind)
    refused = refusals(one_offs)
    if refused:
        raise RuntimeError(
            f"d98d419b349b: {len(refused)} cash back row(s) cannot be moved "
            f"under their card's Cash back item: {'; '.join(refused)}.  "
            f"Leave each match naming only cash back and each row "
            f"Received, then upgrade again.  "
            f"Nothing was changed."
        )
    moved, made = rehome(bind, one_offs)
    print(
        f"d98d419b349b: moved {moved} cash back redemption(s) under their "
        f"cards' Cash back items, making {made} item(s)."
    )


def downgrade():
    """Give every redemption back a one-off of its own; delete the Cash back items.

    Raises:
        RuntimeError: While :func:`_unplaceable` finds an entry under an item
            the restored shape cannot hold, naming each.  Nothing has been
            changed.
    """
    bind = op.get_bind()
    redemptions = bind.execute(sa.text(_REDEMPTIONS_SQL)).all()
    stuck = [
        f"entry {row.entry} of transaction {row.item_row} on card {row.card} "
        f"{why}"
        for row in redemptions if (why := _unplaceable(row)) is not None
    ]
    if stuck:
        raise RuntimeError(
            f"Cannot downgrade past d98d419b349b: {len(stuck)} cash back "
            f"redemption(s) have no place in the shape it restores, an income "
            f"row named for its bank line: {'; '.join(stuck)}.  Match each to "
            f"its line, or delete it, then downgrade again.  Nothing was "
            f"changed."
        )
    deleted = restore_one_offs(bind, redemptions)
    print(
        f"d98d419b349b: gave {len(redemptions)} cash back redemption(s) back a "
        f"one-off of their own, deleting {deleted} Cash back item(s)."
    )
