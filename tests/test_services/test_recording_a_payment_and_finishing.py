"""
Shekel Budget App -- recording a payment is one act, and finishing the bill is another

step#6239.  ``pay_in_part`` records what was paid and leaves the rest to come; Paid records what
is left and finishes.  An envelope takes no part payment and closes on its purchases, and one
closed at a single amount gives it up to the first purchase added since.

**The example**: Electric, ``$120.00``, due Jan 16, read on Jan 20, with checking at $1,000.00
(``tests/_electric_in_parts.py``).  What a part-paid bill still comes to is
``test_a_bill_paid_in_part``'s, and what each of several payments does is
``test_a_bill_paid_in_several``'s.
"""

from decimal import Decimal

import pytest

from app import ref_cache
from app.enums import StatusEnum
from app.exceptions import ValidationError
from app.extensions import db
from app.services import transaction_service
from app.services.row_valuation import settled_figure
from tests._cards import add_card, add_savings
from tests._electric_in_parts import (
    FIFTY,
    JAN_16,
    JAN_17,
    JAN_20,
    SEVENTY,
    electric_planned,
    held,
    left_of,
    paychecks_end,
    seventy_paid,
    stands_at,
)
from tests._events import (
    bought,
    paid,
    paid_in_part,
    payment_of,
    payments_of,
    purchases_of,
)
from tests._test_helpers import (
    add_txn,
    an_entered_day,
    freeze_today,
    generate_row_of,
    leftover_answer_for,
    make_expense_template,
)

_HUNDRED = Decimal("100.00")
_TWENTY = Decimal("20.00")


@pytest.fixture(name="electric")
def _electric(seed_user, seed_periods, monkeypatch):
    """Electric, $120.00 and nothing paid, read on Jan 20."""
    freeze_today(monkeypatch, JAN_20)
    return electric_planned(seed_user, seed_periods)


@pytest.fixture(name="part_paid")
def _part_paid(electric):
    """Electric with $70.00 of its $120.00 paid on Jan 17."""
    return seventy_paid(electric)


@pytest.fixture(name="groceries")
def _groceries(seed_user, seed_periods, monkeypatch):
    """A $100.00 Groceries envelope in the paycheck of Jan 16, nothing bought, on Jan 20."""
    freeze_today(monkeypatch, JAN_20)
    row = generate_row_of(
        make_expense_template(
            db.session, seed_user, amount="100.00", name="Groceries",
            category_key="Groceries", is_envelope=True,
        ),
        seed_periods[1],
    )
    db.session.commit()
    return row


class TestAPartPayment:
    """What it records, and that it finishes nothing."""

    def test_from_another_account_on_a_day_nobody_named(self, seed_user, electric):
        """$70.00 from Savings, today's: checking is to pay the $50.00 left, 1000 - 50."""
        savings = add_savings(seed_user)

        transaction_service.pay_in_part(electric, amount=SEVENTY, tender_account_id=savings.id)
        db.session.commit()

        assert held(electric) == [(JAN_20, SEVENTY)]
        assert payment_of(electric).side.account_id == savings.id
        assert stands_at(electric, StatusEnum.PROJECTED)
        assert left_of(electric) == FIFTY
        assert paychecks_end(electric) == Decimal("950.00")

    @pytest.mark.parametrize("status", [StatusEnum.DONE, StatusEnum.CANCELLED])
    def test_a_bill_that_is_not_open_takes_none(self, electric, status):
        """Paid, it owes nothing more; cancelled, it was never to be paid."""
        transaction_service.apply_requested_status(electric, ref_cache.status_id(status))
        db.session.commit()
        before = held(electric)

        with pytest.raises(ValidationError, match="Electric is not waiting to be paid"):
            transaction_service.pay_in_part(electric, amount=SEVENTY)

        assert held(electric) == before

    def test_a_deposit_is_refused_in_its_own_word(self, seed_user, seed_periods, monkeypatch):
        """Received once, a refund is not waiting to be received."""
        freeze_today(monkeypatch, JAN_20)
        refund = add_txn(
            db.session, seed_user, seed_periods[1], "Refund", "120.00", is_income=True,
        )
        paid(refund)

        with pytest.raises(ValidationError, match="Refund is not waiting to be received"):
            transaction_service.pay_in_part(refund, amount=SEVENTY)

    def test_an_envelope_takes_none(self, groceries):
        """What was spent on it is a purchase."""
        with pytest.raises(
            ValidationError, match="Groceries takes purchases, so what was spent on it is added",
        ):
            transaction_service.pay_in_part(groceries, amount=_TWENTY)

        assert not held(groceries)

    def test_nothing_is_no_payment(self, electric):
        """$0.00 says nobody paid anything."""
        with pytest.raises(ValidationError, match="Type how much of Electric was paid"):
            transaction_service.pay_in_part(electric, amount=Decimal("0.00"))

        assert not held(electric)

    def test_it_is_put_on_no_card(self, seed_user, electric):
        """Credit puts the whole bill on one, and is the one act that does."""
        card = add_card(seed_user)

        with pytest.raises(ValidationError, match="'Visa' is a credit card, so a payment cannot"):
            transaction_service.pay_in_part(
                electric, amount=SEVENTY, tender_account_id=card.id,
            )

        assert not held(electric)


def test_paid_on_a_bill_holding_purchases_records_what_is_left_beside_them(groceries):
    """$20.00 bought of $100.00: $80.00 is recorded, and the bill cost its $100.00.

    No page makes such a bill: it is staged as an envelope made a bill past the doors.
    """
    bought(groceries, _TWENTY, JAN_17)
    groceries.template.leftover_answer_id = leftover_answer_for()
    db.session.commit()

    transaction_service.settle_transaction(groceries)
    db.session.commit()

    assert held(groceries) == [(JAN_20, Decimal("80.00"))]
    assert [one.amount for one in purchases_of(groceries)] == [_TWENTY]
    assert settled_figure(groceries) == _HUNDRED
    assert stands_at(groceries, StatusEnum.DONE)


class TestCorrectingAnOpenBillsPayment:
    """The $70.00 is corrected as it stands, and the bill stays unpaid."""

    @staticmethod
    def _save(row, day=None, **stated):
        """Save what is said of one payment, the bill's status as it is."""
        transaction_service.apply_requested_status(
            row, row.status_id, settle_day=None if day is None else an_entered_day(day),
            stated=transaction_service.StatedRecord(
                payment_id=payments_of(row)[0].ref, **stated,
            ),
        )
        db.session.commit()

    def test_its_amount(self, part_paid):
        """It was $65.00: $55.00 is left, and the paycheck still ends at 1000 - 120."""
        before = part_paid.version_id

        self._save(part_paid, figure=Decimal("65.00"))

        assert held(part_paid) == [(JAN_17, Decimal("65.00"))]
        assert left_of(part_paid) == Decimal("55.00")
        assert paychecks_end(part_paid) == Decimal("880.00")
        assert stands_at(part_paid, StatusEnum.PROJECTED)
        assert part_paid.version_id > before, "a page drawn before is told"

    def test_its_day(self, part_paid):
        """The bank took it on Jan 16."""
        self._save(part_paid, JAN_16)

        assert held(part_paid) == [(JAN_16, SEVENTY)]
        assert left_of(part_paid) == FIFTY

    def test_its_account(self, seed_user, part_paid):
        """It came out of Savings: checking is to pay the $50.00 alone, 1000 - 50."""
        savings = add_savings(seed_user)

        self._save(part_paid, tender_account_id=savings.id)

        assert payment_of(part_paid).side.account_id == savings.id
        assert paychecks_end(part_paid) == Decimal("950.00")

    def test_not_to_nothing(self, part_paid):
        """$0.00 would leave the bill as if nothing had been paid, which is what an undo says."""
        with pytest.raises(ValidationError) as refused:
            self._save(part_paid, figure=Decimal("0.00"))
        db.session.rollback()

        assert str(refused.value) == (
            "Electric is not paid yet, so its amount cannot be $0.00. If no money moved, undo "
            "the payment; if it did, type what it was."
        )
        assert held(part_paid) == [(JAN_17, SEVENTY)]

    def test_an_amount_of_no_payment_named_is_refused(self, part_paid):
        """It could be the $70.00 put right or $65.00 more, and nothing says which."""
        with pytest.raises(ValidationError, match="Electric holds 1 payment. Open it and pick"):
            transaction_service.apply_requested_status(
                part_paid, part_paid.status_id,
                stated=transaction_service.StatedRecord(figure=Decimal("65.00")),
            )
        db.session.rollback()

        assert held(part_paid) == [(JAN_17, SEVENTY)]


class TestTheFromBoxBesideAPayment:
    """A save of the bill's window posts its "From" box, and names no payment (step#6537)."""

    @staticmethod
    def _save(row, account):
        """Save the bill as it is, its "From" box at *account*."""
        transaction_service.apply_requested_status(
            row, row.status_id,
            stated=transaction_service.StatedRecord(tender_account_id=account.id),
        )
        db.session.commit()

    def test_left_alone_it_says_nothing(self, seed_user, part_paid):
        """It is where the $50.00 left will come from, so the $70.00 stays as it was."""
        self._save(part_paid, seed_user["account"])

        assert held(part_paid) == [(JAN_17, SEVENTY)]
        assert left_of(part_paid) == FIFTY

    def test_left_alone_where_the_payment_was_from_another_account(self, seed_user, electric):
        """$70.00 came out of Savings, and the box is at Checking, where the bill is planned."""
        savings = add_savings(seed_user)
        paid_in_part(electric, SEVENTY, on=JAN_17, account=savings)
        db.session.commit()

        self._save(electric, seed_user["account"])

        assert payment_of(electric).side.account_id == savings.id

    def test_another_account_has_nothing_to_record(self, seed_user, part_paid):
        """The $70.00 did not come from it, and the $50.00 is not being paid."""
        savings = add_savings(seed_user)

        with pytest.raises(ValidationError, match="the new account has nothing to record"):
            self._save(part_paid, savings)
        db.session.rollback()

        assert payment_of(part_paid).side.account_id == seed_user["account"].id


class TestAnEnvelopeClosedAtOneAmount:
    """A purchase takes the place of the payment that closed it (**ruling#7829**).

    What the purchase does is ``test_entry_service/test_a_purchase_takes_an_amounts_place``'s.
    """

    def test_paid_pressed_again_records_nothing_more(self, groceries):
        """A second press from a page drawn before the first: the $20.00 bought, as it was."""
        paid(groceries)
        bought(groceries, _TWENTY, JAN_20)
        db.session.commit()

        transaction_service.settle_transaction(groceries)
        db.session.commit()

        assert not held(groceries)
        assert settled_figure(groceries) == _TWENTY

    def test_it_takes_no_amount_after(self, groceries):
        """Its purchases are what it cost, so $80.00 typed for it is refused."""
        paid(groceries)
        bought(groceries, _TWENTY, JAN_20)
        db.session.commit()

        with pytest.raises(ValidationError, match="closed on the purchases recorded under it"):
            transaction_service.apply_requested_status(
                groceries, groceries.status_id,
                stated=transaction_service.StatedRecord(figure=Decimal("80.00")),
            )
        db.session.rollback()

        assert settled_figure(groceries) == _TWENTY


def test_a_bill_paid_in_part_and_made_an_envelope_holds_both(electric):
    """$70.00 paid as a bill, then $20.00 bought and closed: $90.00, and each is put right alone.

    The $70.00 was $60.00, so it cost 60.00 + 20.00 = $80.00, and checking keeps $920.00.
    """
    paid_in_part(electric, SEVENTY, on=JAN_17)
    electric.template.leftover_answer_id = leftover_answer_for(is_envelope=True)
    db.session.flush()
    bought(electric, _TWENTY, JAN_20)
    paid(electric)
    db.session.commit()
    assert settled_figure(electric) == Decimal("90.00")

    transaction_service.apply_requested_status(
        electric, electric.status_id,
        stated=transaction_service.StatedRecord(
            figure=Decimal("60.00"), payment_id=payment_of(electric).ref,
        ),
    )
    db.session.commit()

    assert held(electric) == [(JAN_17, Decimal("60.00"))]
    assert settled_figure(electric) == Decimal("80.00")
    assert paychecks_end(electric) == Decimal("920.00")
