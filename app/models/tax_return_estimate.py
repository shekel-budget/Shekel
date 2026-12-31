"""
Shekel Budget App -- Tax Return Estimate Model (budget schema)

What the Taxes tab said a tax return came to on the day its refund, or the tax owed on it, was
recorded (step#7648), so an owner can see how close the estimate was.

**Kept, where every other tax figure is worked out each time.**  The tab's figure goes on moving
after the money comes: with a pay stub corrected, a tax rule corrected, or the count of children,
which has no date.  A figure that moved afterwards would grade itself.

**It is the return's own figure, and never what the plan's row said**, since an owner may have
typed the filed amount over that, and the two would then always agree.

**It belongs to the payment**: one row for the share that records it, gone with it when the
payment is undone, and still there when only the amount is corrected.  A payment whose tax year
could not be worked out has none.  :mod:`app.services.money_writer` alone makes one, in the act
that records the payment.
"""

from sqlalchemy.orm import Mapped

from app.extensions import db
from app.models.columns import CreatedAt


class TaxReturnEstimate(db.Model):
    """What one tax return was estimated to come to when its money was recorded.

    Columns:
        share_id -- how much of the money that moved was this return's: the payment.  It says
            whose this is, and its plan says which return and which year.
        refund -- what the return came to: below zero where tax was owed, the same whichever of
            the two was recorded.
    """

    created_at: Mapped[CreatedAt]

    __tablename__ = "tax_return_estimates"
    __table_args__ = (
        db.PrimaryKeyConstraint("id", name="pk_tax_return_estimates"),
        # A payment has one.
        db.UniqueConstraint("share_id", name="uq_tax_return_estimates_share"),
        # Any amount of money, either way.  PostgreSQL sorts NaN above every number.
        db.CheckConstraint(
            "refund < 'NaN'::numeric", name="ck_tax_return_estimates_refund_is_a_number",
        ),
        {"schema": "budget"},
    )

    id = db.Column(db.Integer, autoincrement=True, nullable=False)
    share_id = db.Column(
        db.Integer,
        db.ForeignKey(
            "budget.financial_event_shares.id",
            name="fk_tax_return_estimates_share", ondelete="CASCADE",
        ),
        nullable=False,
    )
    refund = db.Column(db.Numeric(12, 2), nullable=False)

    share = db.relationship("EventShare", back_populates="tax_return_estimate")

    def __repr__(self) -> str:
        return f"<TaxReturnEstimate ${self.refund} of share {self.share_id}>"
