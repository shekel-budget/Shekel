"""When a row of the plan is due: the day somebody gave it, and the day it shows.

:class:`DueDatedMixin` is what :class:`~app.models.transaction.Transaction` and
:class:`~app.models.transfer.Transfer` share about both (step#6536).
"""

from datetime import date
from typing import ClassVar

from sqlalchemy import ColumnElement, case, func, inspect, select
from sqlalchemy.ext.hybrid import hybrid_property
from sqlalchemy.orm import MappedSQLExpression, column_property, declared_attr

from app.extensions import db
from app.models.pay_period import PayPeriod
from app.utils.due_days import day_a_row_shows, day_before_its_card


class DueDatedMixin:
    """The due date every reader asks for, over the one somebody gave.

    The two are different facts, so they have different names.  ``stated_due_date`` is
    the column ``due_date``: the day the owner, the bank or a schedule gave the row, or
    the one written on a card's bill for the card to count it from (ruling#2965,
    ruling#2976); empty where there is none, and the one a writer names.
    :attr:`due_date` is what a
    page shows, and **it cannot be assigned**: an edit that read
    it and wrote it back would turn a day the app worked out into one the owner gave.
    """

    #: The model's column naming the definition a row is of.
    _definition_key: ClassVar[str]

    #: A day somebody gave.  NULL says nobody did (ruling#6883), and :attr:`due_date`
    #: answers for it.  A schedule gives every row it makes one.
    stated_due_date = db.Column("due_date", db.Date, nullable=True)

    #: The day the row came onto the card it is on (**ruling#4836**); a transfer's card is the
    #: one it pays.  A card counts a row from its date, so a repeating row is due the later of
    #: this day and the one its rule gives it (``due_days.day_on_a_card``), and each
    #: regeneration works that date out again from here; the recurrence engine writes it
    #: (``card_row_dates.RowDating``, which says which day it is).  A one-off nobody gave a day
    #: is due the later of this day and its paycheck's first (``due_days.day_a_row_shows``,
    #: step#6536): the door that adds or moves it writes this.
    #:
    #: NULL where no card has counted the row from its date.  A repeating row off a card, an
    #: envelope on one, and a card's own worked-out payment, whose rows its repeat places
    #: (ruling#2669, ruling#2671), hold none.  A one-off nobody gave a day keeps its own as it
    #: leaves the card or becomes an envelope, since that may be the day it is due.
    on_card_from = db.Column(db.Date, nullable=True)

    #: The day the row's repeat gave it on the date it ANSWERS (**ruling#5109**): written with
    #: the row, and written again only where its schedule moves it to another date (``put_on``,
    #: ruling#5682, task#6412).  Nothing else changes it: not a move by hand, not an edit that
    #: leaves it on its date, not a card moving :attr:`due_date` later.  It says which paycheck
    #: its repeat funded the row from, the one holding this day (``recurrence._row_day.date_row``
    #: answers the occurrence inside its paycheck, or that paycheck's payday).  An edit
    #: overwrites the repeat that placed the row, so no later read of the repeat can answer
    #: that, and an edit must not delete a bill left over from an ended paycheck
    #: (**ruling#4960**): its pass asks this (``GenerationSchedule.is_left_over``).
    #:
    #: A DATE, not a ``pay_periods.id``: a schedule change deletes and re-creates paychecks.
    #:
    #: NULL on a row no schedule wrote, took in or kept.  **On a transaction this is WHETHER a
    #: schedule wrote it** (:attr:`Transaction.recurs`, task#8006), which its item cannot say:
    #: an item that repeats holds rows somebody added by themselves beside its schedule's.  The
    #: day given to one of those stands for it until a schedule's line takes the row in as its
    #: item first repeats (``line_start.begin_the_line``), which saves the day here
    #: (``ck_transactions_place_has_a_first_day``).
    first_due_on = db.Column(db.Date, nullable=True)

    @declared_attr
    @classmethod
    def __payday_as_loaded(cls) -> MappedSQLExpression[date]:
        """The first day of the paycheck this row names, read in the row's own ``SELECT``.

        Loaded with the row because an undated row asks for it wherever its day is read:
        fetched on asking, a fold over ten paychecks of plan read ``budget.pay_periods``
        eleven times (measured 2026-12-24).  :attr:`payday` is its one reader.

        ``correlate_except`` keeps the paycheck the look-up's own, so a query that joins
        ``budget.pay_periods`` itself does not lend this one its row.
        """
        return column_property(
            select(PayPeriod.start_date)
            .where(PayPeriod.id == cls.pay_period_id)
            .correlate_except(PayPeriod)
            .scalar_subquery()
        )

    @hybrid_property
    def due_date(self) -> date | None:
        """The day this row is due.

        The day given, else the first day of the paycheck it is in, or the day it came
        onto its card where that is later: a card counts a row from its due date, so
        one added after its paycheck began is due the day it was added (ruling#2965).

        ``None`` only on a transfer with no definition and no day given, whose loan
        reads that as its own monthly day
        (:func:`~app.services.loan_loaders.loan_payment_due_date`).

        A hybrid so that a query filters and sorts on it by the class name.  To date a
        row, write ``stated_due_date``.
        """
        if self.stated_due_date is not None:
            return self.stated_due_date
        if getattr(self, self._definition_key) is None:
            return None
        return day_a_row_shows(None, self.payday, self.on_card_from)

    @due_date.inplace.expression
    @classmethod
    def _due_date_in_sql(cls) -> ColumnElement[date | None]:
        """:attr:`due_date` for a query: the same three answers, in the same order.

        PostgreSQL's ``GREATEST`` passes over a NULL, so a row off a card takes its
        payday.
        """
        return func.coalesce(
            cls.stated_due_date,
            case((
                getattr(cls, cls._definition_key).is_not(None),
                func.greatest(cls.payday, cls.on_card_from),
            )),
        )

    @property
    def day_off_a_card(self) -> date | None:
        """The day this row would be due with no card dating it later.

        **The day that says which account it is on** (step#5218): an item moved to a card
        from Mar 1 has Feb 25's bill on the account it left, and the card's own later date
        cannot be asked first, since whether the row is on the card is what the answer says.

        :func:`~app.utils.due_days.day_before_its_card`'s answer.  A row nobody gave a day
        is asked by its paycheck's first day; ``None`` where :attr:`due_date` is.
        """
        if self.due_date is None:
            return None
        if self.stated_due_date is None:
            return self.payday
        return day_before_its_card(
            self.due_date, given=self.first_due_on, on_card_from=self.on_card_from,
        )

    @property
    def priced_on(self) -> date | None:
        """The day this row's price is read on, where its definition's prices give it one.

        **The day it is due, but for the one a card dated it later** (a Decision on
        step#5218).  $100.00 due Jan 7 and $120.00 from Jan 15, moved onto a card on Jan
        28: the card counts it from Jan 28 (ruling#2965), and it is Jan 7's $100.00 still.

        A row nobody gave a day is priced on the one it shows; ``None`` where
        :attr:`due_date` is.
        """
        return self.due_date if self.stated_due_date is None else self.day_off_a_card

    @hybrid_property
    def payday(self) -> date:
        """The first day of the paycheck this row is in NOW.

        The day loaded with the row answers for a saved row still in the paycheck it was
        loaded in: the one act that puts a payday on another day lets go of every row it had
        loaded (``pay_period_write.move_payday``).  A row whose
        ``pay_period_id`` was just written, and one not saved yet, fetch the paycheck
        they name: the doors that move a row ask what it takes in its new one before
        they save it.  A bulk ``UPDATE`` of the column writes past the row, so a door
        that makes one expires the rows it moved
        (``carry_forward_service._discrete._move_discrete_rows``).
        """
        if inspect(self).attrs.pay_period_id.history.has_changes():
            return db.session.get(PayPeriod, self.pay_period_id).start_date
        return self.__payday_as_loaded

    @payday.inplace.expression
    @classmethod
    def _payday_in_sql(cls) -> ColumnElement[date]:
        """:attr:`payday` for a query: the column loaded with the row."""
        return cls.__payday_as_loaded
