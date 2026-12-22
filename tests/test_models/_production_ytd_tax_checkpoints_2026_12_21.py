"""What production's catalogue held for ``salary.ytd_tax_checkpoints``, which task#5254 drops.

Read on production, read-only, on 2026-12-21 at revision ``e7b4a91d05c2``: the
oracle revision ``d5f91700da2e``'s downgrade is graded against
(``test_the_ytd_tax_checkpoint_table_goes_migration.py``).  Spelled here as
read, never from the revision, so the grade cannot echo what it grades.  The
table held no row, and ``system.audit_log`` no row of it, that day.
"""

#: The table's columns in production's order: name, type, numeric precision and
#: scale, character length, nullability and default (``information_schema.columns``).
PRODUCTION_COLUMNS = [
    (
        'id',
        'integer',
        32,
        0,
        None,
        'NO',
        "nextval('salary.ytd_tax_checkpoints_id_seq'::regclass)",
    ),
    ('as_of_date', 'date', None, None, None, 'NO', None),
    ('ytd_gross', 'numeric', 12, 2, None, 'NO', None),
    ('ytd_federal', 'numeric', 12, 2, None, 'NO', None),
    ('ytd_state', 'numeric', 12, 2, None, 'NO', None),
    ('ytd_social_security', 'numeric', 12, 2, None, 'NO', None),
    ('ytd_medicare', 'numeric', 12, 2, None, 'NO', None),
    ('notes', 'text', None, None, None, 'YES', None),
    ('salary_profile_id', 'integer', 32, 0, None, 'NO', None),
    ('created_at', 'timestamp with time zone', None, None, None, 'NO', 'now()'),
    ('updated_at', 'timestamp with time zone', None, None, None, 'NO', 'now()'),
]

#: The table's keys, CHECKs and NOT NULLs by name, with their definitions
#: (``pg_constraint``, ordered by name under the ``C`` collation).
PRODUCTION_CONSTRAINTS = [
    ('ck_ytd_tax_checkpoints_federal_le_gross', 'CHECK ((ytd_federal <= ytd_gross))'),
    ('ck_ytd_tax_checkpoints_medicare_le_gross', 'CHECK ((ytd_medicare <= ytd_gross))'),
    ('ck_ytd_tax_checkpoints_nonneg_federal', 'CHECK ((ytd_federal >= (0)::numeric))'),
    ('ck_ytd_tax_checkpoints_nonneg_gross', 'CHECK ((ytd_gross >= (0)::numeric))'),
    ('ck_ytd_tax_checkpoints_nonneg_medicare', 'CHECK ((ytd_medicare >= (0)::numeric))'),
    ('ck_ytd_tax_checkpoints_nonneg_ss', 'CHECK ((ytd_social_security >= (0)::numeric))'),
    ('ck_ytd_tax_checkpoints_nonneg_state', 'CHECK ((ytd_state >= (0)::numeric))'),
    ('ck_ytd_tax_checkpoints_ss_le_gross', 'CHECK ((ytd_social_security <= ytd_gross))'),
    ('ck_ytd_tax_checkpoints_state_le_gross', 'CHECK ((ytd_state <= ytd_gross))'),
    ('uq_ytd_tax_checkpoints_profile_date', 'UNIQUE (salary_profile_id, as_of_date)'),
    ('ytd_tax_checkpoints_as_of_date_not_null', 'NOT NULL as_of_date'),
    ('ytd_tax_checkpoints_created_at_not_null', 'NOT NULL created_at'),
    ('ytd_tax_checkpoints_id_not_null', 'NOT NULL id'),
    ('ytd_tax_checkpoints_pkey', 'PRIMARY KEY (id)'),
    (
        'ytd_tax_checkpoints_salary_profile_id_fkey',
        'FOREIGN KEY (salary_profile_id) REFERENCES salary.salary_profiles(id) '
        'ON DELETE CASCADE',
    ),
    ('ytd_tax_checkpoints_salary_profile_id_not_null', 'NOT NULL salary_profile_id'),
    ('ytd_tax_checkpoints_updated_at_not_null', 'NOT NULL updated_at'),
    ('ytd_tax_checkpoints_ytd_federal_not_null', 'NOT NULL ytd_federal'),
    ('ytd_tax_checkpoints_ytd_gross_not_null', 'NOT NULL ytd_gross'),
    ('ytd_tax_checkpoints_ytd_medicare_not_null', 'NOT NULL ytd_medicare'),
    ('ytd_tax_checkpoints_ytd_social_security_not_null', 'NOT NULL ytd_social_security'),
    ('ytd_tax_checkpoints_ytd_state_not_null', 'NOT NULL ytd_state'),
]

#: The table's indexes by name, with their definitions (``pg_indexes``).
PRODUCTION_INDEXES = [
    (
        'uq_ytd_tax_checkpoints_profile_date',
        'CREATE UNIQUE INDEX uq_ytd_tax_checkpoints_profile_date ON salary.ytd_tax_checkpoints '
        'USING btree (salary_profile_id, as_of_date)',
    ),
    (
        'ytd_tax_checkpoints_pkey',
        'CREATE UNIQUE INDEX ytd_tax_checkpoints_pkey ON salary.ytd_tax_checkpoints '
        'USING btree (id)',
    ),
]

#: The table's triggers by name, with their definitions: its audit trigger alone.
PRODUCTION_TRIGGERS = [
    (
        'audit_ytd_tax_checkpoints',
        'CREATE TRIGGER audit_ytd_tax_checkpoints AFTER INSERT OR DELETE OR UPDATE ON '
        'salary.ytd_tax_checkpoints FOR EACH ROW EXECUTE FUNCTION system.audit_trigger_func()',
    ),
]
