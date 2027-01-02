"""a date the app filled in on a card is not the day he says he paid

Revision ID: 3c8e5a1f7d29
Revises: 5b1e7d94c2a8
Create Date: 2027-01-01

step#6537, task#8024::

    budget.financial_events.occurred_on    the app's own date of a card's bill, NULL

**Why.**  Paid, Credit or a tick with no day typed puts a bill on a card on the bill's own date:
its due date, or its payday where it has none.  The app kept that as two days, the one the card
counts the charge from and the one he says he paid, and he said neither.  The day money was paid
now says which paycheck it counts in, as the earlier of his word and the bank's, so a date
nobody said would put a charge the bank shows later in the paycheck before.

**Which payments.**  A bill's or a deposit's on a credit card whose day is its own date, recorded
after that date had come: pressed on the date itself, the day is the press's and is kept.

**No balance moves.**  The card goes on counting each from ``stated_bank_day``, or from the bank
line matched to it, and neither is touched.

**The downgrade writes the day an account counts a payment from as his word again** wherever one
gives the first and not the second, which is what the app before this wrote for every one of them.
One put on a card and since moved to checking is among them, and the upgrade, which reads cards
alone, would leave it so.
"""

from alembic import op


# revision identifiers, used by Alembic.
revision = "3c8e5a1f7d29"
down_revision = "5b1e7d94c2a8"
branch_labels = None
depends_on = None

#: A bill's or a deposit's payment, by its one side and its one share.
_A_PAYMENT = """
      FROM budget.financial_event_sides AS side
      JOIN budget.financial_event_shares AS share
        ON share.event_id = side.event_id AND NOT share.is_purchase
      JOIN budget.transactions AS plan ON plan.id = share.transaction_id
"""


def upgrade():
    """Take back, as his word, each date the app filled in for a payment on a card."""
    op.execute(f"""
        UPDATE budget.financial_events AS event
           SET occurred_on = NULL
        {_A_PAYMENT}
          JOIN budget.pay_periods AS paycheck ON paycheck.id = plan.pay_period_id
          JOIN budget.accounts AS account ON account.id = side.account_id
          JOIN ref.account_types AS kind
            ON kind.id = account.account_type_id AND kind.has_revolving_credit
         WHERE side.event_id = event.id
           AND event.occurred_on = side.stated_bank_day
           AND event.occurred_on = COALESCE(plan.due_date, paycheck.start_date)
           AND event.occurred_on
               < (event.created_at AT TIME ZONE 'America/New_York')::date
    """)


def downgrade():
    """Write the day its account counts each payment from as his word again."""
    op.execute(f"""
        UPDATE budget.financial_events AS event
           SET occurred_on = side.stated_bank_day
        {_A_PAYMENT}
         WHERE side.event_id = event.id
           AND event.occurred_on IS NULL
           AND side.stated_bank_day IS NOT NULL
    """)
