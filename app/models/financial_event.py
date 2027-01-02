"""Money that moved: what happened, the accounts it moved through, and the plans it was for.

Three tables, one subject (``docs/design/event_model.md``, step#7254):

* :class:`FinancialEvent` -- one real thing that happened: a purchase, a payment, a deposit or a
  transfer.
* :class:`EventSide` -- one account its money moved through.  A purchase, a payment and a deposit
  have one side, and a transfer has the one the money left and the one it reached.
* :class:`EventShare` -- how much of it was for one plan.

**Nothing here says whether a plan is paid.**  A plan's own state says that, and a share says
whether it is a payment or a purchase: neither is worked out from the other (step#6239).

**Each fact is stored where somebody said it, and nowhere is one worked out and kept.**  A day the
owner gave is stored; a day or an amount only a bank line gives is read from the line each time
(:mod:`app.models._line_word`), and a day only a typed balance gives is read from the balance
(:mod:`app.services.money_moved`).  So a match writes nothing over what was put down, and undoing
one has nothing to put back.

**What no key here can say is in** :mod:`app.event_infrastructure`: that money that moved is for
some plan and has some day, and that a transfer holding it is marked Paid.  Written by
:mod:`app.services.money_writer` alone, and read through :mod:`app.services.money_moved`.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal

from sqlalchemy import ColumnElement, ScalarSelect
from sqlalchemy.ext.hybrid import hybrid_property
from sqlalchemy.orm import Mapped, column_property, validates
from sqlalchemy.orm.attributes import set_committed_value

from app.extensions import db
from app.models.columns import CreatedAt, UpdatedAt
from app.models.mixins import OptimisticLockMixin, reject_settle_instant

#: Which account of its event a side is on, as the database works it out from the side's links:
#: a transfer's two, or the one account of anything else.
_SIDE_END_SQL = (
    "CASE WHEN from_transfer_id IS NOT NULL THEN 'from' "
    "WHEN to_transfer_id IS NOT NULL THEN 'to' ELSE 'own' END"
)


class FinancialEvent(OptimisticLockMixin, db.Model):
    """One real thing that happened: a purchase, a payment, a deposit or a transfer.

    Columns:
        owner_id -- whose money it is, held equal to the owner of each account it moved through
            and of each plan it was for by the keys of its sides and shares.
        recorded_by_id -- who recorded it: the owner, or the companion who made the purchase.
            RESTRICT: a record of money does not go with the login that typed it.
        transfer_id -- the transfer, where it is one.  NULL is everything else.  A transfer has
            one event at most.
        occurred_on -- the day it happened, as somebody said it.  NULL where nobody did: a bank
            line or a typed balance then gives the day, read each time (Decision on step#7254).
        description -- what the owner called it, or the plan's name as it read when it was paid.
            NULL exactly on a transfer, whose sides are named after its two accounts.
        form_key -- the one-time key of the FORM that recorded it, or NULL where no form carrying
            one did.  One form records one event however often it is sent (step#1038).
        version_id -- raised by every change to the event, a side or a share, so a form drawn
            before one is refused.

    ``is_transfer``, ``first_end``, ``second_end`` and ``transfer_deleted`` are worked out by the
    database for its own keys, which hold an event to exactly the sides its kind has and a
    transfer holding money to not being deleted.  Nothing reads them.
    """

    created_at: Mapped[CreatedAt]
    updated_at: Mapped[UpdatedAt]

    __tablename__ = "financial_events"
    __table_args__ = (
        db.PrimaryKeyConstraint("id", name="pk_financial_events"),
        db.CheckConstraint("version_id > 0", name="ck_financial_events_version_id_positive"),
        db.CheckConstraint(
            "(transfer_id IS NULL) = (description IS NOT NULL)",
            name="ck_financial_events_transfer_has_its_plans_name",
        ),
        # What its sides and shares name, so each is this owner's, of this kind and of this
        # transfer.  They constrain nothing (``id`` is unique alone): PostgreSQL asks for a
        # UNIQUE over exactly the columns a key refers to.
        db.UniqueConstraint("id", "owner_id", name="uq_financial_events_id_owner"),
        db.UniqueConstraint("id", "transfer_id", name="uq_financial_events_id_transfer"),
        db.UniqueConstraint("id", "is_transfer", name="uq_financial_events_id_is_transfer"),
        # No ``ondelete``: a transfer whose money moved is not deleted from under it
        # (rulings R-CC54, R-CC64).
        db.ForeignKeyConstraint(
            ["transfer_id", "owner_id"], ["budget.transfers.id", "budget.transfers.user_id"],
            name="fk_financial_events_transfer",
        ),
        # A DELETED transfer holds no money, whichever of the two arrives second (R-CC89,
        # R-CC92).  Asked at COMMIT, so one save may hide a transfer and remove its money.
        db.ForeignKeyConstraint(
            ["transfer_id", "transfer_deleted"],
            ["budget.transfers.id", "budget.transfers.is_deleted"],
            name="fk_financial_events_transfer_not_deleted",
            deferrable=True, initially="DEFERRED",
        ),
        # The sides its kind has: one of its own, or a from side and a to side.  A side's end is
        # unique in its event, so there is no other.  Asked at COMMIT, since a side is written
        # after its event; ``use_alter`` because the two tables name each other.
        db.ForeignKeyConstraint(
            ["id", "first_end"],
            ["budget.financial_event_sides.event_id", "budget.financial_event_sides.side_end"],
            name="fk_financial_events_first_side",
            deferrable=True, initially="DEFERRED", use_alter=True,
        ),
        db.ForeignKeyConstraint(
            ["id", "second_end"],
            ["budget.financial_event_sides.event_id", "budget.financial_event_sides.side_end"],
            name="fk_financial_events_second_side",
            deferrable=True, initially="DEFERRED", use_alter=True,
        ),
        db.Index(
            "uq_financial_events_transfer", "transfer_id",
            unique=True, postgresql_where=db.text("transfer_id IS NOT NULL"),
        ),
        # The door that takes a form's key looks it up before it writes, after the owner's write
        # lock, so this is its backstop.  Per OWNER, so no owner's key refuses another's.
        db.Index(
            "uq_financial_events_owner_form_key", "owner_id", "form_key",
            unique=True, postgresql_where=db.text("form_key IS NOT NULL"),
        ),
        {"schema": "budget"},
    )

    # ``autoincrement`` is said, here and on the two tables below, because a key of the table's
    # holds the column: SQLAlchemy numbers no such column unless told to.
    id = db.Column(db.Integer, autoincrement=True, nullable=False)
    owner_id = db.Column(db.Integer, nullable=False)
    recorded_by_id = db.Column(
        db.Integer,
        db.ForeignKey(
            "auth.users.id", name="fk_financial_events_recorded_by", ondelete="RESTRICT",
        ),
        nullable=False,
    )
    transfer_id = db.Column(db.Integer, nullable=True)
    occurred_on = db.Column(db.Date, nullable=True)
    description = db.Column(db.String(200), nullable=True)
    form_key = db.Column(db.Uuid, nullable=True)
    is_transfer = db.Column(
        db.Boolean, db.Computed("transfer_id IS NOT NULL", persisted=True), nullable=False,
    )
    first_end = db.Column(
        db.String(4),
        db.Computed("CASE WHEN transfer_id IS NULL THEN 'own' ELSE 'from' END", persisted=True),
        nullable=False,
    )
    second_end = db.Column(
        db.String(4),
        db.Computed("CASE WHEN transfer_id IS NOT NULL THEN 'to' END", persisted=True),
    )
    transfer_deleted = db.Column(
        db.Boolean,
        db.Computed("CASE WHEN transfer_id IS NOT NULL THEN false END", persisted=True),
    )

    transfer = db.relationship(
        "Transfer", back_populates="event",
        primaryjoin="FinancialEvent.transfer_id == Transfer.id", foreign_keys=[transfer_id],
    )
    recorded_by = db.relationship("User", foreign_keys=[recorded_by_id])
    # Its delete takes both by their keys, so the unit of work leaves them to the database.  The
    # paying side is made first, so it has the lower id.
    sides = db.relationship(
        "EventSide", back_populates="event", foreign_keys="EventSide.event_id",
        primaryjoin="FinancialEvent.id == EventSide.event_id",
        cascade="all, delete-orphan", passive_deletes=True, order_by="EventSide.id",
    )
    shares = db.relationship(
        "EventShare", back_populates="event", foreign_keys="EventShare.event_id",
        primaryjoin="FinancialEvent.id == EventShare.event_id",
        cascade="all, delete-orphan", passive_deletes=True, order_by="EventShare.id",
    )

    @validates("occurred_on")
    def _refuse_an_instant(self, _key: str, value: date | None) -> date | None:
        """Refuse a ``datetime``, which PostgreSQL would cut to its UTC day (finding N-179)."""
        return reject_settle_instant(value)

    def __repr__(self) -> str:
        return f"<FinancialEvent {self.description or f'transfer {self.transfer_id}'} ({self.id})>"


class EventSide(db.Model):
    """One account an event's money moved through, and what is known of it there.

    Columns:
        event_id -- the event.
        owner_id -- its event's owner, held equal to the event's and to the account's.
        account_id -- the account the money moved THROUGH.  A purchase may be on another account
            than its plan (R-BAL75, R-BAL76); a transfer's side is on that end of the transfer,
            by key, and follows it there.
        from_transfer_id, to_transfer_id -- on a side of a transfer, the transfer, in the one
            that says which end this is.  Both NULL on everything else.
        match_id -- the match of the bank line that shows this money, or NULL while none does.
        stated_bank_day -- the day its owner says the bank took the money, or NULL.
        in_balance_id -- the typed balance its owner says already had the money, or NULL.  NULL
            is UNKNOWN and not "not in one": the date rule answers then
            (``typed_balances.StatementCoverage``).
        after_balance_id -- the last typed balance the money was NOT in, or NULL.  A balance
            closes its own day, so no day can say that a payment was made after one typed that
            same day.  On a transfer alone: nothing else is asked it.

    A side of a transfer that holds none of the last four has a day worked out as it is read
    (``money_moved._worked_out``).  A purchase that holds none has not reached the bank.

    ``side_end``, ``transfer_id`` and ``is_transfer`` are worked out by the database for its keys.
    """

    __tablename__ = "financial_event_sides"
    __table_args__ = (
        db.PrimaryKeyConstraint("id", name="pk_financial_event_sides"),
        db.UniqueConstraint(
            "event_id", "side_end", name="uq_financial_event_sides_event_end",
        ),
        # What a match names to hold the share that takes the rest of its line to money on it.
        db.UniqueConstraint(
            "match_id", "event_id", name="uq_financial_event_sides_match_event",
        ),
        db.CheckConstraint(
            "num_nonnulls(from_transfer_id, to_transfer_id) <= 1",
            name="ck_financial_event_sides_one_end",
        ),
        # One balance cannot both have had the money and have been read before it moved.
        db.CheckConstraint(
            "after_balance_id <> in_balance_id",
            name="ck_financial_event_sides_after_balance_not_in",
        ),
        db.CheckConstraint(
            "after_balance_id IS NULL "
            "OR num_nonnulls(from_transfer_id, to_transfer_id) = 1",
            name="ck_financial_event_sides_after_balance_of_a_transfer",
        ),
        db.ForeignKeyConstraint(
            ["event_id", "owner_id"],
            ["budget.financial_events.id", "budget.financial_events.owner_id"],
            name="fk_financial_event_sides_event", ondelete="CASCADE",
        ),
        # A transfer's side belongs to a transfer's event, and to that very transfer's.
        db.ForeignKeyConstraint(
            ["event_id", "is_transfer"],
            ["budget.financial_events.id", "budget.financial_events.is_transfer"],
            name="fk_financial_event_sides_event_kind",
        ),
        db.ForeignKeyConstraint(
            ["event_id", "transfer_id"],
            ["budget.financial_events.id", "budget.financial_events.transfer_id"],
            name="fk_financial_event_sides_event_transfer",
        ),
        # RESTRICT: an account holding money that moved does not vanish (ruling R-CC32).
        db.ForeignKeyConstraint(
            ["account_id", "owner_id"], ["budget.accounts.id", "budget.accounts.user_id"],
            name="fk_financial_event_sides_account", ondelete="RESTRICT",
        ),
        # The side is on that end of its transfer.  ON UPDATE CASCADE (ruling R-BAL168): a
        # transfer moved to another account carries its side there in the same statement.
        db.ForeignKeyConstraint(
            ["from_transfer_id", "account_id"],
            ["budget.transfers.id", "budget.transfers.from_account_id"],
            name="fk_financial_event_sides_from", onupdate="CASCADE",
        ),
        db.ForeignKeyConstraint(
            ["to_transfer_id", "account_id"],
            ["budget.transfers.id", "budget.transfers.to_account_id"],
            name="fk_financial_event_sides_to", onupdate="CASCADE",
        ),
        # A line or a balance of its own account's alone (ruling R-FL).  The match's key is NO
        # ACTION: whoever ends a match says so on each side first.
        db.ForeignKeyConstraint(
            ["match_id", "account_id"],
            ["budget.statement_matches.id", "budget.statement_matches.account_id"],
            name="fk_financial_event_sides_match", use_alter=True,
        ),
        db.ForeignKeyConstraint(
            ["account_id", "in_balance_id"],
            ["budget.account_anchor_history.account_id", "budget.account_anchor_history.id"],
            name="fk_financial_event_sides_in_balance", ondelete="RESTRICT",
        ),
        db.ForeignKeyConstraint(
            ["account_id", "after_balance_id"],
            ["budget.account_anchor_history.account_id", "budget.account_anchor_history.id"],
            name="fk_financial_event_sides_after_balance", ondelete="RESTRICT",
        ),
        db.Index("ix_financial_event_sides_account", "account_id"),
        db.Index(
            "ix_financial_event_sides_in_balance", "in_balance_id",
            postgresql_where=db.text("in_balance_id IS NOT NULL"),
        ),
        db.Index(
            "ix_financial_event_sides_after_balance", "after_balance_id",
            postgresql_where=db.text("after_balance_id IS NOT NULL"),
        ),
        {"schema": "budget"},
    )

    id = db.Column(db.Integer, autoincrement=True, nullable=False)
    event_id = db.Column(db.Integer, nullable=False)
    owner_id = db.Column(db.Integer, nullable=False)
    account_id = db.Column(db.Integer, nullable=False)
    from_transfer_id = db.Column(db.Integer, nullable=True)
    to_transfer_id = db.Column(db.Integer, nullable=True)
    match_id = db.Column(db.Integer, nullable=True)
    stated_bank_day = db.Column(db.Date, nullable=True)
    in_balance_id = db.Column(db.Integer, nullable=True)
    after_balance_id = db.Column(db.Integer, nullable=True)
    side_end = db.Column(
        db.String(4), db.Computed(_SIDE_END_SQL, persisted=True), nullable=False,
    )
    transfer_id = db.Column(
        db.Integer, db.Computed("COALESCE(from_transfer_id, to_transfer_id)", persisted=True),
    )
    is_transfer = db.Column(
        db.Boolean,
        db.Computed(
            "from_transfer_id IS NOT NULL OR to_transfer_id IS NOT NULL", persisted=True,
        ),
        nullable=False,
    )

    # Each joined on the one column that names it, though its key holds the owner or the account
    # too: a join that named those would make them columns two relationships write.
    event = db.relationship(
        "FinancialEvent", back_populates="sides", foreign_keys=[event_id],
        primaryjoin="EventSide.event_id == FinancialEvent.id",
    )
    account = db.relationship(
        "Account", foreign_keys=[account_id], primaryjoin="EventSide.account_id == Account.id",
    )

    #: What a loaded side reads off the bank line matched to it.  The two acts that join and free
    #: a line expire these on each side they name (``money_writer._bank_line``).
    READS_OFF_ITS_LINE = ("_EventSide__line_day", "_EventSide__line_spent_on")

    @classmethod
    def map_its_line(cls, *, day: ScalarSelect, spent_on: ScalarSelect) -> None:
        """Map what the bank line matched to a side says of its days, read with the side.

        Called once, by :mod:`app.models._line_word`, which writes the SQL when every table it
        reads exists.  Both are private to this class: a ``column_property`` takes an assignment
        in silence, and what reads them here refuses one.

        ``expire_on_flush=False``: a save of the side itself never changes what its line says.
        With the default, every side saved would be read again, one statement each.

        Args:
            day: The SQL of the day the line posted.
            spent_on: The SQL of the day it says the money was spent.
        """
        cls.__line_day = column_property(day, expire_on_flush=False)
        cls.__line_spent_on = column_property(spent_on, expire_on_flush=False)

    @property
    def line_day(self) -> date | None:
        """Return the day the bank line matched to this side posted, or ``None``.

        **The bank's word, never stored here** (step#7250).  No setter: a match is made and
        undone in ``app.services.money_writer`` alone.
        """
        return self.__line_day

    @property
    def line_spent_on(self) -> date | None:
        """Return the day the bank line matched to this side says its money was spent, or ``None``.

        The day it posted where it states no other, and never after it.
        """
        return self.__line_spent_on

    @classmethod
    def days_of_its_line(cls) -> tuple[ColumnElement[date], ColumnElement[date]]:
        """Return :attr:`line_day` and :attr:`line_spent_on` as a query asks them."""
        return cls.__line_day, cls.__line_spent_on

    def await_its_line(self, *, day: date, spent_on: date) -> None:
        """Read these two days until the bank line about to be matched to this side is.

        An act that records money a line shows makes the record first and the match after, and
        reads the record between the two.  Nothing is stored: the match has both read again
        (:attr:`READS_OFF_ITS_LINE`), and a save that makes none is refused as it ends, since
        its money then has no day.

        Args:
            day: The day the line posted.
            spent_on: The day it says the money was spent.
        """
        set_committed_value(self, "_EventSide__line_day", day)
        set_committed_value(self, "_EventSide__line_spent_on", spent_on)

    @validates("stated_bank_day")
    def _refuse_an_instant(self, _key: str, value: date | None) -> date | None:
        """Refuse a ``datetime``, which PostgreSQL would cut to its UTC day (finding N-179)."""
        return reject_settle_instant(value)

    def __repr__(self) -> str:
        return f"<EventSide account={self.account_id} of event {self.event_id} ({self.id})>"


class EventShare(db.Model):
    """How much of an event was for one plan.

    Columns:
        event_id -- the event.
        owner_id -- its event's owner, held equal to the event's and to the plan's.
        transaction_id -- the bill, envelope or paycheck it was for.  NULL exactly on the one
            share of a transfer, whose plan is the transfer its event names.
        amount -- how much, in its plan's direction, as somebody put it down.  Above zero but for
            a refund, a purchase that came back (ruling **bank_import:R-II**).
        amount_from_match_id -- the match whose bank line says how much, where nobody but the
            line ever did (Decision on step#7254).  Exactly one of the two is set.
        is_purchase -- whether it is something bought, and not a payment of the plan or a
            transfer.  Said by the act that records it, with no default, and never changed: a
            bill made an envelope later still holds the payment it was paid by (Decision on
            step#6239).

    A match may give an amount that IS put down here too: the line is then read, and what is here
    is read again once the match is undone (:attr:`moved`).

    ``is_transfer`` and ``plan_deleted`` are worked out by the database for its keys.
    """

    __tablename__ = "financial_event_shares"
    __table_args__ = (
        db.PrimaryKeyConstraint("id", name="pk_financial_event_shares"),
        # What a match names to say which share takes the rest of its line.
        db.UniqueConstraint("id", "event_id", name="uq_financial_event_shares_id_event"),
        db.UniqueConstraint(
            "event_id", "transaction_id", name="uq_financial_event_shares_event_plan",
        ),
        db.CheckConstraint(
            "num_nonnulls(amount, amount_from_match_id) = 1",
            name="ck_financial_event_shares_one_amount",
        ),
        # A share of nothing is not one.  "A typed negative is a typo" is the form's own rule
        # (``EntryCreateSchema``), since a refund is negative here.
        db.CheckConstraint(
            "amount <> 0 AND amount < 'NaN'::numeric",
            name="ck_financial_event_shares_amount_real_nonzero",
        ),
        db.CheckConstraint(
            "transaction_id IS NOT NULL OR amount > 0",
            name="ck_financial_event_shares_transfer_amount_positive",
        ),
        db.CheckConstraint(
            "transaction_id IS NOT NULL OR NOT is_purchase",
            name="ck_financial_event_shares_transfer_is_no_purchase",
        ),
        db.ForeignKeyConstraint(
            ["event_id", "owner_id"],
            ["budget.financial_events.id", "budget.financial_events.owner_id"],
            name="fk_financial_event_shares_event", ondelete="CASCADE",
        ),
        # A share naming no plan is of a transfer's event, and one naming a plan is not.
        db.ForeignKeyConstraint(
            ["event_id", "is_transfer"],
            ["budget.financial_events.id", "budget.financial_events.is_transfer"],
            name="fk_financial_event_shares_event_kind",
        ),
        # No ``ondelete``: a plan holding money is not deleted from under it (R-CC54, R-CC64).
        db.ForeignKeyConstraint(
            ["transaction_id", "owner_id"],
            ["budget.transactions.id", "budget.transactions.user_id"],
            name="fk_financial_event_shares_plan",
        ),
        # A DELETED plan holds no money, as ``fk_financial_events_transfer_not_deleted`` says
        # of a transfer.
        db.ForeignKeyConstraint(
            ["transaction_id", "plan_deleted"],
            ["budget.transactions.id", "budget.transactions.is_deleted"],
            name="fk_financial_event_shares_plan_not_deleted",
            deferrable=True, initially="DEFERRED",
        ),
        # The match gives its rest to this very share, so its line does say how much.
        db.ForeignKeyConstraint(
            ["amount_from_match_id", "id"],
            ["budget.statement_matches.id", "budget.statement_matches.rest_share_id"],
            name="fk_financial_event_shares_amount_from_match",
            deferrable=True, initially="DEFERRED", use_alter=True,
        ),
        db.Index(
            "uq_financial_event_shares_one_of_a_transfer", "event_id",
            unique=True, postgresql_where=db.text("transaction_id IS NULL"),
        ),
        db.Index(
            "ix_financial_event_shares_transaction", "transaction_id",
            postgresql_where=db.text("transaction_id IS NOT NULL"),
        ),
        db.Index(
            "ix_financial_event_shares_amount_from_match", "amount_from_match_id",
            postgresql_where=db.text("amount_from_match_id IS NOT NULL"),
        ),
        {"schema": "budget"},
    )

    id = db.Column(db.Integer, autoincrement=True, nullable=False)
    event_id = db.Column(db.Integer, nullable=False)
    owner_id = db.Column(db.Integer, nullable=False)
    transaction_id = db.Column(db.Integer, nullable=True)
    amount = db.Column(db.Numeric(12, 2), nullable=True)
    amount_from_match_id = db.Column(db.Integer, nullable=True)
    is_purchase = db.Column(db.Boolean, nullable=False)
    is_transfer = db.Column(
        db.Boolean, db.Computed("transaction_id IS NULL", persisted=True), nullable=False,
    )
    plan_deleted = db.Column(
        db.Boolean,
        db.Computed("CASE WHEN transaction_id IS NOT NULL THEN false END", persisted=True),
    )

    event = db.relationship(
        "FinancialEvent", back_populates="shares", foreign_keys=[event_id],
        primaryjoin="EventShare.event_id == FinancialEvent.id",
    )
    transaction = db.relationship(
        "Transaction", back_populates="shares", foreign_keys=[transaction_id],
        primaryjoin="EventShare.transaction_id == Transaction.id",
    )
    # What a tax return was estimated to come to, on the payment that recorded it, and on no
    # other.  Its own table, since nothing worked out is kept here.
    tax_return_estimate = db.relationship(
        "TaxReturnEstimate", back_populates="share", uselist=False,
        cascade="all, delete-orphan", passive_deletes=True,
    )

    #: As :attr:`EventSide.READS_OFF_ITS_LINE`.
    READS_OFF_ITS_LINE = ("_EventShare__line_amount",)

    @classmethod
    def map_its_line(cls, amount: ScalarSelect) -> None:
        """Map what a bank line leaves for a share, as :meth:`EventSide.map_its_line` does a day.

        Args:
            amount: The SQL of what the line leaves for it, in its plan's direction.
        """
        cls.__line_amount = column_property(amount, expire_on_flush=False)

    @hybrid_property
    def line_amount(self) -> Decimal | None:
        """Return what the bank line that gives this share its rest leaves for it, or ``None``.

        In its plan's direction.  ``None`` while no line does: none is matched, or another share
        of its match takes the rest.
        """
        return self.__line_amount

    @property
    def moved(self) -> Decimal | None:
        """Return how much this share moved, in its plan's direction.

        What a bank line leaves for it, else what was put down.  ``None`` only on a share not
        yet stored whose amount a match is about to give.
        """
        return self.amount if self.__line_amount is None else self.__line_amount

    def __repr__(self) -> str:
        said = f"${self.amount}" if self.amount is not None else "its line's amount"
        return f"<EventShare {said} of event {self.event_id} ({self.id})>"
