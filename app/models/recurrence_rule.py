"""
Shekel Budget App -- Recurrence Rule Model (budget schema)

One repeating definition's LINE: its occurrences in order, 1st, 2nd, 3rd...
(**ruling#5682**).  A row says whose line it is and when it ends.  What the occurrences are
planned under -- how often, which day, which paycheck pays them -- is in its
:class:`~app.models.recurrence_stretch.RecurrenceStretch` rows, one for each set of terms
the line has had, from the first occurrence each governs (step#5218), and the accounts the
earlier ones are on in :mod:`app.models.ended_accounts`'.  Until that first table
this one held the terms, one set a rule, and every edit wrote over the last, so an older
unpaid bill's day was on its own saved row or nowhere.

**The END is one fact of the line and not of any one stretch**, so taking it away brings
back whatever it stopped, a bill of the older dates included.  ``end_from_place`` is the
first occurrence it may stop, which its date cannot say (the card's Decision): one already
overdue when its owner typed the end stays owed, and so does one an end moved with new
paydays only passes over.  ``end_date`` and
``max_occurrences`` are ONE authored value above this table
(``app.services.recurrence.EndBound``, plan step R7b-3): the occurrence walk
has read both since plan step R3, and the write door splits the single bound
into this pair on the way in and rejoins it on the way out.  That is what makes
the exclusive arc below structural rather than maintained -- no value in the
application can state two closing bounds, so nothing has to check.  Every stored
end is its owner's word: a loan's payoff is worked out on read
(``recurrence.DerivedStop``) and never written here.

**Every write goes through one door** (:mod:`app.services.recurrence`).  A
caller states what it AUTHORS -- a ``RecurrenceSpec``, never a column -- and
the seam writes the whole spec.  Nothing in ``app/`` or ``scripts/`` constructs
or mutates this model outside that seam.

**A rule is OWNED BY its template, and plan step R-F6 turned that arrow
around.**  The FK used to point from the template to the rule
(``transaction_templates.recurrence_rule_id ON DELETE SET NULL``, and its
transfer twin), which is a satellite referenced by its parent rather than
declaring one -- and three consequences followed from the direction alone:

1. **A hard-deleted template stranded its rule forever** (finding **F-6**).
   ``SET NULL`` fires on the wrong side, so no ``ondelete`` in that direction
   could dispose of the rule; the two hard-delete routes each had to remember,
   and neither did.  Three rows had accumulated on production.
2. **1:1 was unstateable**, so the application carried a runtime census --
   ``_recurrence_form_helpers._rule_is_exclusively_owned`` -- counting the
   templates referencing a rule before daring to delete it, and
   ``scripts/integrity_check`` carried check **OR-02** scanning for the
   orphans afterwards.  Both are DELETED: the arc plus a unique index per arm
   says what they asked.
3. **The rule carried its own ``user_id``**, which the template also carried,
   with nothing tying the two together.  It is a property now
   (:attr:`RecurrenceRule.user_id`), read through the owner, so the pair
   cannot disagree.

The shape is ``budget.template_amount_versions``' exactly (developer,
2026-08-11) -- the OTHER satellite of these same two parents: an exclusive arc
of two nullable typed FKs under one CHECK, ``ON DELETE CASCADE`` on each. The
arc is EXACTLY-one rather than at-most-one, for that table's own reason one
noun over: a cadence nothing repeats is not a cadence.
"""

from app.extensions import db
from app.models.mixins import CreatedAtMixin
from app.models.recurrence_stretch import RecurrenceStretch


class RecurrenceRule(CreatedAtMixin, db.Model):
    """One recurring definition's line of occurrences: whose it is, and when it ends.

    **Written only through :mod:`app.services.recurrence`**, which takes a
    complete authored spec rather than a column at a time.  See the module
    docstring for why the owning FK points from this table rather than at it.
    """

    __tablename__ = "recurrence_rules"
    __table_args__ = (
        # ---- The OWNING arc (plan step R-F6) -----------------------------
        #
        # Exactly one owner.  ``<>`` on two NULL tests is XOR, so both-set and
        # neither-set are equally refused -- and NEITHER-set is what finding
        # **F-6** measured three of on production, a rule whose template was
        # hard-deleted out from under it.  With the FK pointing this way the
        # disposal is the DATABASE'S (``ON DELETE CASCADE`` on each arm below),
        # so it holds for every door that will ever delete a template rather
        # than for the two that exist today.
        #
        # EXACTLY-one rather than at-most-one, which is the same choice
        # ``ck_template_amount_versions_one_owner`` made and for the same kind
        # of reason: an amount nobody stated for anything is not an amount, and
        # a cadence nothing repeats on is not a cadence.  Nothing in the
        # application holds an owner-less rule at all, not even an unsaved one:
        # ``build_transient_rule`` takes an owner exactly as ``author_rule``
        # does, so what a transient rule lacks is a ROW, never an owner.
        # THREE arms since plan step salary:R15-b (ruling R-SAL32): a payroll
        # deduction's cadence is a rule too.  ``<>`` on two NULL tests was XOR;
        # exactly one of three is the sum of the three set-flags equalling 1.
        db.CheckConstraint(
            "(transaction_template_id IS NOT NULL)::int"
            " + (transfer_template_id IS NOT NULL)::int"
            " + (paycheck_line_id IS NOT NULL)::int = 1",
            name="ck_recurrence_rules_one_owner",
        ),
        # 1:1, per arm, and this is what the runtime census plan step R-F6
        # deleted was standing in for: ``_rule_is_exclusively_owned`` counted
        # the templates referencing a rule on every clear, because with the FK
        # on the other side two templates COULD name one rule and deleting it
        # would have stripped a second definition's cadence silently.  A
        # template names at most one rule because it has no column to name a
        # second with; a rule serves at most one template because of these.
        #
        # Each doubles as the index the reverse lookup needs, which is every
        # read of ``rule.user_id`` and every ORM load of the owner.
        #
        # CONSTRAINTS on the bill's arm and the transfer's since step#5218,
        # because a key can only name one: an item's ended accounts are held
        # under its schedule by this column
        # (:mod:`app.models.ended_accounts`), so a transfer's schedule cannot
        # hold a bill's.  A NULL is never another's equal, so the rows of the
        # other arms are not refused.
        db.UniqueConstraint(
            "transaction_template_id",
            name="uq_recurrence_rules_transaction_template_id",
        ),
        db.UniqueConstraint(
            "transfer_template_id",
            name="uq_recurrence_rules_transfer_template_id",
        ),
        # The payroll line's is PARTIAL for the reason the precedent table's
        # twins are: most of this table's rows carry NULL in it, and an index
        # over those NULLs answers no query.
        db.Index(
            "uq_recurrence_rules_paycheck_line_id",
            "paycheck_line_id",
            unique=True,
            postgresql_where=db.text("paycheck_line_id IS NOT NULL"),
        ),
        # At most ONE closing bound -- the EXCLUSIVE ARC this pair of nullable
        # columns is.  A rule that both ends on a date and after N occurrences
        # has two answers to "when does this stop", and the engine would have
        # to pick one; the schema refuses the question.
        #
        # SQL has no sum type to write "one of three shapes" in, which is why
        # the arc is a pair plus a CHECK here and ONE value above the door
        # (``app.services.recurrence.EndBound``, plan step R7b-3).  This
        # constraint therefore guards writers that never see that value -- a
        # restore, a hand edit, a raw-SQL migration -- rather than the
        # application, which cannot express the violation.
        db.CheckConstraint(
            "end_date IS NULL OR max_occurrences IS NULL",
            name="ck_recurrence_rules_single_end_bound",
        ),
        db.CheckConstraint(
            "max_occurrences IS NULL OR max_occurrences > 0",
            name="ck_recurrence_rules_positive_max_occurrences",
        ),
        # An end says where it may stop, and only an end does.
        db.CheckConstraint(
            "(end_from_place IS NULL) = (end_date IS NULL AND max_occurrences IS NULL)",
            name="ck_recurrence_rules_end_from_place_with_an_end",
        ),
        db.CheckConstraint(
            "end_from_place IS NULL OR end_from_place >= 1",
            name="ck_recurrence_rules_positive_end_from_place",
        ),
        {"schema": "budget"},
    )

    id = db.Column(db.Integer, primary_key=True)
    # ---- The owner: exactly one of these two (plan step R-F6) ------------
    #
    # ``ON DELETE CASCADE`` is the whole of finding **F-6**'s fix: the rule
    # goes when its definition does, from the hard-delete routes, from a user
    # deletion, from a restore, from hand SQL -- from anywhere, because it is
    # the database that disposes of it rather than a route that remembers to.
    # ``budget.recurrence_rules`` is in ``audit_infrastructure.AUDITED_TABLES``
    # and a cascaded DELETE fires row-level triggers, so the disposal is still
    # recorded in ``system.audit_log`` (verified against the live server).
    #
    # Nullable, and the nullability is the ARC rather than an optional owner:
    # ``ck_recurrence_rules_one_owner`` above requires exactly one, so every
    # row has an owner and no row has two.
    #
    # Pylint: ``duplicate-code`` -- the arc's two FK columns and the two
    # relationships below read almost verbatim like
    # ``template_amount_version``'s, and that is the POINT rather than an
    # accident: both are satellites of the same two parent tables and the
    # developer ruled the same shape for both (2026-08-11 there, 2026-08-18
    # here).  What is shared is a SCHEMA DECLARATION, not logic -- the two
    # tables' unique indexes differ (one row per owner here, one per owner per
    # date there), their relationships carry different ``back_populates`` and
    # cardinality, and their ``__table_args__`` share nothing else -- so a
    # mixin could hoist the two ``db.Column`` calls and would leave every
    # constraint that gives them meaning behind, which is indirection that
    # removes no rule (coding-standards rule 13).  One-sided disable; the
    # precedent module stays un-disabled.
    # pylint: disable=duplicate-code
    transaction_template_id = db.Column(
        db.Integer,
        db.ForeignKey(
            "budget.transaction_templates.id", ondelete="CASCADE",
            name="fk_recurrence_rules_transaction_template_id",
        ),
        nullable=True,
    )
    transfer_template_id = db.Column(
        db.Integer,
        db.ForeignKey(
            "budget.transfer_templates.id", ondelete="CASCADE",
            name="fk_recurrence_rules_transfer_template_id",
        ),
        nullable=True,
    )
    # The third arm (plan step salary:R15-b, rulings R-SAL3 and R-SAL32): a
    # payroll deduction's own FREQUENCY is a recurrence rule against the pay
    # calendar -- "every paycheck, at most 2 a month" for the 24-per-year
    # line, "monthly, on the first paycheck on or after the 1st" for the 12
    # -- and NO rule is R-SAL3's NULL, every paycheck.  Same disposal as the
    # other two arms: the database cascades the rule with its deduction.
    paycheck_line_id = db.Column(
        db.Integer,
        db.ForeignKey(
            "salary.paycheck_lines.id", ondelete="CASCADE",
            name="fk_recurrence_rules_paycheck_line_id",
        ),
        nullable=True,
    )
    # Optional end date -- recurrence stops generating after this date.
    # NULL means indefinite (no end).
    end_date = db.Column(db.Date, nullable=True)
    # Count-bounded end: stop after this many occurrences.  Genuinely
    # optional and mutually exclusive with ``end_date`` (see the
    # ``ck_recurrence_rules_single_end_bound`` CHECK above); NULL means "not
    # count-bounded", which is what all 46 live rules carry as of 2026-08-13.
    # Read by the occurrence walk since plan step R3
    # (``recurrence._occurrence._bounded``); its first WRITER is plan step
    # R7b-3's "Ends" form control, which took the count-bounded end over from
    # plan step R8's four add-ons.
    max_occurrences = db.Column(db.Integer, nullable=True)
    # The first place in the line that end may stop: none before it is, whatever its day or
    # its number.  NULL is a line with no end.  $50.00 a week, Feb 28's unpaid, then $200.00
    # every paycheck from Mar 1, ended Feb 28: new paydays move Mar 1 to Feb 27 and the end to
    # Feb 26, and Feb 28's $50.00 is still owed; its owner typing Feb 26 drops it.
    end_from_place = db.Column(db.Integer, nullable=True)

    # Relationships
    #
    # The line's sets of terms, by the first occurrence each governs.
    # ``lazy="joined"`` because a rule is read for them and for nothing else a definition
    # does not say: a load of definitions brings them in its own statement, where
    # ``select`` would send one a definition.
    # :mod:`app.services.recurrence._authoring` is the only writer.
    stretches = db.relationship(
        "RecurrenceStretch",
        back_populates="rule",
        cascade="all, delete-orphan",
        passive_deletes=True,
        lazy="joined",
        order_by="RecurrenceStretch.from_place",
    )
    # The accounts its earlier occurrences are on, each with the last place it held
    # (:mod:`app.models.ended_accounts`).  Only a bill's schedule can hold the first and
    # only a transfer's the second.  ``lazy="joined"`` as :attr:`stretches` is and for its
    # reason: whoever reads an item's account asks which place it is of.
    bill_ended_accounts = db.relationship(
        "BillEndedAccount",
        back_populates="rule",
        cascade="all, delete-orphan",
        passive_deletes=True,
        lazy="joined",
        order_by="BillEndedAccount.until_place",
    )
    transfer_ended_accounts = db.relationship(
        "TransferEndedAccounts",
        back_populates="rule",
        cascade="all, delete-orphan",
        passive_deletes=True,
        lazy="joined",
        order_by="TransferEndedAccounts.until_place",
    )
    # The owning definition, one arm of the exclusive arc each.  MANY-TO-ONE
    # onto a primary key, so SQLAlchemy resolves each from the identity map
    # when the owner is already loaded (the ``use_get`` path) -- which is every
    # reader that reached the rule through ``template.recurrence_rule``, so
    # reading :attr:`user_id` back off a rule costs no query on the paths that
    # have one.  ``lazy="select"`` rather than joined: a rule is loaded FROM
    # its template far more often than the reverse, and eager-joining the owner
    # would re-fetch on every such load the row the caller is already holding.
    transaction_template = db.relationship(
        "TransactionTemplate", back_populates="recurrence_rule",
    )
    transfer_template = db.relationship(
        "TransferTemplate", back_populates="recurrence_rule",
    )
    paycheck_line = db.relationship(
        "PaycheckLine", back_populates="recurrence_rule",
    )

    @property
    def newest(self) -> RecurrenceStretch:
        """The terms the line's next occurrences are planned under, the last to start.

        What an edit form shows and changes, and what the Recurring page words.  An
        occurrence already planned may be under earlier ones.

        Returns:
            The stretch with the greatest ``from_place``, found rather than taken from the
            end of the list, whose order is the load's and not a write's.

        Raises:
            ValueError: The line has no terms.  The write door makes a rule and its first
                stretch together, so this names a rule built outside it.
        """
        if not self.stretches:
            raise ValueError(
                f"recurrence rule {self.id} has no terms: a rule is written with its first "
                f"RecurrenceStretch, by app.services.recurrence and nothing else."
            )
        return max(self.stretches, key=lambda stretch: stretch.from_place)

    @property
    def user_id(self) -> int:
        """The owner, reached through the definition this rule belongs to.

        A COLUMN until plan step R-F6, beside the ``user_id`` its template
        carried, with nothing tying the two together -- so the pair could
        disagree and one runtime comparison in one route helper was the whole
        of what noticed.  Derived here instead, which is what makes them one
        value rather than two that agree.

        Kept under the column's own name deliberately: every reader states
        ``calendar_for(rule.user_id)`` or ``RecurrenceSpec(user_id=...)``, and
        those readers are asking who owns the rule, not which table holds the
        answer.

        Returns:
            The owning user's id.

        Raises:
            ValueError: The rule has no owner at all.  Unreachable through
                either write door -- both take one -- and unreachable for a
                row, which ``ck_recurrence_rules_one_owner`` refuses without
                one (exactly one of THREE since plan step salary:R15-b).  What
                it catches is a rule CONSTRUCTED directly, which is a fixture
                bypassing the seam rather than an application state,
                and it names that rather than surfacing as an ``AttributeError``
                on ``None`` three frames down.
        """
        # ``is None`` rather than truthiness, per the coding standard: an ORM
        # instance defines no ``__bool__`` today, so the two agree -- and a
        # model that later defined one would silently make this read the wrong
        # arm of the arc.
        owner = self.transaction_template
        if owner is None:
            owner = self.transfer_template
        if owner is None:
            # The deduction arm (plan step salary:R15-b) reaches the owner
            # through its profile: ``PaycheckLine.user_id`` is that read.
            owner = self.paycheck_line
        if owner is None:
            raise ValueError(
                "this RecurrenceRule has no owning definition, so it has no "
                "owner to report.  A rule with no owning FK set is a "
                "TRANSIENT rule (build_transient_rule); state the user on the "
                "RecurrenceSpec instead of reading it back off the rule."
            )
        return owner.user_id

    def __repr__(self):
        return (
            f"<RecurrenceRule id={self.id} "
            f"terms from places {[stretch.from_place for stretch in self.stretches]}>"
        )
