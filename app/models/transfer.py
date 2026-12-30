"""
Shekel Budget App -- Transfer Model (budget schema)

Tracks transfers between accounts (checking ↔ savings) within pay periods.
Supports the transfers a recurring definition generates, the one-time transfer a
definition with no rule places, and ad-hoc transfers that name no definition.
"""


from sqlalchemy import ScalarSelect, func
from sqlalchemy.ext.hybrid import hybrid_property
from sqlalchemy.orm import Mapped, column_property

from app.extensions import db
from app.models._derived_flag import DerivedFlag
from app.models._due_date import DueDatedMixin
from app.models.amount_ownership import from_columns
from app.models.settled_figure import settled_figure_from_columns
from app.models.columns import (
    CreatedAt,
    DeletedFlag,
    OverrideFlag,
    OwnerId,
    ScenarioId,
    StatusId,
    UpdatedAt,
    amount_source_key,
)
from app.models.mixins import OptimisticLockMixin


class Transfer(DueDatedMixin, OptimisticLockMixin, db.Model):
    """A transfer between two accounts within a pay period.

    Optimistic locking: ``version_id`` is the SQLAlchemy
    ``version_id_col`` for the row.  Every ORM-emitted UPDATE or
    DELETE is narrowed to ``WHERE id = ? AND version_id = ?`` and
    the stored value is atomically incremented; concurrent
    mutations race for the bump and the loser raises
    :class:`sqlalchemy.orm.exc.StaleDataError`.  Until plan step
    ``balance:X-bi-6-4d-2`` deleted the transfer's two shadow
    transactions, the transfer service propagated parent-transfer
    mutations to both, so the parent's version pin protected the
    three-row write set even though the shadow rows carried their
    own ``version_id`` columns.  See commit C-18 of the 2026-04-15
    security remediation plan.
    """

    user_id: Mapped[OwnerId]
    is_override: Mapped[OverrideFlag]
    is_deleted: Mapped[DeletedFlag]
    created_at: Mapped[CreatedAt]
    updated_at: Mapped[UpdatedAt]

    __tablename__ = "transfers"
    __table_args__ = (
        db.Index("idx_transfers_period_scenario", "pay_period_id", "scenario_id"),
        db.CheckConstraint(
            "from_account_id != to_account_id",
            name="ck_transfers_different_accounts",
        ),
        db.CheckConstraint("amount > 0", name="ck_transfers_positive_amount"),
        db.CheckConstraint(
            "version_id > 0",
            name="ck_transfers_version_id_positive",
        ),
        # THE AMOUNT MODEL'S ONE CONSTRAINT, on the second of the two columns it
        # covers (ruling **R-FI**, plan step X-au-c1).  Identical in form and in
        # purpose to ``ck_transactions_amount_ownership`` -- see that constraint
        # for why the pairing is written as two NULL tests rather than against a
        # source value, and for the write-side teeth it buys.  On THIS table
        # this comment named two writers: ``transfer_service`` copied the
        # parent's figure onto both shadows, and a drift corrector repaired the
        # copies that got away.  Plan step X-au-g-2c-2 deleted both by making a shadow READ
        # its parent (``1f2b98a40``, ruling **R-IN**, which took in X-au-f's
        # shadow half), and plan step ``balance:X-bi-6-4d-2`` deleted the
        # shadows.
        #
        # ``ck_transfers_positive_amount`` (``amount > 0``) is UNCHANGED and
        # still admits the NULL (a comparison with NULL is UNKNOWN, which a CHECK
        # passes), so this constraint alone decides when the column may be empty.
        db.CheckConstraint(
            "(amount_source_id IS NULL) = (amount IS NOT NULL)",
            name="ck_transfers_amount_ownership",
        ),
        # An AD-HOC transfer owns its amount, because no definition states a
        # price for it -- the amount model
        # (``cash_ledger._amount_source._resolve_transfer_amount``) answers OWN
        # for a transfer with no template, so a declaration on one names a relation
        # that cannot be reached.
        #
        # **It is a constraint rather than a comment because
        # ``uq_transfers_adhoc_dedupe`` DEPENDS on it, and an adversarial review
        # is why.**  That index prevents the double-submit that silently doubles a
        # projected debit and credit (F-050 / C-22), and its key includes
        # ``amount``.  PostgreSQL indexes NULLs as DISTINCT by default, so two
        # ad-hoc transfers with a NULL amount and otherwise identical keys would
        # BOTH insert -- the guard disabled by a column the amount model made
        # nullable.  The first draft of the comment above asserted the index was
        # unaffected "because an ad-hoc transfer owns its amount", which was true
        # and enforced by nothing; this is that sentence made structural.
        db.CheckConstraint(
            "amount_source_id IS NULL OR transfer_template_id IS NOT NULL",
            name="ck_transfers_adhoc_owns_amount",
        ),
        # THE SETTLED FIGURE'S TWO STORAGE RULES (plan step
        # ``balance:X-bi-6-4d-2``, rulings **R-BAL365** and **R-BAL366**).
        # The figure is a MAGNITUDE -- a settle verb takes one, and each
        # side's direction is its own -- and ``$0.00`` is storable: a close
        # of nothing stores ``0.00`` and who typed it until plan step
        # ``balance:X-db`` refuses a new one at every door and tightens this
        # to ``> 0``.  The pair is stored whole or not at all, written as an
        # equality of two NULL tests (``ck_transfers_amount_ownership``'s
        # form); :class:`~app.models.settled_figure.SettledFigure` makes the
        # half pair unconstructible, and this is its backstop for a writer
        # that is not this application.
        db.CheckConstraint(
            "settled_figure >= 0",
            name="ck_transfers_settled_figure_non_negative",
        ),
        db.CheckConstraint(
            "(settled_figure IS NULL) = (settled_figure_source_id IS NULL)",
            name="ck_transfers_settled_figure_source_pairing",
        ),
        # WHAT A GENERATED ROW IS, stated as storage (plan step **R17**).  A
        # row answers ONE occurrence of its template's cadence; the pay period
        # is where that occurrence's money lands, which is a DERIVED placement
        # and not the row's identity -- the owner may move it, and moving it is
        # exactly what ledger row **D57** was.  Keyed on the paycheck, this
        # index made a moved row vacate its own occurrence, so the next
        # generate pass answered it a second time: 8 rows, $1,482.93, measured
        # on a production clone 2026-08-28.
        #
        # An UNDATED row has an index of its own, because ``occurs_on`` is
        # NULLABLE and PostgreSQL treats NULLs as distinct -- an index over it
        # would let a template hold unlimited undated rows in one paycheck,
        # which is the "one row per template per paycheck" rule this table has
        # always had.  A row that answers NO occurrence therefore keeps the OLD key,
        # and that split is the same rule
        # ``_occurrence_claims.OccurrenceClaims`` applies in Python: identity is
        # the occurrence where it is known, and the paycheck where it is not.
        # Letting an undated row claim nothing was measured at 41 phantom
        # transfers / $20,500 at the unarchive door.
        #
        # **The place key names no ``is_override``; the undated key below exempts
        # the rows that carry it.**  The exemption guards a PAYCHECK-keyed
        # collision: a move does not change a row's occurrence, and plan step
        # X-au-h made a RE-PRICE raise the flag, so exempting flagged rows from
        # the occurrence's key would drop re-priced ones out of its guarantee
        # (ruling **R-JR**, developer 2026-09-03; migration ``e7c3a1f9b482`` and
        # the transaction twin carry the full argument and the measurement).
        #
        # **A transfer with a place is keyed by its place since step#5216**:
        # the twin of the transaction index in
        # ``models/_transaction_table_args.py``, which carries the argument
        # (migration ``6b51949c2c1b``).
        #
        # **A dated transfer with NO place is keyed by nothing** (ruling#5996),
        # where the transaction table keeps its date key.  Those here are a
        # one-time transfer, the only one of its definition, and the transfers
        # a cleared schedule leaves (``transfer_service.take_the_places_away``).
        # Two of the latter can fall on one date, each a real payment: a change
        # of the schedule's dates moves an unpaid one onto the day of one paid
        # early.  Nothing generates for a definition with no schedule, so no
        # second write is left for a date key to refuse; one stood here until
        # task#5915 and answered "Does not repeat" with a database error.  No
        # door clears a bill's schedule (ruling **R-BAL23**), and its
        # definition can hold several one-off rows, so its key stays.
        db.Index(
            "idx_transfers_template_scenario_place",
            "transfer_template_id", "scenario_id", "place_in_line",
            unique=True,
            postgresql_where=db.text(
                "transfer_template_id IS NOT NULL "
                "AND place_in_line IS NOT NULL "
                "AND is_deleted = FALSE"
            ),
        ),
        # The twins of ``ck_transactions_positive_place_in_line``,
        # ``ck_transactions_place_is_a_dated_occurrence`` and
        # ``ck_transactions_place_has_a_first_day``, for their reasons.
        db.CheckConstraint(
            "place_in_line >= 1",
            name="ck_transfers_positive_place_in_line",
        ),
        db.CheckConstraint(
            "place_in_line IS NULL "
            "OR (transfer_template_id IS NOT NULL AND occurs_on IS NOT NULL)",
            name="ck_transfers_place_is_a_dated_occurrence",
        ),
        db.CheckConstraint(
            "place_in_line IS NULL OR first_due_on IS NOT NULL",
            name="ck_transfers_place_has_a_first_day",
        ),
        # The twin of ``ck_transactions_positive_series_number``, and what that
        # table's NOT NULL says there: a transfer of a definition names the price
        # series it reads.  One way, because ``transfer_template_id`` is ON DELETE
        # SET NULL: a settled transfer whose definition is deleted keeps a number
        # that then says nothing.
        db.CheckConstraint(
            "series_number >= 1",
            name="ck_transfers_positive_series_number",
        ),
        db.CheckConstraint(
            "transfer_template_id IS NULL OR series_number IS NOT NULL",
            name="ck_transfers_template_row_names_its_series",
        ),
        db.Index(
            "idx_transfers_template_scenario_undated",
            "transfer_template_id", "scenario_id", "pay_period_id",
            unique=True,
            postgresql_where=db.text(
                "transfer_template_id IS NOT NULL "
                "AND occurs_on IS NULL "
                "AND is_deleted = FALSE "
                "AND (is_override = FALSE OR due_date IS NULL)"
            ),
        ),
        # The SUPERKEYS a transfer side's payment names to prove its account is
        # that side's endpoint (``fk_transaction_entries_expense_side`` /
        # ``fk_transaction_entries_income_side``, plan step
        # ``balance:X-bi-6-4d-2``, ruling **R-BAL88**).  They constrain nothing
        # -- ``id`` is already the primary key -- and exist only because
        # PostgreSQL requires a UNIQUE over exactly the referenced columns
        # before a composite foreign key may target them: the construction
        # ``uq_transactions_id_user`` uses one table over.
        db.UniqueConstraint(
            "id", "from_account_id", name="uq_transfers_id_from_account",
        ),
        db.UniqueConstraint(
            "id", "to_account_id", name="uq_transfers_id_to_account",
        ),
        # The superkey a bank-line act's record of the transfer it MADE names
        # to hold that transfer to the act's owner
        # (``fk_statement_match_creations_transfer_owner``, task#5267 under
        # step#5047), as ``uq_transactions_id_user`` serves a created row.
        db.UniqueConstraint("id", "user_id", name="uq_transfers_id_user"),
        # **A TRANSFER'S ACCOUNTS ARE ITS OWNER'S** (plan step
        # ``balance:X-bi-6-4d-2``, ruling **R-BAL107**): each endpoint keys,
        # with ``user_id``, onto ``uq_accounts_id_user``, exactly as
        # ``fk_transactions_owner_account`` does for a row.  A transfer naming
        # another user's account is unstorable, and a side's payment, whose
        # account the side keys hold to an endpoint, is the owner's by that
        # chain.  ``ON DELETE RESTRICT`` matches the single-column endpoint keys
        # beside them, which stay as the ``from_account`` / ``to_account``
        # relationships' declared join paths.
        db.ForeignKeyConstraint(
            ["from_account_id", "user_id"],
            ["budget.accounts.id", "budget.accounts.user_id"],
            name="fk_transfers_owner_from_account",
            ondelete="RESTRICT",
        ),
        db.ForeignKeyConstraint(
            ["to_account_id", "user_id"],
            ["budget.accounts.id", "budget.accounts.user_id"],
            name="fk_transfers_owner_to_account",
            ondelete="RESTRICT",
        ),
        # **THE BALANCE A PAYMENT CAME AFTER IS ONE TYPED FOR THE ACCOUNT IT
        # GOES INTO** (task#5093), in the form
        # ``fk_transaction_entries_reconciled_by`` has: keyed with
        # ``to_account_id``, so another account's balance is unstorable, and a
        # transfer moved to another account must let go of its own first
        # (``transfer_service._endpoints``).
        db.ForeignKeyConstraint(
            ["to_account_id", "after_balance_id"],
            ["budget.account_anchor_history.account_id",
             "budget.account_anchor_history.id"],
            name="fk_transfers_after_balance",
            ondelete="RESTRICT",
        ),
        db.Index("idx_transfers_after_balance", "after_balance_id"),
        # The same for the account the money leaves (step#7251).
        db.ForeignKeyConstraint(
            ["from_account_id", "paying_after_balance_id"],
            ["budget.account_anchor_history.account_id",
             "budget.account_anchor_history.id"],
            name="fk_transfers_paying_after_balance",
            ondelete="RESTRICT",
        ),
        db.Index("idx_transfers_paying_after_balance", "paying_after_balance_id"),
        # **THE GOALS A SIDE'S MONEY IS FOR ARE GOALS OF THAT SIDE'S ACCOUNT** (step#7072), by
        # the form of the two keys above: a transfer moved to another account lets go of its
        # split first.
        db.ForeignKeyConstraint(
            ["from_goal_split_id", "from_account_id"],
            ["budget.goal_splits.id", "budget.goal_splits.account_id"],
            name="fk_transfers_from_goal_split", ondelete="RESTRICT",
        ),
        db.ForeignKeyConstraint(
            ["to_goal_split_id", "to_account_id"],
            ["budget.goal_splits.id", "budget.goal_splits.account_id"],
            name="fk_transfers_to_goal_split", ondelete="RESTRICT",
        ),
        db.Index("ix_transfers_from_goal_split_id", "from_goal_split_id"),
        db.Index("ix_transfers_to_goal_split_id", "to_goal_split_id"),
        # Ad-hoc duplicate prevention (F-050 / C-22).  Without this index
        # a double-submit of the ad-hoc transfer form -- network retry,
        # double-click, browser back-and-resubmit -- creates two parent
        # transfers in the same period.  Each duplicate transfer is a
        # second debit and a second credit (with two more shadow
        # transactions, until plan step ``balance:X-bi-6-4d-2`` deleted
        # the shadows), so a single accidental double-click silently
        # doubles the user's projected debit and credit; balance
        # projections drift by ``2 * amount`` until the user notices and
        # manually reconciles.
        # The composite key (user_id, from_account_id, to_account_id,
        # amount, pay_period_id, scenario_id) plus the
        # ``transfer_template_id IS NULL`` predicate scopes the
        # constraint to ad-hoc transfers only -- recurring transfers
        # are protected by the index above and may legitimately repeat
        # across periods.  ``is_deleted = FALSE`` keeps soft-deleted
        # rows out of the index so a delete-and-recreate workflow
        # remains legal.  scenario_id is
        # included so an ad-hoc transfer in the baseline scenario
        # does not block the same transfer in a what-if scenario.
        db.Index(
            "uq_transfers_adhoc_dedupe",
            "user_id", "from_account_id", "to_account_id",
            "amount", "pay_period_id", "scenario_id",
            unique=True,
            postgresql_where=db.text(
                "transfer_template_id IS NULL "
                "AND is_deleted = FALSE"
            ),
        ),
        {"schema": "budget"},
    )

    id = db.Column(db.Integer, primary_key=True)
    from_account_id = db.Column(
        db.Integer, db.ForeignKey("budget.accounts.id", ondelete="RESTRICT"),
        nullable=False,
    )
    to_account_id = db.Column(
        db.Integer, db.ForeignKey("budget.accounts.id", ondelete="RESTRICT"),
        nullable=False,
    )
    # F-136 / C-43: ondelete=CASCADE replaces the historical RESTRICT
    # so the FK matches the sibling tables (``budget.transactions``
    # and ``budget.account_anchor_history`` both CASCADE on
    # ``pay_period_id``).  The asymmetry was an unintentional drift:
    # PostgreSQL evaluates every referential action for a single
    # DELETE in one pass, so a user-cascade that fans out into
    # ``pay_periods`` and ``transfers`` simultaneously would
    # previously have raised a RESTRICT error even though every
    # row was destined for deletion.  Until plan step
    # ``balance:X-bi-6-4d-2`` deleted the shadows, CASCADE also kept
    # a transfer with its two shadow transactions: the three and
    # their pay period disappeared together rather than leaving the
    # parent transfer orphaned after the shadows cascaded away
    # through ``transactions.pay_period_id``.
    # Name follows the SHEKEL_NAMING_CONVENTION (see
    # app/extensions.py).
    pay_period_id = db.Column(
        db.Integer,
        db.ForeignKey(
            "budget.pay_periods.id",
            name="fk_transfers_pay_period_id",
            ondelete="CASCADE",
        ),
        nullable=False,
    )
    scenario_id: Mapped[ScenarioId]
    status_id: Mapped[StatusId]
    transfer_template_id = db.Column(
        db.Integer,
        db.ForeignKey("budget.transfer_templates.id", ondelete="SET NULL"),
    )
    name = db.Column(db.String(200))
    # The transfer's OWN amount, and NULLABLE since plan step X-au-c1: a transfer
    # whose amount is DERIVED does not store one (ruling **R-FI**).  NULL means
    # "ask the amount model" (``cash_ledger.amounts_by_key``, which prices a
    # leg as its transfer), which for a generated transfer is its
    # definition's effective-dated price series as of the
    # transfer's own due date, and for a loan payment (a definition carrying
    # loan-payment settings) amount rule 4: the contract's cash in derive mode
    # or the series in manual mode, each plus the standing extra principal.
    # No production row was NULL at that step.  Plan step X-au-f emptied it
    # for every transfer of a definition its owner had not overridden
    # (migration ``b7e4c1f38a20``), and both creators of a transfer of a
    # definition write it derived since
    # (``transfer_recurrence._create_from_definition``, from
    # ``DerivedTransferFields``, and the one-time transfer's producer
    # ``one_time_transfer.place_one_time_transfer``); an ad-hoc transfer owns
    # its figure.
    #
    # **PRIVATE since plan step X-au-k**, with the SQL name unchanged: read it
    # through :attr:`amount`, write it through :attr:`amount_ownership`.  The
    # transaction twin (``Transaction._estimated_amount``) states the argument
    # in full.
    #
    # **The name is DOUBLE-underscored, and that is the seal rather than a
    # style**: Python mangles it to ``_Transfer__amount``, so the single-underscore
    # spelling a reader would guess -- ``row._amount`` -- binds a plain
    # instance attribute that reaches no column at all.  A write that misses
    # the seam is then a no-op the next read exposes, instead of the
    # half-written pair this step exists to make unrepresentable.
    __amount = db.Column("amount", db.Numeric(12, 2))
    # WHICH RELATION prices this transfer, or NULL when it owns its own figure
    # (ruling **R-FI**, plan step X-au-c1).  Only ``template`` is meaningful here
    # -- a transfer has no parent transfer.
    #
    # **PRIVATE since plan step X-au-k**, for the reason its partner states,
    # and double-underscored for the same seal.
    __amount_source_id: Mapped[int | None] = amount_source_key(__tablename__)
    # THE PAIR ABOVE, AS ONE ATTRIBUTE (plan step **X-au-k**), and the twin of
    # ``Transaction.amount_ownership`` -- see that attribute for why the pair
    # is one assignment and why ``ck_transfers_amount_ownership`` stays.  The
    # attribute carries the SAME name on both models even though the figure
    # COLUMN does not, which is what let the write seam stop dispatching on the
    # model to find out which column a table stores a figure in.
    amount_ownership = db.composite(from_columns, __amount, __amount_source_id)
    # WHAT THIS TRANSFER'S MONEY MOVED once it settled, and who wrote the
    # figure (plan step ``balance:X-bi-6-4d-2``, rulings **R-BAL365**,
    # **R-BAL366**): ONE figure for the transfer, where until this step each
    # side's payment record carried a copy.  NULLABLE: NULL is "not paid",
    # and a transfer that is not settled always holds it (step#6229: an undo
    # clears the figure with the two records, and the band rule refuses one,
    # :mod:`app.side_band_infrastructure`).  Written by the status seam's
    # Transfer arm alone (:mod:`app.services.status_seam._side`).
    #
    # PRIVATE and double-underscored, for the seal ``__amount`` states: read
    # through :attr:`settled_figure`, which a matched bank line answers first,
    # write through :attr:`settled_figure_pair`.
    __settled_figure = db.Column("settled_figure", db.Numeric(12, 2))
    # WHO WROTE the settled figure: the ``ref.movement_figure_sources`` row
    # (``resolved`` / ``typed`` / ``observed``), RESTRICT for the reason
    # ``transaction_entries.figure_source_id`` states -- a vanishing
    # catalogue row would leave a figure with no source.  NULL exactly when
    # the figure is (``ck_transfers_settled_figure_source_pairing``).
    __settled_figure_source_id = db.Column(
        "settled_figure_source_id",
        db.Integer,
        db.ForeignKey(
            "ref.movement_figure_sources.id",
            name="fk_transfers_settled_figure_source_id",
            ondelete="RESTRICT",
        ),
    )
    # THE PAIR ABOVE, AS ONE ATTRIBUTE (the X-au-k seal
    # :attr:`amount_ownership` uses): a writer assigns a
    # :class:`~app.models.settled_figure.SettledFigure` or ``None``, never one
    # column.
    settled_figure_pair = db.composite(
        settled_figure_from_columns,
        __settled_figure, __settled_figure_source_id,
    )
    #: What a loaded transfer reads off the bank line matched to either side.  The two acts
    #: that join and free a line expire it (``money_writer._bank_line``).
    READS_OFF_ITS_LINE = ("_Transfer__line_amount",)
    category_id = db.Column(
        db.Integer, db.ForeignKey("budget.categories.id", ondelete="SET NULL"),
    )
    notes = db.Column(db.Text)
    # The day a transfer is DUE is ``DueDatedMixin``'s: :attr:`due_date`, over
    # ``stated_due_date``, the day somebody gave it.  A generated transfer's is
    # ``recurrence.compute_due_date``'s answer, until a move into a card re-dates it
    # (ruling#2991); a one-time transfer given none stores none (step#6536), and so does
    # an ad-hoc one, which names no definition and shows none either.  Each side's leg
    # reads it here (``TransferLeg.due_date``, :mod:`app.services.transfer_legs`).
    #
    # On a LOAN PAYMENT the ``due_date`` is a POSTING INPUT, not
    # display metadata: it is the INSTALLMENT the payment satisfies (the loan
    # engine reads it via ``loan_loaders.loan_payment_due_date`` rather than
    # re-deriving it from the pay period, which is wrong for a payment settled
    # late), and the loan walk orders payments by it and applies its
    # strict ``anchor_date < due_date`` post-anchor boundary against it.  Moving
    # it therefore changes the loan's balance, which every reader works out
    # from the column as it stands, so a writer of it owes nothing after.  (It
    # was in ``transfer_service._POSTING_RELEVANT_FIELDS``, and a writer had to
    # follow it with a posting reconcile, until task#3075 deleted
    # the stored ledger's transfer doors.)
    _definition_key = "transfer_template_id"
    # WHICH OCCURRENCE this transfer is.  A GENERATED transfer's is the date
    # its template's cadence named when the transfer recurrence engine wrote
    # it: the parallel of ``Transaction.occurs_on``, which carries the full
    # statement; both engines write it from the same
    # ``PlannedOccurrence.occurrence`` and the shared skip predicate reads it
    # identically, so a divergence here would be the drift
    # ``_recurrence_common`` exists to prevent (plan step **R17**).  A transfer
    # the one-time transfer's producer (``one_time_transfer``) PLACES answers the
    # due date somebody gave it, and none where nobody did (step#6536): it
    # writes the two equal at birth, and ``transfer_service`` writes
    # ``occurs_on`` beside a placed transfer's due date whenever that date
    # moves (ruling **R-BAL94**).  One placed shape differs until its date
    # first moves: a cleared cadence's survivor keeps the occurrence its
    # cadence named (``transfer_service/_update.py``'s due-date arm).  An
    # ad-hoc transfer answers no occurrence (NULL).
    #
    # **It was never mirrored onto the two shadow transactions** plan step
    # ``balance:X-bi-6-4d-2`` deleted: a shadow was not the rule's own row
    # (``transfer_service`` created it from the parent, never the recurrence
    # engine from an occurrence), and no generate pass asked a shadow whether
    # an occurrence had been written.
    occurs_on = db.Column(db.Date, nullable=True)
    # WHICH PLACE IN ITS SCHEDULE'S LINE this transfer answers (step#5216,
    # ruling#5682): the parallel of ``Transaction.place_in_line``, which
    # carries the full statement, and the unique key of a transfer that has one
    # (``idx_transfers_template_scenario_place``).  NULL where it answers no
    # place: an undated transfer, every transfer of a definition with no
    # schedule (the one-time branch's, and a cleared cadence's survivor), an
    # ad-hoc transfer, and one off its definition's schedule.
    place_in_line = db.Column(db.Integer, nullable=True)
    # Which of its definition's price series prices this transfer (step#5216's
    # task#6205): the parallel of ``Transaction.series_number``, which carries the
    # argument.  NULL on an ad-hoc transfer, which owns its figure and names no
    # definition (``ck_transfers_template_row_names_its_series``).
    series_number = db.Column(db.Integer, nullable=True)
    # The day a repeating transfer came onto the CARD it pays, the parallel of
    # ``Transaction.on_card_from``, which carries the full statement
    # (**ruling#4836**).  NULL into any other account, and on a card's own worked-out
    # payment, whose rows its repeat places (ruling#2669, ruling#2671).
    on_card_from = db.Column(db.Date, nullable=True)
    # The day the transfer's repeat gave it on the date it answers, the parallel of
    # ``Transaction.first_due_on``, which carries the full statement
    # (**ruling#5109**).  NULL on a transfer no repeat wrote, took in or kept.
    first_due_on = db.Column(db.Date, nullable=True)
    # The last balance typed for the card that this payment is NOT in
    # (task#5093): the mirror of a record's ``reconciled_by_id``, which names one
    # that showed it.  A balance closes its own day, so a day cannot say that a
    # payment was made after the balance typed that same day; this does, and only
    # a later balance can then hold the payment (``StatementCoverage.anchor_holding``).
    # Written as a payment into a card is marked paid
    # (``transfer_service._card_dates``), as the card's own line is matched to one
    # already paid, or as its owner says so (``transfer_service._balance_question``),
    # and kept across a correction, a revert and an undone match.  NULL is every other
    # transfer, a payment whose dates say which balance holds it, and one nobody has
    # been asked about: unpaid, it is in none.
    after_balance_id = db.Column(db.Integer, nullable=True)
    # The balance the account the money LEAVES was opened with, where the owner says it was
    # not yet out of it, while the transfer is unpaid (step#7251): he can say so before it is
    # Paid, when no record exists to hold it.  Paid moves it onto the record
    # (``TransactionEntry.after_balance_id``) and Undo moves it back (``money_writer``), so
    # one with a record holds none here.  NULL is also every transfer nobody said it of.
    paying_after_balance_id = db.Column(db.Integer, nullable=True)
    # Which goals of the account the money leaves, and of the one it goes to, it is for
    # (:mod:`app.models.goal_split`, step#7072).  NULL: whichever goal has the rest of the
    # account.  An unpaid transfer of a repeat holds its definition's, a paid one what it was
    # paid for, and one changed by hand its owner's.
    from_goal_split_id = db.Column(db.Integer, nullable=True)
    to_goal_split_id = db.Column(db.Integer, nullable=True)
    # version_id + its version_id_col mapper config: from OptimisticLockMixin.

    # Relationships
    template = db.relationship("TransferTemplate", back_populates="transfers")
    from_account = db.relationship(
        "Account", foreign_keys=[from_account_id], lazy="joined"
    )
    to_account = db.relationship(
        "Account", foreign_keys=[to_account_id], lazy="joined"
    )
    status = db.relationship("Status", lazy="joined")
    pay_period = db.relationship("PayPeriod")
    scenario = db.relationship("Scenario")
    category = db.relationship("Category", lazy="joined")
    # **EACH SIDE'S PAYMENT RECORD, and a delete never takes one** (plan step
    # ``balance:X-bi-6-4d-2``, ruling **R-BAL88**; ``Transaction.entries``'
    # shape, rulings **R-CC54** and **R-CC64**).  At most one per side
    # (``uq_transaction_entries_one_expense_side_record`` /
    # ``..._one_income_side_record``): where and when the from-side's money
    # left and the to-side's arrived -- never how much, which the transfer
    # stores once (:attr:`settled_figure`) -- always dated, and held only while
    # the transfer is settled (step#6229: an undo removes both).  No
    # ``delete`` cascade and ``passive_deletes="all"``: the side keys are
    # ``NO ACTION``, so deleting a
    # transfer still holding a record is REFUSED at flush, and the one act that
    # takes a movement off the books (:func:`app.services.money_writer.remove`)
    # deletes each record itself and takes it out of THIS list
    # (``transfer_legs.parent_entries``).  Written by the status seam's
    # Transfer arm (:mod:`app.services.status_seam._side`); read through
    # :mod:`app.services.transfer_legs`.
    expense_movements = db.relationship(
        "TransactionEntry",
        primaryjoin="Transfer.id == TransactionEntry.expense_transfer_id",
        foreign_keys="TransactionEntry.expense_transfer_id",
        back_populates="expense_transfer",
        lazy="select",
        cascade="save-update, merge, refresh-expire, expunge",
        passive_deletes="all",
        order_by="TransactionEntry.id",
    )
    income_movements = db.relationship(
        "TransactionEntry",
        primaryjoin="Transfer.id == TransactionEntry.income_transfer_id",
        foreign_keys="TransactionEntry.income_transfer_id",
        back_populates="income_transfer",
        lazy="select",
        cascade="save-update, merge, refresh-expire, expunge",
        passive_deletes="all",
        order_by="TransactionEntry.id",
    )

    @hybrid_property
    def amount(self):
        """Return the figure this transfer states as its own, or ``None``.

        The read-only projection of :attr:`amount_ownership`, and the twin of
        ``Transaction.estimated_amount`` -- see it for why there is no setter
        and why this is a hybrid rather than a plain property.  To state this
        transfer's amount, assign :attr:`amount_ownership` through
        ``app.services.amount_ownership``.

        Returns:
            The stored figure, or ``None`` when this transfer's amount is
            derived or not yet stated.
        """
        return self.__amount

    @hybrid_property
    def amount_source_id(self):
        """Return the id of the relation pricing this transfer, or ``None``.

        The read-only twin of :attr:`amount`.  ``None`` means the transfer
        owns its figure, which is the NULL test
        ``ck_transfers_amount_ownership`` is written over.

        Returns:
            The ``ref.amount_sources`` id, or ``None`` when the transfer owns
            its amount or has not stated its ownership yet.
        """
        return self.__amount_source_id

    @classmethod
    def map_its_line(cls, amount: ScalarSelect) -> None:
        """Map what the bank line matched to either side says moved, read with the transfer.

        Called once, by :mod:`app.models._line_word`, which writes the SQL when every table
        it reads exists.  Private to this class: :attr:`settled_figure` reads it and refuses
        an assignment, which a ``column_property`` takes in silence.

        ``expire_on_flush=False``: a save of the transfer never changes what its line says,
        and with the default every one saved would be read again.

        Args:
            amount: The SQL of what the line leaves for the transfer.
        """
        cls.__line_amount = column_property(amount, expire_on_flush=False)

    @hybrid_property
    def settled_figure(self):
        """Return what this transfer's money moved once it settled, or ``None``.

        What the bank line matched to either of its sides says (step#7250,
        :mod:`app.models._line_word`), else the figure stored
        (:attr:`settled_figure_pair`).  A hybrid for the reason :attr:`amount`
        is one: a query filters by it by the class name
        (``money_moved.holds_money``).

        Returns:
            The figure (``0.00`` for a close of nothing, ruling
            **R-BAL365**), or ``None`` when no figure is stored.
        """
        if self.__line_amount is not None:
            return self.__line_amount
        return self.__settled_figure

    @settled_figure.inplace.expression
    @classmethod
    def _settled_figure_in_sql(cls):
        """:attr:`settled_figure` for a query: the same two answers, in the same order."""
        return func.coalesce(cls.__line_amount, cls.__settled_figure)

    @hybrid_property
    def settled_figure_source_id(self):
        """Return the ``ref.movement_figure_sources`` id of who wrote the figure.

        The read-only twin of :attr:`settled_figure`.

        Returns:
            The source id, or ``None`` exactly when no figure is stored.
        """
        return self.__settled_figure_source_id

    @property
    def purchases(self) -> tuple[()]:
        """``()``: a transfer holds no purchase.

        What ``Transaction.purchases`` answers for a plan row -- what a person
        recorded against it, less the status seam's covering movement --
        asked of the other parent (**ruling#1983**, "price the parent,
        draw the side").  A movement filed under a transfer is a side's
        RECORD (``ck_transaction_entries_side_link_is_a_record``), never a
        purchase, so the answer is the schema's.  It is asked by the rules
        that price a parent whatever its table: whether a settle books a
        parent's purchases (``transaction_service.settles_from_entries``) and
        what the plan reserves for them (``cash_ledger._entry_aware_amount``);
        a side's ``purchases`` reads it off its transfer.
        """
        return ()

    @property
    def takes_one_time_expenses(self) -> bool:
        """``False``: only an expense is set aside for them (step#6129).

        ``Transaction.takes_one_time_expenses``, asked of the other parent as
        :attr:`purchases` is.
        """
        return False

    @DerivedFlag
    def recurs(self):
        """True when this transfer's definition has a recurrence rule.

        **The ONE accessor for "is there a cadence to derive this transfer
        from"** (plan step ``balance:X-ci-1``, the twin of
        :attr:`Transaction.recurs` under ruling **R-BAL20**): it delegates to
        :attr:`TransferTemplate.recurs` and is what every site that used to
        read ``transfer_template_id`` as *generated* reads instead -- the
        override flip on a typed figure or a period move
        (``routes/transfers/mutations``), carry-forward's transfer move, the
        due-date gate and the discardable count.  A transfer of a RULE-LESS
        definition -- a one-time transfer, or a cleared cadence's survivor --
        answers ``False`` here while its link is set, so those sites treat it
        as the one-time transfer it is (:attr:`is_placed`): it takes a due
        date, moves without a flag, and is counted unrecoverable.  An ad-hoc
        transfer (no definition at all, the shape ``X-ci-3`` makes
        unrepresentable) answers ``False`` too, as it always did.

        Reads the template relationship only when ``transfer_template_id``
        is set, so a link-less row costs no load; the rule rides on the
        template's own joined load.  A :class:`DerivedFlag` for the reason
        its neighbours are: the answer lives on the rule's table, and a
        query keyed on the class-level name refuses to build rather than
        restating that rule in SQL -- ``pay_period_discards
        .count_lost_items`` loads and asks (finding **BAL-492**).

        **Until this leaf the due-date gate read a property of its own,
        ``due_date_is_its_definitions``**, kept on the row because the
        transfer had TWO edit doors (finding BAL-476); leaf
        ``balance:X-bi-6-1`` deleted the second, and a property that
        returned another property for one caller was two spellings of one
        rule, so the gate reads this directly as its transaction twin does.
        """
        if self.transfer_template_id is None:
            return False
        return self.template.recurs

    @DerivedFlag
    def is_placed(self):
        """True when this transfer was PLACED by a rule-less definition.

        **The ONE accessor for "is this a one-time transfer"** (plan step
        ``balance:X-ci-1``, the twin of :attr:`Transaction.is_placed`): a
        definition with no recurrence rule PLACES its one transfer
        (``one_time_transfer.place_one_time_transfer``, in the paycheck its
        caller chose, holding the day the caller gives or none) where a definition
        with a rule GENERATES them, and an ad-hoc transfer names no
        definition at all.  Three doors fork on exactly this until ``X-ci-3``
        deletes the ad-hoc shape: the PATCH's due-date gate lets such a
        transfer's date MOVE but not CLEAR (an ad-hoc one may still clear it,
        the developer-ratified behaviour the ad-hoc door keeps until it
        goes), the same PATCH restates its definition's price on a typed
        figure (**R-BAL92**) where an ad-hoc transfer takes the figure as its
        own, and the full-edit form renders its date input ``required``.
        The service door says what a period move leaves its date
        (``transfer_service._placed``) and keeps ``occurs_on`` equal to the
        day it was given (**R-BAL94**) by asking this.

        Once ``transfer_template_id`` is NOT NULL (``X-ci-3``) this is
        ``not recurs`` for every row; it stays named because the doors ask
        *is this a one-time transfer*, not *is this not recurring*, and the
        transaction twin keeps both names for the same reason.
        """
        if self.transfer_template_id is None:
            return False
        return not self.template.recurs

    def __repr__(self):
        return f"<Transfer '{self.name}' ${self.amount} ({self.id})>"
