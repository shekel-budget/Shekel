"""
Shekel Budget App -- Statement Match Models (budget schema)

WHICH of the app's own money a recorded bank line IS.  Two tables, one subject
(plan step ``bank_import:X-f6a-2``, rulings **R-FS** and **R-FV**):

  * :class:`StatementMatch` -- one bank line explained, reviewed and accepted by
    the owner.
  * :class:`StatementMatchCreation` -- one thing that act brought into
    EXISTENCE, which is not the same set as what it explains the line by (plan
    step ``bank_import:X-f6f``, ruling **R-GG**): a budget row, a purchase, or
    since task#5267 a transfer.

**The relation is IDENTITY, and identity is the fact this arc was missing.**
Which typed balance already had some money (``EventSide.in_balance_id``, ruling
**R-FL**) answers a different question, and is DERIVABLE from identity once a
statement carries the line, where identity is not derivable from absorption.  So
an accepted match stores the identity and nothing else, and ruling **R-FV** is
that sentence: a match does not write that link, and a bank's day leaves it
standing (step#6891, :func:`app.services.money_writer.owner_denies`).

**One row for each line, and the money points at it** (step#7254, the first
Decisions on it and on step#6237).  One payroll deposit can be three app rows,
which ruling **R-FS** measured on the developer's own accounts, so the sides it
explains each name the match (:attr:`~app.models.financial_event.EventSide.match_id`)
and a side is explained by one line at most.  Several lines under one match, which
no page ever offered, are not a thing the tables can say.

**What a match ASSERTS, and the one thing that is checked at the door rather
than the database**: the signed amounts add up.  ``line.amount == Sigma(shares)``
is a cross-row, cross-table equality no key can state, and it is the whole claim
a match makes.  The database states only the half a key can: every side a match
names is on the account it was matched for, so a match can never move money
between accounts.  The rest is the door's, and it needs no refusal to stay so:
the one share that takes what the others leave has no amount of its own to
disagree with the line.  *The figure a match was accepted at is refused at the
door where any of its records would not then read as it was reviewed*
(:mod:`app.services.statement_match._accept`).

**A match cannot stop agreeing with the bank.**  Nothing here records the day or
the amount it asserted: both are read from its line
(:mod:`app.models._line_word`, step#7250).
"""

from sqlalchemy.orm import Mapped

from app.extensions import db
from app.models.columns import AccountId, CreatedAt, OwnerId


class StatementMatch(db.Model):
    """One bank line explained: this line IS this money.

    Ruling **R-FP**: *a match is a PROPOSAL, never a silent apply*.  A row here
    exists because somebody agreed to it: the owner on the page, or their own
    earlier word to an import (:attr:`filed_at_import`).  That is why the act is
    a table at all -- a derived correspondence would need no record of who
    agreed to it.

    Columns:
        account_id -- the account both sides belong to
            (:data:`~app.models.columns.AccountId`).  The line and every side are
            held to it by a composite key, so a match spanning two accounts is
            unrepresentable rather than untested: it is a claim about ONE
            bank's record of ONE account.
        user_id -- who accepted it (:data:`~app.models.columns.OwnerId`),
            held equal to the account's owner by
            ``fk_statement_matches_owner`` so it is a co-located key rather
            than a copy.  The same construction
            ``fk_account_external_identities_owner`` uses.
        created_at -- when (:data:`~app.models.columns.CreatedAt`).  A
            match is never edited: correcting one is deleting it and matching
            again, which is why there is no ``updated_at``.
        filed_at_import -- whether an IMPORT performed this act with no press,
            rather than the owner ticking it (ruling **R-GT**, plan step
            ``bank_import:X-gd-2``; named ``applied_by_rule`` until
            ruling#6042).  See below.
        bank_line_id -- the line.  A line is explained once at most
            (``uq_statement_matches_bank_line``).
        rest_share_id, rest_event_id -- the share that takes what the others
            leave of the line, and its event.  See below.

    **Its own ``id`` is what an Undo names, and not the line's**: a page left
    open names the match it showed, so an old Undo never ends a newer match of
    the same line (the first Decision on step#7254).

    **It stores no amount and no day**, and both absences are the rule rather
    than an omission: they are the line's.  Storing either would put a derived
    value beside its source with nothing reconciling them, which is the root
    cause three of this project's arcs exist to remove.

    **...and it stores WHO CONSENTED, because that one is not derivable**
    (ruling **R-GT**).  An import files a line with no press on consent given
    before it: a standing rule is the owner's, given once (ruling **R-GH**),
    a card's cash back is recorded on ruling#5675, with no rule at all, and a
    match that changes nothing of theirs is made on ruling#7756 (step#7760).
    Such an act is still consented to -- but it is a different fact from a
    tick, and the receipt an application owes (ruling **R-GI**) has to be able
    to say which.

    **WHAT filed it is deliberately NOT stored**, and that is the same argument
    the two absences above make.  A match of something already written down
    created nothing.  A redemption is an entry under its card's
    Cash back item, which what the act created already says.  Any other act
    filed at an import is a rule's, and WHICH rule the matched line says: it
    carries the account and the merchant, which is exactly
    ``budget.merchant_rules``' key, so a foreign key to the rule row would
    store a pointer the line already determines -- and it would force a choice
    none of whose arms is right: ``CASCADE`` deletes money records when a rule
    is restated away, ``SET NULL`` claims the owner ticked it, and ``RESTRICT``
    refuses to change a rule that ever fired, which is the dead end finding
    **N-302** records one arc over.  What is left over -- that the import acted
    rather than a person -- is not derivable from what the act names, because a
    person may tick a line whose merchant has a rule, or cash back a guard held
    back.  That is the whole of what this column holds.

    **NOT NULL with no default.**  The writer states it or the flush refuses
    (:func:`app.services.money_writer.attach`).  A default of
    ``false`` would be correct for every row that exists today and would still
    be wrong, because the value it supplies is *the owner agreed to this*.

    **Exactly one share takes what the others leave** (step#7250).  A bank line
    says what its money comes to together, so each amount but one is the share's
    own and that one is the line less the others.  A match of one share names
    that share.  Two keys hold it to money ON this line: the share is of that
    event, and that event has a side this match explains.  Both are asked at
    COMMIT, because a match is stored before the sides that name it.  So a match
    that explains a line by nothing cannot be stored either.
    """

    account_id: Mapped[AccountId]
    user_id: Mapped[OwnerId]
    created_at: Mapped[CreatedAt]

    __tablename__ = "statement_matches"
    __table_args__ = (
        # The SUPERKEY the sides and the creations name so their own ``account_id``
        # is this act's.  It constrains nothing -- ``id`` is already the primary
        # key -- and exists only because PostgreSQL requires a UNIQUE over exactly
        # the referenced columns before a composite foreign key may target them.
        # The same construction, for the same reason, as ``uq_transactions_id_user``.
        db.UniqueConstraint(
            "id", "account_id", name="uq_statement_matches_id_account",
        ),
        # What a share with no amount of its own names: the match that gives it one.
        db.UniqueConstraint(
            "id", "rest_share_id", name="uq_statement_matches_id_rest_share",
        ),
        # A line is explained once.
        db.UniqueConstraint("bank_line_id", name="uq_statement_matches_bank_line"),
        # This act's owner IS its account's, guaranteed rather than maintained.
        db.ForeignKeyConstraint(
            ["account_id", "user_id"],
            ["budget.accounts.id", "budget.accounts.user_id"],
            name="fk_statement_matches_owner",
            ondelete="CASCADE",
        ),
        # **No ``ondelete`` -- the default NO ACTION, deliberately** (plan step
        # ``bank_import:X-f6a-4``).  The database refuses to remove a bank line
        # while a match names it, so whoever deletes one ends the match first and
        # the money it explained says so.
        db.ForeignKeyConstraint(
            ["bank_line_id", "account_id"],
            ["budget.bank_statement_lines.id",
             "budget.bank_statement_lines.account_id"],
            name="fk_statement_matches_bank_line",
        ),
        db.ForeignKeyConstraint(
            ["rest_share_id", "rest_event_id"],
            ["budget.financial_event_shares.id", "budget.financial_event_shares.event_id"],
            name="fk_statement_matches_rest_share",
            deferrable=True, initially="DEFERRED",
        ),
        db.ForeignKeyConstraint(
            ["id", "rest_event_id"],
            ["budget.financial_event_sides.match_id", "budget.financial_event_sides.event_id"],
            name="fk_statement_matches_rest_side",
            deferrable=True, initially="DEFERRED",
        ),
        db.Index("idx_statement_matches_account", "account_id"),
        db.Index("ix_statement_matches_rest_share", "rest_share_id"),
        {"schema": "budget"},
    )

    # Said, because ``fk_statement_matches_rest_side`` holds this column too:
    # SQLAlchemy numbers no key column that is part of a foreign key unless
    # told to, and a database built from the models would have no sequence.
    id = db.Column(db.Integer, primary_key=True, autoincrement=True)
    filed_at_import = db.Column(db.Boolean, nullable=False)
    bank_line_id = db.Column(db.Integer, nullable=False)
    rest_share_id = db.Column(db.Integer, nullable=False)
    rest_event_id = db.Column(db.Integer, nullable=False)

    # **Both joined on the COMPOSITE key, which is what puts the account in the
    # JOIN rather than in a filter a reader has to remember** (finding
    # **bank_import:N-358**, plan step ``bank_import:X-gf-2``): a reader holding
    # an act it has proved the owner's cannot reach another account's line or
    # money through one.  ``viewonly`` because the WRITER states the ids
    # (:func:`app.services.money_writer.attach`), and a second, writable path to
    # the same columns is the drift this arc keeps removing.
    line = db.relationship(
        "BankStatementLine",
        foreign_keys="[StatementMatch.bank_line_id, StatementMatch.account_id]",
        viewonly=True,
    )
    sides = db.relationship(
        "EventSide",
        primaryjoin="and_(StatementMatch.id == EventSide.match_id, "
                    "StatementMatch.account_id == EventSide.account_id)",
        foreign_keys="[EventSide.match_id, EventSide.account_id]",
        order_by="EventSide.id", viewonly=True,
    )
    creations = db.relationship(
        "StatementMatchCreation", back_populates="match",
        cascade="all, delete-orphan", passive_deletes=True,
    )

    def __repr__(self):
        return f"<StatementMatch account={self.account_id} ({self.id})>"


class StatementMatchCreation(db.Model):
    """One app row or transfer a match act brought into EXISTENCE, and whether it is theirs now.

    Plan step ``bank_import:X-f6f``, developer ruling **R-GG** (2026-08-24).
    **What an act NAMES and what an act MAKES are two relations**, and
    conflating them is what left the create-a-purchase arm without an inverse
    (findings **N-333** and **N-340**).  What a match NAMES are the sides its
    line is, so their signed amounts must add up; the rows it CREATED are what
    an undo has to take back, and they are not the same set in either
    direction:

    * a group's residual is BOTH -- created, and named, so it closes the gap
      (ruling **R-FN**);
    * a purchase recorded from a bank line is BOTH, and so is a payment added
      to a bill already Paid (step#8039), whose bill the act did not make;
    * the ENVELOPE that purchase went into, when the act minted one, is
      created and NOT named -- naming an envelope beside its own purchase
      counts the same money twice (ruling **R-FM**), and no act can: a match
      names sides, and an envelope has none of its own;
    * a TRANSFER the Transfer button made from a line (task#5267 under
      step#5047, ruling#5048) is BOTH, through its side on the act's
      account: the act names that side, and the record names the transfer,
      which is what an undo takes back.

    Columns:
        match_id -- the act that created this row.
        account_id -- the STATEMENT's account, held equal to the act's by
            ``fk_statement_match_creations_match_account``.
        user_id -- the owner, held equal to the account's by
            ``fk_statement_match_creations_owner`` so it is a co-located key
            rather than a copy, and to a created ROW's by
            ``fk_statement_match_creations_transaction_owner``.  **It is what a
            created row is held by** (task#5051): a card's act makes
            its envelope on Checking, where the spending is budgeted, so that
            row's account is not the statement's and its owner is.  A purchase
            is held so too, by ``fk_statement_match_creations_event_owner``, and
            is on the statement's account because the match names its side.
        transaction_id -- the budget row, when the subject is one.
        event_id -- the purchase, or the payment added to a paid bill, when
            the subject is one.
        transfer_id -- the transfer, when the subject is one: held to the
            owner by ``fk_statement_match_creations_transfer_owner``, as a
            created row is, since a transfer is on two accounts and the
            statement's is only one of them.
        changed_by_hand_at -- when a person first changed the subject, or
            anything else this act made, by hand: a name, a category, a
            paycheck, a note, the day it was bought.  NULL while nobody has.
            Undoing the match then leaves the subject to them (ruling#5423,
            step#7253).  Written by :mod:`app.services.money_writer._by_hand`,
            which says what counts.

    **The record passes from one act to another** where the subject outlives the act
    that made it: a transfer to the act on its other side (ruling#5259), an envelope to
    an act with a purchase in it (step#7253).  So the subject goes with the last bank
    line that shows it.

    Whichever of the three the arc carries is reachable as :attr:`transaction`,
    :attr:`event` or :attr:`transfer`, each joined with its owner.

    **It is a date somebody's own save sets, and not the subject's version**
    (step#7253).  The version stood here until then and moves for the app's own
    writes too: a later line filed into the same envelope moved it, so an
    envelope several lines filled outlived every undo.

    **A SUBJECT and a CONTAINER are told apart by what the match NAMES, not by a
    column here.**  A creation whose subject is also named by the same act is what
    the act is ABOUT; a creation that is not is a container, which an undo removes
    only when nothing is left in it.  A stored copy of that would be a second
    answer to a question this schema already answers.

    **There is no BANK LINE arm, and its absence is the constraint.**  A match
    act cannot bring a line into existence: an import does that, and the line
    is what the act is ABOUT.  The old column needed a CHECK to say so; here it
    is unspellable.

    **A subject is created by at most ONE act**, which the three partial unique
    indexes make structural.  Two acts each claiming to have minted one row
    would each offer to remove it, and the second would find it gone.

    **The three subject keys CASCADE, and a side's key to its match does not**
    (ruling **R-CC54**).  A side naming a match is a CLAIM that a bank line is
    this money, so losing one silently is a false statement about the
    bank; a creation is only a record of what an undo would take back, so a
    subject the owner deletes themselves -- through the one act for a
    movement, through the row's own door for an emptied container -- takes
    its creation record with it, and the undo has nothing to remove and
    nothing to refuse.  Refusing that delete because of a record the user
    cannot see from the row is the dead end finding **N-302** records one
    table over.
    """

    __tablename__ = "statement_match_creations"
    __table_args__ = (
        # THE EXCLUSIVE ARC: exactly one subject.
        db.CheckConstraint(
            "num_nonnulls(transaction_id, event_id, transfer_id) = 1",
            name="ck_statement_match_creations_one_subject",
        ),
        # This creation's account IS its act's.
        db.ForeignKeyConstraint(
            ["match_id", "account_id"],
            ["budget.statement_matches.id",
             "budget.statement_matches.account_id"],
            name="fk_statement_match_creations_match_account",
            ondelete="CASCADE",
        ),
        # ...and this creation's owner IS that account's, guaranteed rather
        # than maintained -- keyed onto ``uq_accounts_id_user``, the
        # construction ``fk_merchant_rules_owner`` uses.
        db.ForeignKeyConstraint(
            ["account_id", "user_id"],
            ["budget.accounts.id", "budget.accounts.user_id"],
            name="fk_statement_match_creations_owner",
            ondelete="CASCADE",
        ),
        # ...and IS the created ROW's owner.  **The owner and not the account
        # since task#5051** (finding#1511): a card's act makes
        # its envelope on Checking, which the account key refused.  ``MATCH
        # SIMPLE`` (PostgreSQL's default) is what lets the two subject keys sit
        # beside one another: a creation whose ``transaction_id`` is NULL
        # satisfies this one whatever ``user_id`` says.
        db.ForeignKeyConstraint(
            ["transaction_id", "user_id"],
            ["budget.transactions.id", "budget.transactions.user_id"],
            name="fk_statement_match_creations_transaction_owner",
            ondelete="CASCADE",
        ),
        # ...and so is a created PURCHASE, and a created TRANSFER, which moves
        # money between two of the owner's accounts, the statement's one of them.
        db.ForeignKeyConstraint(
            ["event_id", "user_id"],
            ["budget.financial_events.id", "budget.financial_events.owner_id"],
            name="fk_statement_match_creations_event_owner",
            ondelete="CASCADE",
        ),
        db.ForeignKeyConstraint(
            ["transfer_id", "user_id"],
            ["budget.transfers.id", "budget.transfers.user_id"],
            name="fk_statement_match_creations_transfer_owner",
            ondelete="CASCADE",
        ),
        # One subject, at most one act that made it.  Partial, because two of
        # the three columns are NULL on every row and a NULL is not a claim.
        db.Index(
            "uq_statement_match_creations_transaction", "transaction_id",
            unique=True,
            postgresql_where=db.text("transaction_id IS NOT NULL"),
        ),
        db.Index(
            "uq_statement_match_creations_event", "event_id",
            unique=True,
            postgresql_where=db.text("event_id IS NOT NULL"),
        ),
        db.Index(
            "uq_statement_match_creations_transfer", "transfer_id",
            unique=True,
            postgresql_where=db.text("transfer_id IS NOT NULL"),
        ),
        # The reader loads a whole act at once.
        db.Index("idx_statement_match_creations_match", "match_id"),
        {"schema": "budget"},
    )

    id = db.Column(db.Integer, primary_key=True)
    # No direct single-column keys: every relationship above is reached through
    # a composite key that also holds the account or the owner equal.
    match_id = db.Column(db.Integer, nullable=False)
    account_id = db.Column(db.Integer, nullable=False)
    user_id = db.Column(db.Integer, nullable=False)
    # NULLABLE, all three: the arc sets exactly one
    # (``ck_statement_match_creations_one_subject``).
    transaction_id = db.Column(db.Integer)
    event_id = db.Column(db.Integer)
    transfer_id = db.Column(db.Integer)
    changed_by_hand_at = db.Column(db.DateTime(timezone=True))

    match = db.relationship(
        "StatementMatch", back_populates="creations",
        foreign_keys=[match_id, account_id],
    )
    # The same two-column join, for the same reason, as :class:`StatementMatch`'s
    # two -- and here it does one more thing.
    # **The row is joined with its OWNER, as its key is**: joined with the
    # statement's account, an envelope a card's act made on Checking would load
    # as ``None``, which the undo reads as *that row has gone* and leaves
    # standing without a word.
    # The undo reached each subject with ``db.session.get`` and paid 478
    # queries folding 230 acts, so a bulk reader had to WARM the identity map
    # first and then HOLD the result, SQLAlchemy's identity map being weak.  A
    # relationship is loaded by the same eager option as the rest of the act
    # and is held by the act itself, so neither the warm nor the holding is a
    # thing a caller can forget.
    transaction = db.relationship(
        "Transaction",
        foreign_keys=[transaction_id, user_id],
        viewonly=True,
    )
    event = db.relationship(
        "FinancialEvent",
        foreign_keys=[event_id, user_id],
        viewonly=True,
    )
    transfer = db.relationship(
        "Transfer",
        foreign_keys=[transfer_id, user_id],
        viewonly=True,
    )

    def __repr__(self):
        if self.transaction_id is not None:
            subject = f"txn={self.transaction_id}"
        elif self.event_id is not None:
            subject = f"event={self.event_id}"
        else:
            subject = f"transfer={self.transfer_id}"
        return f"<StatementMatchCreation match={self.match_id} {subject}>"
