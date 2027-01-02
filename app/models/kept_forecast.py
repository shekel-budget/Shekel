"""
Shekel Budget App -- Kept Forecast Models (budget schema)

**What Shekel showed for the paychecks ahead, written down on a payday** (step#7101), so a
later balance it showed can be set beside what the account came to, and what made the
difference can be named.

A balance shown for a later paycheck is worked out on each read, from a plan that changes with
every bill and by code that changes too.  Once either does, the figure shown is gone.  So one
is written down as it is shown, as everything it is made of
(:func:`app.services.balance_at.itemized_steps`)::

    KeptForecast       one account's plan as it stood on a day, and the last day it reaches
      KeptForecastItem   one thing its balances are made of, and what it had moved by that day
        KeptForecastMove   one amount of it still to come, and the day it was planned for

**The balance shown for a day is not stored, since it is these added up**: what every item had
moved, plus each amount planned by that day.

**It is a fact of its day and never a second home of a balance** (``CLAUDE.md`` rule 14).
Nothing reads one into a balance, a plan or a payment, and what a paycheck came to is worked
out from today's records on each view, never written beside it.

**It points at no item and at no paycheck**, by a key.  A key would stop an item's delete or
blank the record, and the record would stop a pay schedule's rebuild or go with it.  An item is
kept by its number and the name it had, and a number is never used again, so a deleted item's
can only mean that item, or the one it was joined into (:mod:`app.models.joined_item`).  A
bill's and a transfer's numbers are two tables' and do collide, so each has a column of its own.

**Append-only through both tiers.**  A figure that could be edited would grade itself.  The
shared trigger ``budget.refuse_append_only_change`` (:mod:`app.append_only_infrastructure`)
refuses every UPDATE and TRUNCATE, and a DELETE unless the account goes; the two lower tables
hold no account and ask whether the row above them still stands.  The listener pair
:func:`~app.models.append_only.install_append_only_guards` installs is the named half, and
``system.audit_log`` records every row.
"""

from sqlalchemy.orm import Mapped

from app.extensions import db
from app.models.append_only import (
    AppendOnlyViolation,
    install_append_only_guards,
)
from app.models.columns import AccountId, CreatedAt


class KeptForecastImmutableError(AppendOnlyViolation):
    """Raised when ORM code tries to UPDATE or DELETE any part of a forecast written down."""


class KeptForecast(db.Model):
    """One account's plan ahead, as Shekel showed it at the close of a day.

    Columns:

      ``account_id`` -- the account it is of, which it goes with (ON DELETE CASCADE).
      ``kept_on``    -- the day it was written down: what had moved ends here and what was
          planned begins.  One a day an account (``uq_kept_forecasts_account_id_kept_on``).
      ``reaches_to`` -- the last day it speaks for, the end of the last paycheck saved then.  A
          later day's balance was an estimate, and this says nothing of it.
      ``created_at`` -- when it was written.
    """

    account_id: Mapped[AccountId]
    created_at: Mapped[CreatedAt]

    __tablename__ = "kept_forecasts"
    __table_args__ = (
        # Also what an account's forecasts are read by, in the order they were kept.
        db.UniqueConstraint(
            "account_id", "kept_on", name="uq_kept_forecasts_account_id_kept_on",
        ),
        db.CheckConstraint(
            "reaches_to >= kept_on", name="ck_kept_forecasts_reaches_its_own_day",
        ),
        {"schema": "budget"},
    )

    id = db.Column(db.Integer, primary_key=True)
    kept_on = db.Column(db.Date, nullable=False)
    reaches_to = db.Column(db.Date, nullable=False)

    items = db.relationship(
        "KeptForecastItem", back_populates="forecast", passive_deletes=True,
    )

    def __repr__(self):
        return (
            f"<KeptForecast account={self.account_id} kept_on={self.kept_on} "
            f"reaches_to={self.reaches_to}>"
        )


class KeptForecastItem(db.Model):
    """One thing a forecast's balances are made of: an item, or money no item holds.

    Columns:

      ``forecast_id``             -- the forecast it is part of, which it goes with.
      ``transaction_template_id`` -- the bill or income it is, by number and no key.
      ``transfer_template_id``    -- the transfer it is, the same way.
      ``transfer_id``             -- one transfer that repeats nothing and belongs to nothing
          else, by its own number.
      ``money_kind_id``           -- which money no item holds
          (:class:`app.enums.ItemlessMoneyEnum`): what the account opened with is one.
      ``name``                    -- what the item was called that day, shown once it is gone;
          NULL for money no item holds, whose kind says what it is.
      ``moved``                   -- what it had moved the account by, in all, through the day
          the forecast was kept: signed into the account, $0.00 for one still wholly to come.

    Exactly one of the four says what it is, and a forecast holds each thing once.
    """

    __tablename__ = "kept_forecast_items"
    __table_args__ = (
        db.CheckConstraint(
            "num_nonnulls(transaction_template_id, transfer_template_id, transfer_id, "
            "money_kind_id) = 1",
            name="ck_kept_forecast_items_is_one_thing",
        ),
        db.CheckConstraint(
            "(name IS NULL) = (money_kind_id IS NOT NULL)",
            name="ck_kept_forecast_items_an_item_has_its_name",
        ),
        # Also what a forecast's items are read by.
        db.UniqueConstraint(
            "forecast_id", "transaction_template_id", "transfer_template_id", "transfer_id",
            "money_kind_id",
            name="uq_kept_forecast_items_once_a_forecast",
            postgresql_nulls_not_distinct=True,
        ),
        {"schema": "budget"},
    )

    id = db.Column(db.Integer, primary_key=True)
    forecast_id = db.Column(
        db.Integer,
        db.ForeignKey(
            "budget.kept_forecasts.id", name="fk_kept_forecast_items_forecast_id",
            ondelete="CASCADE",
        ),
        nullable=False,
    )
    # NULL but for the one of the four that says what this is
    # (``ck_kept_forecast_items_is_one_thing``).
    transaction_template_id = db.Column(db.Integer, nullable=True)
    transfer_template_id = db.Column(db.Integer, nullable=True)
    transfer_id = db.Column(db.Integer, nullable=True)
    money_kind_id = db.Column(
        db.Integer,
        db.ForeignKey(
            "ref.itemless_money_kinds.id", name="fk_kept_forecast_items_money_kind_id",
            ondelete="RESTRICT",
        ),
        nullable=True,
    )
    name = db.Column(db.String(200), nullable=True)
    # No sign CHECK: money in is above zero and money out below it.
    moved = db.Column(db.Numeric(12, 2), nullable=False)

    forecast = db.relationship("KeptForecast", back_populates="items")
    moves = db.relationship(
        "KeptForecastMove", back_populates="item", passive_deletes=True,
    )

    def __repr__(self):
        return (
            f"<KeptForecastItem forecast={self.forecast_id} "
            f"bill={self.transaction_template_id} transfer={self.transfer_template_id} "
            f"one_transfer={self.transfer_id} kind={self.money_kind_id} moved={self.moved}>"
        )


class KeptForecastMove(db.Model):
    """One amount still to come when a forecast was kept, and the day it was planned for.

    Columns:

      ``item_id``       -- what it is of, which it goes with.
      ``place_in_line`` -- which of its item's occurrences it is, the 3rd Electricity bill, by
          its place in the item's line (:class:`app.services.unpaid_item.ItemKey`).
      ``record_id``     -- the occurrence's own row, by number and no key, where it has no
          place: a one-time item.
      ``lands_on``      -- the day the balance was to take it in.
      ``amount``        -- what it was to move the account by, signed into it.  $0.00 is kept:
          an item planned at nothing was there, and what it later costs was not added since.

    Neither number is set for money no item holds, and for a transfer that belongs to nothing
    else, which is its own one occurrence and is named by its item's row.  An occurrence has one
    amount for each day it lands on.
    """

    __tablename__ = "kept_forecast_moves"
    __table_args__ = (
        db.CheckConstraint(
            "num_nonnulls(place_in_line, record_id) <= 1",
            name="ck_kept_forecast_moves_one_occurrence",
        ),
        db.CheckConstraint(
            "place_in_line >= 1", name="ck_kept_forecast_moves_positive_place_in_line",
        ),
        # Also what an item's planned amounts are read by.
        db.UniqueConstraint(
            "item_id", "place_in_line", "record_id", "lands_on",
            name="uq_kept_forecast_moves_once_a_day",
            postgresql_nulls_not_distinct=True,
        ),
        {"schema": "budget"},
    )

    id = db.Column(db.Integer, primary_key=True)
    item_id = db.Column(
        db.Integer,
        db.ForeignKey(
            "budget.kept_forecast_items.id", name="fk_kept_forecast_moves_item_id",
            ondelete="CASCADE",
        ),
        nullable=False,
    )
    # NULL where the class docstring says its item has no line, or it no place there.
    place_in_line = db.Column(db.Integer, nullable=True)
    record_id = db.Column(db.Integer, nullable=True)
    lands_on = db.Column(db.Date, nullable=False)
    # No sign CHECK: money in is above zero and money out below it.
    amount = db.Column(db.Numeric(12, 2), nullable=False)

    item = db.relationship("KeptForecastItem", back_populates="moves")

    def __repr__(self):
        return (
            f"<KeptForecastMove item={self.item_id} place={self.place_in_line} "
            f"record={self.record_id} lands_on={self.lands_on} amount={self.amount}>"
        )


for _part in (KeptForecast, KeptForecastItem, KeptForecastMove):
    install_append_only_guards(_part, KeptForecastImmutableError)
