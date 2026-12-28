"""
Shekel Budget App -- Unexplained Drop Answer Model (budget schema)

The owner's word that no payment he planned explains what a card's typed balances, up to one
of them, are lower by (step#7183).

A balance typed lower than the records come to can be a payment sent and never marked Paid,
so he is asked about each automatic payment it could be
(:func:`app.services.balance_at.unexplained_drop`).  Once he has said No and none is left to
ask about, something else brought the card down: a refund nobody recorded, say.  That is a
fact about the BALANCE, and it is what this row says.

**It is not what each No says of its payment.**  "This payment is not in that balance" is
kept on the payment (:attr:`~app.models.transfer.Transfer.after_balance_id`), which it dates.
The one was read off the other until this table, and went wrong both ways: $300.00 typed
later over a payment answered No brought its $600.00 back, and a No about one of two payments
stopped him being asked about the other.  Kept here, it stands whatever becomes of the
payment: paid, cancelled, deleted, typed over or sent to another card.

**A row beside the balance, since a balance is never edited**
(:mod:`app.models.append_only`), as :class:`~app.models.anchor_release.AnchorRelease` stands
beside a bank's.  Unlike a release it can be taken back: a payment he says after all was in
that balance contradicts it, and its row goes.

Writes and reads: :mod:`app.services.transfer_service._open_drop` alone.
"""

from sqlalchemy.orm import Mapped

from app.extensions import db
from app.models.columns import CreatedAt


class UnexplainedDropAnswer(db.Model):
    """One balance typed for a card, whose drop no planned payment explains.

    Attributes:
        account_id: The card.  Held equal to the balance's account by the composite key,
            which is the one path to it.
        anchor_id: The balance, a ``budget.account_anchor_history`` row the owner typed.
            Nothing his balances were lower by up to it is asked about again.
    """

    created_at: Mapped[CreatedAt]

    __tablename__ = "unexplained_drop_answers"
    __table_args__ = (
        # A balance is answered for or it is not.
        db.UniqueConstraint("anchor_id", name="uq_unexplained_drop_answers_anchor"),
        # Keyed onto ``uq_anchor_history_account_id``, so an answer cannot name another
        # account's balance.  CASCADE: a balance goes only with its account, and its
        # answer with it.
        db.ForeignKeyConstraint(
            ["account_id", "anchor_id"],
            ["budget.account_anchor_history.account_id",
             "budget.account_anchor_history.id"],
            name="fk_unexplained_drop_answers_anchor",
            ondelete="CASCADE",
        ),
        # The one read: a card's answers.
        db.Index("idx_unexplained_drop_answers_account", "account_id"),
        {"schema": "budget"},
    )

    id = db.Column(db.Integer, primary_key=True)
    account_id = db.Column(db.Integer, nullable=False)
    anchor_id = db.Column(db.Integer, nullable=False)

    def __repr__(self):
        return (
            f"<UnexplainedDropAnswer card={self.account_id} "
            f"balance={self.anchor_id}>"
        )
