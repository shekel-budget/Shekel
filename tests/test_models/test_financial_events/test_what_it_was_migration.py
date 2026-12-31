"""Migration ``dc7a2556c5de``: each share says whether it was bought, or paid its plan.

step#6239, task#7734.  Before it, a plan's being paid said so for all its money at once.  On
records the app's own doors made, one of each shape there is:

* **up** gives each the answer the old rule worked out, and **down** drops it and nothing else;
* down is refused where the old rule would answer otherwise, and up where it answers for two
  payments of one plan, and neither writes anything.

Every day is counted from the owner's first payday, day 0.
"""

from datetime import date
from decimal import Decimal
from typing import NamedTuple

import pytest
from sqlalchemy import text

from app.extensions import db
from app.models.transaction import Transaction
from tests._empty import EMPTY_LIST
from tests._events import bought, paid, paid_in_part, transferred
from tests._plans import a_plan, day_of, savings_of
from tests._test_helpers import (
    create_transfer,
    leftover_answer_for,
    load_migration_module,
    run_migration_callable,
)

_MIGRATION = load_migration_module("dc7a2556c5de_a_share_says_whether_it_was_bought.py")

#: The next revision, whose rule reads the column: off before it goes, and on after it is back.
_NEXT = load_migration_module("e1098f65e4e1_a_paid_plan_holds_a_payment.py")

#: Whether each share was bought, by what recorded it (:func:`_the_records`).
_WERE_BOUGHT = {
    "a purchase of an open envelope": True,
    "a refund of it": True,
    "a purchase of an envelope closed on what it holds": True,
    "the payment of an envelope closed at one figure": False,
    "the payment of a bill": False,
    "the payment of a deposit": False,
    "a transfer": False,
}

_COLUMN = """
SELECT data_type, is_nullable, column_default FROM information_schema.columns
 WHERE table_schema = 'budget' AND table_name = 'financial_event_shares'
   AND column_name = 'is_purchase'
"""


class _Books(NamedTuple):
    """The plans a case changes, a day the bank took money, and each record's side by its name."""

    rent: Transaction
    phone: Transaction
    day_3: date
    sides: dict[str, int]


@pytest.fixture(name="books")
def _the_records(seed_user):
    """One record of each shape, and a Phone bill that is not paid."""
    day_2, day_3 = day_of(seed_user, 2), day_of(seed_user, 3)
    groceries, dining, gifts = (
        a_plan(seed_user, name, "100.00", is_envelope=True)
        for name in ("Groceries", "Dining", "Gifts")
    )
    rent, phone = a_plan(seed_user, "Rent", "120.00"), a_plan(seed_user, "Phone", "60.00")
    salary = a_plan(seed_user, "Salary", "900.00", is_income=True)
    sent = create_transfer(
        seed_user, seed_user["account"], savings_of(seed_user), seed_user["bootstrap_period"],
        amount=Decimal("50.00"),
    )
    records = {
        "a purchase of an open envelope": bought(groceries, Decimal("25.00"), day_2),
        "a refund of it": bought(groceries, Decimal("-5.00"), day_2),
        "a purchase of an envelope closed on what it holds": bought(
            dining, Decimal("40.00"), day_2,
        ),
        "the payment of an envelope closed at one figure": paid(
            gifts, on=day_3, amount=Decimal("80.00"),
        ),
        "the payment of a bill": paid(rent, on=day_3),
        "the payment of a deposit": paid(salary, on=day_3),
    }
    paid(dining, on=day_3)
    transferred(sent, on=day_3)
    db.session.commit()
    return _Books(
        rent, phone, day_3, {name: one.ref for name, one in records.items()} | {
            "a transfer": sent.event.sides[0].id,
        },
    )


def _down() -> None:
    """Take the column off."""
    def both():
        """In one transaction, so a refusal leaves the next one's rule on."""
        _NEXT.downgrade()
        _MIGRATION.downgrade()

    run_migration_callable(both, db.session)


def _up() -> None:
    """Put it on."""
    def both():
        """In one transaction, as the way down is."""
        _MIGRATION.upgrade()
        _NEXT.upgrade()

    run_migration_callable(both, db.session)


def _shares() -> list[dict]:
    """Every share as it is stored."""
    return [dict(row) for row in db.session.execute(
        text("SELECT * FROM budget.financial_event_shares ORDER BY id"),
    ).mappings()]


def _said(books: _Books) -> dict[str, bool]:
    """What each record's share says of itself."""
    held = {row.id: row.is_purchase for row in db.session.execute(text(
        "SELECT side.id, share.is_purchase FROM budget.financial_event_sides AS side "
        "JOIN budget.financial_event_shares AS share ON share.event_id = side.event_id"
    ))}
    return {name: held[ref] for name, ref in books.sides.items()}


def test_up_gives_each_the_answer_it_had(books):
    """Filled from the plans alone, it is what each act says as it records."""
    assert _said(books) == _WERE_BOUGHT
    before = _shares()

    _down()
    assert db.session.execute(text(_COLUMN)).all() == EMPTY_LIST
    assert _shares() == [
        {name: value for name, value in share.items() if name != "is_purchase"}
        for share in before
    ]
    _up()

    assert db.session.execute(text(_COLUMN)).one() == ("boolean", "NO", None)
    assert _shares() == before


class TestWhatIsRefused:
    """A plan the old rule and the shares would tell two things of."""

    @staticmethod
    def _is_refused(step, plan, held):
        """Expect *step* to refuse, naming *plan* and how many records it holds."""
        before = _shares()
        saying = f"refuses: {plan.name} ({plan.id}) holds {held}.  "
        with pytest.raises(RuntimeError) as caught:
            step()
        db.session.rollback()
        assert saying in str(caught.value)
        assert _shares() == before

    def test_down_with_an_open_bill_paid_in_part(self, books):
        """The old rule calls the $20.00 a purchase."""
        paid_in_part(books.phone, Decimal("20.00"), on=books.day_3)
        db.session.commit()

        self._is_refused(_down, books.phone, 1)

    def test_down_with_a_bill_paid_twice(self, books):
        """The old code reads one payment of a plan, and raises on two.

        $20.00 of the Phone's $60.00, then Paid for the $40.00 left.
        """
        paid_in_part(books.phone, Decimal("20.00"), on=books.day_3)
        paid(books.phone, on=books.day_3)
        db.session.commit()

        self._is_refused(_down, books.phone, 2)

    def test_down_with_a_payment_beside_purchases(self, books):
        """$20.00 of the Phone's $60.00, then the bill made an envelope and $10.00 bought in it."""
        paid_in_part(books.phone, Decimal("20.00"), on=books.day_3)
        books.phone.template.leftover_answer_id = leftover_answer_for(is_envelope=True)
        db.session.commit()
        bought(books.phone, Decimal("10.00"), books.day_3)
        db.session.commit()

        self._is_refused(_down, books.phone, 2)

    def test_up_with_a_bill_paid_twice(self, books):
        """No act of the older code records it, and nothing says which of the two paid the bill."""
        _down()
        db.session.execute(text(
            "WITH made AS (INSERT INTO budget.financial_events "
            "(owner_id, recorded_by_id, occurred_on, description) "
            "SELECT user_id, user_id, :day, 'Rent' FROM budget.transactions WHERE id = :rent "
            "RETURNING id, owner_id), "
            "side AS (INSERT INTO budget.financial_event_sides (event_id, owner_id, account_id) "
            "SELECT made.id, made.owner_id, plan.account_id "
            "FROM made, budget.transactions AS plan WHERE plan.id = :rent) "
            "INSERT INTO budget.financial_event_shares "
            "(event_id, owner_id, transaction_id, amount) "
            "SELECT id, owner_id, :rent, 1.00 FROM made"
        ), {"rent": books.rent.id, "day": books.day_3})
        db.session.commit()

        self._is_refused(_up, books.rent, 2)
