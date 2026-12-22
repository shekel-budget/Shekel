"""taxed, not paid to you: an amount the employer taxes and never pays is a line kind

Revision ID: 0def88754ef5
Revises: 21ee71039006
Create Date: 2026-12-21

Plan step **step#2638**, task **task#5276** (**ruling#5261**, "A new line
kind", and **ruling#5264**, its name "Taxed, not paid to you"; finding
**finding#2641**)::

    ref.paycheck_line_kinds  +=  'imputed_income'

**One reference row and nothing else; no figure moves.**  A line's kind is its
position in the paycheck's waterfall (ruling R-SAL38), and an amount the
employer adds to the taxed wages but never pays out -- the imputed cost of
group-term life insurance, the personal use of a company car -- had no
position: anything that joined the taxed wages joined the deposit too.  This
row is that position.  It joins the Social Security and Medicare wages and the
income-tax wage and never the deposit, and the gross stays the money paid
(**ruling#5262**).  The tax formulas charge it on the taxed gross in the same
commit as this revision, so no tree holds a kind row nothing prices and none
holds an enum member without its row (the ref cache refuses the latter at
start-up) -- the ``6c15d2a97b78`` and ``47beea2b628a`` precedent.

**Every saved paycheck prices byte-identical at upgrade**, because no line,
stub line amount or one-off carries the kind here.  The owner then adds the
line, and records its amount on each saved pay stub whose taxes already hold
it, in one sitting: until a stub records it, the paychecks that stub prices
count the tax on it twice.

Inline-seeded ``ON CONFLICT (name) DO NOTHING`` so a freshly upgraded database
resolves the enum before the idempotent reseed in ``app/ref_seeds.py`` runs.

**The downgrade REFUSES, by name, any line, stub line amount or one-off of the
kind** before it deletes the row: the three foreign keys are ``ON DELETE
RESTRICT``, so the delete would fail anyway, but a refusal that names the rows
and says why is the R18-b and S11-e shape -- no kind below this revision
prices such an amount, and re-kinding one to a taxable earning to make the
downgrade pass would put money that is never paid into every deposit it
prices.  With none, the row is deleted, which is the tree below this revision
exactly.
"""
from alembic import op
from sqlalchemy import text


# Revision identifiers, used by Alembic.
revision = "0def88754ef5"
# The head of ``dev`` at ``357b23909`` (step#1241's revision: a removed
# line's imports stop covering its day), measured on this branch's merge of it
# on 2026-12-21 (257 revisions, one head once this points at it, by
# alembic.script.ScriptDirectory).  Another lane landing a revision first
# makes two heads, which git merges cleanly and ``flask db upgrade`` refuses:
# re-point this at the measured head as the last edit before the pull request.
down_revision = "21ee71039006"
branch_labels = None
depends_on = None


#: The kind this revision adds, spelled once; the enum
#: (``app.enums.PaycheckLineKindEnum.IMPUTED_INCOME``) and the reseed list
#: carry the same string.
KIND = "imputed_income"

#: Every row that names a kind: what it is, read in words for the refusal.
_HOLDERS = (
    (
        "payroll line",
        "SELECT l.id, l.name FROM salary.paycheck_lines l"
        "  JOIN ref.paycheck_line_kinds k ON k.id = l.paycheck_line_kind_id"
        " WHERE k.name = :kind ORDER BY l.id",
    ),
    (
        "pay stub line amount",
        "SELECT a.id, s.payday::text || ' ' || l.name"
        "  FROM salary.pay_stub_line_amounts a"
        "  JOIN salary.pay_stubs s ON s.id = a.pay_stub_id"
        "  JOIN salary.paycheck_lines l ON l.id = a.paycheck_line_id"
        "  JOIN ref.paycheck_line_kinds k ON k.id = a.paycheck_line_kind_id"
        " WHERE k.name = :kind ORDER BY a.id",
    ),
    (
        "pay stub one-off",
        "SELECT o.id, s.payday::text || ' ' || o.name"
        "  FROM salary.pay_stub_one_offs o"
        "  JOIN salary.pay_stubs s ON s.id = o.pay_stub_id"
        "  JOIN ref.paycheck_line_kinds k ON k.id = o.paycheck_line_kind_id"
        " WHERE k.name = :kind ORDER BY o.id",
    ),
)


def _rows_of_the_kind(connection):
    """Return ``(what, id, label)`` for every row that names the kind."""
    return [
        (what, row_id, label)
        for what, query in _HOLDERS
        for row_id, label in connection.execute(text(query), {"kind": KIND}).all()
    ]


def upgrade():
    """Seed the taxed-not-paid kind, idempotently."""
    op.execute(
        f"INSERT INTO ref.paycheck_line_kinds (name) VALUES ('{KIND}') "
        "ON CONFLICT (name) DO NOTHING"
    )


def downgrade():
    """Delete the kind; refuses while any line, stub line amount or one-off carries it."""
    connection = op.get_bind()
    rows = _rows_of_the_kind(connection)
    if rows:
        listed = "; ".join(f"{what} {row_id} ('{label}')" for what, row_id, label in rows)
        raise RuntimeError(
            f"{len(rows)} row(s) carry the kind 'Taxed, not paid to you' "
            f"({KIND}) the tree below this revision cannot hold: {listed}.  "
            f"No kind below it prices an amount that is taxed and never paid, "
            f"and as a 'Taxable earning' it would join every deposit it prices.  "
            f"Delete or change each through the salary page and the pay stub "
            f"door first, or keep this revision."
        )
    op.execute(f"DELETE FROM ref.paycheck_line_kinds WHERE name = '{KIND}'")
