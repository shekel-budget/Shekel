"""What a payment records: the amount and day read of it once a bank line shows it, a save or a
correction changes it, or it is closed at nothing; and what no purchase door may do to it.
"""

from datetime import timedelta
from decimal import Decimal

import pytest

from app import ref_cache
from app.enums import TxnTypeEnum
from app.exceptions import ValidationError
from app.extensions import db
from app.services import (
    cash_ledger,
    entry_service,
    row_valuation,
    status_seam,
    transaction_service,
    transfer_service,
)
from app.services.entry_service import EntryDetails
from app.services.transfer_legs import parent_of
from app.utils.dates import display_today
from tests._events import (
    BankDay,
    HowKnown,
    event,
    event_of,
    events_of,
    in_balance,
    matches,
    paid,
    payment_of,
    purchases_of,
    shown,
    unmatched,
)
from tests._ledger_rows import an_assertion
from tests._test_helpers import (
    an_entered_day,
    leftover_answer_for,
    one_off_row_of,
    priced_alone,
)

from ._helpers import (
    _bill,
    _legs_of,
    _revert,
    _settle,
    _settled_pair,
    _the_payment,
)


def _bought_by_hand(seed_user, envelope, amount):
    """A purchase of *amount* he typed into *envelope*, on its period's first day."""
    bought = entry_service.create_entry(
        envelope.id, seed_user["user"].id,
        EntryDetails(
            figure=Decimal(amount), description="Kroger",
            purchased_on=envelope.pay_period.start_date,
        ),
    )
    db.session.flush()
    return bought.side.id


class TestWhatABankLineMakesOfIt:
    """A bank line says what moved and when, and the payment keeps what he put down."""

    def test_a_paid_bill_matched_at_another_figure_reads_the_banks(
        self, app, seed_user, seed_periods,
    ):
        """A bill already paid, $148.32, matched to a line of $148.40: read as the line's.

        The match undone, the payment is $148.32 again, as he put it down.
        """
        with app.app_context():
            txn = _bill(seed_user, seed_periods[0])
            _settle(txn)
            db.session.flush()
            shown(
                event_of(txn), Decimal("-148.40"), seed_periods[0].start_date,
                difference=Decimal("-0.08"),
            )
            assert status_seam.recorded_settlement(txn).amount == Decimal("148.40")

            unmatched(matches()[0])

            assert status_seam.recorded_settlement(txn).amount == Decimal("148.32")

    def test_a_purchase_matched_at_another_figure_reads_the_banks(
        self, app, seed_user, seed_periods,
    ):
        """Typed at $12.79, its line $12.97: read as the line's, and $12.79 once undone."""
        with app.app_context():
            envelope = _bill(seed_user, seed_periods[0], "100.00", is_envelope=True)
            bought = _bought_by_hand(seed_user, envelope, "12.79")
            shown(
                event(bought), Decimal("-12.97"), seed_periods[0].start_date,
                difference=Decimal("-0.18"),
            )
            assert event(bought).amount == Decimal("12.97")

            unmatched(matches()[0])

            assert event(bought).amount == Decimal("12.79")

    def test_an_undone_bank_figure_is_not_booked_by_the_next_settle(
        self, app, seed_user, seed_periods,
    ):
        """The bank's ``$148.40``, undone, paid with nothing stated: the plan's ``$148.32``.

        step#6229's first Decision: from leaf X-bi-3e-2 until then a revert kept
        the payment, and the bank's figure settled the same row again (ruling R-BAL61).
        """
        with app.app_context():
            txn = _bill(seed_user, seed_periods[0])
            shown(
                txn, Decimal("-148.40"), seed_periods[0].start_date,
                difference=Decimal("-0.08"),
            )
            first = _the_payment(txn)
            assert first.amount == Decimal("148.40")
            unmatched(matches()[0])
            assert status_seam.recorded_settlement(txn) is None
            _settle(txn)
            db.session.flush()
            payment = _the_payment(txn)
            assert payment.ref != first.ref
            assert payment.amount == Decimal("148.32")
            assert payment.happened_on == display_today()

    def test_a_bank_line_on_the_ticks_own_day_is_read_as_the_banks(
        self, app, seed_user, seed_periods,
    ):
        """Finding N-332: a day the bank confirms is no longer a bound.

        The panel ticked the bill in a balance, and a bank line then
        confirms that very day.  It reads as the bank's, over the tick's day,
        which stays on the record with its balance (step#7252).
        """
        with app.app_context():
            txn = _bill(seed_user, seed_periods[0])
            day = seed_periods[0].start_date + timedelta(days=1)
            in_balance(an_assertion(seed_user, observed_on=day), txn)
            ticked = _the_payment(txn).side
            assert ticked.bank_day == BankDay(day, HowKnown.BALANCE)
            assert ticked.in_balance_id is not None

            shown(event_of(txn), Decimal("-148.32"), day)

            showed = _the_payment(txn).side
            assert showed.bank_day == BankDay(day, HowKnown.BANK)
            assert showed.in_balance_id == ticked.in_balance_id

    def test_a_save_that_says_nothing_of_the_day_keeps_what_the_bank_showed(
        self, app, seed_user, seed_periods,
    ):
        """Ticked in a balance, then shown by the bank that same day: both stay.

        The payment's day is its own, so a save naming no day has none to write over it.
        """
        with app.app_context():
            txn = _bill(seed_user, seed_periods[0])
            day = seed_periods[0].start_date + timedelta(days=1)
            in_balance(an_assertion(seed_user, observed_on=day), txn)
            shown(event_of(txn), Decimal("-148.32"), day)
            before = _the_payment(txn).side
            assert before.in_balance_id is not None

            status_seam.apply_status_change(txn, txn.status_id)
            db.session.flush()

            after = _the_payment(txn).side
            assert after == before
            assert after.bank_day == BankDay(day, HowKnown.BANK)


class TestTheDayHeCorrects:
    """A new day for a payment ticked in a balance keeps the tick or ends it."""

    def test_a_settle_day_correction_moves_the_payments_day(
        self, app, seed_user, seed_periods,
    ):
        """The day before the balance's own: that balance had it, so the tick stands."""
        with app.app_context():
            txn = _bill(seed_user, seed_periods[0])
            day = seed_periods[0].start_date + timedelta(days=1)
            in_balance(an_assertion(seed_user, observed_on=day), txn)
            ticked_in = _the_payment(txn).side.in_balance_id
            assert ticked_in is not None
            moved_to = day - timedelta(days=1)

            status_seam.apply_status_change(
                txn, txn.status_id,
                settle_day=an_entered_day(moved_to),
            )
            db.session.flush()

            payment = _the_payment(txn)
            assert payment.happened_on == moved_to
            assert payment.side.in_balance_id == ticked_in

    def test_a_settle_day_after_the_balance_ends_the_tick(
        self, app, seed_user, seed_periods,
    ):
        """The day after the balance's own: it had not got the money."""
        with app.app_context():
            txn = _bill(seed_user, seed_periods[0])
            day = seed_periods[0].start_date + timedelta(days=1)
            in_balance(an_assertion(seed_user, observed_on=day), txn)
            assert _the_payment(txn).side.in_balance_id is not None

            status_seam.apply_status_change(
                txn, txn.status_id,
                settle_day=an_entered_day(day + timedelta(days=1)),
            )
            db.session.flush()

            assert _the_payment(txn).side.in_balance_id is None


class TestAPaymentIsNoPurchase:
    """The purchase doors refuse a payment, and no payment is stored over purchases."""

    def test_the_purchase_doors_refuse_a_payment(
        self, app, seed_user, seed_periods,
    ):
        """A payment can be neither edited nor deleted through the purchase doors, and stays."""
        with app.app_context():
            envelope = _bill(seed_user, seed_periods[0], "100.00", is_envelope=True)
            _settle(envelope)
            db.session.flush()
            payment = _the_payment(envelope)
            with pytest.raises(ValidationError, match="payment record"):
                entry_service.update_entry(
                    payment.ref, seed_user["user"].id,
                    settle_day=an_entered_day(payment.happened_on - timedelta(days=1)),
                )
            with pytest.raises(ValidationError, match="payment record"):
                entry_service.delete_entry(payment.ref, seed_user["user"].id)
            assert _the_payment(envelope) == payment

    def test_a_figure_typed_over_a_real_purchase_is_refused(
        self, app, seed_user, seed_periods,
    ):
        """An envelope settled on its purchases takes no typed figure beside them.

        It is settled, its *Track individual purchases* is unticked, and a figure is typed
        over it.  Ruling **R-BAL78** (plan step ``balance:X-bi-4a``): the purchases ARE the
        figure, and a stated one over them would be counted beside them, so the door and the
        seam each refuse it and the row stands exactly as it was.
        """
        with app.app_context():
            # A bank-born envelope as the bank door mints one since X-bi-7b-3
            # (``statement_match._container._create_envelope`` on the
            # producer): a rule-less definition's placed row, whose flag is
            # the DEFINITION's (ruling R-BAL36) -- which is where the
            # popover's untick lands, below.
            envelope = one_off_row_of(
                seed_periods[0],
                name="Kayla's Spending Money",
                amount=Decimal("100.00"),
                user_id=seed_user["user"].id,
                account_id=seed_user["account"].id,
                scenario_id=seed_user["scenario"].id,
                transaction_type_id=ref_cache.txn_type_id(TxnTypeEnum.EXPENSE),
                category_id=seed_user["categories"]["Rent"].id,
                is_envelope=True,
            )
            db.session.flush()
            _bought_by_hand(seed_user, envelope, "57.96")
            _settle(envelope)
            db.session.flush()
            [bought] = events_of(envelope)
            assert payment_of(envelope) is None
            # Put there past the doors: a save that would make a bill of a paycheck
            # holding purchases is refused (step#6530).
            envelope.template.leftover_answer_id = leftover_answer_for()
            db.session.flush()
            assert envelope.tracks_purchases is False
            # The DOOR refuses first: a row holding purchases takes its figure
            # from them whatever the flag says (``settles_from_entries``).
            with pytest.raises(ValidationError, match="takes its figure from the purchases"):
                transaction_service.apply_requested_status(
                    envelope, envelope.status_id,
                    stated=transaction_service.StatedRecord(figure=Decimal("999.99")),
                )
            # The SEAM refuses on its own, for a caller around the door.
            with pytest.raises(ValidationError, match="records its money as purchases"):
                status_seam.apply_status_change(
                    envelope, envelope.status_id,
                    settlement=status_seam.Settlement(Decimal("999.99"), stated=True),
                )
            db.session.flush()

            assert status_seam.recorded_settlement(envelope) == status_seam.Settlement(None)
            assert events_of(envelope) == (bought,)
            assert bought.amount == Decimal("57.96")

    def test_an_envelope_paid_from_its_purchases_records_no_figure(
        self, app, seed_user, seed_periods,
    ):
        """An envelope paid from its ``$12.79`` purchase has a record that states no figure."""
        with app.app_context():
            envelope = _bill(seed_user, seed_periods[0], "100.00", is_envelope=True)
            _bought_by_hand(seed_user, envelope, "12.79")
            _settle(envelope)
            db.session.flush()
            assert [one.amount for one in purchases_of(envelope)] == [Decimal("12.79")]
            assert status_seam.recorded_settlement(envelope) == status_seam.Settlement(None)


class TestAClosedRowThatPaidNothing:
    """A close at ``$0.00`` is a paid row with no payment (ruling **R-BAL82**)."""

    def test_a_typed_zero_is_a_close_of_nothing_and_an_undo_leaves_none(
        self, app, seed_user, seed_periods,
    ):
        """A ``$0.00`` typed figure holds no payment: a close of nothing.

        Worked as the ruling was put: 'Water' budgeted `$148.32` here, closed at a typed
        `$0.00`, then undone -- the panel used to OFFER and re-book `$0.00`, and offers the
        plan now unless the owner re-types `$0.00`.
        """
        with app.app_context():
            txn = _bill(seed_user, seed_periods[0])
            _settle(txn)
            db.session.flush()
            transaction_service.apply_requested_status(
                txn, txn.status_id,
                stated=transaction_service.StatedRecord(figure=Decimal("0.00")),
            )
            db.session.flush()
            assert payment_of(txn) is None
            assert row_valuation.settled_figure(txn) == Decimal("0")
            assert status_seam.recorded_settlement(txn) == status_seam.Settlement(None)

            _revert(txn)
            db.session.flush()
            assert status_seam.recorded_settlement(txn) is None
            basis = cash_ledger.derived_amount_basis(
                seed_user["user"].id, seed_user["scenario"].id,
            )
            assert priced_alone(
                transaction_service.settle_amounts_by_key, txn, basis,
            ) == Decimal("148.32")

    def test_a_bill_of_nothing_is_a_close_of_nothing(
        self, app, seed_user, seed_periods,
    ):
        """A ``$0.00`` bill marked paid holds no payment, and its record states no figure."""
        with app.app_context():
            txn = _bill(seed_user, seed_periods[0], "0.00")
            _settle(txn)
            db.session.flush()
            assert payment_of(txn) is None
            assert row_valuation.settled_figure(txn) == Decimal("0")
            assert status_seam.recorded_settlement(txn) == status_seam.Settlement(None)

    def test_an_amount_typed_on_a_close_at_nothing_makes_a_clean_payment(
        self, app, seed_user, seed_periods,
    ):
        """Paid, corrected to $0.00, then given $148.32 again.

        $0.00 says there was no payment.  The second is on the day the bill was closed, as a
        day the owner gave, and no balance is said to have it, as after an undo and a new
        Paid (step#6236).  One ticked in a balance is not corrected to $0.00 at all:
        ``test_a_ticked_payment_cannot_be_nothing``.
        """
        with app.app_context():
            txn = _bill(seed_user, seed_periods[0])
            day = seed_periods[0].start_date + timedelta(days=1)
            first = paid(txn, on=day)

            for amount in ("0.00", "148.32"):
                transaction_service.apply_requested_status(
                    txn, txn.status_id,
                    stated=transaction_service.StatedRecord(figure=Decimal(amount)),
                )
                db.session.flush()

            again = _the_payment(txn)
            assert again.ref != first.ref
            assert again.amount == Decimal("148.32")
            assert again.happened_on == day
            assert again.side.in_balance_id is None


def test_each_leg_of_a_corrected_transfer_records_the_one_figure(
    app, seed_user, seed_periods,
):
    """Paid at $500.00 and corrected to $480.00: each leg's record reads $480.00.

    Read through ``status_seam.recorded_settlement`` of the leg's parent, the read the
    transfer settle takes its retained record by (ruling#1983).

    What moved between two accounts is one amount, whichever end it is read from.
    """
    with app.app_context():
        xfer, _, _ = _settled_pair(seed_user, seed_periods[0])
        transfer_service.update_transfer(
            xfer.id, seed_user["user"].id, figure=Decimal("480.00"),
        )
        db.session.flush()
        assert xfer.settled_figure == Decimal("480.00")
        for leg in _legs_of(xfer):
            assert leg.record is not None
            retained = status_seam.recorded_settlement(parent_of(leg))
            assert retained.amount == Decimal("480.00")
