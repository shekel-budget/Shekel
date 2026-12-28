"""
Shekel Budget App -- Card Item Model (budget schema)

WHICH DEFINITIONS a card's own money is recorded under: its cash back
(step#1038), its interest and its fees (step#1247).

**One row says "this definition is this card's item of this kind"**, and the
kind is ``ref.card_item_kinds``' (:class:`app.enums.CardItemKindEnum`):

* **Cash back** (ruling#5568: "The card owns one 'Cash back' item, and every
  redemption is an entry under it").  A redemption is a credit on the card that
  lowers what it owes, by hand or by the issuer's automatic redemption.  It is
  stored as a refund is, a purchase below zero under a spending row
  (ruling#5812).  Cash back the card took back is an entry above zero there
  (task#5679).
* **Interest** and **Fees** (step#1247's decision, ruling#6719: "One table and
  one set of rules for all three").  Each charge is an entry above zero, and
  money the card company gives back is one below zero.

What tells such an entry from any other purchase is WHICH DEFINITION its row
belongs to, the one this row names.  So a reader asks an id, never a name or a
category (``.claude/rules/coding.md``, reference tables), and an entry the
statement import recorded and one added by hand are the same kind of entry.

**The definition is an ordinary rule-less transaction definition**
(:class:`~app.models.transaction_template.TransactionTemplate`, ruling
**R-BAL20**): a spending ENVELOPE on the card with no repeat, budgeting $0.00,
made by :func:`app.services.card_item.card_item_for` the first time a write
door needs it.  It holds one row a paycheck, and the row holds each entry made
in it.

**The card is named ONCE.**  ``card_account_id`` sits beside the definition's
``account_id`` because the one-per-card key needs a column on THIS table, and
``fk_card_items_definition`` holds the two equal: a composite key onto
``uq_transaction_templates_id_account``, the definition's ``(id, account_id)``
superkey.  The row can therefore never name a definition on another account,
and a definition cannot move off its card while a row names it (``ON UPDATE NO
ACTION``).  ``uq_card_items_card_account_id_kind_id`` keeps one item of each
kind per card, and ``uq_card_items_transaction_template_id`` keeps a
definition to one kind; it is also the index the question *is this definition
a card's own item* reads.  The row dies with its definition (``CASCADE``): a
rule-less definition goes with its last row (ruling **R-BAL27**), and the
producer makes the item again on the next entry.

**Its owner is GUARANTEED rather than maintained**, the key
``pay_calendar:C13-c`` gives the owner-scoped tables: ``fk_card_items_owner``
holds ``user_id`` equal to the card's owner by a composite key onto
``uq_accounts_id_user``, the construction
:class:`~app.models.card_payment_settings.CardPaymentSettings` uses.

**Only a credit card can hold one.**  The doors refuse first, each with its
own sentence: an account re-type that would leave an item on a non-card
(:func:`app.utils.account_validation._validate_account_type_change`) and an
edit of the definition that would move it off the card
(:func:`app.routes.templates.crud.update_template`).  The database is the
backstop for every other writer: :mod:`app.card_only_infrastructure`'s card
item rule, which reads the card's type through its account, so the type is
never copied here.
"""

from sqlalchemy.orm import Mapped

from app.extensions import db
from app.models.columns import CreatedAt, OwnerId, UpdatedAt


class CardItem(db.Model):
    """One of a card's own items: the definition its money of one kind is recorded under.

    Columns:

      ``card_account_id``        -- the card; at most one row of a kind per
          card (``uq_card_items_card_account_id_kind_id``), and the row dies
          with it (``fk_card_items_owner``, CASCADE).
      ``kind_id``                -- which item it is: cash back, interest or
          fee (``ref.card_item_kinds``, RESTRICT).
      ``transaction_template_id`` -- the spending definition every such entry
          on the card is under, held on the card by
          ``fk_card_items_definition``, and the row dies with it (CASCADE);
          one item at most (``uq_card_items_transaction_template_id``).
      ``user_id``                -- :data:`~app.models.columns.OwnerId`'s,
          held equal to the card's owner by ``fk_card_items_owner``.

    No ORM relationship is declared to any side, for the reason
    :class:`~app.models.credit_card_params.CreditCardParams` gives: a joined
    backref on ``Account`` or ``TransactionTemplate`` would add a join to every
    load of a table most rows of which no card names.  The definition is
    deleted through the session
    (``definition_delete.permanently_delete_definition``) and this row goes by
    the database's cascade, which an ORM relationship would otherwise try to
    null out first.
    """

    user_id: Mapped[OwnerId]
    created_at: Mapped[CreatedAt]
    updated_at: Mapped[UpdatedAt]

    __tablename__ = "card_items"
    __table_args__ = (
        db.UniqueConstraint(
            "card_account_id", "kind_id",
            name="uq_card_items_card_account_id_kind_id",
        ),
        db.UniqueConstraint(
            "transaction_template_id",
            name="uq_card_items_transaction_template_id",
        ),
        # The definition, and the card it is on, in one key: onto the
        # definition's ``(id, account_id)`` superkey, so the card named here
        # is always the account the definition is on.
        db.ForeignKeyConstraint(
            ["transaction_template_id", "card_account_id"],
            [
                "budget.transaction_templates.id",
                "budget.transaction_templates.account_id",
            ],
            name="fk_card_items_definition",
            ondelete="CASCADE",
        ),
        # This row's owner IS its card's, keyed onto ``uq_accounts_id_user``.
        db.ForeignKeyConstraint(
            ["card_account_id", "user_id"],
            ["budget.accounts.id", "budget.accounts.user_id"],
            name="fk_card_items_owner",
            ondelete="CASCADE",
        ),
        {"schema": "budget"},
    )

    id = db.Column(db.Integer, primary_key=True)
    card_account_id = db.Column(db.Integer, nullable=False)
    transaction_template_id = db.Column(db.Integer, nullable=False)
    kind_id = db.Column(
        db.Integer,
        db.ForeignKey(
            "ref.card_item_kinds.id",
            name="fk_card_items_kind_id",
            ondelete="RESTRICT",
        ),
        nullable=False,
    )

    def __repr__(self):
        return (
            f"<CardItem card={self.card_account_id} kind_id={self.kind_id} "
            f"template_id={self.transaction_template_id}>"
        )
