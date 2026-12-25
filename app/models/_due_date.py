"""When a row of the plan is due: the day somebody gave it, and the day it shows.

:class:`DueDatedMixin` is what :class:`~app.models.transaction.Transaction` and
:class:`~app.models.transfer.Transfer` share about both (step#6536).
"""

from datetime import date
from typing import ClassVar

from sqlalchemy import ColumnElement, case, func, select
from sqlalchemy.ext.hybrid import hybrid_property
from sqlalchemy.orm import aliased

from app.extensions import db
from app.models.pay_period import PayPeriod


class DueDatedMixin:
    """The due date every reader asks for, over the one somebody gave.

    The two are different facts, so they have different names.  ``stated_due_date`` is
    the column ``due_date``: the day the owner, the bank or a schedule gave the row,
    empty where none was given, and the one a writer names.  :attr:`due_date` is what a
    page shows and a price is read on, and **it cannot be assigned**: an edit that read
    it and wrote it back would turn a day the app worked out into one the owner gave.
    """

    #: The model's column naming the definition a row is of.
    _definition_key: ClassVar[str]

    #: A day somebody gave.  NULL says nobody did (ruling#6883), and :attr:`due_date`
    #: answers for it.  A schedule gives every row it makes one.
    stated_due_date = db.Column("due_date", db.Date, nullable=True)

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
        if self.on_card_from is None:
            return self.payday
        return max(self.payday, self.on_card_from)

    @due_date.inplace.expression
    @classmethod
    def _due_date_in_sql(cls) -> ColumnElement[date | None]:
        """:attr:`due_date` for a query: the same three answers, in the same order.

        The paycheck is read under a name of its own, so a query that joins
        ``budget.pay_periods`` itself does not lend this one its row.  PostgreSQL's
        ``GREATEST`` passes over a NULL, so a row off a card takes its payday.
        """
        paycheck = aliased(PayPeriod)
        payday = (
            select(paycheck.start_date)
            .where(paycheck.id == cls.pay_period_id)
            .scalar_subquery()
        )
        return func.coalesce(
            cls.stated_due_date,
            case((
                getattr(cls, cls._definition_key).is_not(None),
                func.greatest(payday, cls.on_card_from),
            )),
        )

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
