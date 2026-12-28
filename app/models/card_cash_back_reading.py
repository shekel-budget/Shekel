"""
Shekel Budget App -- Card Cash Back Reading Model (budget schema)

**What the card company's site showed a card's cash back to be on a day**
(step#1038, task#5578, **ruling#5570**: "a rewards balance read off the
issuer's site is stored as a check beside the walk's figure, never a reset").

The app works a card's cash back out in one walk
(:func:`app.services.balance_at.card_rewards`): the cash back held when its
books opened, plus what each purchase earned, less each redemption.  A reading
is the owner's word for what the issuer's own figure was, and the card page
sets it beside the walk's figure for the same day, with their difference and
what can cause one.  **Nothing reads a reading into the walk**: the derived
figure has one home, and a reading that reset it would hide the very defect
(a missing purchase, a wrong rate, an unstated opening) a difference exists to
show.

**Append-only, the newest reading of the newest day shown.**  A reading is a
fact about a moment, so a correction is a new reading rather than an edit:
the family :mod:`app.models.append_only` names, and its reasons.  The page
shows the reading with the latest ``read_on`` and, of several that day, the
greatest ``id``, the sequence value the INSERT allocates, which no door lets
a user move (``created_at`` is the transaction's start instant, which two
tabs can commit in the opposite order: the argument
:class:`~app.models.account_opening.AccountOpening` makes).  So a reading
mistyped today is answered by reading the site again today.

**Its sign is not checked, and that is a statement rather than an omission.**
The walk's own figure goes below zero where a refund takes back more cash back
than is left after a redemption, and the issuer then holds a negative balance
too (:mod:`app.services.balance_at._card_rewards`); a check that refused the
walk's own range could not check it.  ``Numeric(12, 2)`` and NOT NULL are the
constraints the figure has, as for
:attr:`~app.models.account_opening.AccountOpening.opening_equity`.

**Its owner is GUARANTEED rather than maintained**: ``fk_card_cash_back_readings_owner``
holds ``user_id`` equal to the card's owner, the composite key onto
``uq_accounts_id_user`` that :class:`~app.models.credit_card_params
.CreditCardParams` uses.

**The readings outlive a re-type, as the card's terms do.**  A reading is not
card-only (:mod:`app.card_only_infrastructure`): an append-only row could not
be removed to let an account be re-typed, so a card-only rule would make a
card that was ever read impossible to re-type.  Only the card page reads them,
and only for a card with terms, so on any other account they are read by
nothing.

**Append-only through both tiers**: the shared trigger
``budget.refuse_append_only_change`` (:mod:`app.append_only_infrastructure`)
refuses every UPDATE, a DELETE while the card stands and every TRUNCATE; the
listener pair :func:`~app.models.append_only.install_append_only_guards`
installs is the named half.  ``system.audit_log`` records every row.  A
reading goes only with its card (``ON DELETE CASCADE``).

Writes: ONE function, :func:`app.services.card_cash_back_reading.record_reading`,
the card page's door.  Reads: :func:`app.services.card_cash_back_reading.cash_back_check`.
"""

from sqlalchemy.orm import Mapped

from app.extensions import db
from app.models.append_only import (
    AppendOnlyViolation,
    install_append_only_guards,
)
from app.models.columns import AccountId, CreatedAt, OwnerId


class CardCashBackReadingImmutableError(AppendOnlyViolation):
    """Raised when ORM code tries to UPDATE or DELETE a cash back reading.

    A reading is what the issuer's site showed on a day; a wrong one is
    answered by a newer reading, so the record of what was read survives it.
    """


class CardCashBackReading(db.Model):
    """One reading of a card's cash back off the card company's site.

    See the module docstring for what a reading is, why it never resets the
    walk, and which reading the page shows.

    Columns:

      ``account_id`` -- the card, :data:`~app.models.columns.AccountId`'s
          (NOT unique: a card holds any number of readings), and the column
          the append-only trigger's DELETE arm reads.
      ``read_on``    -- the day the figure is the card's cash back at the
          close of, set beside the walk's figure at the close of the same day.
      ``cash_back``  -- the figure the site showed, signed as the walk's
          (positive, earned and not yet redeemed).  ``Decimal`` money.
      ``user_id``    -- :data:`~app.models.columns.OwnerId`'s, held
          equal to the card's owner by ``fk_card_cash_back_readings_owner``.
      ``created_at`` -- the recording instant, which orders nothing.

    No ORM relationship to the account is declared, for the reason
    :class:`~app.models.credit_card_params.CreditCardParams` gives: two
    foreign-key paths reach it, and a backref would add a join to every
    account load for a table most accounts hold no row in.
    """

    account_id: Mapped[AccountId]
    user_id: Mapped[OwnerId]
    created_at: Mapped[CreatedAt]

    __tablename__ = "card_cash_back_readings"
    __table_args__ = (
        # The one read: a card's readings, newest day first.  ``id`` breaks
        # a day's tie from the heap without a key of its own.
        db.Index(
            "idx_card_cash_back_readings_account",
            "account_id",
            "read_on",
        ),
        # This row's owner IS its card's, keyed onto ``uq_accounts_id_user``.
        db.ForeignKeyConstraint(
            ["account_id", "user_id"],
            ["budget.accounts.id", "budget.accounts.user_id"],
            name="fk_card_cash_back_readings_owner",
            ondelete="CASCADE",
        ),
        {"schema": "budget"},
    )

    id = db.Column(db.Integer, primary_key=True)
    read_on = db.Column(db.Date, nullable=False)
    # NO sign CHECK: the module docstring says why the walk's negative range
    # must be storable here.
    cash_back = db.Column(db.Numeric(12, 2), nullable=False)

    def __repr__(self):
        return (
            f"<CardCashBackReading card={self.account_id} "
            f"read_on={self.read_on} cash_back={self.cash_back}>"
        )


install_append_only_guards(
    CardCashBackReading, CardCashBackReadingImmutableError,
)
