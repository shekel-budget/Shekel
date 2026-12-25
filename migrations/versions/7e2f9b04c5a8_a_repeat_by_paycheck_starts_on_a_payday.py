"""a repeat by paycheck starts on the payday its start already meant

Revision ID: 7e2f9b04c5a8
Revises: d35977b39d66
Create Date: 2026-12-24

Step#5216, task#6624 (ruling#6630, and its Decision that the typed day is stored in
``starts_on`` itself).  A ``starts_on`` between two paydays has meant, of a rule that
repeats by paycheck, the payday of the paycheck it falls in.  From this step it is the
very day the first one is due: "Feb 4" typed on Jan 30 is due Feb 4, where it was Jan 23.
A rule already holding such a day would have its first bill move to a day nobody typed.

What it does
------------

``budget.recurrence_rules.starts_on``, of a rule whose unit is ``period``: a day between two
of its owner's recorded paydays becomes the earlier of the two, which is the day the code
before this step reads it as.  **No bill, amount or due date moves.**  A bill's, a transfer's
and a paycheck line's rule are read alike, archived ones too.

Two kinds of start are left as they are:

* **Before the first recorded payday**: both readings answer that first payday.
* **After the last recorded payday**, with no bill recorded for that day: which days are
  paydays there is the pay schedule's to work out, and this module copies none of it.  Every
  save has stored a payday, so only a change of the pay schedule after the save can leave
  another day there.  Its first bill is paid by the same paycheck under either reading, and
  ``6b51949c2c1b`` has refused every such rule with a bill recorded on that last payday.

The 2026-12-24 production dump holds no rule this changes: each starts on a payday.

Downgrade
---------

The same statement, which is then about the days owners have typed since: the code below
reads one as its paycheck's payday, and stores that payday at its next save.  **The day an
owner typed is forgotten**, but for its bill, which keeps its ``due_date``.  The day that
bill answers (``occurs_on``) goes to the payday with the rule: the code below
``6b51949c2c1b`` knows a bill by it, and would write a second one for the same paycheck.
A bill recorded for a typed day after the last recorded payday shows that the last recorded
paycheck pays it, so its rule goes back too.
"""
import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision = "7e2f9b04c5a8"
down_revision = "d35977b39d66"
branch_labels = None
depends_on = None

#: Every paycheck rule whose start is no payday of its owner's, with the payday of the paycheck
#: it falls in: where a later payday is recorded, or a bill at the start's place answers that day.
OFF_A_PAYDAY = """
    SELECT r.id, r.starts_on, r.starts_at_place, r.transaction_template_id,
           r.transfer_template_id,
           max(p.start_date) FILTER (WHERE p.start_date < r.starts_on) AS payday
    FROM budget.recurrence_rules r
    JOIN ref.recurrence_units u ON u.id = r.unit_id AND u.name = 'period'
    LEFT JOIN budget.transaction_templates bill ON bill.id = r.transaction_template_id
    LEFT JOIN budget.transfer_templates move ON move.id = r.transfer_template_id
    LEFT JOIN salary.paycheck_lines line ON line.id = r.paycheck_line_id
    LEFT JOIN salary.salary_profiles job ON job.id = line.salary_profile_id
    JOIN budget.pay_periods p
      ON p.user_id = COALESCE(bill.user_id, move.user_id, job.user_id)
    GROUP BY r.id
    HAVING min(p.start_date) < r.starts_on
       AND NOT bool_or(p.start_date = r.starts_on)
       AND (
           max(p.start_date) > r.starts_on
           OR EXISTS (
               SELECT 1 FROM budget.transactions t
               WHERE t.template_id = r.transaction_template_id
                 AND t.place_in_line = r.starts_at_place AND t.occurs_on = r.starts_on
           )
           OR EXISTS (
               SELECT 1 FROM budget.transfers t
               WHERE t.transfer_template_id = r.transfer_template_id
                 AND t.place_in_line = r.starts_at_place AND t.occurs_on = r.starts_on
           )
       )
"""


def _start_on_paydays() -> None:
    """Put each start of :data:`OFF_A_PAYDAY`, and the bill that answers it, on its payday.

    One statement, so the bills are found by the starts as they stood before it.
    """
    op.execute(sa.text(f"""
        WITH found AS ({OFF_A_PAYDAY}),
        bills AS (
            UPDATE budget.transactions AS t SET occurs_on = found.payday FROM found
            WHERE t.template_id = found.transaction_template_id
              AND t.place_in_line = found.starts_at_place AND t.occurs_on = found.starts_on
        ),
        transfers AS (
            UPDATE budget.transfers AS t SET occurs_on = found.payday FROM found
            WHERE t.transfer_template_id = found.transfer_template_id
              AND t.place_in_line = found.starts_at_place AND t.occurs_on = found.starts_on
        )
        UPDATE budget.recurrence_rules AS r SET starts_on = found.payday FROM found
        WHERE r.id = found.id
    """))


def upgrade():
    """Store the payday each start between two paydays has meant."""
    _start_on_paydays()


def downgrade():
    """Put each day an owner typed back on the payday the code below reads it as."""
    _start_on_paydays()
