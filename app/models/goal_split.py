"""
Shekel Budget App -- Goal Split Models (budget schema)

Which goals of one savings account a transfer's money is for (step#7072, **ruling#7654**).  A
$250.00 transfer into savings can be $50.00 for Homeschool and the rest for the emergency fund.

**A split is a value, and a transfer names one** (a Decision on the card), and so does the
definition a transfer is one of: ``to_goal_split_id`` for the account the money goes to and
``from_goal_split_id`` for the one it leaves.  Naming none is the usual case: the money is the
goal's that has the rest of the account, by its
:attr:`~app.models.savings_goal.SavingsGoal.takes_the_rest`.  A split is
never changed once made, because paid transfers go on naming it:
:func:`app.services.goal_splits.split_for` finds the one that says the same thing or makes it.

**The parts never have to come to the transfer's amount.**  A part with no amount is what is
left of the transfer, and what no part takes is the rest's.  So a transfer the bank took $10.00
less of gives that much less to whoever has what is left, and nothing needs putting right.

**Keys hold a split to its account**: a part names a goal of the split's own account, and a
transfer's side names a split of that side's account, so money can go to no goal of an account
it does not touch.
"""

from sqlalchemy.orm import Mapped

from app.extensions import db
from app.models.columns import AccountId, CreatedAt, OwnerId


class GoalSplit(db.Model):
    """Which goals of one account a transfer's money is for.

    Columns:

      ``user_id``    -- the owner; the split goes with them.
      ``account_id`` -- the savings account whose goals it names.
    """

    user_id: Mapped[OwnerId]
    account_id: Mapped[AccountId]
    created_at: Mapped[CreatedAt]

    __tablename__ = "goal_splits"
    __table_args__ = (
        # What a part, and a side of a transfer, name to be held to the account.
        db.UniqueConstraint("id", "account_id", name="uq_goal_splits_id_account"),
        # The account is its owner's, as ``fk_transfers_owner_to_account`` holds a transfer's.
        db.ForeignKeyConstraint(
            ["account_id", "user_id"],
            ["budget.accounts.id", "budget.accounts.user_id"],
            name="fk_goal_splits_owner_account", ondelete="CASCADE",
        ),
        db.Index("ix_goal_splits_account_id", "account_id"),
        {"schema": "budget"},
    )

    id = db.Column(db.Integer, primary_key=True)

    parts = db.relationship(
        "GoalSplitPart", back_populates="split", cascade="all, delete-orphan",
        passive_deletes=True, lazy="selectin", order_by="GoalSplitPart.id",
    )

    def __repr__(self):
        return f"<GoalSplit {self.id} account={self.account_id}>"


class GoalSplitPart(db.Model):
    """What one goal gets of a transfer.

    Columns:

      ``goal_split_id`` -- the split; the part goes with it.
      ``account_id``    -- the split's account, here so both keys below can name it.
      ``goal_id``       -- the goal, at most once a split.
      ``amount``        -- what it gets, a magnitude whichever way the money moves.  NULL for
                           what the other parts leave of the transfer, at most one a split.
    """

    __tablename__ = "goal_split_parts"
    __table_args__ = (
        db.ForeignKeyConstraint(
            ["goal_split_id", "account_id"],
            ["budget.goal_splits.id", "budget.goal_splits.account_id"],
            name="fk_goal_split_parts_split", ondelete="CASCADE",
        ),
        # A goal is retired by its flag, so this fires only as its account or its owner goes.
        db.ForeignKeyConstraint(
            ["goal_id", "account_id"],
            ["budget.savings_goals.id", "budget.savings_goals.account_id"],
            name="fk_goal_split_parts_goal", ondelete="CASCADE",
        ),
        db.UniqueConstraint(
            "goal_split_id", "goal_id", name="uq_goal_split_parts_split_goal",
        ),
        db.CheckConstraint("amount > 0", name="ck_goal_split_parts_positive_amount"),
        db.Index(
            "uq_goal_split_parts_what_is_left", "goal_split_id", unique=True,
            postgresql_where=db.text("amount IS NULL"),
        ),
        db.Index("ix_goal_split_parts_goal_id", "goal_id"),
        {"schema": "budget"},
    )

    id = db.Column(db.Integer, primary_key=True)
    goal_split_id = db.Column(db.Integer, nullable=False)
    account_id = db.Column(db.Integer, nullable=False)
    goal_id = db.Column(db.Integer, nullable=False)
    amount = db.Column(db.Numeric(12, 2), nullable=True)

    split = db.relationship("GoalSplit", back_populates="parts")

    def __repr__(self):
        return (
            f"<GoalSplitPart split={self.goal_split_id} goal={self.goal_id} "
            f"amount={self.amount}>"
        )
