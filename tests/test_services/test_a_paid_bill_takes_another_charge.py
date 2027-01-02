"""
Shekel Budget App -- a bill already Paid takes one more payment, and stays Paid

step#8039.  The bank took a planned bill in two charges, and the second is found once the first
has paid it.  ``pay_further`` records it beside the first, so the bill reads what both came to
and nothing else of it moves.

**The example**: Electric, ``$120.00``, due Jan 16, read on Jan 20, with checking at $1,000.00
(``tests/_electric_in_parts.py``).  It is marked Paid at the ``$70.00`` the bank took on Jan 17,
and ``$50.00`` more goes out on Jan 19.  The bank line that says so is
``test_statement_match/test_bill_charge``'s.
"""

from datetime import date
from decimal import Decimal

import pytest

from app.enums import StatusEnum
from app.exceptions import ValidationError
from app.extensions import db
from app.services import transaction_service
from app.services.status_seam import Settlement
from tests._card_charges import press_credit
from tests._cards import add_card, add_savings
from tests._electric_in_parts import (
    FIFTY,
    JAN_17,
    JAN_20,
    SEVENTY,
    electric_planned,
    held,
    paychecks_end,
    seventy_paid,
    stands_at,
)
from tests._events import paid, paid_in_part, payments_of
from tests._test_helpers import (
    add_txn,
    an_entered_day,
    freeze_today,
    generate_row_of,
    make_expense_template,
)

_JAN_19 = date(2026, 1, 19)
_JAN_21 = date(2026, 1, 21)


@pytest.fixture(name="electric")
def _electric(seed_user, seed_periods, monkeypatch):
    """Electric, $120.00 and nothing paid, read on Jan 20."""
    freeze_today(monkeypatch, JAN_20)
    return electric_planned(seed_user, seed_periods)


@pytest.fixture(name="paid_short")
def _paid_short(electric):
    """Electric Paid at the $70.00 the bank took on Jan 17."""
    paid(electric, on=JAN_17, amount=SEVENTY)
    db.session.commit()
    return electric


def _charge(bill, account, amount=FIFTY, on=_JAN_19):
    """Add a charge of *amount* on *account* to *bill*, committed."""
    recorded = transaction_service.pay_further(
        bill, amount=amount, settle_day=an_entered_day(on), account_id=account.id,
    )
    db.session.commit()
    return recorded


class TestTheSecondCharge:
    """What it records, and what it leaves alone."""

    def test_the_bill_holds_both_and_stays_paid(self, paid_short):
        """$1,000.00 - $70.00 is $930.00, and $50.00 more is $880.00."""
        assert paychecks_end(paid_short) == Decimal("930.00")

        recorded = _charge(paid_short, paid_short.account)

        assert held(paid_short) == [(JAN_17, SEVENTY), (_JAN_19, FIFTY)]
        assert recorded.side_ids == (payments_of(paid_short)[1].ref,)
        assert stands_at(paid_short, StatusEnum.DONE)
        assert paid_short.closed_on is None
        assert paychecks_end(paid_short) == Decimal("880.00")

    def test_two_that_come_to_more_than_was_planned(self, paid_short):
        """$70.00 and $60.00 are $130.00 of $120.00, as one charge of $130.00 would be."""
        _charge(paid_short, paid_short.account, amount=Decimal("60.00"))

        assert sum(amount for _day, amount in held(paid_short)) == Decimal("130.00")
        assert paychecks_end(paid_short) == Decimal("870.00")

    def test_a_third(self, paid_short):
        """$70.00, $50.00 and $5.00: $1,000.00 - $125.00."""
        _charge(paid_short, paid_short.account)
        _charge(paid_short, paid_short.account, amount=Decimal("5.00"))

        assert [amount for _day, amount in held(paid_short)] == [
            SEVENTY, FIFTY, Decimal("5.00"),
        ]
        assert paychecks_end(paid_short) == Decimal("875.00")

    def test_a_bill_closed_with_nothing_left_keeps_the_day_it_was_closed(self, electric):
        """$70.00 and $50.00 paid in parts, closed on Jan 20 with $0.00 left, then $5.00 more."""
        seventy_paid(electric)
        paid_in_part(electric, FIFTY, on=_JAN_19)
        paid(electric, on=JAN_20)
        db.session.commit()
        assert electric.closed_on == JAN_20

        _charge(electric, electric.account, amount=Decimal("5.00"))

        assert electric.closed_on == JAN_20
        assert stands_at(electric, StatusEnum.DONE)
        assert sum(amount for _day, amount in held(electric)) == Decimal("125.00")

    def test_a_bill_on_the_card_takes_it_on_the_card(self, seed_user, electric):
        """The card's second charge is owed on the card, and checking still has $1,000.00."""
        card = add_card(seed_user)
        press_credit(electric, card_account_id=card.id)

        _charge(electric, card, amount=Decimal("5.00"), on=JAN_20)

        assert [one.side.account_id for one in payments_of(electric)] == [card.id, card.id]
        assert stands_at(electric, StatusEnum.DONE)
        assert paychecks_end(electric) == Decimal("1000.00")


class TestWhatTakesNone:
    """Each is refused, and holds what it held."""

    @staticmethod
    def _refused(row, account, says, **charge):
        """Charging *row* on *account* is refused in these words and records nothing."""
        before = held(row)
        with pytest.raises(ValidationError, match=says):
            _charge(row, account, **charge)
        db.session.rollback()
        assert held(row) == before

    def test_a_bill_still_to_be_paid(self, electric):
        """Its next payment is a part of it, or pays it."""
        self._refused(electric, electric.account, "Electric is not a paid bill")

    def test_a_deposit(self, seed_user, seed_periods, monkeypatch):
        """Money that came in cost nothing."""
        freeze_today(monkeypatch, JAN_20)
        refund = add_txn(
            db.session, seed_user, seed_periods[1], "Refund", "120.00", is_income=True,
        )
        paid(refund, on=JAN_17)
        db.session.commit()

        self._refused(refund, refund.account, "Refund is not a paid bill")

    def test_an_envelope(self, seed_user, seed_periods, monkeypatch):
        """Closed at one amount with nothing listed, it is Paid and holds a payment."""
        freeze_today(monkeypatch, JAN_20)
        gas = generate_row_of(
            make_expense_template(
                db.session, seed_user, amount="80.00", name="Gas",
                category_key="Groceries", is_envelope=True,
            ),
            seed_periods[1],
        )
        paid(gas, on=JAN_17)
        db.session.commit()

        self._refused(gas, gas.account, "Gas takes purchases")

    def test_a_deleted_bill(self, electric):
        """It says it was deleted, not that it is unpaid."""
        electric.is_deleted = True
        db.session.commit()

        self._refused(electric, electric.account, "was deleted")

    def test_an_account_it_was_not_paid_from(self, seed_user, paid_short):
        """Savings took none of it."""
        self._refused(
            paid_short, add_savings(seed_user), "Electric was not paid from this account",
        )

    def test_a_day_that_has_not_come(self, paid_short):
        """Nothing has gone out on Jan 21 when it is Jan 20."""
        self._refused(paid_short, paid_short.account, "2026-01-21", on=_JAN_21)


@pytest.mark.parametrize("amount", [None, Decimal("0.00")])
def test_a_further_payment_is_of_some_money(amount):
    """One of nothing would be no payment beside the others."""
    with pytest.raises(ValueError, match="A further payment is of some money"):
        Settlement(amount, further=True)
