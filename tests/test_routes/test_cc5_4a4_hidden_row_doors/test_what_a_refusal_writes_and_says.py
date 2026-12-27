"""A settle verb refusing a hidden row writes no staged state (reviews 7 and 8), and a refused
purchase removal is the list's banner and not a 500 (CC-376).

The card payback's refusals of a purchase write, and the sentences naming the payback in dollars
(review 6's M3, review 7's L4, review 8's L5), were graded here until the payback sync they belonged
to went at step#1034's task#5585 (ruling#5552).
"""

from __future__ import annotations

from datetime import timedelta
from decimal import Decimal

import pytest
from sqlalchemy import event

from app.enums import StatusEnum
from app.exceptions import ValidationError
from app.extensions import db
from app.models.transaction import Transaction
from app.services.transaction_service import (
    settle_amounts_by_key, settle_from_entries, settle_transaction,
)
from app.utils.hidden_row import HiddenRow
from tests._events import events_of, payment_of, planted, purchases_of
from tests._test_helpers import amount_basis_for
from tests.test_services.test_statement_match._builders import a_transaction

from ._helpers import _occurrence, _settle


def _settle_by(verb, row, basis):
    """Call the settle verb named *verb* on *row*, the way a service caller does.

    The offer's figure is asked of the settle's set door,
    ``settle_amounts_by_key``, with the row a set of one since
    step#4093 (ruling#4123: callers price a set); it asked
    ``settle_amount`` of the row until then.
    """
    if verb == "settle_transaction":
        return settle_transaction(row)
    if verb == "settle_from_entries":
        return settle_from_entries(row)
    return settle_amounts_by_key([row], basis)


class _FlushRecorder:
    """Record what each flush of the test's session would write, while open."""

    def __init__(self):
        """Start with nothing flushed."""
        self.flushed = []
        self._session = None

    def _record(self, flushing, _context, _instances):
        """Keep the class names of the rows this flush would update."""
        self.flushed.append(sorted(type(o).__name__ for o in flushing.dirty))

    def __enter__(self):
        """Listen to the test's session."""
        self._session = db.session()
        event.listen(self._session, "before_flush", self._record)
        return self

    def __exit__(self, *_exc):
        """Stop listening."""
        event.remove(self._session, "before_flush", self._record)


class TestTheHiddenRowsWordsFlushNothing:
    """Reviews 7 and 8: a settle verb refusing a hidden row writes no staged state.

    The three settle verbs ask ``reject_unsettleable`` at their first check,
    before any lock, so a call refused there leaves a caller's staged state
    unwritten.  Its hidden-row sentence reads whether the row's item is
    archived (``HiddenRow.of``, ruling R-CC107).  Review 7 measured all three
    verbs flushing a staged change to another row before raising, through
    that read's autoflush (checkpoint 11); review 8 measured the same for a
    row the caller's commit had EXPIRED, whose columns refresh by a statement
    of their own (checkpoint 12).

    The third verb is the settle's set door, ``settle_amounts_by_key``, since
    step#4093 (ruling#4123), where it was ``settle_amount``.
    The door loads what it prices, so it refreshes an expired row's own
    columns under ``no_autoflush`` and asks the same refusal before it loads
    anything (``cash_ledger.load_settlement_inputs``); the expired case grades
    that order.
    """

    @staticmethod
    def _a_hidden_hotel_and_a_staged_note(auth_client, seed_user, period):
        """The made-up $120.00 Hotel, archived; a note staged on the $80.00 Phone.

        Returns ``(hotel, phone, basis)``: the settle door's basis is built
        before anything is staged, because building it reads the database
        and that read may flush.
        """
        template, hotel = _occurrence(
            seed_user, period, name="Hotel", amount="120.00",
            is_envelope=False,
        )
        _template, phone = _occurrence(
            seed_user, period, name="Phone", amount="80.00",
            is_envelope=False,
        )
        hotel_id, phone_id = hotel.id, phone.id
        assert auth_client.post(f"/templates/{template.id}/archive").status_code == 302
        db.session.expire_all()
        hotel = db.session.get(Transaction, hotel_id)
        assert hotel.is_deleted is True
        basis = amount_basis_for(hotel)
        phone = db.session.get(Transaction, phone_id)
        phone.notes = "Made-up note, not saved yet"
        return hotel, phone, basis

    @pytest.mark.parametrize("expired", (False, True))
    @pytest.mark.parametrize(
        "verb",
        ("settle_transaction", "settle_from_entries", "settle_amounts_by_key"),
    )
    def test_the_refusal_flushes_no_staged_change(
        self, app, db, auth_client, seed_user, seed_periods_today, verb,
        expired,
    ):
        """Each verb on the hidden Hotel, loaded or expired, beside the staged note."""
        with app.app_context():
            hotel, phone, basis = self._a_hidden_hotel_and_a_staged_note(
                auth_client, seed_user, seed_periods_today[3],
            )
            if expired:
                db.session.expire(hotel)

            with _FlushRecorder() as recorder:
                with pytest.raises(ValidationError, match=(
                    "Hotel was archived: a payment cannot be recorded under it"
                )):
                    _settle_by(verb, hotel, basis)

            assert recorder.flushed == []
            assert phone in db.session.dirty
            db.session.rollback()

    def test_the_hidden_rows_read_of_an_expired_row_flushes_nothing(
        self, app, db, auth_client, seed_user, seed_periods_today,
    ):
        """``HiddenRow.of`` asked directly of the expired Hotel (review 8's L1).

        Its own guard covers the row's columns too, which the verbs' first
        check cannot grade: that check has already refreshed the row by the
        time it asks.
        """
        with app.app_context():
            hotel, phone, _basis = self._a_hidden_hotel_and_a_staged_note(
                auth_client, seed_user, seed_periods_today[3],
            )
            db.session.expire(hotel)

            with _FlushRecorder() as recorder:
                answer = HiddenRow.of(hotel)

            assert answer == HiddenRow("Hotel", archived=True)
            assert recorder.flushed == []
            assert phone in db.session.dirty
            db.session.rollback()


class TestARefusedRemovalIsTheListsBanner:
    """CC-376: the purchase delete's refusal is the list's banner, not a 500."""

    def test_a_purchase_under_a_fixed_figure_close_stays_with_a_sentence(
        self, app, db, auth_client, seed_user,
    ):
        """A made-up Done $300.00 Groceries close holding one $12.34 purchase.

        The close records a fixed figure, so removing the purchase is refused
        (``entry_service.closed_purchases_refusal``).  Before: that ``ValidationError``
        had no arm in the route, a 500.

        **No door puts a purchase beside a payment**: the add door refuses it with
        this same sentence.  So the builders write the pair, to see that the delete
        door asks the same rule.
        """
        with app.app_context():
            start = seed_user["bootstrap_period"].start_date
            envelope = a_transaction(
                seed_user, name="Groceries", amount="300.00",
                is_envelope=True, status=StatusEnum.DONE,
                settled_on=start + timedelta(days=1),
            )
            purchase = planted(
                envelope, Decimal("12.34"), start, bank_day=start + timedelta(days=1),
                description="Made-up store",
                reason="the app adds no purchase to a bill paid at a fixed figure",
            )
            db.session.commit()
            envelope_id, purchase_id = envelope.id, purchase.ref

            response = auth_client.delete(
                f"/transactions/{envelope_id}/entries/{purchase_id}",
            )

            body = response.get_data(as_text=True)
            assert response.status_code == 400
            assert response.headers.get("Shekel-Designed-Fragment") == "1"
            assert (
                "Groceries has settled and records a fixed figure, so no "
                "purchase can be added to it, changed or removed"
            ) in body
            assert f'id="entry-list-{envelope_id}"' in body
            assert purchase_id in [one.ref for one in purchases_of(envelope)]

    def test_a_payment_record_is_named_by_its_row(
        self, app, auth_client, seed_user, seed_periods_today,
    ):
        """A Paid $120.00 Hotel's own payment record, asked to go by a crafted id.

        The list never draws the record, so only a crafted request reaches
        this.  Before: "Entry 1 is the payment record of transaction 1 ...".
        """
        with app.app_context():
            period = seed_periods_today[3]
            _template, bill = _occurrence(
                seed_user, period, name="Hotel", amount="120.00",
                is_envelope=False,
            )
            _settle(bill, period.start_date)
            bill_id = bill.id
            record_id = payment_of(bill).ref

            response = auth_client.delete(
                f"/transactions/{bill_id}/entries/{record_id}",
            )

            body = response.get_data(as_text=True)
            assert response.status_code == 400
            assert response.headers.get("Shekel-Designed-Fragment") == "1"
            assert "This is the payment record of Hotel" in body
            assert f"Entry {record_id} is" not in body
            assert "record of transaction" not in body
            assert record_id in [one.ref for one in events_of(bill)]
