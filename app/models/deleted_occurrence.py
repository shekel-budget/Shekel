"""
Shekel Budget App -- Deleted Occurrence Model (budget schema)

One month its owner deleted from a repeating item, and will not be asked for again (step#5217,
the card's Decision "A month you delete is remembered by the bill itself").  The item says so,
not the month's own row, which goes: a hidden row was lost with its paycheck, so removing the
paycheck and adding it back owed the month again, and nothing on it told a delete from an
archive.

**A month is known by its place in the item's line**, the 8th whatever day the 8th falls on, so a
change of the due day, of the price or of the account leaves it deleted.  **One the line has no
place for is known by its date**: the schedule was stopped, or how often it repeats was changed.
When a schedule begins again on that date the month takes its new place
(:mod:`app.services.deleted_occurrences`, the one writer).

**It names no scenario**, as the item's schedule names none.
"""

from sqlalchemy.orm import Mapped

from app.extensions import db
from app.models._definition_owner import (
    definition_key,
    one_definition,
    one_for_each_definition,
)
from app.models.columns import CreatedAt


class DeletedOccurrence(db.Model):
    """A month deleted from a bill, an income or a transfer.

    A child of EXACTLY ONE of :class:`~app.models.transaction_template.TransactionTemplate` or
    :class:`~app.models.transfer_template.TransferTemplate`, as a price is
    (:class:`~app.models.template_amount_version.TemplateAmountVersion`).

    Columns:

      ``transaction_template_id`` -- the bill or income; the row dies with it.
      ``transfer_template_id``    -- the transfer; the same.
      ``place_in_line``           -- which of its line's occurrences, or NULL for one off it.
      ``occurs_on``               -- the date of one off the line, else NULL: the schedule gives
          a place its date, and a second one here would part from it at the next change.
      ``on_card_id``              -- the card its row was on, where a card dated it, else NULL.
      ``on_card_from``            -- the day that row came onto the card, before which it was not
          due (``transactions.on_card_from``, whose row is gone).  Brought back onto the same
          card, it is due no earlier (:mod:`app.services.deleted_month_return`).
    """

    created_at: Mapped[CreatedAt]

    __tablename__ = "deleted_occurrences"
    __table_args__ = (
        one_definition(__tablename__),
        db.CheckConstraint(
            "(place_in_line IS NULL) <> (occurs_on IS NULL)",
            name="ck_deleted_occurrences_a_place_or_a_date",
        ),
        db.CheckConstraint(
            "place_in_line >= 1", name="ck_deleted_occurrences_positive_place_in_line",
        ),
        # Not both or neither: the card's own delete clears the card alone.
        db.CheckConstraint(
            "on_card_id IS NULL OR on_card_from IS NOT NULL",
            name="ck_deleted_occurrences_a_card_has_its_day",
        ),
        # A month is deleted once.
        one_for_each_definition(
            "uq_deleted_occurrences_transaction_template_id", "transaction",
            "place_in_line", "occurs_on",
        ),
        one_for_each_definition(
            "uq_deleted_occurrences_transfer_template_id", "transfer",
            "place_in_line", "occurs_on",
        ),
        {"schema": "budget"},
    )

    id = db.Column(db.Integer, primary_key=True)
    transaction_template_id: Mapped[int | None] = definition_key(__tablename__, "transaction")
    transfer_template_id: Mapped[int | None] = definition_key(__tablename__, "transfer")
    place_in_line = db.Column(db.Integer, nullable=True)
    occurs_on = db.Column(db.Date, nullable=True)
    # NULL off a card.  The card's own delete clears the first and leaves the month deleted: the
    # second then says nothing, since no other card is that one.
    on_card_id = db.Column(
        db.Integer,
        db.ForeignKey(
            "budget.accounts.id", ondelete="SET NULL",
            name="fk_deleted_occurrences_on_card_id",
        ),
        nullable=True,
    )
    on_card_from = db.Column(db.Date, nullable=True)

    transaction_template = db.relationship(
        "TransactionTemplate", back_populates="deleted_occurrences",
    )
    transfer_template = db.relationship(
        "TransferTemplate", back_populates="deleted_occurrences",
    )

    def __repr__(self):
        item = (
            f"txn_template_id={self.transaction_template_id}"
            if self.transaction_template_id is not None
            else f"transfer_template_id={self.transfer_template_id}"
        )
        return (
            f"<DeletedOccurrence id={self.id} {item} "
            f"place={self.place_in_line} date={self.occurs_on}>"
        )
