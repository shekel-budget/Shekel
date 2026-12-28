"""
Shekel Budget App -- Paycheck Leftover Choice Model (budget schema)

What the owner chose to happen to one item's money left over in ONE paycheck, where
it differs from the item's setting (step#6530, ``docs/design/envelopes.md`` section
2): back to checking, or carries over.  No row is "as usual", the setting's answer.
:mod:`app.services.paycheck_leftover_service` is the one writer.

**It is keyed on the paycheck, where a change of the setting is dated**
(:class:`~app.models.leftover_answer_change.LeftoverAnswerChange`): the choice is
about the money in that paycheck, so when the paycheck goes the choice has no
subject and goes with it.  The doors that remove paychecks ask first
(:mod:`app.services.pay_period_gates`), and a rebuild, which keeps the bill, makes the
same choice for the paycheck the bill goes to (a Decision on step#5216).

**It is not a column of the row** (step#6530's Decision): two rows of one item in one
paycheck would each hold an answer about the same money, and a choice would travel
with a row moved to another paycheck.

**Only a pooled answer may be stored**, one of the two an envelope has: a bill that
will not be paid is Cancelled, which is its own status (the same Decision).  The
answer's ``is_pooled`` rides along so the database holds that: the key onto
``ref.leftover_answers (id, is_pooled)`` makes it the answer's own, and the CHECK
asks for true.
"""

from sqlalchemy.orm import Mapped

from app.extensions import db
from app.models.columns import CreatedAt, UpdatedAt


class PaycheckLeftoverChoice(db.Model):
    """One item's answer for money left over in one paycheck.

    Columns:

      ``user_id``                 -- the owner, held equal to the item's and the
          paycheck's by the two composite keys, so no choice joins one owner's
          item to another's paycheck.
      ``transaction_template_id`` -- the item.
      ``transaction_type_id``     -- the item's own type, held equal by the
          composite key, so the pair of type and answer is the catalogue's.
      ``scenario_id``             -- the scenario whose rows it speaks of.  A plain
          key, as a row's own is, so no key holds whose scenario it is: its one
          writer copies it from the row the choice is made on.
      ``pay_period_id``           -- the paycheck.
      ``leftover_answer_id``      -- "Back to checking" or "Carries over".
      ``is_pooled``               -- the answer's own flag, always true.

    A row dies with its item, its scenario or its paycheck.
    """

    created_at: Mapped[CreatedAt]
    updated_at: Mapped[UpdatedAt]

    __tablename__ = "paycheck_leftover_choices"
    __table_args__ = (
        # One choice for an item's money in a paycheck.  Also the index the keys
        # onto the item are checked by, and a row's own choice is read by.
        db.UniqueConstraint(
            "transaction_template_id", "scenario_id", "pay_period_id",
            name="uq_paycheck_leftover_choices_item_paycheck",
        ),
        db.CheckConstraint(
            "is_pooled", name="ck_paycheck_leftover_choices_is_pooled",
        ),
        db.ForeignKeyConstraint(
            ["transaction_template_id", "user_id"],
            [
                "budget.transaction_templates.id",
                "budget.transaction_templates.user_id",
            ],
            name="fk_paycheck_leftover_choices_owner_item",
            ondelete="CASCADE",
        ),
        # ON UPDATE CASCADE because an item's type may change: the choice follows
        # it, and the pairs key then refuses one the new type may not have.
        db.ForeignKeyConstraint(
            ["transaction_template_id", "transaction_type_id"],
            [
                "budget.transaction_templates.id",
                "budget.transaction_templates.transaction_type_id",
            ],
            name="fk_paycheck_leftover_choices_item_type",
            ondelete="CASCADE", onupdate="CASCADE",
        ),
        db.ForeignKeyConstraint(
            ["pay_period_id", "user_id"],
            ["budget.pay_periods.id", "budget.pay_periods.user_id"],
            name="fk_paycheck_leftover_choices_owner_period",
            ondelete="CASCADE",
        ),
        db.ForeignKeyConstraint(
            ["transaction_type_id", "leftover_answer_id"],
            [
                "ref.leftover_answers_by_type.transaction_type_id",
                "ref.leftover_answers_by_type.leftover_answer_id",
            ],
            name="fk_paycheck_leftover_choices_answer",
            ondelete="RESTRICT",
        ),
        db.ForeignKeyConstraint(
            ["leftover_answer_id", "is_pooled"],
            ["ref.leftover_answers.id", "ref.leftover_answers.is_pooled"],
            name="fk_paycheck_leftover_choices_pooled_answer",
            ondelete="RESTRICT",
        ),
        # What a paycheck's delete finds its choices by, and a scenario's.
        db.Index("idx_paycheck_leftover_choices_period", "pay_period_id"),
        db.Index("idx_paycheck_leftover_choices_scenario", "scenario_id"),
        {"schema": "budget"},
    )

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, nullable=False)
    transaction_template_id = db.Column(db.Integer, nullable=False)
    transaction_type_id = db.Column(db.Integer, nullable=False)
    scenario_id = db.Column(
        db.Integer,
        db.ForeignKey(
            "budget.scenarios.id",
            name="fk_paycheck_leftover_choices_scenario",
            ondelete="CASCADE",
        ),
        nullable=False,
    )
    pay_period_id = db.Column(db.Integer, nullable=False)
    leftover_answer_id = db.Column(db.Integer, nullable=False)
    is_pooled = db.Column(db.Boolean, nullable=False, default=True)

    def __repr__(self):
        return (
            f"<PaycheckLeftoverChoice template={self.transaction_template_id} "
            f"period={self.pay_period_id} answer={self.leftover_answer_id}>"
        )
