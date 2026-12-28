"""
Shekel Budget App -- Leftover Answer Change Model (budget schema)

One change of what an item says happens to money left over, from one paycheck on
(step#6530, ``docs/design/envelopes.md`` section 2).  The item's first answer is a
column of the item (``transaction_templates.leftover_answer_id``), true of every
paycheck before the first change; each later answer is a row here.
:class:`app.utils.leftover.LeftoverSetting` is the two read together, and
:mod:`app.services.leftover_setting_service` the one writer.

**It is a DATE, not a paycheck's id.**  A paycheck reads the latest change dated
on or before its own first day.  Tied to the paycheck, a change would be deleted
with it, or would refuse the deletion, when the owner rebuilds the schedule; the
setting belongs to the item and outlives any one paycheck (step#6530's Decision).
**The day is that paycheck's name, so a change of the paydays restates it** where the
paycheck is paid on another day, in the same write (step#6852,
:mod:`app.services.pay_period_lines`).

**The type is here so the database can hold the rule on every change**: only an
expense goes back or carries over.  ``fk_leftover_answer_changes_definition``
holds it equal to the item's own type, so it is no second home of that fact, and
``fk_leftover_answer_changes_answer`` holds the pair to the ones the catalogue
allows.
"""

from sqlalchemy.orm import Mapped

from app.extensions import db
from app.models.columns import CreatedAt, UpdatedAt


class LeftoverAnswerChange(db.Model):
    """An item's answer for money left over, from one day on.

    Columns:

      ``transaction_template_id`` -- the item; the row dies with it.
      ``transaction_type_id``     -- the item's own type, held equal by the
          composite key and written by the relationship, never by hand.
      ``effective_date``          -- the first day of the paycheck it starts
          from.  At most one change a day for an item.
      ``leftover_answer_id``      -- the answer from then on.
    """

    created_at: Mapped[CreatedAt]
    updated_at: Mapped[UpdatedAt]

    __tablename__ = "leftover_answer_changes"
    __table_args__ = (
        db.UniqueConstraint(
            "transaction_template_id", "effective_date",
            name="uq_leftover_answer_changes_definition_date",
        ),
        # The window every stated date falls in, as
        # ``ck_template_amount_versions_effective_date_range`` holds a price's.
        # The app writes a saved paycheck's first day, so only a hand-run
        # statement could meet it.
        db.CheckConstraint(
            "effective_date >= DATE '2000-01-01' "
            "AND effective_date <= DATE '2100-12-31'",
            name="ck_leftover_answer_changes_effective_date_range",
        ),
        # The item and its type in one key.  ON UPDATE CASCADE because an item's
        # type may change: its changes follow it, and the next key then refuses
        # one the new type may not have.
        db.ForeignKeyConstraint(
            ["transaction_template_id", "transaction_type_id"],
            [
                "budget.transaction_templates.id",
                "budget.transaction_templates.transaction_type_id",
            ],
            name="fk_leftover_answer_changes_definition",
            ondelete="CASCADE", onupdate="CASCADE",
        ),
        db.ForeignKeyConstraint(
            ["transaction_type_id", "leftover_answer_id"],
            [
                "ref.leftover_answers_by_type.transaction_type_id",
                "ref.leftover_answers_by_type.leftover_answer_id",
            ],
            name="fk_leftover_answer_changes_answer",
            ondelete="RESTRICT",
        ),
        {"schema": "budget"},
    )

    id = db.Column(db.Integer, primary_key=True)
    transaction_template_id = db.Column(db.Integer, nullable=False)
    transaction_type_id = db.Column(db.Integer, nullable=False)
    effective_date = db.Column(db.Date, nullable=False)
    leftover_answer_id = db.Column(db.Integer, nullable=False)

    # The item's side holds the collection
    # (``TransactionTemplate.leftover_changes``), which writes both key columns.
    transaction_template = db.relationship(
        "TransactionTemplate", back_populates="leftover_changes",
    )

    def __repr__(self):
        return (
            f"<LeftoverAnswerChange template={self.transaction_template_id} "
            f"from={self.effective_date} answer={self.leftover_answer_id}>"
        )
