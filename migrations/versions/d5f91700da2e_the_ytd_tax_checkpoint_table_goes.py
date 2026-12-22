"""The YTD tax checkpoint table goes: salary.ytd_tax_checkpoints is dropped

Revision ID: d5f91700da2e
Revises: 59ed0a8d3ea0
Create Date: 2026-12-21
Review: Josh, 2026-12-21 (ruling#5256, "Yes, delete it": "The update would
refuse to run if it ever found an entry there, and undoing it would bring back
the empty table.")
Destructive: salary.ytd_tax_checkpoints, its sequence and its audit trigger
are dropped

Step#2637's task#5254, ruling#5247 ("A stub's year-to-date figures live on the
pay stub alone; the checkpoint form goes").  A YTD tax checkpoint was the five
year-to-date figures of a pay stub (gross and the four taxes), typed into a
form on the Taxes tab.  Since ``59ed0a8d3ea0`` each pay stub records the same
five figures beside its own, the Taxes tab measures from the latest stub's,
and the form, its route, schema and service functions are deleted: nothing
reads or writes the table.  This revision drops it.

**It refuses while the table holds any row**, writing nothing
(:func:`refuse_a_checkpoint_row`): dropping one would destroy figures the
owner typed.  Production held none, and ``system.audit_log`` no row of the
table, on 2026-12-21 (read-only, at ``e7b4a91d05c2``).  The drop names no
CASCADE, so a key added onto the table later makes it refuse too; none points
at it now (measured on production's catalogue the same day).

**The drop and the change log.**  ``DROP TABLE`` takes the table's audit
trigger and its id sequence with it, and fires no row-level DELETE, so the
log keeps what it holds.  ``AUDITED_TABLES`` loses the table in the same
change, so ``EXPECTED_TRIGGER_COUNT`` falls by one.

**The downgrade recreates the table EMPTY in the shape production's catalogue
held on 2026-12-21**, which a database built from the chain matched line for
line that day: every column in its order, the nine CHECKs, the unique key, the
primary key and the CASCADE foreign key under PostgreSQL's generated names,
and both timestamps defaulting to ``now()``.  With it comes **its audit
trigger**: an earlier image's deploy refuses to commit unless it counts at
least as many audit triggers as its ``AUDITED_TABLES`` names
(``require_audit_triggers``, a total, not one per table), and that list
names this one, so without the trigger an earlier image counts one short.  The web login's
grants come from the default privileges of the role that runs this,
``shekel_owner`` (``scripts/init_db_role.sql``), as they did when
``3e501a622c8f`` made the table.  The rows are not restored: there were none.

No ``app`` import: the SQL is this revision's own.
"""
from alembic import op
import sqlalchemy as sa


# Revision identifiers, used by Alembic.
revision = "d5f91700da2e"
down_revision = "59ed0a8d3ea0"
branch_labels = None
depends_on = None


#: The table this revision drops and its downgrade recreates.
TABLE = "salary.ytd_tax_checkpoints"

#: The rows a drop would destroy, as the refusal names them.
_ROWS_SQL = (
    "SELECT salary_profile_id, as_of_date, ytd_gross, ytd_federal, ytd_state, "
    "ytd_social_security, ytd_medicare FROM salary.ytd_tax_checkpoints "
    "ORDER BY salary_profile_id, as_of_date"
)

#: The table as production's catalogue held it on 2026-12-21, column order
#: included.  Its primary key, foreign key and NOT NULLs take PostgreSQL's
#: generated names, as production's do.
CREATE_TABLE_SQL = """
    CREATE TABLE salary.ytd_tax_checkpoints (
        id SERIAL PRIMARY KEY,
        as_of_date DATE NOT NULL,
        ytd_gross NUMERIC(12, 2) NOT NULL,
        ytd_federal NUMERIC(12, 2) NOT NULL,
        ytd_state NUMERIC(12, 2) NOT NULL,
        ytd_social_security NUMERIC(12, 2) NOT NULL,
        ytd_medicare NUMERIC(12, 2) NOT NULL,
        notes TEXT,
        salary_profile_id INTEGER NOT NULL
            REFERENCES salary.salary_profiles (id) ON DELETE CASCADE,
        created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
        updated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
        CONSTRAINT ck_ytd_tax_checkpoints_nonneg_gross CHECK (ytd_gross >= 0),
        CONSTRAINT ck_ytd_tax_checkpoints_nonneg_federal CHECK (ytd_federal >= 0),
        CONSTRAINT ck_ytd_tax_checkpoints_nonneg_state CHECK (ytd_state >= 0),
        CONSTRAINT ck_ytd_tax_checkpoints_nonneg_ss CHECK (ytd_social_security >= 0),
        CONSTRAINT ck_ytd_tax_checkpoints_nonneg_medicare CHECK (ytd_medicare >= 0),
        CONSTRAINT ck_ytd_tax_checkpoints_federal_le_gross CHECK (ytd_federal <= ytd_gross),
        CONSTRAINT ck_ytd_tax_checkpoints_state_le_gross CHECK (ytd_state <= ytd_gross),
        CONSTRAINT ck_ytd_tax_checkpoints_ss_le_gross
            CHECK (ytd_social_security <= ytd_gross),
        CONSTRAINT ck_ytd_tax_checkpoints_medicare_le_gross CHECK (ytd_medicare <= ytd_gross),
        CONSTRAINT uq_ytd_tax_checkpoints_profile_date UNIQUE (salary_profile_id, as_of_date)
    )
"""

#: The table's audit trigger as production carried it, the shape
#: ``app.audit_infrastructure`` attaches; spelled here because a migration
#: reads no app module.
CREATE_AUDIT_TRIGGER_SQL = (
    "CREATE TRIGGER audit_ytd_tax_checkpoints "
    "AFTER INSERT OR UPDATE OR DELETE ON salary.ytd_tax_checkpoints "
    "FOR EACH ROW EXECUTE FUNCTION system.audit_trigger_func()"
)


def refuse_a_checkpoint_row(bind: sa.engine.Connection) -> None:
    """Stop the upgrade before it writes anything while the table holds a row.

    Ruling#5256: the drop refuses if it ever finds an entry.  A checkpoint's
    figures belong on the pay stub of its date now (ruling#5247), and only the
    owner can say which stub that is, so the refusal names each row and leaves
    the decision to the developer.

    Args:
        bind: The connection the revision runs on.

    Raises:
        RuntimeError: Naming each row's job and date, when the table holds any.
    """
    rows = bind.execute(sa.text(_ROWS_SQL)).all()
    if not rows:
        return
    raise RuntimeError(
        f"d5f91700da2e refuses: {len(rows)} YTD tax checkpoint row(s) in "
        f"{TABLE} would be destroyed by the drop (ruling#5256), and nothing can "
        "re-derive what the owner typed: "
        + "; ".join(
            f"salary profile {row.salary_profile_id} as of {row.as_of_date.isoformat()}"
            for row in rows
        )
        + ".  Their figures belong on the pay stub of the same date "
        "(ruling#5247): the developer rules what happens to each.  Nothing was "
        "written.  Read them with: " + _ROWS_SQL
    )


def upgrade():
    """Refuse while a checkpoint row exists; else drop the table, its trigger and sequence."""
    refuse_a_checkpoint_row(op.get_bind())
    op.execute(f"DROP TABLE {TABLE}")


def downgrade():
    """Recreate the table EMPTY in production's shape, with its audit trigger."""
    op.execute(CREATE_TABLE_SQL)
    op.execute(CREATE_AUDIT_TRIGGER_SQL)
