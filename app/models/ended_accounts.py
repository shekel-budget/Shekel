"""
Shekel Budget App -- Ended Accounts Models (budget schema)

The account a repeating item moved money in before it was moved to another, kept for the
occurrences that were planned on it (step#5218, **ruling#5374**).  The item names the account
it is on now (``transaction_templates.account_id``; ``transfer_templates.from_account_id``
and ``to_account_id``), and each row here an earlier one, with the last occurrence it held.
An occurrence is known by its place in its schedule's line (**ruling#5682**), so rent of
$1,200.00 on the 1st, on Checking for January and February and on Savings from March, is on
Savings, with Checking kept here until place 2.
:mod:`app.services.definition_accounts` reads the two together.

**The newest account stays on the item** (the card's Decision): the card's own item and the
card payment are held to their card by a key onto that column.  Only an ended set is a row.

**A row belongs to the schedule's LINE, not to the item**, because its place is a place in
that line.  A $100.00 transfer that left Checking after its fifth, its repeat cleared and set
again, starts a new line at place 1, and its first five are not on Checking.

**A bill has one account and a transfer two, so they are two tables, and each key says which
kind it is**: it names the schedule by the column that names its owner
(``uq_recurrence_rules_transaction_template_id``, and the transfer's), so a transfer's
schedule cannot hold a bill's old account.
"""

from app.extensions import db
from app.models.mixins import CreatedAtMixin


class BillEndedAccount(CreatedAtMixin, db.Model):
    """The account a bill or an income was on, up to one place in its line.

    Columns:

      ``transaction_template_id`` -- the item, by its schedule; the row dies with it.
      ``until_place``             -- the last occurrence it held, at most one set a place.
      ``account_id``              -- the account.
    """

    __tablename__ = "bill_ended_accounts"
    __table_args__ = (
        db.UniqueConstraint(
            "transaction_template_id", "until_place",
            name="uq_bill_ended_accounts_transaction_template_id_until_place",
        ),
        # A line is counted from its first place (``recurrence.FIRST_PLACE_IN_LINE``), so a
        # set that ended before it held nothing.
        db.CheckConstraint(
            "until_place >= 1", name="ck_bill_ended_accounts_positive_until_place",
        ),
        # What a delete of the account asks (``ON DELETE RESTRICT``).
        db.Index("ix_bill_ended_accounts_account_id", "account_id"),
        {"schema": "budget"},
    )

    id = db.Column(db.Integer, primary_key=True)
    until_place = db.Column(db.Integer, nullable=False)
    transaction_template_id = db.Column(
        db.Integer,
        db.ForeignKey(
            "budget.recurrence_rules.transaction_template_id", ondelete="CASCADE",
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

    rule = db.relationship("RecurrenceRule", back_populates="bill_ended_accounts")

    def __repr__(self):
        return (
            f"<BillEndedAccount template={self.transaction_template_id} "
            f"until place {self.until_place} account={self.account_id}>"
        )


class TransferEndedAccounts(CreatedAtMixin, db.Model):
    """The two accounts a transfer moved money between, up to one place in its line.

    Both are kept though only one of them changed: which pair an occurrence moves money
    between is one fact.

    Columns:

      ``transfer_template_id`` -- the item, by its schedule; the row dies with it.
      ``until_place``          -- the last occurrence they held, at most one set a place.
      ``from_account_id``      -- the account the money left.
      ``to_account_id``        -- the account it went to.
    """

    __tablename__ = "transfer_ended_accounts"
    __table_args__ = (
        db.UniqueConstraint(
            "transfer_template_id", "until_place",
            name="uq_transfer_ended_accounts_transfer_template_id_until_place",
        ),
        # See the bill's.
        db.CheckConstraint(
            "until_place >= 1", name="ck_transfer_ended_accounts_positive_until_place",
        ),
        # As ``ck_transfer_templates_different_accounts`` holds the item's own pair.
        db.CheckConstraint(
            "from_account_id != to_account_id",
            name="ck_transfer_ended_accounts_different_accounts",
        ),
        db.Index("ix_transfer_ended_accounts_from_account_id", "from_account_id"),
        db.Index("ix_transfer_ended_accounts_to_account_id", "to_account_id"),
        {"schema": "budget"},
    )

    id = db.Column(db.Integer, primary_key=True)
    until_place = db.Column(db.Integer, nullable=False)
    transfer_template_id = db.Column(
        db.Integer,
        db.ForeignKey(
            "budget.recurrence_rules.transfer_template_id", ondelete="CASCADE",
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

    rule = db.relationship("RecurrenceRule", back_populates="transfer_ended_accounts")

    def __repr__(self):
        return (
            f"<TransferEndedAccounts template={self.transfer_template_id} "
            f"until place {self.until_place} "
            f"from={self.from_account_id} to={self.to_account_id}>"
        )
