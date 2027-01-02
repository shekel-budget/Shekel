"""
Shekel Budget App -- Transaction Template Model (budget schema)

A template defines a recurring income or expense (e.g. "Car Payment")
along with its recurrence rule and its price: a dated series
(``amount_versions``), the paycheck a salary profile works out, or a tax
year's refund.  The
recurrence engine uses templates to auto-generate Transaction rows into
future pay periods.
"""

from sqlalchemy.dialects.postgresql import ExcludeConstraint
from sqlalchemy.orm import Mapped

from app import ref_cache
from app.extensions import db
from app.models._derived_flag import DerivedFlag
from app.models.columns import CreatedAt, OwnerId, SortOrder, UpdatedAt
from app.models.mixins import ArchivedOnMixin, OptimisticLockMixin
from app.utils.leftover import LeftoverChange, LeftoverSetting
from app.utils.names import name_key_clause


class TransactionTemplate(ArchivedOnMixin, OptimisticLockMixin, db.Model):
    """Blueprint for a recurring income or expense line item.

    Optimistic locking: ``version_id`` is the SQLAlchemy
    ``version_id_col`` for the row, narrowing every ORM UPDATE/DELETE
    with ``WHERE id = ? AND version_id = ?`` and atomically
    incrementing the counter.  Concurrent template edits (e.g. two
    tabs both renaming it) race for the bump; the
    loser raises :class:`sqlalchemy.orm.exc.StaleDataError`, which
    the route converts into a flash + redirect.  See commit C-18 of
    the 2026-04-15 security remediation plan.
    """

    user_id: Mapped[OwnerId]
    sort_order: Mapped[SortOrder]
    created_at: Mapped[CreatedAt]
    updated_at: Mapped[UpdatedAt]

    __tablename__ = "transaction_templates"
    __table_args__ = (
        # The SUPERKEY ``fk_merchant_rules_template_owner`` targets, so a
        # merchant rule's template is provably the rule's own OWNER's.  It held
        # the template to the rule's ACCOUNT from plan step
        # ``bank_import:X-f6a-3d`` until task#5051
        # (finding#1511): a card's rule names an envelope on Checking.  It constrains
        # nothing -- ``id`` is already the primary key -- and exists only
        # because PostgreSQL requires a UNIQUE over exactly the referenced
        # columns before a composite foreign key may target them.  The same
        # construction, for the same reason, as ``uq_accounts_id_user``.
        # **Declared HERE as well as in the migration**: a constraint the
        # migration creates and the model does not know about is one the next
        # ``flask db migrate`` emits a DROP for.
        db.UniqueConstraint(
            "id", "user_id", name="uq_transaction_templates_id_user",
        ),
        # Unique by construction (``id`` is the key): the superkey a composite
        # foreign key needs as its target, so a card's own item names the
        # account its definition is on without a second copy of that fact
        # (``fk_card_items_definition``, step#1038).  The
        # transfer twin is ``uq_transfer_templates_id_to_account``.
        db.UniqueConstraint(
            "id", "account_id", name="uq_transaction_templates_id_account",
        ),
        # Unique by construction too: what ``fk_leftover_answer_changes_definition``
        # targets, so a dated change of the answer is of this definition's type.
        db.UniqueConstraint(
            "id", "transaction_type_id", name="uq_transaction_templates_id_type",
        ),
        db.Index("idx_templates_user_type", "user_id", "transaction_type_id"),
        # **One name is one item** (ruling#6571, ruling#8004): of one owner, account,
        # direction, category and name, capitals and extra spaces aside, as
        # ``app/services/item_of_a_name.py`` asks before any door makes or renames one.  With
        # two, one thing has two rows on the grid and its leftover money is split.
        # **Asked as a transaction ends**: joining two is the last part of the save that
        # gives one the other's name (``app/services/item_join.py``).  An EXCLUDE, since a
        # UNIQUE takes no expression.
        ExcludeConstraint(
            ("user_id", "="), ("account_id", "="), ("transaction_type_id", "="),
            (db.text("coalesce(category_id, 0)"), "="),
            (name_key_clause(db.column("name")), "="),
            name="ex_transaction_templates_one_item_of_a_name",
            using="btree", deferrable=True, initially="DEFERRED",
        ),
        # The type and the answer are ONE key onto the pairs the catalogue
        # allows, so income that carries over is a row the database refuses
        # (step#6530's Decision).  The forms and services refuse it first.
        db.ForeignKeyConstraint(
            ["transaction_type_id", "leftover_answer_id"],
            [
                "ref.leftover_answers_by_type.transaction_type_id",
                "ref.leftover_answers_by_type.leftover_answer_id",
            ],
            name="fk_transaction_templates_leftover_answer",
            ondelete="RESTRICT",
        ),
        db.CheckConstraint(
            "version_id > 0",
            name="ck_transaction_templates_version_id_positive",
        ),
        db.CheckConstraint(
            "amount_turned_down >= 0",
            name="ck_transaction_templates_nonneg_amount_turned_down",
        ),
        db.CheckConstraint(
            "amount_kept >= 0", name="ck_transaction_templates_nonneg_amount_kept",
        ),
        # An amount turned down says nothing without the one it was turned down for.
        db.CheckConstraint(
            "(amount_turned_down IS NULL) = (amount_kept IS NULL)",
            name="ck_transaction_templates_turned_down_beside_kept",
        ),
        # An owner has one Unplanned item at a time (ruling#7566), an archived one not
        # counted: a one-time expense says only that it takes from Unplanned, so with two
        # nothing would say which.
        db.Index(
            "uq_transaction_templates_one_takes_one_time_expenses", "user_id",
            unique=True,
            postgresql_where=db.text(
                "takes_one_time_expenses AND archived_on IS NULL"
            ),
        ),
        # An owner has one refund from each tax return at a time, and one item for the tax
        # owed on it (step#7648), an archived one not counted: a second would count the same
        # year's money twice.  :mod:`app.services.tax_return_items` says so first.
        db.Index(
            "uq_transaction_templates_one_live_item_of_a_tax_return",
            "user_id", "tax_return_kind_id", "transaction_type_id",
            unique=True,
            postgresql_where=db.text(
                "tax_return_kind_id IS NOT NULL AND archived_on IS NULL"
            ),
        ),
        {"schema": "budget"},
    )

    id = db.Column(db.Integer, primary_key=True)
    # The account the item is on NOW, named so that no reader takes it for the account of
    # one bill: an earlier one can be on the account the item was moved from
    # (:mod:`app.services.definition_accounts`, step#5218).
    newest_account_id = db.Column(
        "account_id",
        db.Integer, db.ForeignKey("budget.accounts.id", ondelete="RESTRICT"),
        nullable=False,
    )
    # NULLABLE since plan step ``balance:X-bi-7b`` (ruling **R-BAL24**), for
    # ONE producer: ``statement_match._uncategorized.mint_uncategorized`` mints
    # a definition for the row a bank line's money requires, and two of its
    # three callers state no category -- the app does not know what that
    # money was, and saying so is what books its counter leg to the per-owner
    # Uncategorized LEDGER ACCOUNT (**R-FN**) rather than misfiling it.  Every
    # definition the template form or the grid mints carries one (their
    # schemas require it).  Migration ``9c1e4b7a2d3f``; its downgrade
    # re-adds ``NOT NULL`` and REFUSES while a category-less definition exists.
    category_id = db.Column(
        db.Integer, db.ForeignKey("budget.categories.id", ondelete="RESTRICT"),
        nullable=True,
    )
    transaction_type_id = db.Column(
        db.Integer, db.ForeignKey("ref.transaction_types.id", ondelete="RESTRICT"),
        nullable=False,
    )
    name = db.Column(db.String(200), nullable=False)
    # No price column: a definition's price is its dated series
    # (``amount_versions``), or a computation for a salary profile's
    # definition and a tax return's.  ``default_amount`` stored a copy of the newest version
    # until plan step X-bp dropped it (rulings R-IY, R-BAL16).
    # WHAT HAPPENS TO MONEY LEFT OVER when a paycheck ends
    # (:class:`~app.enums.LeftoverAnswerEnum`; step#6530,
    # ``docs/design/envelopes.md`` section 3).  It took the place of
    # ``is_envelope``, "Track individual purchases": whether an expense takes
    # purchases is read off the answer now.
    #
    # **This is the FIRST answer, true before any change of it** (the rows of
    # :attr:`leftover_changes`), so no reader takes it as the answer: each asks
    # :attr:`leftover_setting` for a paycheck.
    #
    # NO DEFAULT, in Python or in the database (step#6530's Decision): every
    # writer of a definition states its answer, so none can be born saying
    # something nobody chose.
    leftover_answer_id = db.Column(db.Integer, nullable=False)
    # WHETHER A COMPANION OF THE OWNER MAY SEE the rows this definition
    # generates -- the definition's own setting, read for every one of them
    # by ``Transaction.visible_to_companion`` and never that row's own cell.
    companion_visible = db.Column(
        db.Boolean, nullable=False, default=False, server_default="false",
    )
    # WHETHER ITS OWNER PAYS IT BY HAND (step#7066): a bill they have to go and pay, which
    # the Budget grid calls out until it is paid (:mod:`app.services.hand_paid_bills`).  No
    # until they tick it on the item's form, for a bill on auto-pay and spending money alike:
    # nothing asks which of the two an item is.  Read for every row the definition holds.
    paid_by_hand = db.Column(
        db.Boolean, nullable=False, default=False, server_default="false",
    )
    # WHETHER THE BANK TAKES IT THE BUSINESS DAY BEFORE where its due day is one the bank is
    # closed (step#1253, ruling#7743); no says the business day after, which is where every
    # item starts.  A fact about who takes the money, so it is not dated: one answer is read for
    # every row, and one that was wrong is put right for all of them at once.  A paid row's
    # too, which says the day the calendar draws it on and whether it was paid on time.
    # :mod:`app.utils.money_day` says which items it is asked of, and gives the day.
    business_day_before = db.Column(
        db.Boolean, nullable=False, default=False, server_default="false",
    )
    # WHETHER THE PAYCHECK'S ONE-TIME EXPENSES COME OUT OF THIS ITEM (step#6129): the
    # owner's Unplanned money, set aside each paycheck for spending nobody has planned.
    # Said when the item is made and never changed: archiving the item ends it.
    # :mod:`app.services.unplanned_expense` says what such an item must be, and which
    # expenses take from it is each one's own answer (``Transaction.one_time_answer_id``).
    takes_one_time_expenses = db.Column(
        db.Boolean, nullable=False, default=False, server_default="false",
    )
    # WHICH TAX RETURN THIS ITEM'S MONEY COMES FROM (:class:`~app.enums.TaxReturnKindEnum`;
    # step#7648): income is each year's refund and an expense the tax owed, of the year before
    # the one it falls in.  Such an item states no amount: the Taxes tab's figure for that year
    # prices each of its rows (``AmountRule.TAX_RETURN``).  NULL on every other item.  Said
    # when the item is made and never changed: archiving the item ends it.
    tax_return_kind_id = db.Column(
        db.Integer,
        db.ForeignKey(
            "ref.tax_return_kinds.id",
            name="fk_transaction_templates_tax_return_kind",
            ondelete="RESTRICT",
        ),
        nullable=True,
    )
    # THE AMOUNT SHEKEL SUGGESTED AND ITS OWNER TURNED DOWN, AND THE ONE HE KEPT (step#7650):
    # the Budgets tab does not suggest it again while the item still has the amount he kept, so
    # the two lapse by themselves when he changes it (:mod:`app.services.budget_offer`, their
    # one reader and writer).  NULL, both, until he turns one down.
    amount_turned_down = db.Column(db.Numeric(12, 2), nullable=True)
    amount_kept = db.Column(db.Numeric(12, 2), nullable=True)
    # archived_on: from ArchivedOnMixin.
    # version_id + its version_id_col mapper config: from OptimisticLockMixin.

    # Relationships
    newest_account = db.relationship("Account", lazy="joined")
    category = db.relationship("Category", lazy="joined")
    # 0-or-1 cadence, and the FK is on the RULE (plan step R-F6): a template
    # that does not repeat simply has no rule row, where it used to hold a NULL
    # in a ``recurrence_rule_id`` column.  ``uselist=False`` because
    # ``uq_recurrence_rules_transaction_template_id`` makes at most one possible;
    # ``lazy="joined"`` preserves the load this was doing from the other side,
    # so every reader of ``template.recurrence_rule`` still costs no second
    # query.  ``delete-orphan`` is what makes "this no longer repeats"
    # (``_recurrence_form_helpers._clear_recurrence_rule``) a disposal rather
    # than a detach -- and the DB FK is ``ON DELETE CASCADE`` besides, for the
    # hard-delete route's bulk path and for every writer that never sees this
    # mapper.  Exactly the pair ``amount_versions`` below already carries.
    recurrence_rule = db.relationship(
        "RecurrenceRule", uselist=False, lazy="joined",
        cascade="all, delete-orphan",
        back_populates="transaction_template",
    )
    # The account its bills due up to a day are on, where its owner moved it from a day
    # typed (:mod:`app.models.ended_accounts`, step#5218).  ``lazy="joined"``, as
    # :attr:`leftover_changes` is and for its reason: which account a bill is on is asked
    # of nearly every row loaded.
    # :func:`app.services.definition_accounts.write_accounts` is the only writer.
    ended_accounts = db.relationship(
        "BillEndedAccount",
        back_populates="template",
        cascade="all, delete-orphan",
        passive_deletes=True,
        lazy="joined",
        order_by="BillEndedAccount.until_day",
    )
    # The months its owner deleted (:mod:`app.models.deleted_occurrence`, step#5217), read
    # with it as :attr:`ended_accounts` is: a schedule is never read without them.
    # :mod:`app.services.deleted_occurrences` is the only writer.
    deleted_occurrences = db.relationship(
        "DeletedOccurrence",
        back_populates="transaction_template",
        cascade="all, delete-orphan",
        passive_deletes=True,
        lazy="joined",
    )
    transaction_type = db.relationship("TransactionType", lazy="joined")
    transactions = db.relationship(
        "Transaction", back_populates="template", lazy="select"
    )
    # The effective-dated history of the definition's price (plan step
    # X-au-a), its only price since X-bp.  A
    # salary-linked template has NONE and must not, and nor must a tax
    # return's: the paycheck calculator or the tax year prices its rows, so a
    # version here would record a figure nobody stated.
    # :mod:`app.services.template_amount_service` owns both the predicate and
    # the write door; ``delete-orphan`` disposes the history with the template
    # (the DB FK is ON DELETE CASCADE too, for the hard-delete route's bulk
    # path).
    amount_versions = db.relationship(
        "TemplateAmountVersion",
        back_populates="transaction_template",
        cascade="all, delete-orphan",
        lazy="select",
    )
    # Each later answer for money left over, from a paycheck on.
    # ``lazy="joined"``, as the rule is: whether a row takes purchases is asked
    # of nearly every row loaded, and a load of definitions brings their changes
    # in the same statement.  ``select`` would send one a definition, and
    # ``selectin`` one more a load, pricing's included, which never reads them.
    # :mod:`app.services.leftover_setting_service` is the only writer.
    leftover_changes = db.relationship(
        "LeftoverAnswerChange",
        back_populates="transaction_template",
        cascade="all, delete-orphan",
        lazy="joined",
        order_by="LeftoverAnswerChange.effective_date",
    )

    @DerivedFlag
    def recurs(self):
        """True when this definition has a recurrence rule.

        **The ONE accessor for "does this definition repeat"** (plan step
        ``balance:X-bi-7a``, ruling **R-BAL20**), stated on the definition
        because that is where the fact lives -- the 0-or-1 cadence
        ``recurrence:R-F6`` put on the RULE's side -- and delegated to by
        :attr:`Transaction.recurs` for every row it generated.  A definition
        with no rule is a ONE-OFF's: its rows are PLACED rather than
        generated (one per one-off since the family's doors and cutover
        leaves, ``X-bi-7b`` and ``X-bi-7d-2``; a cleared cadence's
        survivors too), no pass ever regenerates
        them, the account-delete refusal counts these out, and
        ``recurrence_engine.propagate_to_unruled_definition`` is how its
        edits reach its rows.

        A :class:`DerivedFlag` rather than a plain property because the
        question is one a query would want to ask -- *the recurring
        definitions on this account* -- and a plain property at class level
        compares ``False`` to everything, so ``filter_by(recurs=True)`` would
        return no rows with no error.  Spelling it in SQL (``has()`` over the
        rule) would be a second body of one rule (ruling **R-IZ**); the
        readers load and ask.
        """
        return self.recurrence_rule is not None

    @property
    def leftover_setting(self) -> LeftoverSetting:
        """What this definition says happens to money left over, on any paycheck.

        The first answer and each change of it as one value
        (:class:`~app.utils.leftover.LeftoverSetting`), whose ``answer_on`` and
        ``is_envelope_on`` a reader asks with the paycheck's first day.  There
        is no plain "is this an envelope" of a definition: it can be one in
        Dec 3's paycheck and a bill from Dec 17's on.
        """
        return LeftoverSetting(
            first=self.leftover_answer_id,
            changes=tuple(
                LeftoverChange(change.effective_date, change.leftover_answer_id)
                # A change appended by the save in progress stands last until
                # the item is loaded again.
                for change in sorted(
                    self.leftover_changes, key=lambda each: each.effective_date,
                )
            ),
        )

    @property
    def is_income(self):
        """True when this definition's rows are income.

        Generation copies the definition's ``transaction_type_id`` onto every
        row it writes (``recurrence_engine._amounts._derive_row_fields``), so
        this is :attr:`Transaction.is_income` asked of the definition, and both
        ask the one test (:func:`app.ref_cache.transaction_type_is_income`).
        Its readers ask it of a definition whose row does not exist yet: the
        balance seam's estimate, for the side of the account an occurrence
        moves money on, and the salary pricer's income gate
        (``cash_ledger.definition_cash_by_row``), task#4154.
        Each spelled the comparison by hand until then.
        """
        return ref_cache.transaction_type_is_income(self.transaction_type_id)

    def __repr__(self):
        return f"<TransactionTemplate {self.id} '{self.name}'>"
