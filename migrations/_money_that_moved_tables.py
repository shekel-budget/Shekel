"""The DDL of revision ``e4a91c6d7f38`` (step#7254): its three tables, and the two it drops.

The new ones say in SQL what :mod:`app.models.financial_event` and
:mod:`app.models.statement_match` declare; ``scripts/schema_parity.py`` compares the two on every
build of the test template.  The old ones are what the database held the moment before, name for
name, for the way back.  Every value is a tuple of single statements, in the order to run them.
"""

from __future__ import annotations

#: The three tables, and the columns that point at them from the matches.  Nothing here is held
#: yet to a row that is carried later (:data:`KEYS_AFTER_THE_CARRY`).
NEW_TABLES: tuple[str, ...] = (
    "ALTER TABLE budget.transactions "
    "ADD CONSTRAINT uq_transactions_id_deleted UNIQUE (id, is_deleted)",
    "ALTER TABLE budget.transfers "
    "ADD CONSTRAINT uq_transfers_id_deleted UNIQUE (id, is_deleted)",
    """
CREATE TABLE budget.financial_events (
    id SERIAL NOT NULL,
    owner_id INTEGER NOT NULL,
    recorded_by_id INTEGER NOT NULL,
    transfer_id INTEGER,
    occurred_on DATE,
    description VARCHAR(200),
    form_key UUID,
    version_id INTEGER NOT NULL DEFAULT 1,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    is_transfer BOOLEAN NOT NULL GENERATED ALWAYS AS (transfer_id IS NOT NULL) STORED,
    first_end VARCHAR(4) NOT NULL GENERATED ALWAYS AS (
        CASE WHEN transfer_id IS NULL THEN 'own' ELSE 'from' END) STORED,
    second_end VARCHAR(4) GENERATED ALWAYS AS (
        CASE WHEN transfer_id IS NOT NULL THEN 'to' END) STORED,
    transfer_deleted BOOLEAN GENERATED ALWAYS AS (
        CASE WHEN transfer_id IS NOT NULL THEN false END) STORED,
    CONSTRAINT pk_financial_events PRIMARY KEY (id),
    CONSTRAINT ck_financial_events_version_id_positive CHECK (version_id > 0),
    CONSTRAINT ck_financial_events_transfer_has_its_plans_name
        CHECK ((transfer_id IS NULL) = (description IS NOT NULL)),
    CONSTRAINT uq_financial_events_id_owner UNIQUE (id, owner_id),
    CONSTRAINT uq_financial_events_id_transfer UNIQUE (id, transfer_id),
    CONSTRAINT uq_financial_events_id_is_transfer UNIQUE (id, is_transfer),
    CONSTRAINT fk_financial_events_recorded_by FOREIGN KEY (recorded_by_id)
        REFERENCES auth.users (id) ON DELETE RESTRICT,
    CONSTRAINT fk_financial_events_transfer FOREIGN KEY (transfer_id, owner_id)
        REFERENCES budget.transfers (id, user_id),
    CONSTRAINT fk_financial_events_transfer_not_deleted
        FOREIGN KEY (transfer_id, transfer_deleted)
        REFERENCES budget.transfers (id, is_deleted) DEFERRABLE INITIALLY DEFERRED
)
""",
    "CREATE UNIQUE INDEX uq_financial_events_transfer "
    "ON budget.financial_events (transfer_id) WHERE transfer_id IS NOT NULL",
    "CREATE UNIQUE INDEX uq_financial_events_owner_form_key "
    "ON budget.financial_events (owner_id, form_key) WHERE form_key IS NOT NULL",
    """
CREATE TABLE budget.financial_event_sides (
    id SERIAL NOT NULL,
    event_id INTEGER NOT NULL,
    owner_id INTEGER NOT NULL,
    account_id INTEGER NOT NULL,
    from_transfer_id INTEGER,
    to_transfer_id INTEGER,
    match_id INTEGER,
    stated_bank_day DATE,
    in_balance_id INTEGER,
    after_balance_id INTEGER,
    side_end VARCHAR(4) NOT NULL GENERATED ALWAYS AS (
        CASE WHEN from_transfer_id IS NOT NULL THEN 'from'
             WHEN to_transfer_id IS NOT NULL THEN 'to' ELSE 'own' END) STORED,
    transfer_id INTEGER GENERATED ALWAYS AS (
        COALESCE(from_transfer_id, to_transfer_id)) STORED,
    is_transfer BOOLEAN NOT NULL GENERATED ALWAYS AS (
        from_transfer_id IS NOT NULL OR to_transfer_id IS NOT NULL) STORED,
    CONSTRAINT pk_financial_event_sides PRIMARY KEY (id),
    CONSTRAINT uq_financial_event_sides_event_end UNIQUE (event_id, side_end),
    CONSTRAINT uq_financial_event_sides_match_event UNIQUE (match_id, event_id),
    CONSTRAINT ck_financial_event_sides_one_end
        CHECK (num_nonnulls(from_transfer_id, to_transfer_id) <= 1),
    CONSTRAINT ck_financial_event_sides_after_balance_not_in
        CHECK (after_balance_id <> in_balance_id),
    CONSTRAINT ck_financial_event_sides_after_balance_of_a_transfer
        CHECK (after_balance_id IS NULL
               OR num_nonnulls(from_transfer_id, to_transfer_id) = 1),
    CONSTRAINT fk_financial_event_sides_event FOREIGN KEY (event_id, owner_id)
        REFERENCES budget.financial_events (id, owner_id) ON DELETE CASCADE,
    CONSTRAINT fk_financial_event_sides_event_kind FOREIGN KEY (event_id, is_transfer)
        REFERENCES budget.financial_events (id, is_transfer),
    CONSTRAINT fk_financial_event_sides_event_transfer FOREIGN KEY (event_id, transfer_id)
        REFERENCES budget.financial_events (id, transfer_id),
    CONSTRAINT fk_financial_event_sides_account FOREIGN KEY (account_id, owner_id)
        REFERENCES budget.accounts (id, user_id) ON DELETE RESTRICT,
    CONSTRAINT fk_financial_event_sides_from FOREIGN KEY (from_transfer_id, account_id)
        REFERENCES budget.transfers (id, from_account_id) ON UPDATE CASCADE,
    CONSTRAINT fk_financial_event_sides_to FOREIGN KEY (to_transfer_id, account_id)
        REFERENCES budget.transfers (id, to_account_id) ON UPDATE CASCADE,
    CONSTRAINT fk_financial_event_sides_match FOREIGN KEY (match_id, account_id)
        REFERENCES budget.statement_matches (id, account_id),
    CONSTRAINT fk_financial_event_sides_in_balance FOREIGN KEY (account_id, in_balance_id)
        REFERENCES budget.account_anchor_history (account_id, id) ON DELETE RESTRICT,
    CONSTRAINT fk_financial_event_sides_after_balance
        FOREIGN KEY (account_id, after_balance_id)
        REFERENCES budget.account_anchor_history (account_id, id) ON DELETE RESTRICT
)
""",
    "CREATE INDEX ix_financial_event_sides_account "
    "ON budget.financial_event_sides (account_id)",
    "CREATE INDEX ix_financial_event_sides_in_balance "
    "ON budget.financial_event_sides (in_balance_id) WHERE in_balance_id IS NOT NULL",
    "CREATE INDEX ix_financial_event_sides_after_balance "
    "ON budget.financial_event_sides (after_balance_id) WHERE after_balance_id IS NOT NULL",
    """
ALTER TABLE budget.financial_events
    ADD CONSTRAINT fk_financial_events_first_side FOREIGN KEY (id, first_end)
        REFERENCES budget.financial_event_sides (event_id, side_end)
        DEFERRABLE INITIALLY DEFERRED,
    ADD CONSTRAINT fk_financial_events_second_side FOREIGN KEY (id, second_end)
        REFERENCES budget.financial_event_sides (event_id, side_end)
        DEFERRABLE INITIALLY DEFERRED
""",
    """
CREATE TABLE budget.financial_event_shares (
    id SERIAL NOT NULL,
    event_id INTEGER NOT NULL,
    owner_id INTEGER NOT NULL,
    transaction_id INTEGER,
    amount NUMERIC(12, 2),
    amount_from_match_id INTEGER,
    is_transfer BOOLEAN NOT NULL GENERATED ALWAYS AS (transaction_id IS NULL) STORED,
    plan_deleted BOOLEAN GENERATED ALWAYS AS (
        CASE WHEN transaction_id IS NOT NULL THEN false END) STORED,
    CONSTRAINT pk_financial_event_shares PRIMARY KEY (id),
    CONSTRAINT uq_financial_event_shares_id_event UNIQUE (id, event_id),
    CONSTRAINT uq_financial_event_shares_event_plan UNIQUE (event_id, transaction_id),
    CONSTRAINT ck_financial_event_shares_one_amount
        CHECK (num_nonnulls(amount, amount_from_match_id) = 1),
    CONSTRAINT ck_financial_event_shares_amount_real_nonzero
        CHECK (amount <> 0 AND amount < 'NaN'::numeric),
    CONSTRAINT ck_financial_event_shares_transfer_amount_positive
        CHECK (transaction_id IS NOT NULL OR amount > 0),
    CONSTRAINT fk_financial_event_shares_event FOREIGN KEY (event_id, owner_id)
        REFERENCES budget.financial_events (id, owner_id) ON DELETE CASCADE,
    CONSTRAINT fk_financial_event_shares_event_kind FOREIGN KEY (event_id, is_transfer)
        REFERENCES budget.financial_events (id, is_transfer),
    CONSTRAINT fk_financial_event_shares_plan FOREIGN KEY (transaction_id, owner_id)
        REFERENCES budget.transactions (id, user_id),
    CONSTRAINT fk_financial_event_shares_plan_not_deleted
        FOREIGN KEY (transaction_id, plan_deleted)
        REFERENCES budget.transactions (id, is_deleted) DEFERRABLE INITIALLY DEFERRED
)
""",
    "CREATE UNIQUE INDEX uq_financial_event_shares_one_of_a_transfer "
    "ON budget.financial_event_shares (event_id) WHERE transaction_id IS NULL",
    "CREATE INDEX ix_financial_event_shares_transaction "
    "ON budget.financial_event_shares (transaction_id) WHERE transaction_id IS NOT NULL",
    "CREATE INDEX ix_financial_event_shares_amount_from_match "
    "ON budget.financial_event_shares (amount_from_match_id) "
    "WHERE amount_from_match_id IS NOT NULL",
    """
ALTER TABLE budget.statement_matches
    ADD COLUMN bank_line_id INTEGER,
    ADD COLUMN rest_share_id INTEGER,
    ADD COLUMN rest_event_id INTEGER
""",
    "ALTER TABLE budget.statement_match_creations ADD COLUMN event_id INTEGER",
)

#: What holds the carried rows together, and what the matches lose for it.
KEYS_AFTER_THE_CARRY: tuple[str, ...] = (
    """
ALTER TABLE budget.statement_matches
    DROP CONSTRAINT fk_statement_matches_rest_member,
    DROP COLUMN rest_entry_id,
    ALTER COLUMN bank_line_id SET NOT NULL,
    ALTER COLUMN rest_share_id SET NOT NULL,
    ALTER COLUMN rest_event_id SET NOT NULL,
    ADD CONSTRAINT uq_statement_matches_bank_line UNIQUE (bank_line_id),
    ADD CONSTRAINT uq_statement_matches_id_rest_share UNIQUE (id, rest_share_id),
    ADD CONSTRAINT fk_statement_matches_bank_line FOREIGN KEY (bank_line_id, account_id)
        REFERENCES budget.bank_statement_lines (id, account_id),
    ADD CONSTRAINT fk_statement_matches_rest_share FOREIGN KEY (rest_share_id, rest_event_id)
        REFERENCES budget.financial_event_shares (id, event_id)
        DEFERRABLE INITIALLY DEFERRED,
    ADD CONSTRAINT fk_statement_matches_rest_side FOREIGN KEY (id, rest_event_id)
        REFERENCES budget.financial_event_sides (match_id, event_id)
        DEFERRABLE INITIALLY DEFERRED
""",
    "CREATE INDEX ix_statement_matches_rest_share "
    "ON budget.statement_matches (rest_share_id)",
    """
ALTER TABLE budget.financial_event_shares
    ADD CONSTRAINT fk_financial_event_shares_amount_from_match
        FOREIGN KEY (amount_from_match_id, id)
        REFERENCES budget.statement_matches (id, rest_share_id)
        DEFERRABLE INITIALLY DEFERRED
""",
    """
ALTER TABLE budget.statement_match_creations
    DROP CONSTRAINT ck_statement_match_creations_one_subject,
    DROP CONSTRAINT fk_statement_match_creations_entry_account,
    DROP COLUMN transaction_entry_id,
    ADD CONSTRAINT ck_statement_match_creations_one_subject
        CHECK (num_nonnulls(transaction_id, event_id, transfer_id) = 1),
    ADD CONSTRAINT fk_statement_match_creations_event_owner FOREIGN KEY (event_id, user_id)
        REFERENCES budget.financial_events (id, owner_id) ON DELETE CASCADE
""",
    "CREATE UNIQUE INDEX uq_statement_match_creations_event "
    "ON budget.statement_match_creations (event_id) WHERE event_id IS NOT NULL",
)

#: The tables and columns that go, once every row of theirs is carried.
DROPS: tuple[str, ...] = (
    "DROP TABLE budget.statement_match_members",
    "DROP TABLE budget.transaction_entries",
    """
ALTER TABLE budget.transfers
    DROP COLUMN settled_figure,
    DROP COLUMN settled_figure_source_id
""",
    "DROP TABLE ref.movement_figure_sources",
    "DROP TABLE ref.settled_day_bases",
)

#: What the database held before, for the way back, with no row in it but the two catalogues'.
#: **The catalogues' ids are said**: ``system.audit_log`` names rows of both by them.
OLD_TABLES: tuple[str, ...] = (
    """
CREATE TABLE ref.settled_day_bases (
    id SERIAL PRIMARY KEY,
    name VARCHAR(20) NOT NULL UNIQUE
)
""",
    """
CREATE TABLE ref.movement_figure_sources (
    id SERIAL PRIMARY KEY,
    name VARCHAR(20) NOT NULL UNIQUE
)
""",
    "INSERT INTO ref.settled_day_bases (id, name) "
    "VALUES (1, 'observed'), (2, 'asserted'), (3, 'entered')",
    "INSERT INTO ref.movement_figure_sources (id, name) "
    "VALUES (1, 'resolved'), (2, 'typed'), (3, 'observed')",
    "SELECT setval('ref.settled_day_bases_id_seq', 3), "
    "setval('ref.movement_figure_sources_id_seq', 3)",
    """
ALTER TABLE budget.transfers
    ADD COLUMN settled_figure NUMERIC(12, 2),
    ADD COLUMN settled_figure_source_id INTEGER,
    ADD CONSTRAINT fk_transfers_settled_figure_source_id
        FOREIGN KEY (settled_figure_source_id)
        REFERENCES ref.movement_figure_sources (id) ON DELETE RESTRICT,
    ADD CONSTRAINT ck_transfers_settled_figure_non_negative CHECK (settled_figure >= 0),
    ADD CONSTRAINT ck_transfers_settled_figure_source_pairing
        CHECK ((settled_figure IS NULL) = (settled_figure_source_id IS NULL))
""",
    """
CREATE TABLE budget.transaction_entries (
    id SERIAL PRIMARY KEY,
    transaction_id INTEGER,
    user_id INTEGER NOT NULL REFERENCES auth.users (id) ON DELETE CASCADE,
    amount NUMERIC(12, 2),
    description VARCHAR(200) NOT NULL,
    purchased_on DATE NOT NULL DEFAULT CURRENT_DATE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    version_id INTEGER NOT NULL DEFAULT 1,
    settled_on DATE,
    account_id INTEGER NOT NULL,
    reconciled_by_id INTEGER,
    settled_day_basis_id INTEGER,
    figure_source_id INTEGER,
    covers_settlement BOOLEAN NOT NULL DEFAULT false,
    owner_id INTEGER NOT NULL,
    expense_transfer_id INTEGER,
    income_transfer_id INTEGER,
    form_key UUID,
    after_balance_id INTEGER,
    CONSTRAINT uq_transaction_entries_id_account UNIQUE (id, account_id),
    CONSTRAINT ck_transaction_entries_after_balance_not_shown
        CHECK (after_balance_id <> reconciled_by_id),
    CONSTRAINT ck_transaction_entries_after_balance_paying_side
        CHECK (after_balance_id IS NULL OR expense_transfer_id IS NOT NULL),
    CONSTRAINT ck_transaction_entries_cleared_needs_settle_day
        CHECK (reconciled_by_id IS NULL OR settled_on IS NOT NULL OR transaction_id IS NULL),
    CONSTRAINT ck_transaction_entries_one_parent
        CHECK (num_nonnulls(transaction_id, expense_transfer_id, income_transfer_id) = 1),
    CONSTRAINT ck_transaction_entries_positive_amount CHECK (amount <> 0),
    CONSTRAINT ck_transaction_entries_row_payment_is_dated
        CHECK (NOT covers_settlement OR settled_on IS NOT NULL OR transaction_id IS NULL),
    CONSTRAINT ck_transaction_entries_settle_day_basis_pairing
        CHECK ((settled_on IS NULL) = (settled_day_basis_id IS NULL)),
    CONSTRAINT ck_transaction_entries_settled_not_before_purchase
        CHECK (settled_on IS NULL OR settled_on >= purchased_on),
    CONSTRAINT ck_transaction_entries_side_link_is_a_record
        CHECK ((expense_transfer_id IS NULL AND income_transfer_id IS NULL)
               OR covers_settlement),
    CONSTRAINT ck_transaction_entries_side_record_names_no_figure_source
        CHECK ((expense_transfer_id IS NULL AND income_transfer_id IS NULL)
               = (figure_source_id IS NOT NULL)),
    CONSTRAINT ck_transaction_entries_side_record_states_no_figure
        CHECK ((expense_transfer_id IS NULL AND income_transfer_id IS NULL)
               = (amount IS NOT NULL)),
    CONSTRAINT ck_transaction_entries_version_id_positive CHECK (version_id > 0),
    CONSTRAINT fk_transaction_entries_account_id FOREIGN KEY (account_id)
        REFERENCES budget.accounts (id) ON DELETE RESTRICT,
    CONSTRAINT fk_transaction_entries_owner_account FOREIGN KEY (account_id, owner_id)
        REFERENCES budget.accounts (id, user_id) ON DELETE RESTRICT,
    CONSTRAINT fk_transaction_entries_transaction_id FOREIGN KEY (transaction_id)
        REFERENCES budget.transactions (id),
    CONSTRAINT fk_transaction_entries_owner_transaction FOREIGN KEY (transaction_id, owner_id)
        REFERENCES budget.transactions (id, user_id),
    CONSTRAINT fk_transaction_entries_expense_side
        FOREIGN KEY (expense_transfer_id, account_id)
        REFERENCES budget.transfers (id, from_account_id) ON UPDATE CASCADE,
    CONSTRAINT fk_transaction_entries_income_side FOREIGN KEY (income_transfer_id, account_id)
        REFERENCES budget.transfers (id, to_account_id) ON UPDATE CASCADE,
    CONSTRAINT fk_transaction_entries_reconciled_by FOREIGN KEY (account_id, reconciled_by_id)
        REFERENCES budget.account_anchor_history (account_id, id) ON DELETE RESTRICT,
    CONSTRAINT fk_transaction_entries_after_balance FOREIGN KEY (account_id, after_balance_id)
        REFERENCES budget.account_anchor_history (account_id, id) ON DELETE RESTRICT,
    CONSTRAINT fk_transaction_entries_settled_day_basis_id FOREIGN KEY (settled_day_basis_id)
        REFERENCES ref.settled_day_bases (id) ON DELETE RESTRICT,
    CONSTRAINT fk_transaction_entries_figure_source_id FOREIGN KEY (figure_source_id)
        REFERENCES ref.movement_figure_sources (id) ON DELETE RESTRICT
)
""",
    "CREATE INDEX idx_transaction_entries_txn_id "
    "ON budget.transaction_entries (transaction_id)",
    "CREATE INDEX idx_transaction_entries_reconciled_by "
    "ON budget.transaction_entries (reconciled_by_id)",
    "CREATE INDEX idx_transaction_entries_after_balance "
    "ON budget.transaction_entries (after_balance_id)",
    "CREATE UNIQUE INDEX uq_transaction_entries_one_settlement_record "
    "ON budget.transaction_entries (transaction_id) WHERE covers_settlement = true",
    "CREATE UNIQUE INDEX uq_transaction_entries_one_expense_side_record "
    "ON budget.transaction_entries (expense_transfer_id) "
    "WHERE expense_transfer_id IS NOT NULL",
    "CREATE UNIQUE INDEX uq_transaction_entries_one_income_side_record "
    "ON budget.transaction_entries (income_transfer_id) WHERE income_transfer_id IS NOT NULL",
    "CREATE UNIQUE INDEX uq_transaction_entries_owner_form_key "
    "ON budget.transaction_entries (owner_id, form_key) WHERE form_key IS NOT NULL",
    """
CREATE TABLE budget.statement_match_members (
    id SERIAL PRIMARY KEY,
    match_id INTEGER NOT NULL,
    account_id INTEGER NOT NULL,
    bank_statement_line_id INTEGER,
    transaction_entry_id INTEGER,
    CONSTRAINT uq_statement_match_members_match_entry UNIQUE (match_id, transaction_entry_id),
    CONSTRAINT ck_statement_match_members_one_subject
        CHECK ((bank_statement_line_id IS NOT NULL)::integer
               + (transaction_entry_id IS NOT NULL)::integer = 1),
    CONSTRAINT fk_statement_match_members_match_account FOREIGN KEY (match_id, account_id)
        REFERENCES budget.statement_matches (id, account_id) ON DELETE CASCADE,
    CONSTRAINT fk_statement_match_members_line_account
        FOREIGN KEY (bank_statement_line_id, account_id)
        REFERENCES budget.bank_statement_lines (id, account_id),
    CONSTRAINT fk_statement_match_members_entry_account
        FOREIGN KEY (transaction_entry_id, account_id)
        REFERENCES budget.transaction_entries (id, account_id)
)
""",
    "CREATE INDEX idx_statement_match_members_match "
    "ON budget.statement_match_members (match_id)",
    "CREATE UNIQUE INDEX uq_statement_match_members_line "
    "ON budget.statement_match_members (bank_statement_line_id) "
    "WHERE bank_statement_line_id IS NOT NULL",
    "CREATE UNIQUE INDEX uq_statement_match_members_entry "
    "ON budget.statement_match_members (transaction_entry_id) "
    "WHERE transaction_entry_id IS NOT NULL",
    "ALTER TABLE budget.statement_matches ADD COLUMN rest_entry_id INTEGER",
    "ALTER TABLE budget.statement_match_creations ADD COLUMN transaction_entry_id INTEGER",
)

#: The way back's :data:`KEYS_AFTER_THE_CARRY`, and the drop of the three tables.  The keys that
#: tie the tables in a circle go first.
OLD_KEYS_AND_DROPS: tuple[str, ...] = (
    """
ALTER TABLE budget.statement_match_creations
    DROP CONSTRAINT ck_statement_match_creations_one_subject,
    DROP CONSTRAINT fk_statement_match_creations_event_owner,
    DROP COLUMN event_id,
    ADD CONSTRAINT ck_statement_match_creations_one_subject
        CHECK ((transaction_id IS NOT NULL)::integer
               + (transaction_entry_id IS NOT NULL)::integer
               + (transfer_id IS NOT NULL)::integer = 1),
    ADD CONSTRAINT fk_statement_match_creations_entry_account
        FOREIGN KEY (transaction_entry_id, account_id)
        REFERENCES budget.transaction_entries (id, account_id) ON DELETE CASCADE
""",
    "CREATE UNIQUE INDEX uq_statement_match_creations_entry "
    "ON budget.statement_match_creations (transaction_entry_id) "
    "WHERE transaction_entry_id IS NOT NULL",
    "ALTER TABLE budget.financial_event_shares "
    "DROP CONSTRAINT fk_financial_event_shares_amount_from_match",
    "ALTER TABLE budget.financial_event_sides DROP CONSTRAINT fk_financial_event_sides_match",
    """
ALTER TABLE budget.statement_matches
    DROP CONSTRAINT fk_statement_matches_rest_share,
    DROP CONSTRAINT fk_statement_matches_rest_side,
    DROP COLUMN bank_line_id,
    DROP COLUMN rest_share_id,
    DROP COLUMN rest_event_id,
    ALTER COLUMN rest_entry_id SET NOT NULL,
    ADD CONSTRAINT fk_statement_matches_rest_member FOREIGN KEY (id, rest_entry_id)
        REFERENCES budget.statement_match_members (match_id, transaction_entry_id)
        DEFERRABLE INITIALLY DEFERRED
""",
    "ALTER TABLE budget.financial_events "
    "DROP CONSTRAINT fk_financial_events_first_side, "
    "DROP CONSTRAINT fk_financial_events_second_side",
    "DROP TABLE budget.financial_event_shares",
    "DROP TABLE budget.financial_event_sides",
    "DROP TABLE budget.financial_events",
    "ALTER TABLE budget.transactions DROP CONSTRAINT uq_transactions_id_deleted",
    "ALTER TABLE budget.transfers DROP CONSTRAINT uq_transfers_id_deleted",
)
