"""
Shekel Budget App -- Ended Accounts Models (budget schema)

The account a repeating item was on before a day its owner typed, kept for the bills due up to
then (step#5218, **ruling#5374**).  The item names the account it is on from then on
(``transaction_templates.account_id``; ``transfer_templates.from_account_id`` and
``to_account_id``), and each row here an earlier one, with the last day it held.  Rent of
$1,200.00 on the 1st, moved to Savings "from Mar 1", is on Savings, with Checking kept here
until Feb 28: January's and February's are on Checking whenever they are written.
:mod:`app.services.definition_accounts` reads the two together.

**Only a change with a date typed leaves a row** (a Decision on the card).  With none typed
every unpaid bill takes the new account (**ruling#5375**), so there is nothing to remember: a
paid one's own row says where it was paid.

**The newest account stays on the item** (another): the card's own item and the card payment
are held to their card by a key onto that column.

**A transfer keeps which goals it was for beside its two accounts** (step#7072, a Decision on
that card), since a goal is one of an account: $50.00 of each $250.00 for Homeschool, and
$100.00 from Mar 1, is $50.00 here until Feb 28.

**A row belongs to the item, not to its schedule**, because a day means the same whatever the
schedule is: a transfer set to "Does not repeat" and repeated again keeps a change still to
come.

**A bill has one account and a transfer two, so they are two tables**, each keyed to its own
kind of item, and neither can hold the other's.
"""

from sqlalchemy.orm import Mapped

from app.extensions import db
from app.models.columns import CreatedAt


class BillEndedAccount(db.Model):
    """The account a bill or an income was on, up to one day.

    Columns:

      ``transaction_template_id`` -- the item; the row dies with it.
      ``until_day``               -- the last day it held, at most one set a day.
      ``account_id``              -- the account.
    """

    created_at: Mapped[CreatedAt]

    __tablename__ = "bill_ended_accounts"
    __table_args__ = (
        db.UniqueConstraint(
            "transaction_template_id", "until_day",
            name="uq_bill_ended_accounts_transaction_template_id_until_day",
        ),
        # What a delete of the account asks (``ON DELETE RESTRICT``).
        db.Index("ix_bill_ended_accounts_account_id", "account_id"),
        {"schema": "budget"},
    )

    id = db.Column(db.Integer, primary_key=True)
    until_day = db.Column(db.Date, nullable=False)
    transaction_template_id = db.Column(
        db.Integer,
        db.ForeignKey(
            "budget.transaction_templates.id", ondelete="CASCADE",
            name="fk_bill_ended_accounts_transaction_template_id",
        ),
        nullable=False,
    )
    account_id = db.Column(
        db.Integer,
        db.ForeignKey(
            "budget.accounts.id", ondelete="RESTRICT",
            name="fk_bill_ended_accounts_account_id",
        ),
        nullable=False,
    )

    template = db.relationship("TransactionTemplate", back_populates="ended_accounts")

    def __repr__(self):
        return (
            f"<BillEndedAccount template={self.transaction_template_id} "
            f"until {self.until_day} account={self.account_id}>"
        )


class TransferEndedAccounts(db.Model):
    """The two accounts a transfer moved money between, up to one day.

    Both are kept though only one of them changed: which two a transfer moves money between
    is one fact.  Where the goals alone changed they are the two it was on before and is on
    since (:func:`app.services.definition_accounts.accounts_of` reads the stretches as one).

    Columns:

      ``transfer_template_id`` -- the item; the row dies with it.
      ``until_day``            -- the last day they held, at most one set a day.
      ``from_account_id``      -- the account the money left.
      ``to_account_id``        -- the account it went to.
      ``from_goal_split_id``   -- which goals of the first it was for
                                  (:mod:`app.models.goal_split`); NULL for the goal that has
                                  the rest of the account.
      ``to_goal_split_id``     -- which goals of the second, likewise.
    """

    created_at: Mapped[CreatedAt]

    __tablename__ = "transfer_ended_accounts"
    __table_args__ = (
        db.UniqueConstraint(
            "transfer_template_id", "until_day",
            name="uq_transfer_ended_accounts_transfer_template_id_until_day",
        ),
        # As ``ck_transfer_templates_different_accounts`` holds the item's own pair.
        db.CheckConstraint(
            "from_account_id != to_account_id",
            name="ck_transfer_ended_accounts_different_accounts",
        ),
        db.Index("ix_transfer_ended_accounts_from_account_id", "from_account_id"),
        db.Index("ix_transfer_ended_accounts_to_account_id", "to_account_id"),
        # A side's split is one of that side's account, as ``fk_transfers_to_goal_split`` holds.
        db.ForeignKeyConstraint(
            ["from_goal_split_id", "from_account_id"],
            ["budget.goal_splits.id", "budget.goal_splits.account_id"],
            name="fk_transfer_ended_accounts_from_goal_split", ondelete="RESTRICT",
        ),
        db.ForeignKeyConstraint(
            ["to_goal_split_id", "to_account_id"],
            ["budget.goal_splits.id", "budget.goal_splits.account_id"],
            name="fk_transfer_ended_accounts_to_goal_split", ondelete="RESTRICT",
        ),
        db.Index("ix_transfer_ended_accounts_from_goal_split_id", "from_goal_split_id"),
        db.Index("ix_transfer_ended_accounts_to_goal_split_id", "to_goal_split_id"),
        {"schema": "budget"},
    )

    id = db.Column(db.Integer, primary_key=True)
    until_day = db.Column(db.Date, nullable=False)
    transfer_template_id = db.Column(
        db.Integer,
        db.ForeignKey(
            "budget.transfer_templates.id", ondelete="CASCADE",
            name="fk_transfer_ended_accounts_transfer_template_id",
        ),
        nullable=False,
    )
    from_account_id = db.Column(
        db.Integer,
        db.ForeignKey(
            "budget.accounts.id", ondelete="RESTRICT",
            name="fk_transfer_ended_accounts_from_account_id",
        ),
        nullable=False,
    )
    to_account_id = db.Column(
        db.Integer,
        db.ForeignKey(
            "budget.accounts.id", ondelete="RESTRICT",
            name="fk_transfer_ended_accounts_to_account_id",
        ),
        nullable=False,
    )
    from_goal_split_id = db.Column(db.Integer, nullable=True)
    to_goal_split_id = db.Column(db.Integer, nullable=True)

    template = db.relationship("TransferTemplate", back_populates="ended_accounts")

    def __repr__(self):
        return (
            f"<TransferEndedAccounts template={self.transfer_template_id} "
            f"until {self.until_day} "
            f"from={self.from_account_id} to={self.to_account_id}>"
        )
