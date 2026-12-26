"""Days stated on many records at once ask each account's opening once, of the earliest.

Reconcile ticks a month of purchases in one save.  Asked of each, 47 of them read the same
opening 47 times (measured 2026-12-25).
"""

from datetime import timedelta
from decimal import Decimal

import pytest

from app import ref_cache
from app.enums import TxnTypeEnum
from app.exceptions import ValidationError
from app.extensions import db
from app.services import money_writer
from app.services.cash_ledger import account_opening_fact
from tests._events import bought, purchases_of
from tests._test_helpers import an_entered_day, counting_calls, one_off_row_of

_ONE_DAY = timedelta(days=1)


@pytest.fixture(name="groceries")
def _three_purchases(app, seed_user):
    """An envelope of three $10.00 purchases made the day after the books opened."""
    with app.app_context():
        opened_on = account_opening_fact(seed_user["account"].id).opened_on
        envelope = one_off_row_of(
            seed_user["bootstrap_period"], name="Groceries", amount=Decimal("80.00"),
            user_id=seed_user["user"].id, account_id=seed_user["account"].id,
            scenario_id=seed_user["scenario"].id,
            transaction_type_id=ref_cache.txn_type_id(TxnTypeEnum.EXPENSE),
            is_envelope=True,
        )
        for _ in range(3):
            bought(envelope, Decimal("10.00"), opened_on + _ONE_DAY)
        db.session.commit()
        yield envelope, opened_on


def _bank_days(envelope):
    """The day each purchase is stored with, read fresh; ``None`` for one not seen."""
    db.session.expire_all()
    return [
        None if one.side.bank_day is None else one.side.bank_day.day
        for one in purchases_of(envelope)
    ]


def test_three_purchases_of_one_account_ask_its_opening_once(groceries):
    """Each takes its own day, and one question answers for the three."""
    envelope, opened_on = groceries
    days = [opened_on + _ONE_DAY * after for after in (3, 1, 2)]
    stated = {
        one.ref: an_entered_day(day)
        for one, day in zip(purchases_of(envelope), days, strict=True)
    }

    with counting_calls(
        ("app.services.cash_ledger", "reject_movement_before_books_open"),
    ) as asked:
        money_writer.state_bank_day(stated)
    db.session.commit()

    assert asked == {"reject_movement_before_books_open": 1}
    assert _bank_days(envelope) == days


@pytest.mark.parametrize("early", [0, 1, 2])
def test_one_day_inside_the_opening_refuses_them_all(groceries, early):
    """Wherever it stands among the others, and nothing is written."""
    envelope, opened_on = groceries
    stated = {
        one.ref: an_entered_day(opened_on if place == early else opened_on + _ONE_DAY * 2)
        for place, one in enumerate(purchases_of(envelope))
    }

    with pytest.raises(ValidationError, match=r"books open on"):
        money_writer.state_bank_day(stated)
    db.session.commit()

    assert _bank_days(envelope) == [None, None, None]
