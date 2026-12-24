"""Plan step ``balance:X-bi-6-4a-3``: a transfer answers the pay-period doors for itself.

The pay-period lock and the reset's settled count read a transfer's settled
state off its OWN status (ruling **R-JM**), and the reset refusal counts a
transfer ONCE (ruling **R-BAL126**).

A transfer holds a payment only while it is settled (step#6229), so its status
is all either door asks of it.  Until then a revert kept each side's payment,
and every door that asked "does this transfer hold a payment" asked one clause
(rulings **R-BAL125**, **R-BAL157**), graded here with the lock and the reset
refusal it gave a reverted transfer; the clause and those cases went with the
kept payment.  ``test_pay_period_remove_earlier/test_what_a_paycheck_may_hold.py``
grades a transfer paid and then undone.
"""

from __future__ import annotations

from decimal import Decimal

import pytest

from app.enums import StatusEnum
from app.exceptions import PayPeriodResetBlocked
from app.extensions import db
from app.models.transaction import Transaction
from app.models.transfer import Transfer
from app.services import pay_period_admin, pay_period_gates, transfer_service
from app.services.pay_calendar import calendar_for
from app.services.pay_period_locks import (
    PeriodLockReason,
    classify_schedule_locks,
)
from app.utils.balance_predicates import is_projected
from app.utils.dates import display_today
from tests._test_helpers import (
    add_txn,
    create_account_of_type,
    create_settled_transfer,
    create_transfer,
    rhythm_of,
    transfer_side_record,
    typed,
)


def _savings(seed_user, periods):
    """A Savings account the transfers pay into, its books open before them."""
    savings = create_account_of_type(
        seed_user, db.session, "Savings", "Savings",
        anchor_balance=Decimal("0.00"), observed_on=periods[0].start_date,
    )
    db.session.commit()
    return savings


def _paid_500(seed_user, periods):
    """A $500.00 Checking -> Savings transfer in today's period, Paid today."""
    xfer = create_settled_transfer(
        seed_user, db.session, seed_user["account"],
        _savings(seed_user, periods), periods[4],
        amount=Decimal("500.00"), settled_on=display_today(),
    )
    db.session.commit()
    return xfer


def _side_records(xfer):
    """The records the transfer's two sides hold, read by their own SQL.

    From-side then to-side, ``None`` for a side holding none
    (:func:`~tests._test_helpers.transfer_side_record`).
    """
    return [
        transfer_side_record(db.session, xfer.id, account_id)
        for account_id in (xfer.from_account_id, xfer.to_account_id)
    ]


class TestThePeriodLock:
    """The classifier reads a transfer's own status."""

    def test_a_paid_transfer_alone_locks_its_period(
        self, app, db, seed_user, seed_periods_today,
    ):
        """No row of the period is settled; the $500.00 transfer is.

        A transfer's status lives in its one row since plan step
        ``balance:X-bi-6-4d-2`` (ruling **R-BAL258**).  Until plan step
        ``balance:X-bi-6-4d-2`` its two shadow rows carried the same status
        on this door-written state, so the case could not tell which of the
        three the lock read, and :class:`TestTheLockReadsTheTransfersOwnStatus` planted
        a drift to tell them apart; from that step a settle left the twins
        Projected under the Paid transfer, until the next deleted them.  The
        plant's count also left the shadows out
        (``transfer_id IS NULL``), a term no row could fail since
        (``ck_transactions_names_no_transfer``, until plan step
        balance:X-bi-6-5 dropped the column), dropped at that step's
        vacuous-residue checkpoint: the count was 0 with it and without it
        (measured).
        """
        with app.app_context():
            period = seed_periods_today[4]
            _paid_500(seed_user, seed_periods_today)
            assert db.session.query(Transaction).filter(
                Transaction.pay_period_id == period.id,
            ).count() == 0, "the plant: the transfer is all the period holds"

            locks = classify_schedule_locks(
                calendar_for(seed_user["user"].id), as_of=display_today(),
            )

            assert locks[period.id] is PeriodLockReason.SETTLED_TXN


class TestTheLockReadsTheTransfersOwnStatus:
    """The TRANSFER's status is what the lock reads (ruling **R-JM**).

    As ``pay_period_locks.settled_items`` states it.  The class planted the
    two status drifts Transfer Invariant 3 forbade around the service,
    because on every door-written state the transfer and its legs shared
    one status, so a lock still reading the LEGS' status passed every test
    above.  Drift A, a leg set Paid under a Projected transfer, was deleted
    at plan step ``balance:X-bi-6-4d-2`` (ruling **R-BAL313**): a transfer
    came with two shadow rows until that step made it one row (ruling
    **R-BAL258**).  Drift B, the transfer set Paid alone
    over its two Projected legs, is the one case left, and it is no drift
    any more: a Paid transfer whose sides hold no record is the ``$0.00``
    close the status-band rule admits (``side_band_infrastructure``), so
    the case closes the transfer at ``$0.00`` through its settle door.
    """

    def test_a_transfer_closed_at_zero_is_settled(
        self, app, db, seed_user, seed_periods_today,
    ):
        """The $500.00 transfer marked Paid at $0.00: no record, and its period locked as settled.

        A ``$0.00`` close stores no record on either side (rulings
        **R-BAL82**, **R-BAL141**), so the lock and the settled count read
        the transfer's own status alone.  Until plan step
        ``balance:X-bi-6-4d-2``'s vacuous-residue checkpoint the case wrote
        the status Done around the service: drift B, over two Projected
        shadows until that step made a transfer one row (a lock reading the
        legs' status found no settled item there), and its plant read those
        legs, an empty list since (measured).  Renamed from
        ``test_a_paid_transfer_over_projected_legs_is_settled``.
        """
        with app.app_context():
            period = seed_periods_today[4]
            xfer = create_transfer(
                seed_user, seed_user["account"],
                _savings(seed_user, seed_periods_today), period,
                amount=Decimal("500.00"),
            )
            db.session.commit()
            transfer_service.settle_transfer(
                xfer.id, seed_user["user"].id, submitted=typed(Decimal("0.00")),
            )
            db.session.commit()
            db.session.expire_all()
            assert not is_projected(db.session.get(Transfer, xfer.id)) and (
                _side_records(xfer) == [None, None]
            ), "the plant: a Paid transfer holding no record on either side"
            user_id = seed_user["user"].id

            locks = classify_schedule_locks(
                calendar_for(user_id), as_of=display_today(),
            )

            assert locks[period.id] is PeriodLockReason.SETTLED_TXN
            assert pay_period_gates.settled_item_count(user_id) == 1


class TestTheResetCounts:
    """Ruling R-BAL126: the reset refusal counts a transfer ONCE."""

    @staticmethod
    def _refusal(seed_user, seed_periods_today):
        """Press Reset and return what refused it; nothing is written."""
        with pytest.raises(PayPeriodResetBlocked) as caught:
            pay_period_admin.reset_pay_periods(
                seed_user["user"].id,
                new_start_date=seed_periods_today[0].start_date,
                num_periods=4, rhythm=rhythm_of(14),
            )
        db.session.rollback()
        return caught.value

    def test_a_paid_transfer_counts_once_beside_a_paid_row(
        self, app, db, seed_user, seed_periods_today,
    ):
        """One Received $2,000.00 paycheck + one Paid $500.00 transfer = 2.

        It read 3 until this step: the paycheck, and the transfer once per
        settled shadow.
        """
        with app.app_context():
            add_txn(
                db.session, seed_user, seed_periods_today[2], "Paycheck",
                "2000.00", status_enum=StatusEnum.RECEIVED, is_income=True,
            )
            _paid_500(seed_user, seed_periods_today)
            user_id = seed_user["user"].id

            assert pay_period_gates.settled_item_count(user_id) == 2
            refusal = self._refusal(seed_user, seed_periods_today)
            assert (refusal.settled_count, refusal.holding_count) == (2, 0)
            assert str(refusal).startswith(
                "Cannot reset the schedule: you have 2 settled transaction(s)."
            )
