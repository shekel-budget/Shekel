"""An owner on Feb 5 2026 who tries a purchase, and may then make it (step#7085).

Paydays are Jan 2, 16 and 30, Feb 13 and 27 2026 and every 14 days on, the last saved one May 8
(``seed_periods``).  Every read pass is held at **Feb 5**, a week into the Jan 30 paycheck.
Checking holds $1,000.00.
"""

from datetime import date
from decimal import Decimal

from app import ref_cache
from app.enums import TxnTypeEnum
from app.extensions import db
from app.services.balance_at import BalanceContext
from app.services.one_time_answer import state_terms, terms_when_added
from app.services.tried_purchase import tried_purchase
from tests._events import bought
from tests._test_helpers import one_off_row_of, paycheck_holding
from tests._typed_balances import say_checking_holds

#: The day every pass is held at.
TODAY = date(2026, 2, 5)


class OwnerTrying:
    """The owner on Feb 5, who tries a purchase and then makes it.

    Attributes:
        checking: His checking account, holding $1,000.00.
        periods: His saved paychecks, payday ascending.
    """

    def __init__(self, seed_user, periods):
        """Stand on the owner's seeded books."""
        self._seeded = seed_user
        self.checking = seed_user["account"]
        self.periods = periods

    def opens(self, tried=None):
        """A read pass held at Feb 5, on what is stored now."""
        return BalanceContext.build(self._seeded["user"].id, as_of=TODAY, tried=tried)

    def types_what_checking_holds(self, holds):
        """Type *holds* for checking on Feb 5."""
        say_checking_holds(self._seeded, holds, TODAY)

    def names(self, account, amount, day, picked=None):
        """A purchase of *amount* from *account* on *day*, on no pass yet."""
        return tried_purchase(account, Decimal(amount), day, self.opens(), picked)

    def trying(self, account, amount, day, picked=None):
        """The pass that holds a purchase of *amount* from *account* on *day*, read afresh."""
        db.session.expire_all()
        return self.opens(self.names(account, amount, day, picked))

    def adds(self, account, amount, day, *, is_envelope=False, is_income=False):
        """One item added for real, as the app's form adds it on Feb 5, still to happen."""
        period = paycheck_holding(self.periods, day)
        kind = TxnTypeEnum.INCOME if is_income else TxnTypeEnum.EXPENSE
        row = one_off_row_of(
            period, name="Bought", amount=amount, is_envelope=is_envelope, due_date=day,
            user_id=self._seeded["user"].id, account_id=account.id,
            scenario_id=self._seeded["scenario"].id,
            transaction_type_id=ref_cache.txn_type_id(kind),
            category_id=self._seeded["categories"]["Groceries"].id,
        )
        state_terms(row, terms_when_added(
            is_income=is_income, payday=period.start_date, today=TODAY,
        ))
        db.session.commit()
        return row

    def swipes(self, card, amount):
        """The same purchase made on *card* on Feb 5, which nobody has seen post."""
        row = self.adds(card, amount, TODAY, is_envelope=True)
        bought(row, Decimal(amount), TODAY)
        db.session.commit()
