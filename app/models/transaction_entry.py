"""
Shekel Budget App -- Transaction Entry Model (budget schema)

An individual purchase recorded against a parent transaction.
Entry-capable transactions (``Transaction.tracks_purchases``: money left over
in them goes back to checking or carries over) accumulate entries that determine
the remaining budget and the checking balance impact.
"""

from datetime import date
from decimal import Decimal

from sqlalchemy import ScalarSelect
from sqlalchemy.ext.hybrid import hybrid_property
from sqlalchemy.orm import InstrumentedAttribute, Mapped, column_property, validates

from app.extensions import db
from app.models.columns import CreatedAt, OwnerId, UpdatedAt
from app.models.mixins import OptimisticLockMixin, reject_settle_instant


class TransactionEntry(OptimisticLockMixin, db.Model):
    """An individual purchase recorded against a parent transaction.

    Entries accumulate against the parent transaction's estimated amount.
    The sum of all entries determines the remaining budget and the
    checking balance impact for entry-capable transactions.

    **A purchase carries TWO days, and the second one is not decoration.**
    They answer different questions and the app needs both, exactly as
    ``money_moved.Share`` carries a cash clock beside a budget clock
    and a loan payment carries a ``due_date`` beside its pay period.  A single
    ``entry_date`` carried both until 2026-08-01 and that ambiguity was the
    root defect ruling R-M and ruling R-DH (e) were fighting over: R-M defined
    it as the day the purchase happened (so never in the future), R-DH (e) as
    the day the money hit the account (one to two days later for a debit
    card).  Both are right about their own fact.  See
    ``docs/audits/balance_architecture/archive/anchor_settle_partition.md``.

    Columns:
        transaction_id  -- The parent transaction this entry belongs to, or
                           NULL when a side link below names a transfer side
                           instead (plan step ``balance:X-bi-6-4d-2``).
        expense_transfer_id, income_transfer_id -- The TRANSFER whose from- or
                           to-side this movement is the payment of, keyed with
                           ``account_id`` onto that side's endpoint (ruling
                           **R-BAL88**).  Exactly one of these two and
                           ``transaction_id`` is set
                           (``ck_transaction_entries_one_parent``).
        after_balance_id -- On a transfer's PAYING side alone: the last balance
                           typed for its account that its money was not yet out
                           of, or NULL (step#6528).
        account_id      -- The account this movement's money moved THROUGH:
                           its own, and free to differ from its parent's since
                           plan step ``credit_card:CC-5-1`` (rulings
                           **R-BAL75**, **R-BAL76**), so that a card purchase
                           inside a checking envelope is a movement on the
                           card: the purchase door writes one since
                           ``CC-5-2`` and the settle verb's TENDER since
                           ``CC-5-3`` (a bill charged to the card holds its
                           covering movement there, ruling **R-CC15**); every
                           other door writes the parent's account.  The
                           parent's ``account_id`` is
                           where the row was EXPECTED to be paid from (ruling
                           **R-CC16**).  Held to the ROW's
                           OWNER by ``fk_transaction_entries_owner_account``
                           below, so a movement on another owner's account is
                           unwritable rather than gated.  Through that step it
                           was the parent's by construction
                           (``fk_transaction_entries_parent_account``).
        owner_id        -- The OWNER of this movement: the parent row's
                           ``user_id``, a co-located key column held equal to
                           it by ``fk_transaction_entries_owner_transaction``
                           and to the account's by
                           ``fk_transaction_entries_owner_account`` -- the
                           construction ``fk_transactions_owner_account`` uses
                           one table up.  A side-linked movement names no row,
                           so the row key skips it (MATCH SIMPLE on a NULL),
                           and the chain holds it instead: its account is the
                           owner's, the side key makes that account a
                           transfer endpoint, and an endpoint is the
                           transfer owner's (ruling **R-BAL107**).  Never the
                           author: a companion who records a purchase writes
                           ``user_id``, and the purchase is still the owner's.
        user_id         -- The user who created the entry (owner or companion):
                           the AUTHOR, never the owner.
        amount          -- What the purchase cost, as a signed figure
                           (CHECK ``<> 0``).  POSITIVE for a purchase and
                           NEGATIVE for a REFUND, which is a merchant credit
                           filed back against this envelope rather than booked
                           as income (ruling **bank_import:R-II**).  See the
                           constraint below for why the bound is non-zero
                           rather than positive, and where positivity went.
                           NULL on a transfer side's record, and only there:
                           a transfer's figure lives once, on the transfer
                           (ruling **R-BAL366**).
        description     -- Short description of the purchase (e.g. "Kroger").
        purchased_on    -- The day the purchase was MADE (defaults to today).
                           Never after the user's today -- ruling R-M, refused
                           at both write doors by
                           ``entry_service._reject_future_purchase_date``.
                           This is the BUDGET clock: remaining-budget
                           consumption, the out-of-period warning and the
                           entry list's ordering all read it.
        settled_on      -- The day the bank TOOK the money, recorded only when
                           the user has seen it on a statement.  Always set on
                           a bill's payment
                           (``ck_transaction_entries_row_payment_is_dated``,
                           step#6229), and NULL on a transfer's side nobody
                           gave a day (step#7250).  NULLABLE for a purchase, and
                           NULL means "not observed to have posted" -- the
                           conservative answer, under which the envelope keeps
                           holding the whole budget back.  This is the CASH
                           clock, and the only column the reconciliation
                           question turns on: an entry is reconciled iff
                           ``settled_on`` is on or before the latest day its
                           account has asserted a balance for
                           (``AccountAnchorHistory.observed_on``) -- ruling
                           R-DH (d), evaluated at READ time.  Meaningful only
                           for debit entries.
                           CHECK ``settled_on >= purchased_on``: money cannot
                           leave the account before it was spent.  No upper
                           bound -- any "at most N days ahead" rule would be an
                           unjustifiable constant, and a wrong forward date is
                           visible on the row and self-corrects at the next
                           true-up.
        settled_day_basis_id -- WHICH KIND of day ``settled_on`` is: a day the
                           bank showed (``observed``), the day a balance was
                           asserted for and so an UPPER BOUND (``asserted``; on
                           a purchase ticked on a card, the day it was made), or
                           the owner's own entry (``entered``).  Paired to
                           ``settled_on`` by a BICONDITIONAL check, so the two
                           are born and released together.  Plan step **X-az**,
                           :class:`app.enums.SettledDayBasisEnum`.
        covers_settlement -- Whether this movement IS its parent's settlement
                           record: the covering movement the status seam
                           writes when a bill, a paycheck, a transfer leg or
                           an envelope closed empty settles on the MANUAL
                           branch, as against a purchase a person or the bank
                           recorded.  Set by the seam
                           alone; the entry doors refuse to edit or delete one
                           (``entry_service._reject_settlement_record``); at
                           most one per row
                           (``uq_transaction_entries_one_settlement_record``).
                           Plan step **X-bi-3a**, ruling **R-BAL39**.
        figure_source_id -- WHO WROTE ``amount``: the settle priced it from the
                           plan (``resolved``), a person stated it (``typed``)
                           or the bank's own line stated it (``observed``).
                           No default: both writers of a movement state it,
                           and it is NULL exactly where ``amount`` is (a
                           transfer side's record, ruling **R-BAL366**).
                           Plan step **X-bi-3a**, ruling
                           **R-BAL39**, :class:`app.enums.MovementFigureSourceEnum`.
        form_key        -- The one-time key of the FORM that recorded this
                           entry, or NULL where no form carrying one did.  One
                           form records one entry however often it is sent
                           (``uq_transaction_entries_owner_form_key``).  The
                           card page's Redeem form is the one that carries one
                           (step#1038, task#6169).

    **A row of this table is a MOVEMENT, and since plan step X-bi-3a a settle
    writes one for a bill too -- since X-bi-3b for a paycheck, and since
    X-bi-3c for each leg of a transfer** (ruling **R-BAL39**): the COVERING
    MOVEMENT, the payment row that records a bill's, a paycheck's or a
    transfer leg's money the way a purchase records an envelope's, in the
    parent's direction (``cash_ledger.movement_cash_leg``, ruling
    **R-BAL35**).  It is an ordinary row here -- its ``amount`` is the figure
    the settle booked (a transfer side's record excepted: it states none,
    and its transfer's ``settled_figure`` is what moved, ruling
    **R-BAL366**), its ``purchased_on`` the settle day (the only day a
    bill's payment has, so
    ``ck_transaction_entries_settled_not_before_purchase`` holds as
    equality), its ``description`` the plan's name as it read at the settle,
    and its day pair and statement link the row's own assertion.  The
    status seam is its ONE writer (``status_seam._covering``), and
    ``covers_settlement`` is how the seam finds its own mirror again: a
    settled row may legitimately hold BOTH -- a settled envelope whose
    expense was then made a bill, with a figure typed over it, left a
    stored-figure row holding real purchases -- so which entry is the record
    is a stored fact of the movement, never a derivation over the row.
    **It exists only while its parent is paid, and a bill's always has a day**
    (step#6229's first Decision, ruling#2030): an undo removes it, and the
    next settle writes a new one from the plan.  The database holds both
    halves, the CHECK ``ck_transaction_entries_row_payment_is_dated`` and
    :mod:`app.side_band_infrastructure`.  Until that step a revert KEPT it
    un-dated (ruling **R-BAL61**).  A reader that means the row's PURCHASES
    reads :attr:`~app.models.transaction.Transaction.purchases` (the entries
    less this mark) rather than ``entries`` (ruling **R-BAL68**), because a
    settled row's entries hold the payment too; the family readers below are
    the ones that keep the whole collection.  Every family reader of this table -- the fold, the
    ledger's movement rule, the statement matcher's pricing -- is kind-blind and
    sums by ruling **R-FM**'s identity over POSTED movements, so a covered
    bill's own leg nets to zero and its dated movement carries the money,
    and an un-dated purchase carries nothing; the movement rule branches only on
    the COUNTER leg, booking a transfer leg's movement against the owner's
    Transfers-in-transit account rather than a category (ruling **R-BAL45**'s
    shape C, built at plan step ``balance:X-bi-6-3``).
    The bill / envelope distinction is the plan item's KIND, kept on its
    definition (ruling **R-BAL85**); no reader of this table derives it here.

    **The stored ``is_cleared`` boolean this replaced is DELETED** (ruling
    R-DH (d), migration ``d7c1f4a9e603``).  It was written as a side effect of
    the anchor true-up -- a bulk UPDATE over every entry dated on or before the
    SERVER's today -- so whether a purchase counted as reconciled was decided
    by the order two buttons were pressed: record then true up and it cleared,
    true up then record and it never did.  A derived answer cannot go stale and
    cannot disagree with the balance walk, which answers the same question
    about settled transactions with the same predicate.
    """

    user_id: Mapped[OwnerId]
    created_at: Mapped[CreatedAt]
    updated_at: Mapped[UpdatedAt]

    __tablename__ = "transaction_entries"
    __table_args__ = (
        db.Index("idx_transaction_entries_txn_id", "transaction_id"),
        # **A purchase worth nothing is not a purchase, and that is the WHOLE
        # of what this table has to say about the amount** (ruling
        # **bank_import:R-II**, migration ``b8e4c1f7a903``).  It was
        # ``amount > 0`` until 2026-08-31, and the name is kept because the
        # subject did not change -- only the answer.
        #
        # A NEGATIVE purchase is a REFUND: a merchant credit filed as a contra
        # against the envelope its merchant rule names, rather than as income
        # under a spending category.  The arithmetic was already sign-general
        # and was measured so before the constraint moved --
        # ``ledger_lines.purchase_target`` at ``-28.29`` emits
        # ``{cash: +28.29, category: -28.29}`` with no branch, and
        # the row's own leg's three terms (through ``X-bi-3e``) were sums
        # that net -- which is what made the old bound a FENCE rather than an
        # invariant.
        #
        # **Positivity did not disappear, it moved to the door that owns it.**
        # "A typed negative is a typo" is a statement about a hand-entry form
        # composing a NEW purchase, so it lives on that form
        # (``EntryCreateSchema``, the add-purchase input) and NOT on the update
        # door, where the figure being edited may be a sign the BANK stated
        # (developer ruling 2026-08-31).  The non-zero rule is stated at the
        # service tier too (``entry_service._refusals._reject_zero_amount``),
        # so a caller meets a ``ValidationError`` rather than this
        # constraint's ``IntegrityError``; this is the backstop under both.
        db.CheckConstraint(
            "amount <> 0",
            name="ck_transaction_entries_positive_amount",
        ),
        db.CheckConstraint(
            "version_id > 0",
            name="ck_transaction_entries_version_id_positive",
        ),
        # Money cannot leave the account before it was spent.  The only bound
        # on ``settled_on`` -- see the class docstring for why there is no
        # upper one.
        db.CheckConstraint(
            "settled_on IS NULL OR settled_on >= purchased_on",
            name="ck_transaction_entries_settled_not_before_purchase",
        ),
        # The SUPERKEY ``statement_match_members`` names to prove its own
        # ``account_id`` is this movement's -- a purchase's, or a row's payment
        # (plan steps ``bank_import:X-f6a-2``, ``credit_card:CC-5-4a-2``).
        # It constrains nothing -- ``id`` is already the primary key -- and
        # exists only because PostgreSQL requires a UNIQUE over exactly the
        # referenced columns before a composite foreign key may target them.
        # The same construction, for the same reason, as
        # ``uq_transactions_id_user``.
        db.UniqueConstraint(
            "id", "account_id", name="uq_transaction_entries_id_account",
        ),
        # **This movement's OWNER is its parent row's, guaranteed rather than
        # maintained** (plan step ``credit_card:CC-5-1``, ruling **R-BAL76**).
        # The pair keys onto ``uq_transactions_id_user``, the superkey added
        # for exactly this, so ``owner_id`` cannot be written as anyone but
        # the row's owner.  **No ``ondelete`` -- NO ACTION** (plan step
        # ``credit_card:CC-5-4a-4``, rulings **R-CC54**, **R-CC64**), matching
        # the single-column ``transaction_id`` key beside it, which stays as
        # the ``transaction`` relationship's declared join path: that key is
        # about the PARENT'S EXISTENCE and this one is about AGREEMENT, and two
        # keys over the same column deleting differently would make a delete's
        # outcome depend on which PostgreSQL evaluated (ruling **R-CC32**).
        # Both were ``CASCADE`` until migration ``c4a4e7d1b9f2``: a row's
        # delete took its payments and purchases with it, and the template,
        # account and pay-period doors destroyed recorded money that way
        # (finding **CC-363**).  A row holding a movement is history now, and
        # deleting one is refused; see ``transaction_id`` below.
        #
        # Through CC-5-1 the pair here was ``(transaction_id, account_id)``
        # onto ``uq_transactions_id_account`` --
        # ``fk_transaction_entries_parent_account``, plan step X-f3a-1 -- which
        # held a movement's account EQUAL to its parent's, and its ``ON UPDATE
        # CASCADE`` (plan step X-bi-3c, ruling R-BAL46) moved the movements
        # with a re-pointed transfer shadow.  A card purchase in a checking
        # envelope is a movement whose account is NOT its parent's, so the
        # key went with its cascade (ledger row **CC-353**); the endpoint
        # move assigns each leg's movement by hand, as it always did for the
        # session's sake, and a plan row that moves account (the maintain
        # pass, since ruling **R-CC36** at ``CC-5-2``) LEAVES its movements
        # where their money moved -- which is the design.
        db.ForeignKeyConstraint(
            ["transaction_id", "owner_id"],
            ["budget.transactions.id", "budget.transactions.user_id"],
            name="fk_transaction_entries_owner_transaction",
        ),
        # **...AND ITS ACCOUNT IS THAT OWNER'S**, which is the half that makes
        # a movement on another owner's account unrepresentable: the owner key
        # above alone would leave the account free to be anyone's.  Keyed onto
        # ``uq_accounts_id_user``, exactly as ``fk_transactions_owner_account``
        # is one table up.  ``ON DELETE RESTRICT`` matches the single-column
        # ``account_id`` key on the column itself, for the reason its sibling
        # above gives: an account holding a movement cannot vanish -- a card
        # carrying a checking envelope's swipes least of all -- and the
        # account door archives such an account instead (ruling **R-CC32**).
        db.ForeignKeyConstraint(
            ["account_id", "owner_id"],
            ["budget.accounts.id", "budget.accounts.user_id"],
            name="fk_transaction_entries_owner_account",
            ondelete="RESTRICT",
        ),
        # WHICH STATEMENT showed this purchase, as a COMPOSITE key over the
        # MOVEMENT's account (ruling **R-FL**): since plan step
        # ``credit_card:CC-5-1`` that is the account its money moved through,
        # which is what a card statement clearing a card purchase needs and
        # what a checking statement can never have shown.  A single-column key
        # could not say "a balance of THIS record's account", so a writer that
        # forgot the account would leave a link silently wrong about whose
        # statement showed the money.  ``MATCH SIMPLE`` skips it where the link
        # is NULL.
        db.ForeignKeyConstraint(
            ["account_id", "reconciled_by_id"],
            ["budget.account_anchor_history.account_id",
             "budget.account_anchor_history.id"],
            name="fk_transaction_entries_reconciled_by",
            ondelete="RESTRICT",
        ),
        db.Index("idx_transaction_entries_reconciled_by", "reconciled_by_id"),
        # WHICH BALANCE A PAYMENT WAS NOT YET OUT OF (step#6528, ruling#6763): the
        # opposite fact, held to a balance of the record's own account by the same
        # kind of key.
        db.ForeignKeyConstraint(
            ["account_id", "after_balance_id"],
            ["budget.account_anchor_history.account_id",
             "budget.account_anchor_history.id"],
            name="fk_transaction_entries_after_balance",
            ondelete="RESTRICT",
        ),
        db.Index("idx_transaction_entries_after_balance", "after_balance_id"),
        # Only the PAYING side of a transfer holds one.  What a card's balance leaves
        # out can be said of a payment not sent yet, which has no record, so it is the
        # transfer's (``budget.transfers.after_balance_id``) and has no second home here.
        db.CheckConstraint(
            "after_balance_id IS NULL OR expense_transfer_id IS NOT NULL",
            name="ck_transaction_entries_after_balance_paying_side",
        ),
        # One balance cannot both have shown the money and have been read before it left.
        db.CheckConstraint(
            "after_balance_id <> reconciled_by_id",
            name="ck_transaction_entries_after_balance_not_shown",
        ),
        # A statement cannot have shown money that never moved: a day cleared takes
        # the link with it (``money_writer.owner_denies``).  This refuses the pair
        # another writer would leave behind.  A transfer's side moved whether or not
        # anybody gave it a day, so a balance can be known to have it with none.
        db.CheckConstraint(
            "reconciled_by_id IS NULL OR settled_on IS NOT NULL "
            "OR transaction_id IS NULL",
            name="ck_transaction_entries_cleared_needs_settle_day",
        ),
        # A SETTLE DAY SAYS HOW IT IS KNOWN (plan step **X-az**, finding
        # **N-332**).  A BICONDITIONAL: the basis describes the day, so the two
        # are born and released together.  Written as two NULL tests rather than
        # against a basis VALUE, so no ``ref.settled_day_bases`` id is frozen
        # into the schema.  All three kinds are written to a purchase: the
        # bank's day by ``statement_match``, a balance assertion's upper bound
        # by ``reconcile_service._purchases``, and the owner's own by
        # ``entry_service.update_entry``.
        db.CheckConstraint(
            "(settled_on IS NULL) = (settled_day_basis_id IS NULL)",
            name="ck_transaction_entries_settle_day_basis_pairing",
        ),
        # A BILL'S PAYMENT STATES THE DAY ITS MONEY MOVED (step#6229's first
        # Decision, ruling#2030): it exists only while its row is paid, so
        # there is no day it could be waiting for.  A PURCHASE may have none,
        # which is an envelope holding money the bank has not taken yet, so
        # this reads the mark.  A TRANSFER'S SIDE nobody gave a day has none
        # either: it is worked out as it is read (step#7250,
        # ``money_moved._worked_out``).  That its parent IS paid is two tables'
        # fact, and :mod:`app.side_band_infrastructure`'s.
        db.CheckConstraint(
            "NOT covers_settlement OR settled_on IS NOT NULL "
            "OR transaction_id IS NULL",
            name="ck_transaction_entries_row_payment_is_dated",
        ),
        # AT MOST ONE settlement record per row (plan step **X-bi-3a**): the
        # seam writes exactly one covering movement per manual-branch settle,
        # and a second could only reach the table around it.  A partial
        # unique index rather than a CHECK because the rule is a count.
        db.Index(
            "uq_transaction_entries_one_settlement_record",
            "transaction_id",
            unique=True,
            postgresql_where=db.text("covers_settlement = true"),
        ),
        # **A MOVEMENT IS FILED UNDER EXACTLY ONE PARENT** (plan step
        # ``balance:X-bi-6-4d-2``, ruling **R-BAL88**): a plan row, or one side
        # of a transfer.  What makes ``transaction_id``'s NULL a fact rather
        # than a gap, and what lets the two side keys below be the whole of a
        # transfer side's link.
        db.CheckConstraint(
            "num_nonnulls(transaction_id, expense_transfer_id, "
            "income_transfer_id) = 1",
            name="ck_transaction_entries_one_parent",
        ),
        # **A TRANSFER SIDE HOLDS ITS PAYMENT AND NOTHING ELSE**: every door
        # refuses a purchase on a transfer, so a side link names a transfer
        # side's settlement record, and the stored mark says so.
        db.CheckConstraint(
            "(expense_transfer_id IS NULL AND income_transfer_id IS NULL) "
            "OR covers_settlement",
            name="ck_transaction_entries_side_link_is_a_record",
        ),
        # **A TRANSFER SIDE'S RECORD STATES NO FIGURE, AND EVERY OTHER
        # MOVEMENT STATES ONE** (plan step ``balance:X-bi-6-4d-2``'s 4d-4
        # half, ruling **R-BAL366**): a transfer's money is ONE figure, and
        # its home is the transfer (``budget.transfers.settled_figure`` /
        # ``settled_figure_source_id``, ruling **R-BAL365**).  A side record
        # carried a copy of it until migration ``b7d2e4f19a63``; these make
        # that copy unstorable, and ``amount`` / ``figure_source_id``'s NOT
        # NULL for every other movement their right half.  Written as an
        # equality of IS NULL tests, the ``ck_transfers_amount_ownership``
        # shape, so neither half can be dropped alone.
        db.CheckConstraint(
            "(expense_transfer_id IS NULL AND income_transfer_id IS NULL) "
            "= (amount IS NOT NULL)",
            name="ck_transaction_entries_side_record_states_no_figure",
        ),
        db.CheckConstraint(
            "(expense_transfer_id IS NULL AND income_transfer_id IS NULL) "
            "= (figure_source_id IS NOT NULL)",
            name="ck_transaction_entries_side_record_names_no_figure_source",
        ),
        # **THE SIDE KEYS** (ruling **R-BAL88**): the movement's account IS the
        # side's endpoint, so a from-side payment on any account but the
        # transfer's from-account is unstorable.  The transfer's accounts are
        # its owner's (``fk_transfers_owner_from_account`` /
        # ``fk_transfers_owner_to_account``, ruling **R-BAL107**), and this
        # movement's account is ``owner_id``'s (``fk_transaction_entries_owner_
        # account``), so the record is the transfer owner's by the chain: no
        # owner key of its own.
        #
        # **ON UPDATE CASCADE** (ruling **R-BAL168**): changing a transfer's
        # endpoint carries the side's record to the new account, in the same
        # statement; a NO ACTION key would refuse the move in either statement
        # order.  Nothing changes a paid one's: no page offers it, and
        # ``transfer_service._endpoints`` refuses it by name (step#6235), since
        # this key alone would move the money with nothing said.  **No
        # ``ondelete`` -- NO ACTION** (rulings **R-CC54**, **R-CC64**): a
        # transfer holding a payment is history, and the one removal act
        # (:func:`app.services.money_writer.remove`) takes a record off first and
        # on purpose.
        db.ForeignKeyConstraint(
            ["expense_transfer_id", "account_id"],
            ["budget.transfers.id", "budget.transfers.from_account_id"],
            name="fk_transaction_entries_expense_side",
            onupdate="CASCADE",
        ),
        db.ForeignKeyConstraint(
            ["income_transfer_id", "account_id"],
            ["budget.transfers.id", "budget.transfers.to_account_id"],
            name="fk_transaction_entries_income_side",
            onupdate="CASCADE",
        ),
        # AT MOST ONE record per transfer side, the side-link twin of
        # ``uq_transaction_entries_one_settlement_record``: every linked
        # movement is a record (the CHECK above), so the count is over the link
        # alone.  Also the link's index, for the joins and the keys' cascades.
        db.Index(
            "uq_transaction_entries_one_expense_side_record",
            "expense_transfer_id",
            unique=True,
            postgresql_where=db.text("expense_transfer_id IS NOT NULL"),
        ),
        db.Index(
            "uq_transaction_entries_one_income_side_record",
            "income_transfer_id",
            unique=True,
            postgresql_where=db.text("income_transfer_id IS NOT NULL"),
        ),
        # ONE FORM RECORDS ONE ENTRY (step#1038, task#6169).  The door that
        # takes a form's key looks it up before it writes, after the owner's
        # write lock, so this is its backstop.  Per OWNER, so one owner's key
        # can never refuse another's.
        db.Index(
            "uq_transaction_entries_owner_form_key",
            "owner_id", "form_key",
            unique=True,
            postgresql_where=db.text("form_key IS NOT NULL"),
        ),
        {"schema": "budget"},
    )

    id = db.Column(db.Integer, primary_key=True)
    # THE ROW THIS MOVEMENT IS FILED UNDER, and the row's delete does NOT take
    # it (plan step ``credit_card:CC-5-4a-4``, rulings **R-CC54**,
    # **R-CC64**).  **No ``ondelete`` -- NO ACTION, as the bank-line key of a
    # match is** (``fk_statement_match_members_line_account``): a movement is
    # money that moved, so a row holding one is history, and a statement that
    # deletes such a row is REFUSED rather than taking the payment or
    # purchase with it.  The ONE act that takes a movement off the books
    # (:func:`app.services.money_writer.remove`) deletes it first and on
    # purpose; the doors that delete rows as a side effect of something else
    # -- a definition's, an account's or a pay period's removal -- keep a
    # holding row instead (:mod:`app.utils.archive_helpers`).  NO ACTION
    # rather than RESTRICT is the line key's choice, taken for consistency:
    # the two differ only in WHEN the check runs (the end of the statement
    # against each row), and no statement in ``app/`` deletes a row and its
    # movements together, so both refuse the same deletes.  Named at the re-create
    # (migration ``c4a4e7d1b9f2``); it carried Postgres' default
    # ``transaction_entries_transaction_id_fkey`` and ``ON DELETE CASCADE``
    # until then.
    #
    # **NULLABLE since plan step ``balance:X-bi-6-4d-2``, and NULL is a fact**:
    # a movement a side link below files under a TRANSFER names no row
    # (ruling **R-BAL88**).  ``ck_transaction_entries_one_parent`` makes
    # exactly one of the three set, so a NULL here always means "a transfer
    # side's record".  The step's migration filed every stored record that
    # way, and the status seam's Transfer arm writes every new one so
    # (:mod:`app.services.status_seam._side`).
    transaction_id = db.Column(
        db.Integer,
        db.ForeignKey(
            "budget.transactions.id",
            name="fk_transaction_entries_transaction_id",
        ),
        nullable=True,
    )
    # THE TRANSFER whose FROM side this movement is the payment of (plan step
    # ``balance:X-bi-6-4d-2``, ruling **R-BAL88**), or NULL.  Keyed with
    # ``account_id`` onto ``uq_transfers_id_from_account`` by
    # ``fk_transaction_entries_expense_side``, so the movement's account IS the
    # transfer's from-account: a side's payment on any other account is
    # unstorable.  The SIDE is which of the two links is set -- never inferred
    # from an account.  Nullable because a movement names exactly one parent
    # (``ck_transaction_entries_one_parent``).
    expense_transfer_id = db.Column(db.Integer, nullable=True)
    # The to-side twin of ``expense_transfer_id``: keyed onto
    # ``uq_transfers_id_to_account`` by ``fk_transaction_entries_income_side``.
    income_transfer_id = db.Column(db.Integer, nullable=True)
    # The last balance typed for the paying account that this payment was NOT yet out of
    # (step#6528, ruling#6763), said by its owner as it is marked Paid or in its popup
    # (``transfer_service._paying_balance``).  A balance closes its own day, so a day
    # cannot say that the bank had yet to take money sent that day; from here on only a
    # later balance holds it (``StatementCoverage.anchor_holding``).  NULL is every other
    # movement, and a payment its day places.  It goes with the record when the payment
    # is undone, but for one about what the account was opened with, which an unpaid
    # transfer keeps (``Transfer.paying_after_balance_id``) and this record takes as it is
    # made.  It ends when a typed day dates the money before that balance
    # (``money_writer.state_bank_day``); while a bank line does, the line answers and this
    # is kept (``TransferLeg.after_balance_id``, step#7252).
    after_balance_id = db.Column(db.Integer, nullable=True)
    # The account this movement's money moved THROUGH -- its OWN fact since
    # plan step ``credit_card:CC-5-1`` (rulings **R-BAL75**, **R-BAL76**), read
    # on this account by the fold (``money_moved._read._on_account``)
    # and the worked-out ledger (``ledger_lines.purchase_target``), whatever
    # account its parent row names.  (The stored ledger's anchor self-heal read
    # it off the legs posted on this account's linked row from
    # task#2613 until task#3133 deleted it.)
    # ``ON DELETE RESTRICT``, as ``transactions.account_id`` is: a record of
    # money that moved through an account does not vanish with
    # the account (ruling **R-CC32**), and this single-column key is the
    # ``account`` relationship's declared join path beside the composite owner
    # key above that holds the account to the row's owner.
    #
    # Through CC-5-1 it was the PARENT'S account by construction
    # (``fk_transaction_entries_parent_account``), a co-located key column
    # rather than a fact of its own; the reason it was STORED then still holds
    # now that it is one: clearing is a PER-ACCOUNT question, a checking
    # statement shows a transfer's outgoing leg and the savings statement the
    # incoming one, so "which statement showed this" is only checkable against
    # an account, and a cleared purchase is a cash posting on this account
    # (plan step X-f3b).
    account_id = db.Column(
        db.Integer, db.ForeignKey(
            "budget.accounts.id", name="fk_transaction_entries_account_id",
            ondelete="RESTRICT",
        ),
        nullable=False,
    )
    # WHO OWNS this movement: the parent row's owner, as a co-located key
    # column (plan step ``credit_card:CC-5-1``, ruling **R-BAL76**) -- or, for
    # a side-linked movement, which names no row, its TRANSFER's, by the chain
    # the side keys' comment states (plan step ``balance:X-bi-6-4d-2``).  Not a
    # copy some writer keeps in step -- ``fk_transaction_entries_owner_transaction``
    # refuses any value but the row's ``user_id`` and
    # ``fk_transaction_entries_owner_account`` refuses an account that owner
    # does not hold -- so the two writers of a movement (``entry_service.
    # create_entry`` and the status seam's ``_cover``) state it from the row
    # and cannot state it wrong.  No key of its own onto ``auth.users``: a
    # user delete is refused one table up by ``fk_transactions_user_id``
    # (order-independent, migration ``d4a92f6b13c8``), and this column names
    # a real user through the row's, which that key holds.  Stated explicitly
    # at construction rather than derived at flush, as ``account_id`` always
    # was: a line that cannot be silently wrong, only absent, and absent is a
    # NOT NULL violation.
    owner_id = db.Column(db.Integer, nullable=False)
    # NULL exactly on a transfer side's record, whose figure is its
    # transfer's (``ck_transaction_entries_side_record_states_no_figure``,
    # ruling **R-BAL366**); stated on every other movement.
    amount = db.Column(db.Numeric(12, 2), nullable=True)
    description = db.Column(db.String(200), nullable=False)
    purchased_on = db.Column(
        db.Date, nullable=False, server_default=db.text("CURRENT_DATE"),
    )
    # WHEN the money moved, HOW that day is known, and WHICH typed balance already had it:
    # one fact in three columns, on this table alone since step#6236 deleted the copy a
    # bill's row held of its payment's.
    #
    # ``settled_on`` is nullable BY DESIGN and the NULL is a fact rather than a
    # gap.  On a purchase it means the user has not seen it on a statement yet, so
    # the engine treats it as still outstanding; on a transfer's side, that nobody
    # gave the day it moved.  A transfer's ``purchased_on`` is the day it was paid,
    # or its bank's where that is earlier.  Filling it with a default would
    # be storing a guess where a read-time rule can at least be seen.
    settled_on = db.Column(db.Date)
    # ``ck_transaction_entries_settle_day_basis_pairing`` holds the two NULL-nesses equal
    # (plan step **X-az**, finding **N-332**).
    settled_day_basis_id = db.Column(
        db.Integer,
        db.ForeignKey(
            "ref.settled_day_bases.id",
            name="fk_transaction_entries_settled_day_basis_id",
            ondelete="RESTRICT",
        ),
    )
    # ``reconciled_by_id`` is the ``account_anchor_history`` row whose balance the user was
    # reading when they ticked this money off (ruling **R-FL**).  NULL is a FACT too: no
    # balance has been RECORDED as showing it, which is UNKNOWN and not "not cleared", and the
    # one clearing rule (``cash_ledger.StatementCoverage``) then answers from the date.
    # Nothing was backfilled into it: the date rule is a guess, and filling this from it would
    # launder that guess into an observation nobody made.  It does NOT replace ``settled_on``
    # beside it: that is WHEN the money moved, and a balance legitimately shows a line that
    # moved days earlier.  Its key is COMPOSITE over ``account_id``
    # (``fk_transaction_entries_reconciled_by``).
    reconciled_by_id = db.Column(db.Integer)
    # WHETHER THIS MOVEMENT IS ITS PARENT'S SETTLEMENT RECORD (plan step
    # **X-bi-3a**).  Server default false: every existing row is a purchase,
    # and a purchase door never states it -- only the status seam writes true.
    covers_settlement = db.Column(
        db.Boolean, nullable=False, default=False, server_default="false",
    )
    # WHO WROTE ``amount`` (plan step **X-bi-3a**, ruling **R-BAL39**).
    # NULL exactly where ``amount`` is -- a transfer side's record, whose
    # figure's source is its transfer's ``settled_figure_source_id``
    # (``ck_transaction_entries_side_record_names_no_figure_source``, ruling
    # **R-BAL366**).
    # RESTRICT rather than SET NULL: a vanishing catalogue row would leave a
    # figure with no source, which that CHECK exists to forbid.  No default,
    # server-side or ORM-side: the two writers of a movement (the purchase
    # doors and the status seam) each state it, and a default would answer for
    # a writer that forgot -- the stored guess ruling **R-IY** deletes.  No
    # index: nothing queries it, and ``user_id``'s comment on
    # :class:`~app.models.transaction.Transaction` states the predicate for the
    # first reader that does.  Resolved through
    # ``ref_cache.movement_figure_source_id``.
    figure_source_id = db.Column(
        db.Integer,
        db.ForeignKey(
            "ref.movement_figure_sources.id",
            name="fk_transaction_entries_figure_source_id",
            ondelete="RESTRICT",
        ),
        nullable=True,
    )
    # THE KEY OF THE FORM THAT RECORDED THIS ENTRY (step#1038, task#6169), made
    # when the form was drawn.  Without it a form sent twice and two forms
    # stating one amount on one day are the same request.  Nullable because
    # most entries come from no such form: a statement line's, a settlement
    # record, and every form that carries no key.
    form_key = db.Column(db.Uuid, nullable=True)
    # version_id + its version_id_col mapper config: from OptimisticLockMixin.

    # Relationships
    # ``foreign_keys`` on both, because each parent is reached by TWO declared
    # keys -- the single-column one and the composite that also holds the
    # owner (plan step ``credit_card:CC-5-1``) -- and SQLAlchemy cannot pick a
    # join path between them.  The single-column key is the declared path,
    # the choice ``Transaction.account`` makes over
    # ``fk_transactions_owner_account``: adding ``AND owner_id = ...`` to every
    # load would re-check in SQL what the database refused to store, while
    # making ``owner_id`` a column two relationships wanted to write on flush.
    transaction = db.relationship(
        "Transaction", foreign_keys=[transaction_id],
        back_populates="entries",
    )
    # The TRANSFER whose side this movement is the record of (plan step
    # ``balance:X-bi-6-4d-2``): one relationship per side link, joined on the
    # transfer's id alone.  The side key is composite -- the movement's
    # account is the endpoint -- but the join path is the id, the choice
    # ``transaction`` makes over ``fk_transaction_entries_owner_transaction``:
    # a join that also named the account would make ``account_id`` a column
    # this relationship wanted to write on flush, beside ``account``.
    expense_transfer = db.relationship(
        "Transfer",
        primaryjoin="TransactionEntry.expense_transfer_id == Transfer.id",
        foreign_keys=[expense_transfer_id],
        back_populates="expense_movements",
    )
    income_transfer = db.relationship(
        "Transfer",
        primaryjoin="TransactionEntry.income_transfer_id == Transfer.id",
        foreign_keys=[income_transfer_id],
        back_populates="income_movements",
    )
    # The account the money moved through, for a reader that wants the
    # ACCOUNT rather than its id.  Lazy (the default): ``lazy="joined"``
    # here chains ``Account``'s own joined tree onto every movement load
    # (measured at CC-5-1's review: the fold's movement query went from 11
    # joins to 17).  The entry list reads its name (plan step
    # ``credit_card:CC-5-2``), and
    # ``movement_account``, ``entry_service`` and ``transaction_service`` ask
    # whether it is a card.  A read is an identity-map hit on a page that holds
    # ``movement_account.owner_accounts``, every account of the owner's
    # (measured: a swipe on a card, archived or not, adds no statement to the
    # grid render), and otherwise one load each time nothing holds the account.
    account = db.relationship("Account", foreign_keys=[account_id])
    # The bank-line act naming this movement, as its member, or ``None``: at
    # most one (``uq_statement_match_members_entry``).  The member's own
    # ``entry`` reversed, joined on the same composite key so the account is
    # in the JOIN, and ``viewonly`` for that relationship's reason: the
    # match's writer states the member's columns.  Its reader is the undo of
    # a transfer the Transfer button made (``statement_match._made_transfers
    # ._other_side_act``, ruling#5259), which asks whether the transfer's
    # other side is still matched; the act's loader brings it with the act.
    match_member = db.relationship(
        "StatementMatchMember",
        primaryjoin=(
            "and_(TransactionEntry.id"
            " == foreign(StatementMatchMember.transaction_entry_id),"
            " TransactionEntry.account_id"
            " == foreign(StatementMatchMember.account_id))"
        ),
        uselist=False,
        viewonly=True,
    )
    user = db.relationship("User", lazy="joined")

    #: What a loaded record reads off the bank line matched to it.  The two acts that join and
    #: free a line expire these on each record they name (``money_writer._bank_line``).
    READS_OFF_ITS_LINE = (
        "_TransactionEntry__line_day", "_TransactionEntry__line_posted_first",
        "_TransactionEntry__line_spent_on", "_TransactionEntry__line_amount",
    )

    @classmethod
    def map_its_line(
        cls, *, day: ScalarSelect, posted_first: ScalarSelect, spent_on: ScalarSelect,
        amount: ScalarSelect,
    ) -> None:
        """Map what the bank line matched to a record says of it, read with the record.

        Called once, by :mod:`app.models._line_word`, which writes the SQL when every table
        it reads exists.  All are private to this class: a ``column_property`` takes an
        assignment in silence, and what reads them here refuses one.

        ``expire_on_flush=False``: a save of the row itself never changes what its line says.
        With the default, every record saved would be read again, one statement each.

        Args:
            day: The SQL of the day the line posted, the last of them where it has several.
            posted_first: The SQL of the day the first of them posted.
            spent_on: The SQL of the day they say the money was spent.
            amount: The SQL of what the line leaves for the record.
        """
        cls.__line_day = column_property(day, expire_on_flush=False)
        cls.__line_posted_first = column_property(posted_first, expire_on_flush=False)
        cls.__line_spent_on = column_property(spent_on, expire_on_flush=False)
        cls.__line_amount = column_property(amount, expire_on_flush=False)

    @hybrid_property
    def line_day(self) -> date | None:
        """Return the day the bank line matched to this record posted, or ``None``.

        **The bank's word, never stored on the record** (step#7250): worked out with the row by
        :mod:`app.models._line_word`.  ``None`` while no line is matched, and then
        :attr:`settled_on` is what is known of the day.  Asked through
        :func:`app.services.settle_day.recorded_settle_day`, which says which of the two
        answers.

        No setter: a match is made and undone in ``app.services.money_writer`` alone.
        """
        return self.__line_day

    @property
    def line_posted_first(self) -> date | None:
        """Return the day the first bank line matched to this record posted, or ``None``.

        :attr:`line_day` but for money the bank took in parts.  With :attr:`line_spent_on`,
        what is read beside :attr:`purchased_on` for the day a purchase was bought
        (``app.services.bank_line_days.bought_day``), and never stored.
        """
        return self.__line_posted_first

    @property
    def line_spent_on(self) -> date | None:
        """Return the day the bank lines matched to this record say it was spent, or ``None``.

        The day they posted where they state no other, and never after it.
        """
        return self.__line_spent_on

    @property
    def moved(self) -> Decimal | None:
        """Return how much this record moved, in its plan's direction.

        What the bank line matched to it leaves for it (step#7250,
        :mod:`app.models._line_word`), else :attr:`amount`, what was put down: no line is
        matched, or another record of the match takes the rest.  ``None`` on a transfer's side,
        whose transfer holds the amount
        (:attr:`~app.models.transfer.Transfer.settled_figure`).
        """
        return self.amount if self.__line_amount is None else self.__line_amount

    @validates("settled_on")
    def _refuse_a_settle_instant(self, _key, value):
        """Refuse a ``datetime`` for the day the money moved, on any path (finding **N-179**).

        On the COLUMN rather than only at the write door, so a constructor or a plain
        assignment meets it too.  A bulk ``query.update`` does not.

        Args:
            value: The day, or ``None``.

        Raises:
            TypeError: When *value* is a ``datetime``, which PostgreSQL would cut to its UTC
                day (:func:`~app.models.mixins.reject_settle_instant`).
        """
        return reject_settle_instant(value)

    @classmethod
    def listed_order(cls) -> tuple[InstrumentedAttribute, InstrumentedAttribute]:
        """Return the ``ORDER BY`` columns a row's own list of purchases loads in.

        By the day he gave each, then by id, the order they were entered.  The day alone
        leaves one day's purchases in whatever order the database reads them, which can
        change with no change to the data (step#2289); no two rows share an id.

        **Not the order a page lists them in**: a bank line can give a matched purchase an
        earlier day (step#7252), which no column holds, so
        ``app.services.money_moved.purchases_of`` puts them in order by the day shown.

        Returns:
            ``(TransactionEntry.purchased_on, TransactionEntry.id)``.
        """
        return (cls.purchased_on, cls.id)

    def __repr__(self):
        return f"<TransactionEntry '{self.description}' ${self.amount} ({self.id})>"
