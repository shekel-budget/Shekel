"""The stored ledger's tables go: three budget tables, their four ref tables and their function

Revision ID: 93610f087ad4
Revises: d913d743c78c
Create Date: 2026-12-16 23:20:12
Review: Josh, 2026-11-04 (ruling plan#2911, its option A's part 3: "The tables,
triggers and permissions go, along with the lint rule that guards them, in one
migration with a tested downgrade.")
Destructive: budget.account_postings, budget.journal_entries and
budget.ledger_accounts, ref.posting_kinds, ref.posting_sources,
ref.ledger_account_kinds and ref.ledger_account_classes with their rows, and
the function budget.assert_journal_entry_balanced() are dropped

Plan step **balance:X-ew**'s last leaf (card plan#2915, task plan#4783).  The
app works its double-entry ledger out from the owner's records on every read
(:mod:`app.services.ledger_lines`).  Since plan step plan#2914 nothing reads or
writes the stored copy, and that step's ``d913d743c78c`` deleted its rows, the
audit log keeping each one.  What is left is the empty structure, which this
revision drops.

**What goes, and what goes with it.**  A table takes its indexes, constraints,
sequence, grants and triggers with it: the three audit triggers (one for each
of the three entries ``AUDITED_TABLES`` loses in the same change, so
``EXPECTED_TRIGGER_COUNT`` falls by three) and the deferred
``ck_account_postings_balanced``.  It does not take that trigger's FUNCTION,
so ``budget.assert_journal_entry_balanced()`` is dropped by name.  The four
``ref`` tables go because only these three held a key onto them (measured on
production's catalogue, read-only, 2026-12-16).  The legs go first, then the
entries, then the chart rows, then the reference tables, so each table has no
key onto it by the time it is dropped.  No statement says CASCADE: a key added
onto any of the seven later makes the drop refuse.

**It drops no figure.**  Production ran ``d913d743c78c`` in the release of
2026-12-16 and holds no row in any of the three (read that day, read-only).

**Pending trigger events, measured 2026-12-16** (PostgreSQL 18, the whole chain
run as ``shekel_owner``).  PostgreSQL refuses to drop a table that a trigger
event is still pending on, and a deploy runs every revision it needs in one
transaction:

* ``d913d743c78c`` and these drops in one transaction, over a committed entry
  and its two legs: committed.  The balanced-entry trigger has no DELETE arm,
  so emptying the tables leaves nothing pending.  Up, down, up and then the
  drops, in one transaction: committed.
* Legs INSERTED in the same transaction, then both: refused, ``cannot DROP
  TABLE "account_postings" because it has pending trigger events``.
  ``d913d743c78c`` alone refuses that transaction too (``journal entry 1 has 0
  posting(s); >= 2 required``, at the commit), so this revision closes no path
  that was open.  Only the two June 2026 backfills insert legs on the way up
  (``db239773c2fd``, ``7d63529e4300``), so only a database from before them,
  holding settled money, could meet it; a copy of production from 2026-05-13
  is refused well below here, at ``a7c41f9d2b60``.

**The downgrade recreates the empty structure as ``d913d743c78c`` left it**,
read off production's catalogue on 2026-12-16, which a database built from the
empty chain matches line for line over the seven tables (``pg_dump
--schema-only``, the owner's name aside): every column in its order, every key,
CHECK, index and sequence under its name, ``is_owner_bucket``'s NOT NULL still
under the name it took as ``is_fallback``.  One thing differs: the three
budget tables' id sequences restart at 1, where ``d913d743c78c`` left them past
every id ``system.audit_log`` names for a deleted row (finding plan#4804, step
plan#4803).  With it come:

* **The reference rows**, under the ids production and the chain both hold,
  each sequence set to the last of them.  ``system.audit_log`` keeps the
  deleted rows, which name their kinds and classes by those ids, and
  ``d913d743c78c``'s own downgrade looks the classes and the ``linked`` kind up
  by name.
* **The three audit triggers.**  An earlier image counts at least one audit
  trigger for each table its ``AUDITED_TABLES`` names before its deploy commits
  (``require_audit_triggers``), and its list names these three.
* **The balance function and its deferred trigger**, as ``db239773c2fd`` made
  them.
* **The web login's grants.**  Each table and sequence takes ``shekel_app``'s
  from the default privileges of the role that runs this, ``shekel_owner``
  (``scripts/init_db_role.sql``), and UPDATE and DELETE on the journal's two
  tables are then revoked, as ``e3c23fadb21d`` left them.  The revoke is
  guarded on the role, so a cluster without it downgrades.

**It restores no entry, leg or chart row.**  ``d913d743c78c``'s downgrade, the
next one down, restores each account's own chart row, and the earlier release's
deploy hooks rebuild the rest from the records at its first boot (its docstring
gives the measurement).
"""
from alembic import op


# Revision identifiers, used by Alembic.
revision = "93610f087ad4"
down_revision = "d913d743c78c"
branch_labels = None
depends_on = None


#: The seven tables in the order the upgrade drops them: each holds no key onto
#: it once those before it are gone.
DROPPED_TABLES = (
    "budget.account_postings",
    "budget.journal_entries",
    "budget.ledger_accounts",
    "ref.posting_kinds",
    "ref.posting_sources",
    "ref.ledger_account_kinds",
    "ref.ledger_account_classes",
)

#: The function the balanced-entry trigger ran, which dropping its table leaves.
DROP_BALANCE_FUNCTION_SQL = "DROP FUNCTION budget.assert_journal_entry_balanced()"

#: The four reference tables.  Their keys are unnamed, taking PostgreSQL's
#: generated names as production's do: the convention for a ``ref`` lookup
#: table's own two (developer ruling 2026-08-14, finding recurrence:F-3).
CREATE_REF_TABLES_SQL = (
    """
    CREATE TABLE ref.ledger_account_classes (
        id SERIAL PRIMARY KEY,
        name VARCHAR(12) NOT NULL UNIQUE,
        is_debit_normal BOOLEAN NOT NULL
    )
    """,
    """
    CREATE TABLE ref.ledger_account_kinds (
        id SERIAL PRIMARY KEY,
        name VARCHAR(20) NOT NULL UNIQUE
    )
    """,
    """
    CREATE TABLE ref.posting_kinds (
        id SERIAL PRIMARY KEY,
        name VARCHAR(20) NOT NULL UNIQUE
    )
    """,
    """
    CREATE TABLE ref.posting_sources (
        id SERIAL PRIMARY KEY,
        name VARCHAR(20) NOT NULL UNIQUE
    )
    """,
)

#: The reference rows, under production's ids.  ``ref.posting_sources`` starts
#: at 3: ids 1 and 2 were ``transfer`` and ``transaction``, which
#: ``1712c506ee99`` deleted.
RESTORE_REF_ROWS_SQL = (
    """
    INSERT INTO ref.ledger_account_classes (id, name, is_debit_normal) VALUES
        (1, 'Asset', TRUE), (2, 'Liability', FALSE), (3, 'Income', FALSE),
        (4, 'Expense', TRUE), (5, 'Equity', FALSE), (6, 'Unrealized', FALSE)
    """,
    """
    INSERT INTO ref.ledger_account_kinds (id, name) VALUES
        (1, 'linked'), (2, 'category'), (3, 'fallback'), (4, 'orphan'),
        (5, 'loan_interest'), (6, 'loan_escrow'), (7, 'loan_refund'),
        (8, 'equity_opening'), (9, 'anchor_equity'), (10, 'interest_income'),
        (11, 'unrealized_change'), (12, 'transit')
    """,
    """
    INSERT INTO ref.posting_kinds (id, name) VALUES
        (1, 'transfer'), (2, 'income'), (3, 'expense'), (4, 'principal'),
        (5, 'interest'), (6, 'escrow'), (7, 'refund'), (8, 'opening'),
        (9, 'trueup')
    """,
    """
    INSERT INTO ref.posting_sources (id, name) VALUES
        (3, 'loan_payment'), (4, 'loan_opening'), (5, 'loan_trueup'),
        (6, 'account_opening'), (7, 'account_trueup'), (8, 'purchase'),
        (9, 'transfer_movement')
    """,
)

#: Each reference table's sequence set to its last row's id, since the rows
#: above state theirs: the next insert takes the id after it.
SET_REF_SEQUENCE_SQL = (
    "SELECT setval(pg_get_serial_sequence('{table}', 'id'), "
    "(SELECT max(id) FROM {table}))"
)

#: The chart of accounts, its keys, CHECKs and indexes.
CREATE_LEDGER_ACCOUNTS_SQL = (
    """
    CREATE TABLE budget.ledger_accounts (
        id SERIAL PRIMARY KEY,
        class_id INTEGER NOT NULL,
        account_id INTEGER,
        name VARCHAR(100),
        user_id INTEGER NOT NULL REFERENCES auth.users (id) ON DELETE CASCADE,
        created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
        category_id INTEGER,
        is_owner_bucket BOOLEAN DEFAULT FALSE
            CONSTRAINT ledger_accounts_is_fallback_not_null NOT NULL,
        kind_id INTEGER NOT NULL,
        loan_account_id INTEGER,
        CONSTRAINT ck_ledger_accounts_account_or_category_null
            CHECK (account_id IS NULL OR category_id IS NULL),
        CONSTRAINT ck_ledger_accounts_loan_shape
            CHECK (loan_account_id IS NULL
                   OR (account_id IS NULL AND category_id IS NULL AND NOT is_owner_bucket)),
        CONSTRAINT ck_ledger_accounts_name_present
            CHECK (name IS NOT NULL OR account_id IS NOT NULL),
        CONSTRAINT ck_ledger_accounts_owner_bucket_shape
            CHECK (NOT is_owner_bucket OR (account_id IS NULL AND category_id IS NULL)),
        CONSTRAINT fk_ledger_accounts_account_id
            FOREIGN KEY (account_id) REFERENCES budget.accounts (id) ON DELETE CASCADE,
        CONSTRAINT fk_ledger_accounts_category_id
            FOREIGN KEY (category_id) REFERENCES budget.categories (id) ON DELETE SET NULL,
        CONSTRAINT fk_ledger_accounts_class_id
            FOREIGN KEY (class_id) REFERENCES ref.ledger_account_classes (id)
            ON DELETE RESTRICT,
        CONSTRAINT fk_ledger_accounts_kind_id
            FOREIGN KEY (kind_id) REFERENCES ref.ledger_account_kinds (id)
            ON DELETE RESTRICT,
        CONSTRAINT fk_ledger_accounts_loan_account_id
            FOREIGN KEY (loan_account_id) REFERENCES budget.accounts (id) ON DELETE RESTRICT
    )
    """,
    "CREATE INDEX idx_ledger_accounts_user ON budget.ledger_accounts (user_id)",
    "CREATE UNIQUE INDEX uq_ledger_accounts_account_kind "
    "ON budget.ledger_accounts (account_id, kind_id) WHERE account_id IS NOT NULL",
    "CREATE UNIQUE INDEX uq_ledger_accounts_category "
    "ON budget.ledger_accounts (user_id, category_id, class_id) "
    "WHERE category_id IS NOT NULL AND account_id IS NULL",
    "CREATE UNIQUE INDEX uq_ledger_accounts_loan "
    "ON budget.ledger_accounts (user_id, loan_account_id, kind_id) "
    "WHERE loan_account_id IS NOT NULL",
    "CREATE UNIQUE INDEX uq_ledger_accounts_owner_bucket "
    "ON budget.ledger_accounts (user_id, class_id, kind_id) WHERE is_owner_bucket",
)

#: The journal: its entries, then their legs, with their keys, CHECK and indexes.
CREATE_JOURNAL_SQL = (
    """
    CREATE TABLE budget.journal_entries (
        id SERIAL PRIMARY KEY,
        scenario_id INTEGER NOT NULL,
        pay_period_id INTEGER NOT NULL,
        entry_date DATE NOT NULL,
        source_kind_id INTEGER NOT NULL,
        description VARCHAR(200) NOT NULL,
        user_id INTEGER NOT NULL REFERENCES auth.users (id) ON DELETE CASCADE,
        created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
        transaction_entry_id INTEGER,
        CONSTRAINT fk_journal_entries_pay_period_id
            FOREIGN KEY (pay_period_id) REFERENCES budget.pay_periods (id) ON DELETE CASCADE,
        CONSTRAINT fk_journal_entries_scenario_id
            FOREIGN KEY (scenario_id) REFERENCES budget.scenarios (id) ON DELETE CASCADE,
        CONSTRAINT fk_journal_entries_source_kind_id
            FOREIGN KEY (source_kind_id) REFERENCES ref.posting_sources (id)
            ON DELETE RESTRICT,
        CONSTRAINT fk_journal_entries_transaction_entry_id
            FOREIGN KEY (transaction_entry_id) REFERENCES budget.transaction_entries (id)
            ON DELETE SET NULL
    )
    """,
    "CREATE INDEX idx_journal_entries_transaction_entry "
    "ON budget.journal_entries (transaction_entry_id) WHERE transaction_entry_id IS NOT NULL",
    "CREATE INDEX idx_journal_entries_user_scenario_period "
    "ON budget.journal_entries (user_id, scenario_id, pay_period_id)",
    """
    CREATE TABLE budget.account_postings (
        id SERIAL PRIMARY KEY,
        journal_entry_id INTEGER NOT NULL,
        ledger_account_id INTEGER NOT NULL,
        amount NUMERIC(12, 2) NOT NULL,
        posting_kind_id INTEGER NOT NULL,
        created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
        CONSTRAINT ck_account_postings_amount_nonzero CHECK (amount <> 0),
        CONSTRAINT fk_account_postings_journal_entry_id
            FOREIGN KEY (journal_entry_id) REFERENCES budget.journal_entries (id)
            ON DELETE CASCADE,
        CONSTRAINT fk_account_postings_ledger_account_id
            FOREIGN KEY (ledger_account_id) REFERENCES budget.ledger_accounts (id)
            ON DELETE CASCADE,
        CONSTRAINT fk_account_postings_posting_kind_id
            FOREIGN KEY (posting_kind_id) REFERENCES ref.posting_kinds (id)
            ON DELETE RESTRICT
    )
    """,
    "CREATE INDEX idx_account_postings_entry ON budget.account_postings (journal_entry_id)",
    "CREATE INDEX idx_account_postings_ledger ON budget.account_postings (ledger_account_id)",
)

#: The balance function and its deferred trigger, as ``db239773c2fd`` made them.
CREATE_BALANCE_RULE_SQL = (
    """
CREATE FUNCTION budget.assert_journal_entry_balanced()
RETURNS TRIGGER AS $$
DECLARE
    -- Unbounded NUMERIC, not NUMERIC(12,2): this variable accumulates a SUM
    -- of NUMERIC(12,2) legs, and an accumulator must be wider than its
    -- operands.  A balanced entry sums to 0, but on the rejection path an
    -- imbalance can approach the per-leg maximum, and assigning that back
    -- into a NUMERIC(12,2) would raise an opaque overflow instead of the
    -- clean "sum to %" message below.  (Overflow would still fail closed --
    -- it never false-passes -- but the message would be unhelpful.)
    v_sum   NUMERIC;
    v_count INTEGER;
BEGIN
    -- Recompute the owning entry's leg total and count.  Deferred to
    -- COMMIT, so by the time this runs every leg of NEW's entry is present.
    SELECT COALESCE(SUM(amount), 0), COUNT(*)
      INTO v_sum, v_count
      FROM budget.account_postings
     WHERE journal_entry_id = NEW.journal_entry_id;

    IF v_count < 2 THEN
        RAISE EXCEPTION
            'journal entry % has % posting(s); >= 2 required',
            NEW.journal_entry_id, v_count;
    END IF;

    IF v_sum <> 0 THEN
        RAISE EXCEPTION
            'journal entry % postings sum to %; must be 0',
            NEW.journal_entry_id, v_sum;
    END IF;

    RETURN NULL;
END;
$$ LANGUAGE plpgsql
""",
    "CREATE CONSTRAINT TRIGGER ck_account_postings_balanced "
    "AFTER INSERT OR UPDATE ON budget.account_postings "
    "DEFERRABLE INITIALLY DEFERRED "
    "FOR EACH ROW EXECUTE FUNCTION budget.assert_journal_entry_balanced()",
)

#: One table's audit trigger as production carried it, the shape
#: ``app.audit_infrastructure`` attaches; spelled here because a migration
#: reads no app module.
CREATE_AUDIT_TRIGGER_SQL = (
    "CREATE TRIGGER audit_{table} AFTER INSERT OR UPDATE OR DELETE ON budget.{table} "
    "FOR EACH ROW EXECUTE FUNCTION system.audit_trigger_func()"
)

#: The journal's append-only posture for the web login, as ``e3c23fadb21d``
#: made it: the default privileges hand the recreated tables UPDATE and DELETE.
REVOKE_LEDGER_WRITE_SQL = """
DO $$
BEGIN
    IF EXISTS (SELECT FROM pg_roles WHERE rolname = 'shekel_app') THEN
        REVOKE UPDATE, DELETE ON budget.journal_entries, budget.account_postings FROM shekel_app;
    END IF;
END$$
"""


def upgrade():
    """Drop the seven tables, each after every table holding a key onto it, then the function."""
    for table in DROPPED_TABLES:
        op.execute(f"DROP TABLE {table}")
    op.execute(DROP_BALANCE_FUNCTION_SQL)


def downgrade():
    """Recreate the empty structure as ``d913d743c78c`` left it, with its reference rows.

    The reference tables come first, rows and sequences with them, since the
    three budget tables hold keys onto them; then the triggers, and last the
    revoke, which needs both of its tables.
    """
    for statement in (*CREATE_REF_TABLES_SQL, *RESTORE_REF_ROWS_SQL):
        op.execute(statement)
    for table in DROPPED_TABLES:
        if table.startswith("ref."):
            op.execute(SET_REF_SEQUENCE_SQL.format(table=table))
    for statement in (*CREATE_LEDGER_ACCOUNTS_SQL, *CREATE_JOURNAL_SQL,
                      *CREATE_BALANCE_RULE_SQL):
        op.execute(statement)
    for table in ("account_postings", "journal_entries", "ledger_accounts"):
        op.execute(CREATE_AUDIT_TRIGGER_SQL.format(table=table))
    op.execute(REVOKE_LEDGER_WRITE_SQL)
