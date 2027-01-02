"""A payment leaves the books through ONE act, which a bank line it is matched to refuses.

Ruling **R-CC54** (developer 2026-09-22): one act, ``money_writer.remove``, takes a
payment or purchase off the books, and every door calls it.  **ruling#563** (step#7253):
it refuses one a bank line is matched to, "undo the match first", so the popover's Undo
and its ``$0.00`` wait for the match to be undone.  They went through and took the match
with them until that step.

Each is driven through the production doors: ``transaction_service.apply_requested_status``
and ``transfer_service.update_transfer``.  The deletes, and a purchase's X, are
``test_statement_match/test_until_its_match_is_undone``'s, and another account
``test_paid_from_moves_a_payment_between_accounts``'s.
"""

from __future__ import annotations

from datetime import timedelta
from decimal import Decimal

import pytest

from app import ref_cache
from app.enums import StatusEnum
from app.exceptions import MatchedToABankLine
from app.extensions import db
from app.models.statement_match import StatementMatch
from app.models.transaction import Transaction
from app.services import money_writer, transaction_service, transfer_service
from app.services.transaction_service import settle_transaction
from tests._empty import EMPTY_LIST
from tests._events import (
    event_of,
    events_of,
    matched,
    matches,
    paid_in_part,
    payment_of,
    unmatched,
)
from tests._explained import lines_explained_on
from tests._ledger_rows import a_transaction
from tests._statement_rows import a_bank_line, an_import
from tests._test_helpers import an_entered_day, create_account_of_type, create_transfer


def _day(seed_user):
    """A bank day inside the bootstrap period, after the books opened."""
    return seed_user["bootstrap_period"].start_date + timedelta(days=1)


def _settled(seed_user, name, amount):
    """A plain bill on checking, settled on :func:`_day` with its own figure."""
    txn = a_transaction(seed_user, name=name, amount=amount)
    db.session.commit()
    settle_transaction(
        txn, settle_day=an_entered_day(_day(seed_user)),
    )
    db.session.commit()
    return txn


def _line(seed_user, amount, description):
    """One bank line of *amount* on checking, as an import saved it."""
    line = a_bank_line(
        seed_user, an_import(seed_user), amount=amount,
        posted_on=_day(seed_user), description=description,
    )
    db.session.commit()
    return line


def _match(line, *what):
    """Match *line* to *what*, committed -- the act names each settled row's payment.

    A transfer is ticked as its leg on the line's account (leaf
    ``balance:X-bi-6-4c-1``).
    """
    match = matched(line, *what)
    db.session.commit()
    return match


def _record_zero(txn):
    """The popover's Actual box re-recorded at ``$0.00``, through its door."""
    transaction_service.apply_requested_status(
        txn, txn.status_id,
        stated=transaction_service.StatedRecord(figure=Decimal("0.00")),
    )
    db.session.commit()


def _undo(txn):
    """Status set back to Projected, through the popover's door."""
    transaction_service.apply_requested_status(
        txn, ref_cache.status_id(StatusEnum.PROJECTED),
    )
    db.session.commit()


def _paid_transfer(seed_user, amount):
    """A transfer of *amount* from checking to Savings, Paid on today, committed."""
    savings = create_account_of_type(
        seed_user, db.session, "Savings", "Savings",
        anchor_balance=Decimal("2000.00"),
        observed_on=seed_user["bootstrap_period"].start_date,
    )
    xfer = create_transfer(
        seed_user, seed_user["account"], savings,
        seed_user["bootstrap_period"], amount,
    )
    db.session.commit()
    transfer_service.update_transfer(
        xfer.id, seed_user["user"].id,
        status_id=ref_cache.status_id(StatusEnum.DONE),
    )
    db.session.commit()
    return xfer


def _claimed_lines(seed_user):
    """The bank lines of checking that something recorded explains."""
    return lines_explained_on(seed_user["account"].id)


class TestAMatchedPaymentIsNotMadeNothing:
    """The Actual box re-recorded at ``$0.00``, which takes the payment off."""

    def test_it_waits_for_its_match_and_the_line_can_be_matched_again(
        self, app, seed_user,
    ):
        """The $120 Hotel bill matched to HOTEL -$120, then recorded at $0.00.

        Refused with both as they were.  Undone, the $0.00 records, and the line,
        which nothing explains, is matched to another bill.
        """
        with app.app_context():
            hotel = _settled(seed_user, "Hotel", "120.00")
            line = _line(seed_user, "-120.00", "HOTEL")
            match = _match(line, hotel)
            before = payment_of(hotel)

            with pytest.raises(MatchedToABankLine, match="undo the match first"):
                _record_zero(hotel)
            db.session.rollback()
            assert payment_of(hotel) == before
            assert matches() == (match,)

            unmatched(match)
            _record_zero(hotel)

            db.session.expire_all()
            assert payment_of(hotel) is None
            assert line.id not in _claimed_lines(seed_user)
            motel = _settled(seed_user, "Motel", "120.00")
            _match(line, motel)
            assert len(matches()) == 1
            assert line.id in _claimed_lines(seed_user)

    def test_one_that_shares_its_line_waits_too(self, app, seed_user):
        """One -$120 line against Hotel $70 + Parking $50; Hotel re-recorded at $0.00.

        Parking's $50 alone is not the $120, so it is refused and both stand.
        """
        with app.app_context():
            hotel = _settled(seed_user, "Hotel", "70.00")
            parking = _settled(seed_user, "Parking", "50.00")
            line = _line(seed_user, "-120.00", "HOTEL AND PARKING")
            match = _match(line, hotel, parking)

            with pytest.raises(MatchedToABankLine, match="undo the match first"):
                _record_zero(hotel)
            db.session.rollback()

            assert matches() == (match,)
            assert payment_of(hotel).amount == Decimal("70.00")


class TestAMatchedPaymentIsNotUndone:
    """Status set back to Projected on a payment a bank line is matched to."""

    def test_a_bills_waits_for_its_match(self, app, seed_user):
        """The $120 Hotel bill matched to HOTEL -$120: refused; its match undone, undone too.

        Paid again, the row books its $120.00 plan on a new payment, and the
        same line matches it.
        """
        with app.app_context():
            hotel = _settled(seed_user, "Hotel", "120.00")
            line = _line(seed_user, "-120.00", "HOTEL")
            match = _match(line, hotel)
            before = payment_of(hotel)

            with pytest.raises(MatchedToABankLine, match="undo the match first"):
                _undo(hotel)
            db.session.rollback()
            db.session.expire_all()
            hotel = db.session.get(Transaction, hotel.id)
            assert hotel.status.is_settled
            assert payment_of(hotel) == before
            assert line.id in _claimed_lines(seed_user)

            unmatched(match)
            _undo(hotel)

            db.session.expire_all()
            hotel = db.session.get(Transaction, hotel.id)
            assert not hotel.status.is_settled
            assert not events_of(hotel)
            settle_transaction(
                hotel, settle_day=an_entered_day(_day(seed_user)),
            )
            db.session.commit()
            again = payment_of(hotel)
            assert again.ref != before.ref
            assert again.amount == Decimal("120.00")
            _match(line, hotel)
            assert line.id in _claimed_lines(seed_user)

    @pytest.mark.parametrize("act", ["undone", "made nothing"])
    def test_a_transfers_waits_for_the_match_of_either_side(self, app, seed_user, act):
        """$200 to Savings, its checking side matched: both records and the match stand.

        With the match undone, both records and the figure go.
        """
        with app.app_context():
            xfer = _paid_transfer(seed_user, Decimal("200.00"))
            line = _line(seed_user, "-200.00", "TO SAVINGS")
            match = _match(line, xfer)
            asks = {
                "undone": {"status_id": ref_cache.status_id(StatusEnum.PROJECTED)},
                "made nothing": {"figure": Decimal("0.00")},
            }[act]
            before = event_of(xfer)

            with pytest.raises(MatchedToABankLine, match="undo the match first"):
                transfer_service.update_transfer(xfer.id, seed_user["user"].id, **asks)
            db.session.rollback()
            assert event_of(xfer) == before
            assert matches() == (match,)

            unmatched(match)
            transfer_service.update_transfer(xfer.id, seed_user["user"].id, **asks)
            db.session.commit()

            db.session.expire_all()
            assert not events_of(xfer)


def test_a_refused_removal_leaves_the_loaded_match_whole(
    app, seed_user,
):
    """Refused before anything is written, so nothing waits for the door's rollback.

    Nothing is committed, rolled back or expired here.
    The match in the session still holds Hotel's payment, and neither
    payment is on its way out: Parking's, which is matched to nothing, among them.
    """
    with app.app_context():
        hotel = _settled(seed_user, "Hotel", "120.00")
        parking = _settled(seed_user, "Parking", "50.00")
        _match(_line(seed_user, "-120.00", "HOTEL"), hotel)
        (act,) = db.session.query(StatementMatch).all()
        named = [payment_of(hotel).ref]
        assert [side.id for side in act.sides] == named

        with pytest.raises(MatchedToABankLine, match="undo the match first"):
            money_writer.remove([
                payment_of(parking).ref, payment_of(hotel).ref,
            ])

        assert [side.id for side in act.sides] == named
        assert not db.session.deleted and not db.session.dirty


class TestTheRemovedPaymentLeavesWhatItsPlanLoaded:
    """Deleted, AND gone from what its plan had loaded.

    A read later in the same request -- the settle verbs', the entry door's
    re-derivation -- walks what the plan holds, so a payment deleted but left
    there is one it still meets.  Nothing is expired between the act and the
    assertion.
    """

    def test_a_rows_payment_leaves_the_rows_shares(self, app, seed_user):
        """The $70.00 paid of a $120.00 Hotel, taken off by the act.

        The Hotel is open, as the act asks: it refuses to leave a paid plan holding nothing.
        """
        with app.app_context():
            hotel = a_transaction(seed_user, name="Hotel", amount="120.00")
            part = paid_in_part(hotel, Decimal("70.00"), on=_day(seed_user))
            held = hotel.shares
            assert len(held) == 1

            money_writer.remove([part.ref])

            assert hotel.shares == EMPTY_LIST
            assert hotel.shares is held
            db.session.commit()
            assert not events_of(hotel)

    def test_a_paid_rows_payment_is_not_the_acts_to_take(self, app, seed_user):
        """A Paid $120.00 Hotel would stay paid with nothing recorded: refused, all kept."""
        with app.app_context():
            hotel = _settled(seed_user, "Hotel", "120.00")
            payment = payment_of(hotel)

            with pytest.raises(ValueError, match="would stay paid with payment"):
                money_writer.remove([payment.ref])

            db.session.rollback()
            assert payment_of(hotel).ref == payment.ref

    @pytest.mark.usefixtures("app")
    def test_a_bill_said_to_stay_paid_needs_another_payment(self, seed_user):
        """The Hotel's one payment is not taken on the word that it stays paid (step#8039)."""
        hotel = _settled(seed_user, "Hotel", "120.00")
        payment = payment_of(hotel)

        with pytest.raises(ValueError, match="would stay paid with payment"):
            money_writer.remove([payment.ref], stays_paid=hotel)

        db.session.rollback()
        assert payment_of(hotel).ref == payment.ref

    def test_a_transfers_payment_leaves_its_transfer(self, app, seed_user):
        """A Paid $500.00 transfer's payment, both its sides, taken off by the act."""
        with app.app_context():
            xfer = _paid_transfer(seed_user, Decimal("500.00"))
            assert xfer.event is not None

            money_writer.remove([side.id for side in xfer.event.sides])

            assert xfer.event is None
