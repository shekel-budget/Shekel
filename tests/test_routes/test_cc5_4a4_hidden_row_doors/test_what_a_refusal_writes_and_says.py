"""A settle verb refusing a deleted row writes no staged state (reviews 7 and 8), a refused
purchase removal is the list's banner and not a 500 (CC-376), and the payback sentences name the
payback and its dollars.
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
from app.models.transaction_entry import TransactionEntry
from app.services import entry_service
from app.services.transaction_service import (
    settle_amounts_by_key, settle_from_entries, settle_transaction,
)
from app.utils.dates import display_today
from app.utils.hidden_row import HiddenRow
from tests._legacy_credit import plant_old_flagged_purchase
from tests._test_helpers import amount_basis_for, typed
from tests.test_services.test_statement_match._builders import a_purchase, a_transaction

from ._helpers import _occurrence, _settle


def _settle_by(verb, row, basis):
    """Call the settle verb named *verb* on *row*, the way a service caller does.

    The offer's figure is asked of the settle's set door,
    ``settle_amounts_by_key``, with the row a set of one since plan step
    plan#4093 (ruling plan#4123: callers price a set); it asked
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
        self.flushed = []
        self._session = None

    def _record(self, flushing, _context, _instances):
        self.flushed.append(sorted(type(o).__name__ for o in flushing.dirty))

    def __enter__(self):
        self._session = db.session()
        event.listen(self._session, "before_flush", self._record)
        return self

    def __exit__(self, *_exc):
        event.remove(self._session, "before_flush", self._record)


class TestTheHiddenRowsWordsFlushNothing:
    """Reviews 7 and 8: a settle verb refusing a deleted row writes no staged state.

    The three settle verbs ask ``reject_unsettleable`` at their first check,
    before any lock, so a call refused there leaves a caller's staged state
    unwritten.  Its deleted-row sentence reads whether the row's item is
    archived (``HiddenRow.of``, ruling R-CC107).  Review 7 measured all three
    verbs flushing a staged change to another row before raising, through
    that read's autoflush (checkpoint 11); review 8 measured the same for a
    row the caller's commit had EXPIRED, whose columns refresh by a statement
    of their own (checkpoint 12).

    The third verb is the settle's set door, ``settle_amounts_by_key``, since
    plan step plan#4093 (ruling plan#4123), where it was ``settle_amount``.
    The door loads what it prices, so it refreshes an expired row's own
    columns under ``no_autoflush`` and asks the same refusal before it loads
    anything (``cash_ledger.load_settlement_inputs``); the expired case grades
    that order.
    """

    @staticmethod
    def _a_deleted_hotel_and_a_staged_note(auth_client, seed_user, period):
        """The made-up $120.00 Hotel loaded deleted; a note staged on the $80.00 Phone.

        Returns ``(hotel, phone, basis)``: the settle door's basis is built
        before anything is staged, because building it reads the database
        and that read may flush.
        """
        _template, hotel = _occurrence(
            seed_user, period, name="Hotel", amount="120.00",
            is_envelope=False,
        )
        _template, phone = _occurrence(
            seed_user, period, name="Phone", amount="80.00",
            is_envelope=False,
        )
        hotel_id, phone_id = hotel.id, phone.id
        assert auth_client.delete(f"/transactions/{hotel_id}").status_code == 200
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
        """Each verb on the deleted Hotel, loaded or expired, beside the staged note."""
        with app.app_context():
            hotel, phone, basis = self._a_deleted_hotel_and_a_staged_note(
                auth_client, seed_user, seed_periods_today[3],
            )
            if expired:
                db.session.expire(hotel)

            with _FlushRecorder() as recorder:
                with pytest.raises(ValidationError, match=(
                    "Hotel was deleted: a payment cannot be recorded under it"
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
            hotel, phone, _basis = self._a_deleted_hotel_and_a_staged_note(
                auth_client, seed_user, seed_periods_today[3],
            )
            db.session.expire(hotel)

            with _FlushRecorder() as recorder:
                answer = HiddenRow.of(hotel)

            assert answer == HiddenRow("Hotel")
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
        """
        with app.app_context():
            start = seed_user["bootstrap_period"].start_date
            envelope = a_transaction(
                seed_user, name="Groceries", amount="300.00",
                is_envelope=True, status=StatusEnum.DONE,
                settled_on=start + timedelta(days=1),
            )
            purchase = a_purchase(
                seed_user, envelope, amount="12.34",
                description="Made-up store", purchased_on=start,
                settled_on=start + timedelta(days=1),
            )
            db.session.commit()
            envelope_id, purchase_id = envelope.id, purchase.id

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
            db.session.expire_all()
            assert db.session.get(TransactionEntry, purchase_id) is not None

    def test_a_paid_payback_is_named_with_its_dollars(
        self, app, db, auth_client, seed_user, seed_periods_today,
    ):
        """Review 6's M3, an ordinary flow: pay the card, then remove the card purchase.

        A made-up $50.00 card purchase on a $120.00 Groceries envelope creates
        its payback, the payback is marked Paid, and the purchase's delete is
        refused.  Before: "Payback 2 has settled at 50.00 ..." -- an id, and a
        figure with no dollar sign (ruling R-CC98).
        """
        with app.app_context():
            _template, envelope = _occurrence(
                seed_user, seed_periods_today[3], name="Groceries",
                amount="120.00", is_envelope=True,
            )
            envelope_id = envelope.id
            purchase = plant_old_flagged_purchase(
                envelope_id, seed_user["user"].id, entry_service.EntryDetails(
                    figure=typed(Decimal("50.00")), description="Made-up store",
                    purchased_on=display_today(),
                ),
            )
            db.session.commit()
            purchase_id = purchase.id
            payback = db.session.query(Transaction).filter_by(
                credit_payback_for_id=envelope_id,
            ).one()
            payback_id = payback.id
            settle_transaction(payback)
            db.session.commit()

            response = auth_client.delete(
                f"/transactions/{envelope_id}/entries/{purchase_id}",
            )

            body = response.get_data(as_text=True)
            assert response.status_code == 400
            assert response.headers.get("Shekel-Designed-Fragment") == "1"
            assert "CC Payback: Groceries" in body
            assert "has settled at $50.00, so it cannot be removed" in body
            assert f"Payback {payback_id}" not in body
            db.session.expire_all()
            assert db.session.get(TransactionEntry, purchase_id) is not None

    def test_a_payment_record_is_named_by_its_row(
        self, app, db, auth_client, seed_user, seed_periods_today,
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
            record_id = db.session.query(TransactionEntry).filter_by(
                transaction_id=bill_id,
            ).one().id

            response = auth_client.delete(
                f"/transactions/{bill_id}/entries/{record_id}",
            )

            body = response.get_data(as_text=True)
            assert response.status_code == 400
            assert response.headers.get("Shekel-Designed-Fragment") == "1"
            assert "This is the payment record of Hotel" in body
            assert f"Entry {record_id} is" not in body
            assert "record of transaction" not in body
            db.session.expire_all()
            assert db.session.get(TransactionEntry, record_id) is not None


def _card_purchase(envelope_id, user_id, amount, description):
    """Record a made-up card purchase (a negative *amount* is a refund) on *envelope_id*."""
    return plant_old_flagged_purchase(
        envelope_id, user_id, entry_service.EntryDetails(
            figure=typed(Decimal(amount)), description=description,
            purchased_on=display_today(),
        ),
    )


class TestThePaybackSentencesSayDollars:
    """Review 7's L4: review 6's M3 sentences name the payback and its dollars.

    Review 6 made two more of the card payback's refusals name the row and
    print its figures in dollars (ruling R-CC98); no test read either
    sentence past "has settled at", so reverting one to "Payback 2 has
    settled at 1200.00" or dropping a "$" passed the suite (review 7's R1
    and R2).  The figures carry a thousands separator, so the format is
    graded too.
    """

    def test_a_later_card_purchase_names_the_payback_in_dollars(
        self, app, db, seed_user, seed_periods_today,
    ):
        """The $1,200.00 card purchase's payback is Paid, then a $50.00 one is added."""
        with app.app_context():
            _template, envelope = _occurrence(
                seed_user, seed_periods_today[3], name="Groceries",
                amount="1500.00", is_envelope=True,
            )
            envelope_id, user_id = envelope.id, seed_user["user"].id
            _card_purchase(envelope_id, user_id, "1200.00", "Made-up store")
            db.session.commit()
            payback = db.session.query(Transaction).filter_by(
                credit_payback_for_id=envelope_id,
            ).one()
            payback_id = payback.id
            settle_transaction(payback)
            db.session.commit()

            with pytest.raises(ValidationError) as refused:
                _card_purchase(envelope_id, user_id, "50.00", "Made-up store")
            db.session.rollback()

            assert str(refused.value) == (
                "The payback 'CC Payback: Groceries' has settled at "
                "$1,200.00, so it cannot be re-derived to $1,250.00: a "
                "settled row records what MOVED. Set the payback back to "
                "Projected, then record this purchase -- the figure it "
                "recorded is kept, and marking it paid again books the new "
                "total."
            )
            assert f"Payback {payback_id}" not in str(refused.value)

    def test_a_refund_past_the_card_purchases_says_its_dollars(
        self, app, db, seed_user, seed_periods_today,
    ):
        """A $100.00 card purchase, then a $1,334.56 card refund: $1,234.56 over."""
        with app.app_context():
            _template, envelope = _occurrence(
                seed_user, seed_periods_today[3], name="Groceries",
                amount="300.00", is_envelope=True,
            )
            envelope_id, user_id = envelope.id, seed_user["user"].id
            _card_purchase(envelope_id, user_id, "100.00", "Made-up store")
            db.session.commit()

            with pytest.raises(ValidationError) as refused:
                _card_purchase(
                    envelope_id, user_id, "-1334.56", "Made-up refund",
                )
            db.session.rollback()

            assert str(refused.value).startswith(
                "The card refunds on 'Groceries' now exceed its card "
                "purchases by $1,234.56, which would mean the card owes YOU "
                "rather than the other way round."
            )

    def test_a_removed_card_purchase_names_the_payback_in_dollars(
        self, app, db, auth_client, seed_user, seed_periods_today,
    ):
        """The $1,200.00 card purchase's payback is Paid, then the purchase is removed.

        Review 8's L5: the third sentence, graded only at $50.00 (by
        :meth:`TestARefusedRemovalIsTheListsBanner.test_a_paid_payback_is_named_with_its_dollars`),
        so a lost thousands separator passed.
        """
        with app.app_context():
            _template, envelope = _occurrence(
                seed_user, seed_periods_today[3], name="Groceries",
                amount="1500.00", is_envelope=True,
            )
            envelope_id, user_id = envelope.id, seed_user["user"].id
            purchase_id = _card_purchase(
                envelope_id, user_id, "1200.00", "Made-up store",
            ).id
            db.session.commit()
            settle_transaction(db.session.query(Transaction).filter_by(
                credit_payback_for_id=envelope_id,
            ).one())
            db.session.commit()

            response = auth_client.delete(
                f"/transactions/{envelope_id}/entries/{purchase_id}",
            )

            assert response.status_code == 400
            assert "has settled at $1,200.00, so it cannot be removed" in (
                response.get_data(as_text=True)
            )
            db.session.expire_all()
            assert db.session.get(TransactionEntry, purchase_id) is not None
