"""What production's catalogue held for the stored ledger's seven tables, which plan#4783 drops.

Read on production, read-only, on 2026-12-16 at revision ``d913d743c78c``: the
oracle revision ``93610f087ad4``'s downgrade is graded against
(``test_the_stored_ledger_s_tables_go_migration.py``).  Spelled here as read,
never from the revision, so the grade cannot echo what it grades.  A database
built from the empty chain matched it line for line the same day.
"""

#: Each table's columns in production's order: name, type, numeric precision and
#: scale, character length, nullability and default (``information_schema.columns``).
PRODUCTION_COLUMNS = {
    "budget.account_postings": [
        (
            'id',
            'integer',
            32,
            0,
            None,
            'NO',
            "nextval('budget.account_postings_id_seq'::regclass)",
        ),
        ('journal_entry_id', 'integer', 32, 0, None, 'NO', None),
        ('ledger_account_id', 'integer', 32, 0, None, 'NO', None),
        ('amount', 'numeric', 12, 2, None, 'NO', None),
        ('posting_kind_id', 'integer', 32, 0, None, 'NO', None),
        ('created_at', 'timestamp with time zone', None, None, None, 'NO', 'now()'),
    ],
    "budget.journal_entries": [
        ('id', 'integer', 32, 0, None, 'NO', "nextval('budget.journal_entries_id_seq'::regclass)"),
        ('scenario_id', 'integer', 32, 0, None, 'NO', None),
        ('pay_period_id', 'integer', 32, 0, None, 'NO', None),
        ('entry_date', 'date', None, None, None, 'NO', None),
        ('source_kind_id', 'integer', 32, 0, None, 'NO', None),
        ('description', 'character varying', None, None, 200, 'NO', None),
        ('user_id', 'integer', 32, 0, None, 'NO', None),
        ('created_at', 'timestamp with time zone', None, None, None, 'NO', 'now()'),
        ('transaction_entry_id', 'integer', 32, 0, None, 'YES', None),
    ],
    "budget.ledger_accounts": [
        ('id', 'integer', 32, 0, None, 'NO', "nextval('budget.ledger_accounts_id_seq'::regclass)"),
        ('class_id', 'integer', 32, 0, None, 'NO', None),
        ('account_id', 'integer', 32, 0, None, 'YES', None),
        ('name', 'character varying', None, None, 100, 'YES', None),
        ('user_id', 'integer', 32, 0, None, 'NO', None),
        ('created_at', 'timestamp with time zone', None, None, None, 'NO', 'now()'),
        ('category_id', 'integer', 32, 0, None, 'YES', None),
        ('is_owner_bucket', 'boolean', None, None, None, 'NO', 'false'),
        ('kind_id', 'integer', 32, 0, None, 'NO', None),
        ('loan_account_id', 'integer', 32, 0, None, 'YES', None),
    ],
    "ref.ledger_account_classes": [
        (
            'id',
            'integer',
            32,
            0,
            None,
            'NO',
            "nextval('ref.ledger_account_classes_id_seq'::regclass)",
        ),
        ('name', 'character varying', None, None, 12, 'NO', None),
        ('is_debit_normal', 'boolean', None, None, None, 'NO', None),
    ],
    "ref.ledger_account_kinds": [
        (
            'id',
            'integer',
            32,
            0,
            None,
            'NO',
            "nextval('ref.ledger_account_kinds_id_seq'::regclass)",
        ),
        ('name', 'character varying', None, None, 20, 'NO', None),
    ],
    "ref.posting_kinds": [
        ('id', 'integer', 32, 0, None, 'NO', "nextval('ref.posting_kinds_id_seq'::regclass)"),
        ('name', 'character varying', None, None, 20, 'NO', None),
    ],
    "ref.posting_sources": [
        ('id', 'integer', 32, 0, None, 'NO', "nextval('ref.posting_sources_id_seq'::regclass)"),
        ('name', 'character varying', None, None, 20, 'NO', None),
    ],
}

#: Each table's keys, CHECKs and NOT NULLs by name, with their definitions.
PRODUCTION_CONSTRAINTS = {
    "budget.account_postings": [
        ('account_postings_amount_not_null', 'NOT NULL amount'),
        ('account_postings_created_at_not_null', 'NOT NULL created_at'),
        ('account_postings_id_not_null', 'NOT NULL id'),
        ('account_postings_journal_entry_id_not_null', 'NOT NULL journal_entry_id'),
        ('account_postings_ledger_account_id_not_null', 'NOT NULL ledger_account_id'),
        ('account_postings_pkey', 'PRIMARY KEY (id)'),
        ('account_postings_posting_kind_id_not_null', 'NOT NULL posting_kind_id'),
        ('ck_account_postings_amount_nonzero', 'CHECK ((amount <> (0)::numeric))'),
        ('ck_account_postings_balanced', 'TRIGGER DEFERRABLE INITIALLY DEFERRED'),
        (
            'fk_account_postings_journal_entry_id',
            'FOREIGN KEY (journal_entry_id) REFERENCES budget.journal_entries(id) ON DELETE '
            'CASCADE',
        ),
        (
            'fk_account_postings_ledger_account_id',
            'FOREIGN KEY (ledger_account_id) REFERENCES budget.ledger_accounts(id) ON DELETE '
            'CASCADE',
        ),
        (
            'fk_account_postings_posting_kind_id',
            'FOREIGN KEY (posting_kind_id) REFERENCES ref.posting_kinds(id) ON DELETE RESTRICT',
        ),
    ],
    "budget.journal_entries": [
        (
            'fk_journal_entries_pay_period_id',
            'FOREIGN KEY (pay_period_id) REFERENCES budget.pay_periods(id) ON DELETE CASCADE',
        ),
        (
            'fk_journal_entries_scenario_id',
            'FOREIGN KEY (scenario_id) REFERENCES budget.scenarios(id) ON DELETE CASCADE',
        ),
        (
            'fk_journal_entries_source_kind_id',
            'FOREIGN KEY (source_kind_id) REFERENCES ref.posting_sources(id) ON DELETE RESTRICT',
        ),
        (
            'fk_journal_entries_transaction_entry_id',
            'FOREIGN KEY (transaction_entry_id) REFERENCES budget.transaction_entries(id) ON '
            'DELETE SET NULL',
        ),
        ('journal_entries_created_at_not_null', 'NOT NULL created_at'),
        ('journal_entries_description_not_null', 'NOT NULL description'),
        ('journal_entries_entry_date_not_null', 'NOT NULL entry_date'),
        ('journal_entries_id_not_null', 'NOT NULL id'),
        ('journal_entries_pay_period_id_not_null', 'NOT NULL pay_period_id'),
        ('journal_entries_pkey', 'PRIMARY KEY (id)'),
        ('journal_entries_scenario_id_not_null', 'NOT NULL scenario_id'),
        ('journal_entries_source_kind_id_not_null', 'NOT NULL source_kind_id'),
        (
            'journal_entries_user_id_fkey',
            'FOREIGN KEY (user_id) REFERENCES auth.users(id) ON DELETE CASCADE',
        ),
        ('journal_entries_user_id_not_null', 'NOT NULL user_id'),
    ],
    "budget.ledger_accounts": [
        (
            'ck_ledger_accounts_account_or_category_null',
            'CHECK (((account_id IS NULL) OR (category_id IS NULL)))',
        ),
        (
            'ck_ledger_accounts_loan_shape',
            'CHECK (((loan_account_id IS NULL) OR ((account_id IS NULL) AND (category_id IS '
            'NULL) AND (NOT is_owner_bucket))))',
        ),
        (
            'ck_ledger_accounts_name_present',
            'CHECK (((name IS NOT NULL) OR (account_id IS NOT NULL)))',
        ),
        (
            'ck_ledger_accounts_owner_bucket_shape',
            'CHECK (((NOT is_owner_bucket) OR ((account_id IS NULL) AND (category_id IS NULL))))',
        ),
        (
            'fk_ledger_accounts_account_id',
            'FOREIGN KEY (account_id) REFERENCES budget.accounts(id) ON DELETE CASCADE',
        ),
        (
            'fk_ledger_accounts_category_id',
            'FOREIGN KEY (category_id) REFERENCES budget.categories(id) ON DELETE SET NULL',
        ),
        (
            'fk_ledger_accounts_class_id',
            'FOREIGN KEY (class_id) REFERENCES ref.ledger_account_classes(id) ON DELETE RESTRICT',
        ),
        (
            'fk_ledger_accounts_kind_id',
            'FOREIGN KEY (kind_id) REFERENCES ref.ledger_account_kinds(id) ON DELETE RESTRICT',
        ),
        (
            'fk_ledger_accounts_loan_account_id',
            'FOREIGN KEY (loan_account_id) REFERENCES budget.accounts(id) ON DELETE RESTRICT',
        ),
        ('ledger_accounts_class_id_not_null', 'NOT NULL class_id'),
        ('ledger_accounts_created_at_not_null', 'NOT NULL created_at'),
        ('ledger_accounts_id_not_null', 'NOT NULL id'),
        ('ledger_accounts_is_fallback_not_null', 'NOT NULL is_owner_bucket'),
        ('ledger_accounts_kind_id_not_null', 'NOT NULL kind_id'),
        ('ledger_accounts_pkey', 'PRIMARY KEY (id)'),
        (
            'ledger_accounts_user_id_fkey',
            'FOREIGN KEY (user_id) REFERENCES auth.users(id) ON DELETE CASCADE',
        ),
        ('ledger_accounts_user_id_not_null', 'NOT NULL user_id'),
    ],
    "ref.ledger_account_classes": [
        ('ledger_account_classes_id_not_null', 'NOT NULL id'),
        ('ledger_account_classes_is_debit_normal_not_null', 'NOT NULL is_debit_normal'),
        ('ledger_account_classes_name_key', 'UNIQUE (name)'),
        ('ledger_account_classes_name_not_null', 'NOT NULL name'),
        ('ledger_account_classes_pkey', 'PRIMARY KEY (id)'),
    ],
    "ref.ledger_account_kinds": [
        ('ledger_account_kinds_id_not_null', 'NOT NULL id'),
        ('ledger_account_kinds_name_key', 'UNIQUE (name)'),
        ('ledger_account_kinds_name_not_null', 'NOT NULL name'),
        ('ledger_account_kinds_pkey', 'PRIMARY KEY (id)'),
    ],
    "ref.posting_kinds": [
        ('posting_kinds_id_not_null', 'NOT NULL id'),
        ('posting_kinds_name_key', 'UNIQUE (name)'),
        ('posting_kinds_name_not_null', 'NOT NULL name'),
        ('posting_kinds_pkey', 'PRIMARY KEY (id)'),
    ],
    "ref.posting_sources": [
        ('posting_sources_id_not_null', 'NOT NULL id'),
        ('posting_sources_name_key', 'UNIQUE (name)'),
        ('posting_sources_name_not_null', 'NOT NULL name'),
        ('posting_sources_pkey', 'PRIMARY KEY (id)'),
    ],
}

#: Each table's indexes by name, with their definitions.
PRODUCTION_INDEXES = {
    "budget.account_postings": [
        (
            'account_postings_pkey',
            'CREATE UNIQUE INDEX account_postings_pkey ON budget.account_postings USING btree '
            '(id)',
        ),
        (
            'idx_account_postings_entry',
            'CREATE INDEX idx_account_postings_entry ON budget.account_postings USING btree '
            '(journal_entry_id)',
        ),
        (
            'idx_account_postings_ledger',
            'CREATE INDEX idx_account_postings_ledger ON budget.account_postings USING btree '
            '(ledger_account_id)',
        ),
    ],
    "budget.journal_entries": [
        (
            'idx_journal_entries_transaction_entry',
            'CREATE INDEX idx_journal_entries_transaction_entry ON budget.journal_entries '
            'USING btree (transaction_entry_id) WHERE (transaction_entry_id IS NOT NULL)',
        ),
        (
            'idx_journal_entries_user_scenario_period',
            'CREATE INDEX idx_journal_entries_user_scenario_period ON budget.journal_entries '
            'USING btree (user_id, scenario_id, pay_period_id)',
        ),
        (
            'journal_entries_pkey',
            'CREATE UNIQUE INDEX journal_entries_pkey ON budget.journal_entries USING btree (id)',
        ),
    ],
    "budget.ledger_accounts": [
        (
            'idx_ledger_accounts_user',
            'CREATE INDEX idx_ledger_accounts_user ON budget.ledger_accounts USING btree '
            '(user_id)',
        ),
        (
            'ledger_accounts_pkey',
            'CREATE UNIQUE INDEX ledger_accounts_pkey ON budget.ledger_accounts USING btree (id)',
        ),
        (
            'uq_ledger_accounts_account_kind',
            'CREATE UNIQUE INDEX uq_ledger_accounts_account_kind ON budget.ledger_accounts '
            'USING btree (account_id, kind_id) WHERE (account_id IS NOT NULL)',
        ),
        (
            'uq_ledger_accounts_category',
            'CREATE UNIQUE INDEX uq_ledger_accounts_category ON budget.ledger_accounts USING '
            'btree (user_id, category_id, class_id) WHERE ((category_id IS NOT NULL) AND '
            '(account_id IS NULL))',
        ),
        (
            'uq_ledger_accounts_loan',
            'CREATE UNIQUE INDEX uq_ledger_accounts_loan ON budget.ledger_accounts USING btree '
            '(user_id, loan_account_id, kind_id) WHERE (loan_account_id IS NOT NULL)',
        ),
        (
            'uq_ledger_accounts_owner_bucket',
            'CREATE UNIQUE INDEX uq_ledger_accounts_owner_bucket ON budget.ledger_accounts '
            'USING btree (user_id, class_id, kind_id) WHERE is_owner_bucket',
        ),
    ],
    "ref.ledger_account_classes": [
        (
            'ledger_account_classes_name_key',
            'CREATE UNIQUE INDEX ledger_account_classes_name_key ON ref.ledger_account_classes '
            'USING btree (name)',
        ),
        (
            'ledger_account_classes_pkey',
            'CREATE UNIQUE INDEX ledger_account_classes_pkey ON ref.ledger_account_classes '
            'USING btree (id)',
        ),
    ],
    "ref.ledger_account_kinds": [
        (
            'ledger_account_kinds_name_key',
            'CREATE UNIQUE INDEX ledger_account_kinds_name_key ON ref.ledger_account_kinds '
            'USING btree (name)',
        ),
        (
            'ledger_account_kinds_pkey',
            'CREATE UNIQUE INDEX ledger_account_kinds_pkey ON ref.ledger_account_kinds USING '
            'btree (id)',
        ),
    ],
    "ref.posting_kinds": [
        (
            'posting_kinds_name_key',
            'CREATE UNIQUE INDEX posting_kinds_name_key ON ref.posting_kinds USING btree (name)',
        ),
        (
            'posting_kinds_pkey',
            'CREATE UNIQUE INDEX posting_kinds_pkey ON ref.posting_kinds USING btree (id)',
        ),
    ],
    "ref.posting_sources": [
        (
            'posting_sources_name_key',
            'CREATE UNIQUE INDEX posting_sources_name_key ON ref.posting_sources USING btree '
            '(name)',
        ),
        (
            'posting_sources_pkey',
            'CREATE UNIQUE INDEX posting_sources_pkey ON ref.posting_sources USING btree (id)',
        ),
    ],
}

#: Each table's triggers by name, with their definitions.
PRODUCTION_TRIGGERS = {
    "budget.account_postings": [
        (
            'audit_account_postings',
            'CREATE TRIGGER audit_account_postings AFTER INSERT OR DELETE OR UPDATE ON '
            'budget.account_postings FOR EACH ROW EXECUTE FUNCTION system.audit_trigger_func()',
        ),
        (
            'ck_account_postings_balanced',
            'CREATE CONSTRAINT TRIGGER ck_account_postings_balanced AFTER INSERT OR UPDATE ON '
            'budget.account_postings DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE '
            'FUNCTION budget.assert_journal_entry_balanced()',
        ),
    ],
    "budget.journal_entries": [
        (
            'audit_journal_entries',
            'CREATE TRIGGER audit_journal_entries AFTER INSERT OR DELETE OR UPDATE ON '
            'budget.journal_entries FOR EACH ROW EXECUTE FUNCTION system.audit_trigger_func()',
        ),
    ],
    "budget.ledger_accounts": [
        (
            'audit_ledger_accounts',
            'CREATE TRIGGER audit_ledger_accounts AFTER INSERT OR DELETE OR UPDATE ON '
            'budget.ledger_accounts FOR EACH ROW EXECUTE FUNCTION system.audit_trigger_func()',
        ),
    ],
    "ref.ledger_account_classes": [],
    "ref.ledger_account_kinds": [],
    "ref.posting_kinds": [],
    "ref.posting_sources": [],
}

#: Each reference table's rows, by id.  Each sequence stood at its table's last id.
PRODUCTION_REF_ROWS = {
    "ref.ledger_account_classes": [
        (1, 'Asset', True),
        (2, 'Liability', False),
        (3, 'Income', False),
        (4, 'Expense', True),
        (5, 'Equity', False),
        (6, 'Unrealized', False),
    ],
    "ref.ledger_account_kinds": [
        (1, 'linked'),
        (2, 'category'),
        (3, 'fallback'),
        (4, 'orphan'),
        (5, 'loan_interest'),
        (6, 'loan_escrow'),
        (7, 'loan_refund'),
        (8, 'equity_opening'),
        (9, 'anchor_equity'),
        (10, 'interest_income'),
        (11, 'unrealized_change'),
        (12, 'transit'),
    ],
    "ref.posting_kinds": [
        (1, 'transfer'),
        (2, 'income'),
        (3, 'expense'),
        (4, 'principal'),
        (5, 'interest'),
        (6, 'escrow'),
        (7, 'refund'),
        (8, 'opening'),
        (9, 'trueup'),
    ],
    "ref.posting_sources": [
        (3, 'loan_payment'),
        (4, 'loan_opening'),
        (5, 'loan_trueup'),
        (6, 'account_opening'),
        (7, 'account_trueup'),
        (8, 'purchase'),
        (9, 'transfer_movement'),
    ],
}

#: The md5 of the balance function's body, as ``pg_proc.prosrc`` holds it.
PRODUCTION_BALANCE_FUNCTION_MD5 = "90d1ac1ced1917b50de3f6043b6d2a0c"
