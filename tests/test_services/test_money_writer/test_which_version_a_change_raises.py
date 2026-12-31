"""Which version a change of the money raises, so that a page left open is told (step#6235).

A purchase's edit form posts the purchase's version.  A bill's popup posts the bill's, and a
transfer's the transfer's: neither knows the version of the record under it.
"""

from datetime import timedelta
from decimal import Decimal

import pytest

from app import ref_cache
from app.enums import TxnTypeEnum
from app.extensions import db
from app.models.transaction import Transaction
from app.models.transfer import Transfer
from app.services import money_writer
from app.services.transfer_legs import transfer_sides
from tests._events import bought, event, event_of, paid, paid_in_part, transferred
from tests._ledger_rows import an_assertion
from tests._test_helpers import (
    an_entered_day,
    an_observed_day,
    create_account_of_type,
    create_transfer,
    one_off_row_of,
)


@pytest.fixture(name="day")
def _the_day(app, seed_user):
    """The day after the bootstrap paycheck, on which every example's money moved."""
    with app.app_context():
        yield seed_user["bootstrap_period"].start_date + timedelta(days=1)


@pytest.fixture(name="balance_id")
def _a_typed_balance(seed_user, day):
    """The balance typed for Checking the day after the money moved."""
    typed = an_assertion(seed_user, observed_on=day + timedelta(days=1))
    db.session.commit()
    return typed.id


def _plan(seed_user, name, *, is_envelope=False):
    """An open $80.00 bill or envelope on Checking."""
    return one_off_row_of(
        seed_user["bootstrap_period"], name=name, amount=Decimal("80.00"),
        user_id=seed_user["user"].id, account_id=seed_user["account"].id,
        scenario_id=seed_user["scenario"].id,
        transaction_type_id=ref_cache.txn_type_id(TxnTypeEnum.EXPENSE),
        is_envelope=is_envelope,
    )


@pytest.fixture(name="purchase")
def _a_purchase(seed_user, day):
    """``(the envelope, a $20.00 purchase of it the bank has not taken)``."""
    envelope = _plan(seed_user, "Groceries", is_envelope=True)
    recorded = bought(envelope, Decimal("20.00"), day)
    db.session.commit()
    return envelope, recorded.ref


@pytest.fixture(name="bill")
def _a_paid_bill(seed_user, day):
    """``(the bill, its payment's id)``, Paid on the day."""
    bill = _plan(seed_user, "Water")
    payment = paid(bill, on=day)
    db.session.commit()
    return bill, payment.ref


@pytest.fixture(name="transfer")
def _a_paid_transfer(seed_user, day):
    """``(the transfer, its paying side's id)``, $500.00 to Savings, Paid on the day."""
    savings = create_account_of_type(
        seed_user, db.session, "Savings", "Savings",
        anchor_balance=Decimal("2000.00"),
        observed_on=seed_user["bootstrap_period"].start_date,
    )
    transfer = create_transfer(
        seed_user, seed_user["account"], savings, seed_user["bootstrap_period"],
        Decimal("500.00"),
    )
    transferred(transfer, on=day)
    db.session.commit()
    return transfer, transfer_sides(transfer)[0].record.id


def _raised(plan, side_id, change):
    """How far *change* raises ``(the plan's version, the purchase's or payment's)``.

    A transfer's sides have no version of their own to a page, so theirs reads ``None``.
    """
    kind = Transfer if isinstance(plan, Transfer) else Transaction

    def _versions():
        db.session.expire_all()
        record = None if kind is Transfer else event(side_id).record.version
        return db.session.get(kind, plan.id).version_id, record

    before = _versions()
    change()
    db.session.commit()
    after = _versions()
    return after[0] - before[0], None if before[1] is None else after[1] - before[1]


class TestTheBankDay:
    """``state_bank_day``."""

    def test_a_purchase_raises_its_own_and_not_its_envelopes(self, purchase, day):
        """An envelope a match made is taken back only while its version stands."""
        assert _raised(*purchase, lambda: money_writer.state_bank_day(
            {purchase[1]: an_entered_day(day)},
        )) == (0, 1)

    def test_a_payment_raises_its_bills_too(self, bill, day):
        """The bill's popup posts the bill's version."""
        assert _raised(*bill, lambda: money_writer.state_bank_day(
            {bill[1]: an_entered_day(day + timedelta(days=1))},
        )) == (1, 1)

    def test_a_side_raises_its_transfers(self, transfer, day):
        """Both sides stated together raise it once."""
        ids = [leg.record.id for leg in transfer_sides(transfer[0])]
        assert _raised(*transfer, lambda: money_writer.state_bank_day(
            dict.fromkeys(ids, an_entered_day(day + timedelta(days=1))),
        )) == (1, None)

    def test_a_day_a_line_gives_a_side_raises_nothing(self, transfer, day):
        """A match states it before its line is joined, and it is read off the line from then on.

        Nothing of it is stored (step#7252's Decision, comment 6444).
        """
        assert _raised(*transfer, lambda: money_writer.state_bank_day(
            {transfer[1]: an_observed_day(day + timedelta(days=1))},
        )) == (0, None)

    def test_a_day_it_already_has_raises_nothing(self, bill, day):
        """An act told what is already so writes nothing."""
        assert _raised(*bill, lambda: money_writer.state_bank_day(
            {bill[1]: an_entered_day(day)},
        )) == (0, 0)


class TestTheBalance:
    """``in_balance`` and ``not_in_balance``."""

    def test_a_purchase_raises_its_own(self, purchase, day, balance_id):
        """Its edit form, drawn before the tick, would wipe the tick's day."""
        money_writer.state_bank_day({purchase[1]: an_entered_day(day)})
        db.session.commit()
        assert _raised(
            *purchase, lambda: money_writer.in_balance([purchase[1]], balance_id),
        ) == (0, 1)

    def test_a_bills_stands(self, bill, balance_id):
        """Its popup neither shows nor posts which balance had the payment."""
        assert _raised(
            *bill, lambda: money_writer.in_balance([bill[1]], balance_id),
        ) == (0, 1)

    def test_a_transfers_rises_either_way(self, transfer, balance_id):
        """Its popup asks which, so a Yes and then a No each raise it."""
        paying = transfer[1]
        assert _raised(
            *transfer, lambda: money_writer.in_balance([paying], balance_id),
        ) == (1, None)
        assert _raised(
            *transfer, lambda: money_writer.not_in_balance(paying, balance_id),
        ) == (1, None)
        assert event_of(transfer[0]).sides[0].in_balance_id is None

    def test_said_again_it_raises_nothing(self, transfer, balance_id):
        """The same answer twice is one change."""
        money_writer.in_balance([transfer[1]], balance_id)
        db.session.commit()
        assert _raised(
            *transfer, lambda: money_writer.in_balance([transfer[1]], balance_id),
        ) == (0, None)


class TestWhatWasRecorded:
    """``record`` and ``edit``."""

    def test_a_purchase_corrected_raises_its_own(self, purchase, day):
        """Its amount, its name and the day it was made, each alone."""
        for said in (
            {"amount": Decimal("21.00")}, {"name": "Kroger"},
            {"own_day": day - timedelta(days=1)},
        ):
            assert _raised(
                *purchase, lambda said=said: money_writer.edit(purchase[1], **said),
            ) == (0, 1)

    def test_a_payment_corrected_raises_its_bills_too(self, bill):
        """$214.37 typed in one tab, and the other tab still holds $80.00."""
        assert _raised(
            *bill, lambda: money_writer.edit(bill[1], amount=Decimal("214.37")),
        ) == (1, 1)

    def test_a_transfer_corrected_raises_it_once(self, transfer):
        """One amount for both sides."""
        assert _raised(
            *transfer, lambda: money_writer.edit(transfer[1], amount=Decimal("450.00")),
        ) == (1, None)

    def test_said_again_it_raises_nothing(self, purchase, bill, transfer):
        """A second save of the same words is no change, or every other tab is refused."""
        for plan, side_id in (purchase, bill, transfer):
            money_writer.edit(side_id, amount=Decimal("90.00"))
            db.session.commit()
            assert _raised(
                plan, side_id,
                lambda side_id=side_id: money_writer.edit(side_id, amount=Decimal("90.00")),
            ) in ((0, 0), (0, None))

    def test_a_purchase_added_leaves_its_envelopes(self, purchase, seed_user, day):
        """An envelope a match made is taken back only while its version stands."""
        envelope, first = purchase
        assert _raised(envelope, first, lambda: money_writer.record(
            envelope, [money_writer.NewSide(seed_user["account"].id, None)],
            money_writer.NewEvent(
                Decimal("5.00"), by_user_id=seed_user["user"].id, is_purchase=True, name="Milk",
                own_day=day,
            ),
        )) == (0, 0)


class TestAPaymentOfAnOpenBill:
    """A $30.00 part of an open $80.00 bill, which changes nothing else on the bill.

    So the version is the one thing that tells a popup drawn before it.
    """

    @pytest.fixture(name="part")
    def _a_part(self, seed_user, day):
        """``(the open bill, its part payment's id)``."""
        bill = _plan(seed_user, "Water")
        payment = paid_in_part(bill, Decimal("30.00"), on=day)
        db.session.commit()
        return bill, payment.ref

    def test_recorded_it_raises_the_bills(self, part, day):
        """A second one, of $20.00: the first one's own version stands."""
        assert _raised(
            *part, lambda: paid_in_part(part[0], Decimal("20.00"), on=day),
        ) == (1, 0)

    def test_corrected_it_raises_both(self, part):
        """$30.00 that was $35.00."""
        assert _raised(
            *part, lambda: money_writer.edit(part[1], amount=Decimal("35.00")),
        ) == (1, 1)

    def test_taken_off_it_raises_the_bills(self, part):
        """The bill has $80.00 to come again."""
        bill, side_id = part
        before = bill.version_id
        money_writer.remove([side_id])
        db.session.commit()
        assert db.session.get(Transaction, bill.id).version_id == before + 1
