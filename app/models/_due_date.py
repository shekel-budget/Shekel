"""When a row of the plan is due: the day somebody gave it, and the day it shows.

:class:`DueDatedMixin` is what :class:`~app.models.transaction.Transaction` and
:class:`~app.models.transfer.Transfer` share about both.  Each model declares its own
column, since the two tables differ on whether one may be empty.
"""

from datetime import date

from sqlalchemy.ext.hybrid import hybrid_property

from app.extensions import db
from app.models.pay_period import PayPeriod


class DueDatedMixin:
    """The due date every reader asks for, over the one a writer states.

    The two are different facts, so they have different names.  ``stated_due_date`` is
    the column ``due_date``: the day the owner, the bank or a schedule gave the row, and
    the one a writer names.  :attr:`due_date` is what a page shows and a price is read
    on, and **it cannot be assigned**: an edit that read it and wrote it back would turn
    a day the app worked out into one the owner gave.
    """

    @hybrid_property
    def due_date(self) -> date | None:
        """The day this row is due; ``None`` only on a transfer with no definition.

        A hybrid so that a query filters and sorts on it by the class name, as
        ``Transaction.estimated_amount`` is.  To date a row, write
        ``stated_due_date``.
        """
        return self.stated_due_date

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
