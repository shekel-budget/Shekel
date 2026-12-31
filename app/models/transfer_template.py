"""
Shekel Budget App -- Transfer Template Model (budget schema)

A template defines a recurring transfer between accounts (e.g. "Monthly
savings contribution") along with its recurrence rule and its price: a
dated series (``amount_versions``), or the loan's own payment for a loan
payment that follows its loan.  The transfer recurrence engine uses
templates to auto-generate Transfer rows into future pay periods.
"""

from sqlalchemy.orm import Mapped

from app.extensions import db
from app.models._derived_flag import DerivedFlag
from app.models.columns import CreatedAt, OwnerId, SortOrder, UpdatedAt
from app.models.mixins import ArchivedOnMixin, OptimisticLockMixin


class TransferTemplate(ArchivedOnMixin, OptimisticLockMixin, db.Model):
    """Blueprint for a recurring transfer between two accounts.

    Optimistic locking: see :class:`Transaction` for the
    ``version_id_col`` contract.  Concurrent transfer-template edits
    race for the bump; the loser raises ``StaleDataError`` and the
    route surfaces a flash + redirect.  See commit C-18 of the
    2026-04-15 security remediation plan.
    """

    user_id: Mapped[OwnerId]
    sort_order: Mapped[SortOrder]
    created_at: Mapped[CreatedAt]
    updated_at: Mapped[UpdatedAt]

    __tablename__ = "transfer_templates"
    __table_args__ = (
        db.Index("idx_transfer_templates_user", "user_id"),
        db.CheckConstraint(
            "from_account_id != to_account_id",
            name="ck_transfer_templates_different_accounts",
        ),
        db.CheckConstraint(
            "version_id > 0",
            name="ck_transfer_templates_version_id_positive",
        ),
        db.UniqueConstraint("user_id", "name", name="uq_transfer_templates_user_name"),
        # Unique by construction (``id`` is the key): the superkey a composite
        # foreign key needs as its target, so a settings row can name the
        # account its definition pays without a second copy of that fact
        # (``fk_card_payment_settings_payment``, plan step credit_card:CC-6;
        # step#2311 plans the same key for the loan's settings).
        db.UniqueConstraint(
            "id", "to_account_id", name="uq_transfer_templates_id_to_account",
        ),
        # The goals a side's money is for are goals of that side's account, as
        # ``fk_transfers_to_goal_split`` holds a transfer's (step#7072).
        db.ForeignKeyConstraint(
            ["from_goal_split_id", "from_account_id"],
            ["budget.goal_splits.id", "budget.goal_splits.account_id"],
            name="fk_transfer_templates_from_goal_split", ondelete="RESTRICT",
        ),
        db.ForeignKeyConstraint(
            ["to_goal_split_id", "to_account_id"],
            ["budget.goal_splits.id", "budget.goal_splits.account_id"],
            name="fk_transfer_templates_to_goal_split", ondelete="RESTRICT",
        ),
        db.Index("ix_transfer_templates_from_goal_split_id", "from_goal_split_id"),
        db.Index("ix_transfer_templates_to_goal_split_id", "to_goal_split_id"),
        {"schema": "budget"},
    )

    id = db.Column(db.Integer, primary_key=True)
    # The two accounts it is between NOW: see ``TransactionTemplate.newest_account_id``.
    newest_from_account_id = db.Column(
        "from_account_id",
        db.Integer, db.ForeignKey("budget.accounts.id", ondelete="RESTRICT"),
        nullable=False,
    )
    newest_to_account_id = db.Column(
        "to_account_id",
        db.Integer, db.ForeignKey("budget.accounts.id", ondelete="RESTRICT"),
        nullable=False,
    )
    # Which goals of each account the money is for (:mod:`app.models.goal_split`), of the two
    # accounts it is between NOW.  NULL: whichever goal has the rest of the account.
    from_goal_split_id = db.Column(db.Integer, nullable=True)
    to_goal_split_id = db.Column(db.Integer, nullable=True)
    name = db.Column(db.String(200), nullable=False)
    # No price column: a definition's price is its dated series
    # (``amount_versions``), or amount rule 4 for a loan payment that follows
    # its loan.  ``default_amount`` stored a copy until plan step X-bp
    # dropped it (rulings R-IY, R-BAL16).
    # archived_on: from ArchivedOnMixin.
    category_id = db.Column(
        db.Integer, db.ForeignKey("budget.categories.id", ondelete="SET NULL"),
    )
    # Whether its owner sends it by hand: see ``TransactionTemplate.paid_by_hand`` (step#7066).
    paid_by_hand = db.Column(
        db.Boolean, nullable=False, default=False, server_default="false",
    )
    # Whether its money moves the business day before a due day the bank is closed: see
    # ``TransactionTemplate.business_day_before`` (step#1253).
    business_day_before = db.Column(
        db.Boolean, nullable=False, default=False, server_default="false",
    )
    # The live-derive flag + the standing overpayment live in the 1:1
    # ``loan_payment_settings`` row (decision B), reached via ``settings`` below;
    # a template with no settings row is not a loan payment.  The old
    # ``derive_from_loan`` column was dropped by migration ``c1a4f7b9e2d3``.
    # version_id + its version_id_col mapper config: from OptimisticLockMixin.

    # Relationships
    newest_from_account = db.relationship(
        "Account", foreign_keys=[newest_from_account_id], lazy="joined"
    )
    newest_to_account = db.relationship(
        "Account", foreign_keys=[newest_to_account_id], lazy="joined"
    )
    # 0-or-1 cadence, and the FK is on the RULE (plan step R-F6).  See the
    # transaction template's twin for the whole of why; the two are the same
    # relationship onto the same satellite, and this arm is the one a loan
    # payment and an investment contribution ride on.
    recurrence_rule = db.relationship(
        "RecurrenceRule", uselist=False, lazy="joined",
        cascade="all, delete-orphan",
        back_populates="transfer_template",
    )
    # The two accounts its transfers due up to a day are between: see the transaction
    # template's (step#5218).
    ended_accounts = db.relationship(
        "TransferEndedAccounts",
        back_populates="template",
        cascade="all, delete-orphan",
        passive_deletes=True,
        lazy="joined",
        order_by="TransferEndedAccounts.until_day",
    )
    # The months its owner deleted: see the transaction template's (step#5217).
    deleted_occurrences = db.relationship(
        "DeletedOccurrence",
        back_populates="transfer_template",
        cascade="all, delete-orphan",
        passive_deletes=True,
        lazy="joined",
    )
    category = db.relationship("Category", lazy="joined")
    transfers = db.relationship(
        "Transfer", back_populates="template", lazy="select"
    )
    # 1:1 loan-payment settings (decision B): present only for recurring loan
    # payments, holding ``derive_from_loan`` + ``extra_principal``.  ``None`` for
    # every other template (investment contribution, generic transfer); readers
    # default the settings when the row is absent.  ``delete-orphan`` disposes
    # the row with the template (the DB FK is ON DELETE CASCADE too).
    settings = db.relationship(
        "LoanPaymentSettings", uselist=False, back_populates="template",
        cascade="all, delete-orphan",
    )
    # 1:1 card-payment settings (plan step credit_card:CC-6): present only for
    # a card's worked-out payment, holding which amount the card works out.
    # ``None`` for every other transfer, a fixed payment into a card included
    # (ruling#2666).  ``delete-orphan`` disposes the row with the
    # template (the DB key is ON DELETE CASCADE too).
    card_payment_settings = db.relationship(
        "CardPaymentSettings", uselist=False, back_populates="template",
        cascade="all, delete-orphan",
    )
    # The effective-dated history of the definition's price (plan step
    # X-au-a), its only price since X-bp.  A DERIVE-mode loan payment has NONE
    # and must not: amount rule 4 computes its P&I plus escrow from the loan,
    # so a version here would record a derived quantity as a stated price.  A
    # MANUAL loan payment DOES have one -- there the operator owns the base
    # cash.
    # :mod:`app.services.template_amount_service` owns both the predicate and
    # the write door.
    amount_versions = db.relationship(
        "TemplateAmountVersion",
        back_populates="transfer_template",
        cascade="all, delete-orphan",
        lazy="select",
    )

    @DerivedFlag
    def recurs(self):
        """True when this definition has a recurrence rule.

        **The ONE accessor for "does this transfer definition repeat"**
        (plan step ``balance:X-ci-1``, ruling **R-BAL20** applied to the
        transfer twin; the body is :attr:`TransactionTemplate.recurs`'s,
        stated on the definition because that is where the fact lives -- the
        0-or-1 cadence ``recurrence:R-F6`` put on the RULE's side -- and
        delegated to by :attr:`Transfer.recurs` for every row it holds).  A
        definition with no rule is a ONE-TIME transfer's: it moves money
        exactly once, its single Transfer is PLACED by
        ``one_time_transfer.place_one_time_transfer`` rather
        than generated, no pass ever regenerates it, and
        ``transfer_recurrence.propagate_to_unruled_template`` is how its edits
        reach it (a cleared cadence's survivors are the same shape).  Every
        site that read ``recurrence_rule is None`` to ask this reads here
        since X-ci-1; the discardable count, the override flip and the
        due-date gate ask the row, which asks here.

        A :class:`DerivedFlag` for the reason its twin is: the question is
        one a query would want to ask, a plain property at class level
        compares ``False`` to everything, and spelling it in SQL would be a
        second body of one rule (ruling **R-IZ**).  The readers load and ask.
        """
        return self.recurrence_rule is not None

    def __repr__(self):
        return f"<TransferTemplate {self.id} '{self.name}'>"
