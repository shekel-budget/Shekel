"""
Shekel Budget App -- Card Cash Back Item Model (budget schema)

WHICH DEFINITION a card's cash back redemptions are entries under (step#1038,
ruling#5568: "The card owns one 'Cash back' item, and every redemption is an
entry under it").

A redemption is a credit on the card that lowers what it owes, by hand or by
the issuer's automatic redemption.  It is stored as a refund is, a purchase
below zero under a spending row (ruling#5812), and told from one by WHICH
DEFINITION that row belongs to: the one this row names.  Cash back the card
took back is an entry above zero there (task#5679).  So the reader of a
redemption asks an id, never a name or a category (``.claude/rules/coding.md``,
reference tables), and a redemption recorded by the statement import and one
added by hand are the same kind of entry.

**The definition is an ordinary rule-less transaction definition**
(:class:`~app.models.transaction_template.TransactionTemplate`, ruling
**R-BAL20**): a spending ENVELOPE on the card with no repeat, budgeting $0.00,
made by :func:`app.services.card_cash_back.cash_back_item_for` the first time a
write door needs it.  It holds one row a paycheck, and the row holds each
redemption made in it.

**The card is named ONCE.**  ``card_account_id`` sits beside the definition's
``account_id`` because the one-per-card key needs a column on THIS table, and
``fk_card_cash_back_items_definition`` holds the two equal: a composite key
onto ``uq_transaction_templates_id_account``, the definition's
``(id, account_id)`` superkey.  The row can therefore never name a definition
on another account, and a definition cannot move off its card while a row
names it (``ON UPDATE NO ACTION``).  ``uq_card_cash_back_items_card_account_id``
keeps one Cash back item per card.  ``uq_card_cash_back_items_transaction_template_id``
cannot be broken on its own (a definition is on one account, so a second row
naming it names the same card, and the card's key answers first); it is the
index the question *is this definition a card's Cash back item* reads.  The row
dies with its definition (``CASCADE``): a rule-less definition goes with its
last row (ruling **R-BAL27**), and the producer makes the item again on the
next redemption.

**Its owner is GUARANTEED rather than maintained**, the key
``pay_calendar:C13-c`` gives the owner-scoped tables:
``fk_card_cash_back_items_owner`` holds ``user_id`` equal to the card's owner
by a composite key onto ``uq_accounts_id_user``, the construction
:class:`~app.models.card_payment_settings.CardPaymentSettings` uses.

**Only a credit card can hold one.**  The doors refuse first, each with its
own sentence: an account re-type that would leave a Cash back item on a
non-card (:func:`app.utils.account_validation._validate_account_type_change`)
and an edit of the definition that would move it off the card
(:func:`app.routes.templates.crud.update_template`).  The database is the
backstop for every other writer: :mod:`app.card_only_infrastructure`'s
Cash back rule, which reads the card's type through its account, so the type
is never copied here.
"""

from app.extensions import db
from app.models.mixins import TimestampMixin, UserScopedMixin


class CardCashBackItem(UserScopedMixin, TimestampMixin, db.Model):
    """A card's one Cash back item: the definition its redemptions are entries under.

    Columns:

      ``card_account_id``        -- the card; at most one row per card
          (``uq_card_cash_back_items_card_account_id``), and the row dies
          with it (``fk_card_cash_back_items_owner``, CASCADE).
      ``transaction_template_id`` -- the spending definition every redemption
          on the card is an entry under, held on the card by
          ``fk_card_cash_back_items_definition``, and the row dies with it
          (CASCADE); indexed by
          ``uq_card_cash_back_items_transaction_template_id``.
      ``user_id``                -- :class:`~app.models.mixins.UserScopedMixin`'s,
          held equal to the card's owner by ``fk_card_cash_back_items_owner``.

    No ORM relationship is declared to either side, for the reason
    :class:`~app.models.credit_card_params.CreditCardParams` gives: each
    column sits under a composite key, and a joined backref on ``Account`` or
    ``TransactionTemplate`` would add a join to every load of a table most
    rows of which no card names.  The definition is deleted through the
    session (``definition_delete.permanently_delete_definition``) and this row
    goes by the database's cascade, which an ORM relationship would otherwise
    try to null out first.
    """

    __tablename__ = "card_cash_back_items"
    __table_args__ = (
        db.UniqueConstraint(
            "card_account_id",
            name="uq_card_cash_back_items_card_account_id",
        ),
        db.UniqueConstraint(
            "transaction_template_id",
            name="uq_card_cash_back_items_transaction_template_id",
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
            name="fk_card_cash_back_items_definition",
            ondelete="CASCADE",
        ),
        # This row's owner IS its card's, keyed onto ``uq_accounts_id_user``.
        db.ForeignKeyConstraint(
            ["card_account_id", "user_id"],
            ["budget.accounts.id", "budget.accounts.user_id"],
            name="fk_card_cash_back_items_owner",
            ondelete="CASCADE",
        ),
        {"schema": "budget"},
    )

    id = db.Column(db.Integer, primary_key=True)
    card_account_id = db.Column(db.Integer, nullable=False)
    transaction_template_id = db.Column(db.Integer, nullable=False)

    def __repr__(self):
        return (
            f"<CardCashBackItem card={self.card_account_id} "
            f"template_id={self.transaction_template_id}>"
        )
