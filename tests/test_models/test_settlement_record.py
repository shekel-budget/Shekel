"""What a paid row records is what moved for it, and no copy of a figure on the row.

A row's payment says what the bank took.  A settled row nothing moved for is the ``$0.00`` record
(ruling **R-BAL82**): an empty envelope closed, or a bill closed at nothing.  Every reader once
fell back to the row's PLAN there, publishing a forecast as money that had moved (step X-au-c3).

**The record's invariants are the constructor's** (:class:`app.services.status_seam.Settlement`): a
settle door BUILDS one to hand the seam, so a malformed record cannot be written.  Each refusal
below writes the state the rule refuses, beside the states it takes.
"""

from decimal import Decimal

import pytest
from sqlalchemy import text

from app import ref_cache
from app.enums import StatusEnum
from app.exceptions import ValidationError
from app.extensions import db
from app.models.transaction import Transaction
from app.services.row_valuation import settled_figure
from app.services.status_seam import Settlement, apply_status_change, recorded_settlement
from tests._empty import EMPTY_TUPLE
from tests._events import events_of, paid
from tests._test_helpers import generate_row_of, make_expense_template


@pytest.fixture(name="bill")
def _bill(seed_user, seed_periods):
    """An open $300.00 bill in the first paycheck."""
    bill = generate_row_of(
        make_expense_template(
            db.session, seed_user, amount="300.00", name="Rent", category_key="Rent",
        ),
        seed_periods[0],
    )
    db.session.commit()
    return bill


class TestTheRecordIsWhatMoved:
    """Read for a settled row, and never its plan."""

    def test_a_settled_row_nothing_moved_for_is_the_zero_record(self, bill, seed_periods):
        """``$0.00`` and not the ``$300.00`` it planned.

        Written on the row bare, with the day it was closed, which the database asks of a paid
        row holding no payment.
        """
        db.session.execute(
            text("UPDATE budget.transactions SET status_id = :paid, closed_on = :day "
                 "WHERE id = :id"),
            {
                "paid": ref_cache.status_id(StatusEnum.DONE), "id": bill.id,
                "day": seed_periods[0].start_date,
            },
        )
        db.session.commit()

        assert events_of(bill) == EMPTY_TUPLE
        assert settled_figure(bill) == Decimal("0")
        assert recorded_settlement(bill) == Settlement(None)

    def test_a_paid_row_is_read_off_its_payment(self, bill, seed_periods):
        """The $287.31 a person typed, and not the $300.00 planned."""
        paid(bill, on=seed_periods[0].start_date, amount=Decimal("287.31"))

        assert settled_figure(bill) == Decimal("287.31")
        assert recorded_settlement(bill) == Settlement(Decimal("287.31"))


class TestTheConstructorRefuses:
    """A record that contradicts itself, before any row is reached."""

    @pytest.mark.parametrize("amount", ["-1.00", "-0.01"])
    def test_a_negative_figure(self, amount):
        """A settle takes a magnitude; a refund is a negative PURCHASE (bank_import:R-II).

        Or the payment of a plan made for its bank line under a bill's name (step#6532).

        This is the rule's one home: the share's own CHECK is ``amount <> 0``, so it cannot say.
        """
        with pytest.raises(ValueError, match="negative figure"):
            Settlement(Decimal(amount))

    def test_a_figure_somebody_stated_and_there_is_none_of(self):
        """An envelope's purchases state what it spent, so nobody told the close."""
        with pytest.raises(ValueError, match="nobody told the settle one"):
            Settlement(None, stated=True)

    def test_an_account_no_payment_is_booked_on(self):
        """Each purchase carries its own account."""
        with pytest.raises(ValueError, match="names no tender"):
            Settlement(None, account_id=1)

    def test_a_stated_figure_carried_on(self):
        """A carry divides an envelope's budget at what its purchases came to (step X-ax)."""
        with pytest.raises(ValueError, match="carries nothing forward"):
            Settlement(Decimal("48.98"), rolled_into=Transaction())

    def test_what_a_door_builds_constructs(self):
        """CONTROL: a payment, a line's money back, a close at nothing, an envelope's, a carry."""
        into = Transaction()

        assert Settlement(Decimal("48.98"), stated=True, account_id=1).amount == Decimal("48.98")
        assert Settlement(Decimal("-15.00"), by_a_line=True).amount == Decimal("-15.00")
        assert Settlement(Decimal("0.00"), stated=True).amount == Decimal("0.00")
        assert Settlement(None).amount is None
        assert Settlement(None, rolled_into=into).rolled_into is into


class TestTheSeamRefusesAnUnrecordedSettle:
    """Entering the settled band with no record is a programming error."""

    def test_entering_the_band_with_no_settlement_is_refused(self, bill):
        """The seam demands a record, so no door can settle a row silently.

        A ``ValueError`` rather than a ``ValidationError``: no form can express it, so it is a
        mistake at the call site and not a user's.  Without it the door would write the status
        alone, a close of nothing published as the row's money.
        """
        with pytest.raises(ValueError, match="no settlement record"):
            apply_status_change(bill, ref_cache.status_id(StatusEnum.DONE))

        assert bill.status_id == ref_cache.status_id(StatusEnum.PROJECTED)
        assert bill.closed_on is None

    def test_a_record_offered_for_an_unsettled_status_is_refused(self, bill, seed_periods):
        """The other direction: a row records what moved only while it is settled.

        A ``ValidationError``, because it is the twin of the settle-day refusal and reaches the
        route as a 400.
        """
        paid(bill, on=seed_periods[0].start_date)

        with pytest.raises(ValidationError, match="not a settled status"):
            apply_status_change(
                bill, ref_cache.status_id(StatusEnum.PROJECTED),
                settlement=Settlement(Decimal("300.00")),
            )
