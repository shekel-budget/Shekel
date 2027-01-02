"""
Shekel Budget App -- Joined Item Model (budget schema)

What an item that is gone became, where all it held went in another (step#6532).  One name is one
item, so two that come to share one are joined: every purchase of the first is the second's, and
the first is deleted (:func:`app.services.definition_delete.end_in_another`, the one writer).

**It is for what names an item by its number and no key**, which is a forecast written down alone
(:mod:`app.models.kept_forecast`).  A forecast is never edited, so it goes on naming the item that
is gone, and read by that it would list a joined row twice: planned and never come, then come and
never planned.  Everything else that named the item names the other from the day they are joined.

An item joined in its turn takes with it those joined into it: each row here names an item that is
there now, or goes with it.
"""

from sqlalchemy.orm import Mapped

from app.extensions import db
from app.models.columns import CreatedAt


class JoinedItem(db.Model):
    """One bill, income or one-time item that is gone, and the item its money is in now.

    Columns:

      ``gone_item_id``            -- the number the item had, which no other is ever given.  By
          number and no key, since nothing has it.
      ``transaction_template_id`` -- the item it is in, which this row goes with.
      ``created_at``              -- when the two were joined.
    """

    created_at: Mapped[CreatedAt]

    __tablename__ = "joined_items"
    __table_args__ = (
        db.UniqueConstraint("gone_item_id", name="uq_joined_items_gone_item_id"),
        {"schema": "budget"},
    )

    id = db.Column(db.Integer, primary_key=True)
    gone_item_id = db.Column(db.Integer, nullable=False)
    transaction_template_id = db.Column(
        db.Integer,
        db.ForeignKey(
            "budget.transaction_templates.id", name="fk_joined_items_transaction_template_id",
            ondelete="CASCADE",
        ),
        nullable=False,
    )

    def __repr__(self):
        return f"<JoinedItem {self.gone_item_id} is in {self.transaction_template_id}>"
