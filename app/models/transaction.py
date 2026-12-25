"""
Shekel Budget App -- Transaction Model (budget schema)

Each row in the budget grid is a Transaction: an income or expense
assigned to a specific pay period and scenario, with estimated and
actual amounts plus a status workflow.
"""

from datetime import date

from sqlalchemy import and_
from sqlalchemy.ext.hybrid import hybrid_property
from sqlalchemy.orm import foreign

from app.extensions import db
from app import ref_cache
from app.enums import TxnTypeEnum
from app.models.amount_ownership import from_columns
from app.models._derived_flag import DerivedFlag
from app.models._transaction_table_args import transaction_table_args
from app.models.mixins import (
    OptimisticLockMixin,
    SettleDatedMixin,
    SoftDeleteOverridableMixin,
    TimestampMixin,
)
from app.models.pay_period import PayPeriod
from app.models.paycheck_leftover_choice import PaycheckLeftoverChoice
from app.models.transaction_entry import TransactionEntry
from app.utils.dates import days_paid_before_due


class Transaction(
    OptimisticLockMixin,
    SettleDatedMixin,
    SoftDeleteOverridableMixin,
    TimestampMixin,
    db.Model,
):
    """A single income or expense entry within a pay period.

    **A ROW HAS AN OWNER, AND IT IS A COLUMN** (plan step
    ``pay_calendar:C13-a``, ruling **R-PC32**).  ``user_id`` is who this row
    belongs to, and two COMPOSITE foreign keys hold it equal to BOTH of the
    row's parents at once -- ``fk_transactions_owner_account`` against
    ``budget.accounts (id, user_id)`` and ``fk_transactions_owner_period``
    against ``budget.pay_periods (id, user_id)``.  A row whose account and
    whose paycheck belong to different people is therefore UNCONSTRUCTIBLE
    rather than merely unwritten.

    **It is a CO-LOCATED KEY, which is the distinction CLAUDE.md rule 14 turns
    on.**  ``user_id`` IS functionally determined by ``pay_period_id`` once
    ``fk_transactions_owner_period`` exists, so this is a stored copy of a
    derivable value and the rule has to be answered rather than waved at.  What
    answers it is that the derivation and the copy CANNOT DISAGREE: the key is
    the reconciler, it runs on every write, and it lives in the database.  A
    stored copy the rule forbids is one whose source can move underneath it;
    this one's cannot, because moving it is the write the key refuses.

    **The maintenance contract does not vanish -- it MOVES.**  Nine writers in
    ``app/`` now state the owner, each reading it off a different object, so
    the honest claim is not "no writer keeps two homes in step" but "the
    readers stopped having to".  Before this column, nothing required a
    transaction's account and its paycheck to have the same owner, so every
    door that refuses a foreign row stated the relationship BY HAND: nineteen
    such comparisons in ``app/`` (finding **P75**), any one of which could
    forget.  Now a writer that gets it wrong is an ``IntegrityError`` at flush
    and no reader has to know -- which is rule 14's own stated preference, *an
    invariant that cannot be violated because there is nothing to violate is
    worth more than one a reconciler enforces.*

    Measured 2026-08-27 and re-measured 2026-09-02 before the constraint was
    written: **0 mismatched rows** of 1,028 on production and 1,057 on the dev
    clone.  *Unconstructible by every writer that reaches the table as the
    application*: ``SET session_replication_role = 'replica'`` suppresses
    referential triggers and a superuser can still force the row, which
    ``tests/test_scripts/test_integrity_check/test_the_referential_checks.py``
    does on purpose.

    **It is the OWNER, never the AUTHOR**, and the child table next door uses
    the same column name for the other fact:
    :attr:`app.models.transaction_entry.TransactionEntry.user_id` is *the user
    who created the entry (owner or companion)*.  A companion acting on this
    row does not become its owner, so when a door asks
    ``txn.user_id == current_user.id`` it gets *is this the owner*, which is
    what ``routes/entries.py`` asks.

    **The doors read this column since plan step ``pay_calendar:C13-b``**,
    which retired the NINETEEN hand-written ownership comparisons finding
    **P75** counted: ELEVEN walked ``X.pay_period.user_id`` and became one
    equality here, and the EIGHT that refetched a SUBMITTED period id went to
    the owner's derived calendar instead -- this key answers what may be
    STORED, and a submitted id is a question about INPUT (developer 2026-09-03).

    **A transaction carries TWO clocks, and the second one is not decoration.**
    ``pay_period_id`` (with ``due_date``) is the BUDGET clock -- which column
    the user planned this in -- and :attr:`settled_on` is the CASH clock, the
    civil day the money actually moved.  They are the same period for most rows
    and different for 21 of the 156 settled rows on the 2026-08-03 production
    clone, and that difference IS the grid's timing row: a row settled outside
    its own pay period moves the balance in one column while its income /
    expense subtotal sits in another.  The same split is stated on
    ``TransactionEntry`` (``purchased_on`` beside its own ``settled_on``), on
    ``money_moved.Share``, and on a loan payment (``due_date`` beside
    its pay period).

    **``settled_on`` REPLACED a ``paid_at`` instant at plan step X-f1** (ruling
    R-EC, migration ``a3f7c8e21b64``).  That column stored ``db.func.now()`` at
    the moment the user clicked, and eleven read sites across eight modules
    converted it to a display-timezone civil day to get the fact they wanted --
    while nothing read the instant itself and nothing ordered two of them.  On
    real data 65.2% of settled Checking rows shared a click-minute with another
    row, so its precision described a bookkeeping session rather than money.
    Storing the day directly leaves one clock, converted once at the write door.

    **A row carries THREE facts about money, and they have three different
    lifetimes** (plan step **X-au-c3**).  No column belongs to two of them, and
    one of the three is not a column of this table at all:

    ====================  ========================  =========================
    the PLAN              WHAT MOVED                the ASSERTION
    ====================  ========================  =========================
    ``estimated_amount``  ``transaction_entries``   ``settled_on``
    ``amount_source_id``  (the row's ENTRIES)       ``settled_day_basis_id``
                                                    ``reconciled_by_id``
    ====================  ========================  =========================

    * the **PLAN** is what the row is forecast to cost.  It exists from creation
      and no settle path writes it;
    * **WHAT MOVED** is what the bank actually took, and who said so.  It is
      the row's family of movements on ``budget.transaction_entries`` and
      nothing of this table (plan step ``balance:X-bi-4b-2``, rulings
      **R-BAL80**, **R-BAL82**): a person's purchases, and since plan step
      X-bi-3a the settle's own COVERING MOVEMENT (ruling **R-BAL39**) -- the
      payment row that records a bill's, a paycheck's or a transfer leg's
      money the way a purchase records an envelope's, carrying the figure
      and ``figure_source_id``, who wrote it.  A settled row is worth the
      sum of its entries (``row_valuation.settled_figure``); a settled row
      with none is the ``$0.00`` record.  This table carried a second copy,
      ``settled_amount`` / ``settled_basis_id``, from X-au-c3 until
      migration ``45f10b870c8b`` deleted it: the same fact in two homes is
      two sources (rule 14);
    * the **ASSERTION** is "this money moved, on this day, that is what kind of
      day it is, and that statement showed it".  A revert withdraws all of it.
      ``settled_day_basis_id`` joined it at plan step **X-az**: the day and the
      KIND of day are one fact, so they share the assertion's lifetime and are
      released together (finding **N-332**).

    **A revert releases the ASSERTION and keeps WHAT MOVED**, and that asymmetry
    is the model's centre.  A first version of this step made all three one
    "settlement record" under a CHECK pairing the day with the basis, so
    withdrawing the assertion destroyed the figure -- and the full-edit popover
    TELLS the user to revert in order to edit, so the app's own instruction
    deleted a number they had read off a statement.  Splitting the lifetimes
    removes the constraint, the release and the data loss at once, and it is how
    every reconciliation system this was checked against behaves: un-clearing a
    transaction never touches its amount (developer, 2026-08-17).

    **What a CHECK cannot express is the tie to the STATUS**: that predicate is
    ``ref.statuses.is_settled`` and a constraint cannot join, while hardcoding
    the settled ids would be a magic number that breaks when a status is added
    or removed.  So ``status_seam.apply_status_change`` remains the ONE door that
    writes ``status_id``, and it writes the assertion and what moved in the same
    call.  The reading half is ``row_valuation.settled_figure``, which asks the
    STATUS -- not the columns -- whether this row is worth what it recorded or
    what it plans; a settled row that records nothing must FAIL LOUD there rather
    than fall back, because dropping such a row from a fold is silent money loss.

    **``settled_on`` has no bounds, and that is deliberate.**  A settle
    legitimately falls outside its budget period on EITHER side (measured on the
    2026-08-03 production clone: 11 of 156 settled rows before their period's
    start, 10 after its end), so neither bound exists; a "not in
    the future" rule is not expressible in a CHECK (it is not immutable) and
    lives at the write door instead, exactly as ruling R-M's purchase-date guard
    does for an entry.

    Optimistic locking: ``version_id`` is the SQLAlchemy
    ``version_id_col`` for the row.  Every ORM-emitted UPDATE or
    DELETE is automatically narrowed to ``WHERE id = ? AND
    version_id = ?`` and the stored value is incremented in the same
    statement.  Two concurrent requests that both load the row at
    version N race for the bump; the loser's WHERE matches zero
    rows, SQLAlchemy raises :class:`sqlalchemy.orm.exc.StaleDataError`,
    and the calling route returns 409 (HTMX endpoints) or
    flash + redirect (non-HTMX form posts).  See commit C-18 of the
    2026-04-15 security remediation plan.
    """

    __tablename__ = "transactions"
    # **MOVED WHOLE to :mod:`app.models._transaction_table_args`** (developer
    # 2026-09-06, under ruling **balance:R-IR** -- the ceiling stays and the
    # session that breaks a module is the one that splits it).  This module
    # stood at 997 of pylint's 1000-line ceiling, so the next constraint the
    # balance arc adds had nowhere to go.  The value is UNCHANGED, and the
    # evidence is an AST comparison rather than a count: all 25 members are
    # identical in kind, in order and in every keyword argument.  The argument
    # for each index and constraint travelled with it.
    __table_args__ = transaction_table_args

    id = db.Column(db.Integer, primary_key=True)
    # WHO THIS ROW BELONGS TO (plan step ``pay_calendar:C13-a``, ruling
    # **R-PC32**).  Held equal to BOTH parents' owner by the two composite keys
    # in :mod:`app.models._transaction_table_args`; see the class docstring for
    # why that is a co-located key and not the cached copy rule 14 forbids.
    #
    # **It does NOT use :class:`~app.models.mixins.UserScopedMixin`, and the
    # difference is the ``ondelete``** -- the mixin's is ``CASCADE`` and this
    # one is ``RESTRICT`` (developer, 2026-09-02, on the measurement below).
    # That is the same kind of documented exclusion the mixin already carries
    # for the ``ref.*`` per-user override rows, and the reason is R-PC41's, one
    # table over: deleting a user has no live source in ``app/``, so the only
    # ways to reach it are a bug, a hand-run statement, or a future door whose
    # author has not thought about it -- and each of those wants a loud
    # refusal, not a silent wipe.
    #
    # **The mixin's CASCADE was the only candidate shape that CHANGED what a
    # user delete does**, and it changed it into one statement that empties the
    # database.  Migration ``d4a92f6b13c8``'s docstring carries the driven
    # table for all four shapes; it is stated once, there, where the decision
    # was taken.
    #
    # This key is not redundant with the composites, and its second reason is
    # the stronger one.  Without it, ``user_id``'s guarantee of naming a real
    # user is transitive through ``fk_transactions_owner_account`` and leaves
    # with that key.  And it is what makes the refusal ORDER-INDEPENDENT: the
    # composites-only shape refuses only while ``accounts_user_id_fkey``'s
    # referential trigger holds a lower OID than ``pay_periods_user_id_fkey``'s,
    # so re-creating the accounts key -- which any future migration touching it
    # does -- makes the same delete SUCCEED and take everything.
    #
    # **No index over ``user_id`` alone.**  A referencing-side index is what
    # makes a parent's delete check cheap, and every key reading this column
    # leads with one already indexed: ``idx_transactions_account`` serves
    # ``fk_transactions_owner_account``, ``idx_transactions_period_scenario``
    # serves ``fk_transactions_owner_period``.  What is left is this key's own
    # check on a user delete, which is refused rather than performed.
    # ``budget.transaction_entries`` and ``budget.statement_matches`` carry the
    # same column with no index of its own.  *The QUERY half was left for
    # ``C13-b`` to re-decide with its reads in hand; it did, and the answer is
    # STILL NO INDEX* (2026-09-03) -- all nineteen reads it moved are ATTRIBUTE
    # reads on a row already loaded by primary key, and it added no
    # ``WHERE transactions.user_id = ...`` anywhere for an index to serve.  The
    # predicate for the next reader: a query in ``app/`` whose WHERE names it.
    user_id = db.Column(
        db.Integer,
        db.ForeignKey(
            "auth.users.id",
            name="fk_transactions_user_id",
            ondelete="RESTRICT",
        ),
        nullable=False,
    )
    account_id = db.Column(
        db.Integer, db.ForeignKey("budget.accounts.id", ondelete="RESTRICT"),
        nullable=False,
    )
    # THE ROW'S DEFINITION, and NOT NULL since step#1034 (ruling **R-BAL20**,
    # ruling#489: every plan item has exactly one definition).  From plan step
    # ``balance:X-bi-7d-2`` every row named exactly one of two links, this one
    # or a CC Payback's ``credit_payback_for_id``, under
    # ``ck_transactions_one_pricing_link`` (``= 1``; a third, the transfer a
    # shadow named, went at plan step ``balance:X-bi-6-5``).  The paybacks went
    # at step#1034 (``3dc073ccf390``), so its migration ``b7bf7238c785`` made
    # the rule this column's own NOT NULL and dropped the CHECK and the other
    # link.  ``ON DELETE RESTRICT`` since X-bi-7d-2: a key that nulled the link
    # would ask for a row the NOT NULL refuses.  A definition with rows is not
    # deletable under it -- through the ORM the flush nulls the rows' links
    # ahead of the parent delete and the NOT NULL refuses that statement; a raw
    # ``DELETE`` meets this key -- so ``definition_delete`` removes the rows
    # first.  Named ``fk_transactions_template_id`` at the re-create (the key
    # carried Postgres' default ``transactions_template_id_fkey`` until then).
    template_id = db.Column(
        db.Integer,
        db.ForeignKey(
            "budget.transaction_templates.id",
            name="fk_transactions_template_id",
            ondelete="RESTRICT",
        ),
        nullable=False,
    )
    pay_period_id = db.Column(
        db.Integer,
        db.ForeignKey("budget.pay_periods.id", ondelete="CASCADE"),
        nullable=False,
    )
    scenario_id = db.Column(
        db.Integer,
        db.ForeignKey("budget.scenarios.id", ondelete="CASCADE"),
        nullable=False,
    )
    status_id = db.Column(
        db.Integer, db.ForeignKey("ref.statuses.id", ondelete="RESTRICT"),
        nullable=False,
    )
    name = db.Column(db.String(200), nullable=False)
    category_id = db.Column(
        db.Integer, db.ForeignKey("budget.categories.id", ondelete="SET NULL"),
    )
    transaction_type_id = db.Column(
        db.Integer, db.ForeignKey("ref.transaction_types.id", ondelete="RESTRICT"),
        nullable=False,
    )
    # The row's OWN amount, and NULLABLE since plan step X-au-c1: a row whose
    # amount is DERIVED does not store one at all (ruling **R-FI**).  NULL here
    # means "ask the amount model" (``cash_ledger.amounts_by_key``).  No production row
    # was NULL at that step.  The cutovers emptied it: plan step X-au-g-2c-2
    # for every transfer shadow (migration ``c9a4e7b21d58``), whose rows plan
    # step ``balance:X-bi-6-4d-2`` later deleted; X-au-d for every paycheck its
    # owner had not overridden, settled ones included (``d7b2e6c1a483``);
    # X-au-e for every other row of a definition its owner had not overridden
    # (``c8f3a5d2e714``); and ``balance:X-bi-7d-2`` for every bare one-off it
    # minted a definition for, and the detached one-offs it re-attached
    # (``596408fab6f1``, ruling **R-BAL37**).
    #
    # **PRIVATE since plan step X-au-k**, with the SQL name unchanged: the pair
    # this column belongs to is mapped as ONE attribute
    # (:attr:`amount_ownership`), and a column that stayed publicly assignable
    # would be the half-write that attribute exists to make unsayable.  Read it
    # through :attr:`estimated_amount`, which is a read-only projection and
    # still a query expression.
    #
    # **The name is DOUBLE-underscored, and that is the seal rather than a
    # style**: Python mangles it to ``_Transaction__estimated_amount``, so the single-underscore
    # spelling a reader would guess -- ``row._estimated_amount`` -- binds a plain
    # instance attribute that reaches no column at all.  A write that misses
    # the seam is then a no-op the next read exposes, instead of the
    # half-written pair this step exists to make unrepresentable.
    __estimated_amount = db.Column("estimated_amount", db.Numeric(12, 2))
    # WHICH RELATION prices this row, or NULL when the row owns its own figure
    # (ruling **R-FI**, plan step X-au-c1).  RESTRICT rather than SET NULL: a
    # ``ref.amount_sources`` row disappearing under a derived transaction would
    # silently convert it into a row claiming to own an amount it does not have,
    # which is the state ``ck_transactions_amount_ownership`` exists to forbid --
    # so the ref DELETE is refused instead.  Resolved through
    # ``ref_cache.amount_source_id``; the OWN state is a NULL test on this column
    # and needs no cache read.
    #
    # **PRIVATE since plan step X-au-k**, for the reason its partner states,
    # and double-underscored for the same seal.
    __amount_source_id = db.Column(
        "amount_source_id",
        db.Integer,
        db.ForeignKey(
            "ref.amount_sources.id",
            name="fk_transactions_amount_source_id",
            ondelete="RESTRICT",
        ),
    )
    # THE PAIR ABOVE, AS ONE ATTRIBUTE (plan step **X-au-k**).  Assigning it is
    # the only way to move this row between R-FI's two states, so "the one
    # writer of a row's amount-ownership pair" is a property of the mapping
    # rather than a census of call sites -- which is what it was, and what had
    # to be re-run every time a cutover grew the derived population.  The two
    # sites that made the census unmaintainable are splats over a VARIABLE
    # field name (``recurrence_engine/_maintain.py``,
    # ``routes/transactions/mutations.py``): no grep and no AST pass can see
    # them, and neither can reach this attribute by accident.
    #
    # ``ck_transactions_amount_ownership`` STAYS, and the two refuse different
    # things: :class:`~app.models.amount_ownership.AmountOwnership` refuses a
    # figure BESIDE a relation, and the CHECK refuses NEITHER -- the state a
    # row still being built passes through in memory.  The CHECK is also the
    # backstop against a writer that is not this application at all: a
    # migration, a ``psql`` session, a trigger.
    # ``from_columns`` rather than the class itself: it answers ``None`` for a
    # row that has stated no ownership, which keeps that state out of the
    # value object and lets the type be TOTAL over ruling R-FI's two.
    amount_ownership = db.composite(
        from_columns, __estimated_amount, __amount_source_id,
    )
    # **A ROW CARRIES NO FLAG** (plan step ``balance:X-bi-7d-2``, ruling
    # **R-BAL20**).  ``is_envelope`` and ``companion_visible`` were cells here
    # from 2026-06-03 (``aeb04f13caff``) until the cutover dropped them
    # (``596408fab6f1``): constitutive on a bare row, dead on a generated one,
    # sealed at X-bi-1 / X-bi-1b so the dead half could not be read.  Every
    # plan row now names a definition, and the definition states both
    # (:attr:`~app.models.transaction_template.TransactionTemplate.leftover_setting`
    # and ``companion_visible``); :attr:`tracks_purchases` and
    # :attr:`visible_to_companion` read them there.
    # is_override and is_deleted are provided by SoftDeleteOverridableMixin.
    notes = db.Column(db.Text)
    # EVERY ROW IS DATED, NOT NULL since step#1034.  A row of a definition
    # always carried this date (plan step **X-bv-2**, rulings **R-BAL6** and
    # **R-BAL17**, finding **BAL-463**), because amount rule 3 prices it from
    # its definition's series as of THIS day, ruling **D5** forbids the pay
    # period's bounds in its place, and an undated one cannot be priced at all.
    # ``ck_transactions_template_row_needs_due_date`` held that while a row
    # could name no definition; every row names one now (:attr:`template_id`),
    # so migration ``b7bf7238c785`` made it this NOT NULL and dropped the CHECK.
    # A one-off's row is due on its paycheck's start unless the owner states a
    # day (ruling **R-BAL22**; the cutover at ``X-bi-7d-2`` dated every bare
    # row so), or on a card today once that paycheck has started
    # (**ruling#2965**, ``one_off.due_date_for``).
    due_date = db.Column(db.Date, nullable=False)
    # WHICH OCCURRENCE this row is: a GENERATED row's is the date the
    # template's cadence named when the recurrence engine wrote it (plan step
    # **R17**, the first leaf of **R5**); a one-off's is its due date (ruling
    # **R-BAL25**).  Since step#5216 it is a row's identity only while it holds no
    # place in a schedule's line (``place_in_line``, ruling#5682): a placed row's is
    # its DATE, which a change of its schedule's dates moves.  Either way it
    # sits here beside ``template_id`` / ``pay_period_id`` / ``scenario_id``
    # (what the row IS) and deliberately NOT in
    # ``recurrence_engine._amounts.DerivedRowFields`` (what the definition
    # DERIVES for a period).  A maintain pass rewrites it for one reason alone:
    # the row's place in its line has a new date, today or later (ruling#5204,
    # ``app/services/_line_dates.py``).
    #
    # **It is what makes a MOVED row durable**, which is finding **D57**.  The
    # generate pass used to ask "does this PAY PERIOD hold a row", so a row the
    # owner moved to a neighbouring paycheck emptied the period its occurrence
    # named and the next whole-schedule pass wrote a second one -- measured on
    # a production clone 2026-08-27 at **8 rows / $1,482.93 from ONE pass**,
    # seven of them already Paid.  ``pay_period_id`` is the FUNDING and the
    # owner may move it; this column is the cadence, and besides that pass only
    # re-placing a one-off's date rewrites it (``one_off.state_due_date``, and
    # carry-forward's ``re_placed`` pass, which states the same rule in
    # SQL).
    #
    # **NULL means the row answers no occurrence**, and that is a real state
    # rather than a gap -- so this is nullable where plan step R5's
    # specification said ``NOT NULL``.  One live writer creates a
    # template-linked row that answers no occurrence: ``carry_forward_service``
    # rolls an unspent envelope into a fresh ``is_override`` row where the
    # next paycheck holds none to take it.  The one-time transfer's producer
    # (``one_time_transfer.place_one_time_transfer``), named here as a
    # second, writes a TRANSFER and no row of this table, and that transfer
    # records its due date as the occurrence it answers (ruling **R-BAL94**,
    # :attr:`app.models.transfer.Transfer.occurs_on`); a one-off's row does
    # the same (ruling **R-BAL25**).  **The envelope row is DATED
    # since 2026-09-06** (``_execute._leftover_due_date``) and this column is
    # still NULL: a row priced by its definition resolves on its own due date,
    # but no occurrence names it.  On a production clone the backfill
    # considered 736 of 788 template-linked rows -- the rest sit on archived
    # templates it does not walk -- stamped 726 and left 10 NULL.
    #
    # **A NULL row answers no occurrence, so it claims its whole PAY
    # PERIOD instead** -- the pre-R17 rule, which is the only claim that
    # can be made about a row no cadence names.  It does NOT claim
    # nothing: ``_occurrence_claims.OccurrenceClaims`` carries the
    # measurement, and letting such a row block nothing writes 52 rows /
    # $26,000 where the correct answer is 11 / $5,500, at the unarchive
    # door on the developer's own data.
    occurs_on = db.Column(db.Date, nullable=True)
    # WHICH PLACE IN ITS SCHEDULE'S LINE this row answers (step#5216,
    # ruling#5682): the 1st, 2nd, 3rd... occurrence of its definition's
    # schedule, numbered as the walk numbers it
    # (``recurrence._occurrence._numbered``, from the rule's
    # ``starts_at_place``).  A change of when the bills fall due re-dates the
    # line, so the date an occurrence falls due on can move while its place
    # does not, and what the owner did to it (paid it, deleted it, gave it its
    # own price) stays with it.  It is the unique key of a row that has one
    # (``idx_transactions_template_scenario_place``).
    #
    # **NULL where the row answers no place**, which ``occurs_on`` alone
    # decided when the migration gave each existing row its place
    # (``6b51949c2c1b``, whose docstring lists every kind): an undated row,
    # every row of a definition with no schedule (a one-off, whose identity is
    # its date, ruling **R-BAL25**), and a dated row OFF its definition's
    # schedule.  **That last NULL is the stored fact**, and no later save works it
    # out again from the row's date: which row answers each date is settled once,
    # when a line begins (:mod:`app.services.line_start`, task#6406).
    place_in_line = db.Column(db.Integer, nullable=True)
    # WHICH OF ITS DEFINITION'S PRICE SERIES prices this row
    # (``TemplateAmountVersion.series_number``, whose module says why there can be
    # several; step#5216's task#6205).  A row keeps the number it was written with, so a
    # bill left due by an old schedule goes on reading that schedule's price; one a new
    # schedule's line takes in is the one exception
    # (``line_start.begin_the_line``).  It is part of what the row IS,
    # so ``recurrence_engine._amounts.DerivedRowFields`` leaves it out: a maintain pass
    # writes those onto every row it keeps, an old schedule's included.
    #
    # NOT NULL because every row names a definition (:attr:`template_id`), and with no
    # default, so a writer that forgets it is refused at the flush.
    series_number = db.Column(db.Integer, nullable=False)
    # The day a REPEATING row came onto the card it is on (**ruling#4836**).  A card
    # counts a row from its date, so such a row is due the later of this day and the one
    # its rule gives it (``recurrence.day_on_a_card``), and each regeneration works that
    # date out again from here.  The recurrence engine writes it
    # (``card_row_dates.RowDating``, which says which day it is).
    #
    # NULL where no card counts the row from a date its rule gives it: off a card, on an
    # envelope, and on a row no rule dates (a one-off, whose date is its owner's).
    on_card_from = db.Column(db.Date, nullable=True)
    # The day the row's repeat gave it on the date it ANSWERS (**ruling#5109**): written
    # with the row, and written again only where its schedule moves it to another date
    # (``put_on``, ruling#5682, task#6412).  Nothing else changes it: not a move by hand, not
    # an edit that leaves it on its date, not a card moving ``due_date`` later.  It says
    # which paycheck its repeat funded the row from, the one holding this day
    # (``recurrence._row_day.date_row`` answers the occurrence inside its paycheck, or that
    # paycheck's payday).  An edit overwrites the repeat that placed the row, so no later
    # read of the repeat can answer that, and an edit must not delete a bill left over from
    # an ended paycheck (**ruling#4960**): its pass asks this
    # (``GenerationSchedule.is_left_over``).
    #
    # A DATE, not a ``pay_periods.id``: a schedule change deletes and re-creates paychecks.
    # NULL on a row no repeat wrote (a one-off, an envelope's rolled-on remainder), whose
    # own ``due_date`` stands for it until a schedule's line takes the row in or a repeat's
    # pass keeps it, and saves it here (``ck_transactions_place_has_a_first_day``).
    first_due_on = db.Column(db.Date, nullable=True)
    # settled_on, settled_day_basis_id and reconciled_by_id are provided by
    # SettleDatedMixin -- the three columns that ARE this row's ASSERTION, and
    # its ``settled_on`` validator refuses a ``datetime`` on every write path
    # (finding **N-179**).  What is specific to THIS table is stated here:
    #
    # ``settled_on`` is the CASH clock, and its NULL is the invariant rather
    # than a gap: a transaction carries a settle day if and only if it is in a
    # settled status (Paid or Received).  Both halves are written by
    # ONE statement -- ``status_seam.apply_status_change``, the single door that
    # assigns ``status_id`` -- so they cannot diverge.  See the class docstring
    # for why that half is not a CHECK constraint and why the day has no bounds.
    #
    # ``settled_day_basis_id`` says WHICH KIND of day it is, and
    # ``ck_transactions_settle_day_basis_pairing``, in
    # :mod:`app.models._transaction_table_args`, welds the two NULL-nesses
    # (plan step **X-az**, finding **N-332**).
    #
    # ``reconciled_by_id`` names WHICH statement showed this line -- the
    # ``account_anchor_history`` row whose balance the user (or, from plan step
    # X-f6a, the bank's own export) was reading when they confirmed the money
    # had moved.  Ruling **R-FL**.  Nullable, and the NULL is a FACT rather than
    # a gap: it means no statement has been RECORDED as showing this line.  It
    # is not "not cleared" -- the three-state model the developer ruled on
    # 2026-08-14 calls it UNKNOWN, and the ONE clearing rule
    # (``cash_ledger.StatementCoverage``) answers an UNKNOWN line from the date
    # rule this column exists to retire.  What turns UNKNOWN into NOT CLEARED is
    # the statement itself being recorded as walked line by line, which is plan
    # step X-f3a-2's fact and not this column's.
    #
    # **Nothing was backfilled into it and that is deliberate.**  The date rule
    # is a guess -- of 110 movements matched to the developer's bank lines only
    # 33 carry the day the bank posted them -- so backfilling this column from
    # it would launder that guess into an observation nobody made, and no later
    # reader could tell the two apart.  History is filled from the BANK at plan
    # step X-f6a.  Its foreign key is COMPOSITE over ``account_id``; see
    # ``fk_transactions_reconciled_by``, in
    # :mod:`app.models._transaction_table_args`, for why a single-column one
    # cannot express the rule.
    # version_id + its version_id_col mapper config: from OptimisticLockMixin.

    # WHERE THIS ROW'S UNSPENT BUDGET WENT (task#3985 under plan step
    # ``balance:X-ax``, ruling#3973): the row a carry-forward rolled it
    # into, set on the SOURCE.  The link is the carry's only stored fact.  The
    # amount it carries is derived from this row each time it is read, so a
    # purchase added, removed or re-costed here later moves the target's figure
    # with nothing to keep in step (rule 14).  One column, so a source rolls into
    # at most one row; a row may receive several.
    #
    # Nullable, and the NULL is a fact rather than a gap: nothing of this row's
    # was carried.  It has the settle assertion's lifetime, since a carry is the
    # settle's own act (``ck_transactions_carry_needs_settle_day``), and it ends
    # with the row (``ck_transactions_carry_not_from_a_deleted_row``).  Its target
    # is a row of the same owner, definition and scenario, by
    # ``fk_transactions_rolled_into``, a composite key in
    # :mod:`app.models._transaction_table_args`.
    #
    # **No single-column key beside it**, unlike ``account_id`` and
    # ``pay_period_id``.  The composite always binds whenever the link is set:
    # ``user_id``, ``template_id`` and ``scenario_id`` are NOT NULL, so ``MATCH
    # SIMPLE`` never skips it (``ck_transactions_carry_names_a_definition``
    # refused a link on a row with no ``template_id`` until step#1034 made the
    # column NOT NULL).  So it alone proves the target exists, and a second key
    # over the same column would be a second home for that fact.
    rolled_into_id = db.Column(db.Integer)

    # Relationships
    # ``foreign_keys`` on both, because each parent is now reached by TWO
    # declared keys -- the single-column one and the composite that also holds
    # the owner (plan step ``pay_calendar:C13-a``).  Without it SQLAlchemy
    # cannot choose a join path and raises ``AmbiguousForeignKeysError`` at
    # mapper configuration.  The SINGLE-column key is the declared path, which
    # is the same choice ``TransactionEntry.transaction`` makes over
    # ``fk_transaction_entries_owner_transaction``: the join loads a parent, and
    # adding ``AND parent.user_id = t.user_id`` to every load would re-check in
    # SQL what the database has already refused to store -- while making
    # ``user_id`` a column TWO relationships wanted to write on flush.
    #
    # **A JOIN between these tables now needs its onclause named**, and the
    # relationship attribute is how: ``query(Transaction).join(PayPeriod)``
    # raises ``AmbiguousForeignKeysError`` where
    # ``.join(Transaction.pay_period)`` does not, because a relationship
    # carries the ``foreign_keys`` above and a bare entity has nothing to
    # choose with.  Every join in ``app/`` already names one or goes through a
    # relationship; two in ``tests/`` did not and were corrected with this step.
    account = db.relationship(
        "Account", foreign_keys=[account_id], lazy="joined",
    )
    template = db.relationship("TransactionTemplate", back_populates="transactions")
    pay_period = db.relationship(
        "PayPeriod", foreign_keys=[pay_period_id], back_populates="transactions",
    )
    scenario = db.relationship("Scenario")
    status = db.relationship("Status", lazy="joined")
    category = db.relationship("Category", lazy="joined")
    transaction_type = db.relationship("TransactionType", lazy="joined")
    # The row this one's carry rolled into (:attr:`rolled_into_id`).  The join
    # is the composite key's ``rolled_into_id = id`` element alone: ``user_id``,
    # ``template_id`` and ``scenario_id`` are columns the row owns, so naming
    # them as this relationship's foreign columns would have it write them on
    # flush, and the key already refuses a disagreement.
    # Being mapped is also what orders a flush that writes a new target and its
    # source's link together: the target's INSERT goes first.
    rolled_into = db.relationship(
        "Transaction", remote_side="Transaction.id", foreign_keys=[rolled_into_id],
        back_populates="carried_from",
    )
    # The rows whose carries rolled into THIS one: the reverse of
    # :attr:`rolled_into`, and an input of this row's price like its
    # definition and its price history (ruling#4052): the amount model
    # adds each source's unspent budget to the row's own amount
    # (``cash_ledger.amounts_by_key``), whose declared graph
    # (``cash_ledger._input_graph``) loads it with the row's other pricing
    # inputs.  Paired with :attr:`rolled_into`, so a link set in
    # memory is on its target's collection at once, with no flush and no
    # re-read.  No soft-deleted source is in it: the delete clears the link.
    #
    # ``passive_deletes="all"``: deleting a target through the ORM neither
    # loads this collection nor nulls its sources' links, so a hard delete of a
    # row a carry names reaches the database's RESTRICT
    # (``fk_transactions_rolled_into``), behind the doors that release them
    # first (``carry_link.release_carries_into``).  Without it the ORM would
    # set each source's link to NULL and the carried money would vanish without
    # a word, which is why this reverse side was left unmapped until the ruling.
    carried_from = db.relationship(
        "Transaction", foreign_keys=[rolled_into_id],
        back_populates="rolled_into", passive_deletes="all",
    )
    # The choice STORED for this row's item in this row's paycheck, or ``None``
    # (step#6530); ``leftover_choice_in_force`` says whether it counts.  Joined on
    # the three facts the choice is keyed by, not on this row: two rows of one item
    # in one paycheck read the one choice.  Read-only, so no write of a row touches
    # it: ``paycheck_leftover_service`` is its one writer.
    leftover_choice = db.relationship(
        PaycheckLeftoverChoice,
        primaryjoin=lambda: and_(
            Transaction.template_id
            == foreign(PaycheckLeftoverChoice.transaction_template_id),
            Transaction.scenario_id == foreign(PaycheckLeftoverChoice.scenario_id),
            Transaction.pay_period_id
            == foreign(PaycheckLeftoverChoice.pay_period_id),
        ),
        uselist=False, viewonly=True,
    )
    # **A ROW'S DELETE NEVER TAKES ITS MOVEMENTS, at this layer or the
    # database's** (plan step ``credit_card:CC-5-4a-4``, rulings **R-CC54**
    # and **R-CC64**).  A payment or a purchase is money that moved, and a
    # row holding one is history: the ONE act that takes a movement off the
    # books (:mod:`app.services.movement_removal`) deletes each movement
    # itself, and nothing else may.  So this relationship carries no
    # ``delete`` cascade and no ``delete-orphan``, and ``passive_deletes="all"``
    # tells the unit of work to leave the children to the database, whose
    # ``transaction_id`` keys are ``NO ACTION``: deleting a row object still
    # holding a movement is REFUSED at flush rather than silently emitting the
    # movement's ``DELETE`` first, which is what ``cascade="all,
    # delete-orphan"`` did until this step -- a second copy of the database's
    # own cascade one tier up, so flipping the key alone would have protected
    # only the bulk statements (measured on SQLAlchemy 2.0.54: with this shape
    # the parent's ``DELETE`` meets the key; ``passive_deletes="all"`` cannot
    # sit beside either delete cascade).  ``refresh-expire`` and ``expunge``
    # are kept from ``all``: they move session state, never a row.
    entries = db.relationship(
        "TransactionEntry", back_populates="transaction",
        foreign_keys="TransactionEntry.transaction_id",
        lazy="select",
        cascade="save-update, merge, refresh-expire, expunge",
        passive_deletes="all",
        order_by=TransactionEntry.listed_order,
    )

    @DerivedFlag
    def purchases(self):
        """Return the row's PURCHASES: its entries less the seam's covering mark.

        **The ONE reading of "what did a person record against this row"**
        (plan step ``balance:X-bi-3e-2``, ruling **R-BAL68**).  ``entries``
        is the row's whole FAMILY of movements, and since plan step
        ``X-bi-3a`` a settle writes one of them itself -- the covering
        movement, the payment row that records a bill's, a paycheck's, a
        transfer leg's or an empty envelope's money the way a purchase
        records an envelope's (``status_seam._covering``).  A settled row's
        ``entries`` hold that movement, so every reader that means the
        purchases -- the fold's reservation, the reconcile panel's offer,
        carry-forward's leftover, the grid's sums and the settle's own
        booking -- reads THIS and never the family.  Live before ``X-bi-3e-2``
        on 8 settled production envelopes whose purchase list showed the
        movement as a purchase.  (Until step#6229 a row set back to Projected
        held one too, un-dated; an undo removes it now.)

        A derivation over the loaded collection, never a second relationship
        on the same foreign key (a second write-capable path to one table was
        rejected in the loop) -- so it costs no query where ``entries`` is
        loaded, and ``status_seam.covering_clause()`` is its query-side twin
        for a reader that filters in SQL.  A :class:`DerivedFlag` so the
        class-level name refuses to key a query rather than silently
        matching nothing.  Order is ``entries``' own
        (``TransactionEntry.listed_order``).

        Returns:
            The purchases as a list, in ``entries`` order; empty when none.
        """
        return [entry for entry in self.entries if not entry.covers_settlement]

    @DerivedFlag
    def covering_movements(self):
        """Return the row's covering movements: the seam's, not a person's.

        :attr:`purchases`' complement, by the mark the seam leaves
        (``transaction_entries.covers_settlement``); at most one, by the
        partial unique index ``uq_transaction_entries_one_settlement_record``,
        and a list rather than an optional so a caller that walks the family
        needs no branch.  It lived in ``status_seam._record`` until plan step
        ``balance:X-bi-3e-2`` moved both readings of the mark onto the model
        (ruling **R-BAL68**), where every service and the model's own readers
        reach it without an import.

        Returns:
            The covering movements as a list, in ``entries`` order; empty
            when none.
        """
        return [entry for entry in self.entries if entry.covers_settlement]

    @hybrid_property
    def estimated_amount(self):
        """Return the figure this row states as its own, or ``None``.

        A READ-ONLY projection of :attr:`amount_ownership` (plan step
        **X-au-k**), so every reader that asked for the column still gets it
        and no reader has to learn the pair.  It reads the mapped column
        rather than the composite so that a row still being built -- one whose
        ownership has not been stated -- answers ``None`` instead of raising.

        **There is no setter, and that is the whole step.**  ``AttributeError``
        is what a direct write gets, including a ``setattr`` over a variable
        field name, which is the shape the two splat sites use.  To state this
        row's amount, assign :attr:`amount_ownership` through
        ``app.services.amount_ownership``.

        As a ``hybrid_property`` rather than a plain one because
        ``Transaction.estimated_amount`` is also a QUERY expression: at class
        level this returns the mapped column, so ``filter``, ``order_by``,
        ``in_``, ``func`` wrappers and ``aliased()`` all keep working
        unchanged.

        **The exception, stated because an enumeration that lists only what it
        verified reads as complete**: the LOADER options do not take it.
        ``load_only(Transaction.estimated_amount)`` raises ``IndexError`` on
        SQLAlchemy 2.0.49 -- a hybrid is not a mapped attribute and the option
        has no column to defer.  Nothing in ``app/`` or ``tests/`` uses
        ``load_only`` on either name; a caller that needs one wants
        ``Transaction.amount_ownership``, which IS mapped.

        Returns:
            The stored figure, or ``None`` when this row's amount is derived
            or not yet stated.
        """
        return self.__estimated_amount

    @hybrid_property
    def amount_source_id(self):
        """Return the id of the relation pricing this row, or ``None``.

        The read-only twin of :attr:`estimated_amount`; see it for why there
        is no setter and why this is a hybrid.  ``None`` means the row owns
        its figure, which is the NULL test
        ``ck_transactions_amount_ownership`` is written over.

        Returns:
            The ``ref.amount_sources`` id, or ``None`` when the row owns its
            amount or has not stated its ownership yet.
        """
        return self.__amount_source_id

    @property
    def is_income(self):
        """True if this transaction is income.

        The one test (:func:`app.ref_cache.transaction_type_is_income`) asked
        of the row's own type, which :attr:`TransactionTemplate.is_income`
        asks of a definition's (task#4154).
        """
        return ref_cache.transaction_type_is_income(self.transaction_type_id)

    @property
    def is_expense(self):
        """True if this transaction is an expense."""
        return self.transaction_type_id == ref_cache.txn_type_id(TxnTypeEnum.EXPENSE)

    @DerivedFlag
    def recurs(self):
        """True when this row's definition has a recurrence rule.

        **The ONE accessor for "is there a cadence to derive this row
        from"** (plan step ``balance:X-bi-7a``, ruling **R-BAL20**): it
        delegates to :attr:`TransactionTemplate.recurs` and is what every
        site that used to read ``template_id IS NULL`` as *one-off* reads
        instead -- soft-versus-hard delete, the due-date edit refusal,
        carry-forward's rollover gate, the override-on-move
        flip, the discardable count and the popover.  A row of a RULE-LESS
        definition (a one-off's, since the family's cutover at leaf 7d-2
        minted every bare row one; a cleared cadence's survivors) answers
        ``False`` here while its link is set, so those sites treat it as the
        one-off it is: it hard-deletes, takes a due date, moves whole and is
        counted unrecoverable.

        Every row names a definition (ruling **R-BAL20**): the CC payback, the
        last row naming none, went at step#1034, so this has no arm for a row
        without one.  The rule rides on the template's own joined load.  A
        :class:`DerivedFlag` for the reason its neighbours are: the answer
        lives on the rule's table, and a query keyed on the class-level name
        refuses to build rather than restating that rule in SQL --
        ``pay_period_discards.count_lost_items`` loads and asks, as
        **BAL-482**'s remedy did.
        """
        return self.template.recurs

    @DerivedFlag
    def is_placed(self):
        """True when this row was PLACED by a rule-less definition.

        **The ONE accessor for "is this a one-off's row"** (plan step
        ``balance:X-bi-7b``, ruling **R-BAL20**): a definition with no
        recurrence rule PLACES its rows -- a grid one-off's one, a bank-born
        envelope's one per paycheck (**R-BAL24**) -- where a definition with
        a rule GENERATES them, so it is :attr:`recurs`' complement: every row
        names a definition (:attr:`recurs` says why).  Five
        doors fork on exactly this: the popover
        edits such a row's name, category, flags and price on its
        DEFINITION (**R-BAL23**) and restates its price in place
        (**R-BAL29**); a period move re-places it (**R-BAL33**), at both
        doors that move a row; its due date may move but not clear; its
        delete disposes of the definition it was the last row of
        (**R-BAL27**, ``definition_delete.is_last_row_of_its_definition``).
        Each spelled ``template_id is not None and not recurs`` for itself
        before this name existed; the popover template reads it too.

        Reads :attr:`recurs`, so the rule rides on the template's own joined
        load.  A :class:`DerivedFlag` for the reason its neighbours are: the
        answer lives on the rule's table.
        """
        return not self.recurs

    @DerivedFlag
    def tracks_purchases(self):
        """True if individual purchase entries apply to this transaction.

        **The ONE accessor** for the "is this an envelope / entry-capable
        row?" question across services, routes and templates (ruling
        **R-JQ**, plan step ``balance:X-bi-1``): it DERIVES and is never
        stored.  The definition owns the setting for every row it generates or
        places, and every row names one (:attr:`recurs` says why); the setting
        is dated, so the answer is the one in force on THIS row's paycheck
        (:attr:`payday`, step#6530).

        A :class:`DerivedFlag` rather than a hybrid, on purpose: no query
        keys on this predicate and none is planned -- the settle path that
        needs the purchase-tracked set (``X-bi-3``) answers it at a door,
        not in a ``WHERE`` -- so a query written over the class-level name
        refuses to build.
        """
        return ref_cache.leftover_answer_is_pooled(self.leftover_answer_id)

    @property
    def leftover_answer_id(self) -> int:
        """What this row's item says happens to money left over in THIS paycheck.

        The ``ref.leftover_answers`` id in force on :attr:`payday`
        (:meth:`~app.utils.leftover.LeftoverSetting.answer_on`, step#6530).
        """
        setting = self.template.leftover_setting
        if not setting.changes:
            # One answer for every paycheck, so which one this row is in, a
            # load of its own, is not asked.
            return setting.first
        return setting.answer_on(self.payday)

    @property
    def leftover_outcome_id(self) -> int:
        """What happens to THIS paycheck's money left over, the owner's choice first.

        :attr:`leftover_answer_id` unless the owner chose otherwise for this
        paycheck (:attr:`leftover_choice_in_force`).
        """
        choice = self.leftover_choice_in_force
        return self.leftover_answer_id if choice is None else choice.leftover_answer_id

    @property
    def leftover_choice_in_force(self) -> PaycheckLeftoverChoice | None:
        """The owner's choice for this paycheck's money left over, where one counts.

        :attr:`leftover_choice` while the row is an envelope of an item that
        repeats, which is where its card shows the choice (step#6530).  Set to
        "Unpaid until paid" the paycheck is a bill's, and an item that repeats no
        more has its own answer edited on the card instead: in both, a choice made
        before is kept and not read, so nothing follows an answer no screen shows.
        """
        if not self.recurs or not self.tracks_purchases:
            return None
        return self.leftover_choice

    @property
    def payday(self) -> date:
        """The first day of the paycheck this row is in NOW.

        ``row.pay_period`` keeps naming the old paycheck after
        ``row.pay_period_id`` is written, until the row is expired, and the doors
        that move a row ask what it takes in its new one before that: so it is
        read only where it still names the column's, and the column's is fetched
        where it does not.  Read through the row first because the row then HOLDS
        its paycheck: the session keeps no hold of its own, and a page asking
        each row several times fetched one paycheck once a question (the grid's
        141 statements were 181, measured 2026-12-24 with every item changed).
        """
        period = self.pay_period
        if period is None or period.id != self.pay_period_id:
            period = db.session.get(PayPeriod, self.pay_period_id)
        return period.start_date

    @DerivedFlag
    def visible_to_companion(self):
        """True if a companion of the owner may see this transaction.

        **The ONE accessor** for the companion-visibility question, and
        :attr:`tracks_purchases`'s mirror in every respect since plan step
        ``balance:X-bi-1b`` (ruling **R-BAL19**): the answer is the
        DEFINITION's ``companion_visible``, and every row names one
        (:attr:`recurs` says why).

        It is a SECURITY predicate -- ``auth_helpers.get_accessible_transaction``
        and ``companion_service`` both decide what a companion may see by it
        -- and it has no second spelling: the service loads the period's rows
        and asks each one rather than restating this rule in ``WHERE``, which
        is why the class-level name refuses to key a query.
        """
        return self.template.companion_visible

    @property
    def days_until_due(self):
        """Days remaining until the due date, or None.

        Returns a positive integer for future due dates and a negative
        integer for overdue transactions.  Returns None when the transaction
        is already settled (no action needed).  Every row carries a due date
        (the column is NOT NULL: :attr:`due_date` says why).
        """
        if self.status is not None and self.status.is_settled:
            return None
        return (self.due_date - date.today()).days

    @property
    def days_paid_before_due(self):
        """Days between due date and payment, or None.

        Positive means paid early, negative means paid late, zero means
        paid on the due date.  Returns None while the row is not settled
        (:attr:`settled_on` is ``None``), when its timeliness is not yet a
        question.  The arithmetic is
        :func:`app.utils.dates.days_paid_before_due` since plan step
        ``balance:X-bi-6-1b``, where a transfer leg answers the same question
        off its covering movement's day.

        **Both operands are civil dates, and no timezone enters this.**  It
        subtracted ``to_display_date(paid_at)`` until plan step X-f1: an instant
        converted to a day and subtracted from a ``DATE`` column, which was one
        of the eleven statements of the same "which civil day did this settle
        on" derivation the seam now makes once at the write door.  The
        arithmetic is now exact rather than zone-dependent.

        **The behaviour is unchanged for every row that recorded an instant, and
        CHANGED for eight rows that did not** (finding **N-181**, found by a
        neutral review).  This gate used to be "was a settle instant recorded";
        it is now "is the row settled", because the migration backfilled a day
        onto every settled row -- including 8 legacy transfer shadows whose
        ``paid_at`` was NULL and which took their pay period's ``start_date``.
        Those 8 were EXCLUDED from
        ``spending_analysis.payment_timeliness_from_txns`` and were included
        from then, dated by a day nothing observed: measured on production, the
        four expense legs reported 8 days early, on time, on time and 1 day
        late.  The balance was always computed from that same fallback day, so
        no balance moved; what moved is a timeliness metric that used the NULL
        as its "unknown" signal.  Narrowing the backfill instead was REJECTED --
        it would have left 8 settled rows undated, which the balance walk then
        refused, trading a soft metric for a 500 on the grid.  The resolution
        named then was plan step X-f1c's edit door, which let those 8 legacy
        days be corrected; the 8 rows themselves went at plan step
        ``balance:X-bi-6-4d-2``, which deleted every shadow (ruling
        **R-BAL166**).
        """
        return days_paid_before_due(self.due_date, self.settled_on)

    def __repr__(self):
        return f"<Transaction '{self.name}' ${self.estimated_amount} ({self.id})>"
