"""
Tests for a transfer's settled figure: what its one event says moved, and gone with it.

Rulings **R-BAL365**, **R-BAL366**.  These cases grade the figure's lifetime
through the service doors: said by a settle and a correction, ``0.00`` for a
close of nothing, and gone when the payment is undone (step#6229; R-BAL365 for a
close of nothing: "Reverting a $0.00 close clears it, so a re-settle
re-prices").
"""

from decimal import Decimal

from app import ref_cache
from app.enums import StatusEnum
from app.extensions import db
from app.models.transfer import Transfer
from app.services import transfer_service
from tests._events import Plan, events_of
from tests._test_helpers import (
    create_savings_account,
    create_settled_transfer,
)


def _figure(transfer_id):
    """Return what a transfer says its money moved, read again from the database."""
    db.session.expire_all()
    return db.session.get(Transfer, transfer_id).settled_figure


def _moved(transfer_id):
    """Return what moved on a transfer: its one event, or nothing."""
    return events_of(Plan(transfer_id, is_transfer=True))


def _settled(seed_user, seed_periods, amount="120.00"):
    """Settle a ``checking -> savings`` transfer planned at *amount*; return its id."""
    savings = create_savings_account(
        seed_user, db.session, "Savings", Decimal("0.00"),
    )
    xfer = create_settled_transfer(
        seed_user, seed_user["account"], savings, seed_periods[0],
        amount=Decimal(amount),
    )
    db.session.commit()
    return xfer.id


def _move(transfer_id, user_id, member, **kwargs):
    """Move a transfer to *member* through the one transfer writer, and commit."""
    transfer_service.update_transfer(
        transfer_id, user_id, status_id=ref_cache.status_id(member), **kwargs,
    )
    db.session.commit()


class TestTheFigureIsStatedOnce:
    """A settle and a correction state the figure."""

    def test_a_settle_then_a_typed_correction(self, app, seed_user, seed_periods):
        """``$120.00`` at the settle; ``$118.40`` after the correction."""
        with app.app_context():
            xfer_id = _settled(seed_user, seed_periods)
            assert _figure(xfer_id) == Decimal("120.00")
            transfer_service.update_transfer(
                xfer_id, seed_user["user"].id, figure=Decimal("118.40"),
            )
            db.session.commit()
            assert _figure(xfer_id) == Decimal("118.40")

    def test_a_close_of_nothing_stores_zero(self, app, seed_user, seed_periods):
        """A typed ``$0.00`` reads ``0.00``, with nothing moved on either side."""
        with app.app_context():
            xfer_id = _settled(seed_user, seed_periods)
            transfer_service.update_transfer(
                xfer_id, seed_user["user"].id, figure=Decimal("0"),
            )
            db.session.commit()
            assert _figure(xfer_id) == Decimal("0.00")
            assert not _moved(xfer_id)


class TestAnUndo:
    """An undo clears the figure with the records it was moved by, a close of nothing's too."""

    def test_an_undo_clears_a_typed_figure_and_the_next_settle_books_the_plan(
        self, app, seed_user, seed_periods,
    ):
        """Typed ``$118.40``, undone: no figure, nothing moved; paid again: ``$120.00``.

        step#6229's first Decision.  A revert kept the ``$118.40`` and the
        re-settle booked it again until then (ruling R-BAL61).
        """
        with app.app_context():
            user_id = seed_user["user"].id
            xfer_id = _settled(seed_user, seed_periods)
            transfer_service.update_transfer(
                xfer_id, user_id, figure=Decimal("118.40"),
            )
            db.session.commit()
            _move(xfer_id, user_id, StatusEnum.PROJECTED)
            assert _figure(xfer_id) is None
            assert not _moved(xfer_id)
            _move(xfer_id, user_id, StatusEnum.DONE)
            assert _figure(xfer_id) == Decimal("120.00")
            assert _moved(xfer_id)

    def test_a_reverted_close_of_nothing_is_cleared_and_reprices(
        self, app, seed_user, seed_periods,
    ):
        """A ``$0.00`` close reverted stores nothing; re-settled it books the plan's ``$120.00``.

        Ruling **R-BAL365**'s own sentence: "Reverting a $0.00 close clears
        it, so a re-settle re-prices at $500.00, as today" (here the plan is
        ``$120.00``).  A figure kept across this revert would be honoured by
        the re-settle: a payment the owner withdrew, re-booked at nothing.
        """
        with app.app_context():
            user_id = seed_user["user"].id
            xfer_id = _settled(seed_user, seed_periods)
            transfer_service.update_transfer(
                xfer_id, user_id, figure=Decimal("0"),
            )
            db.session.commit()
            _move(xfer_id, user_id, StatusEnum.PROJECTED)
            assert _figure(xfer_id) is None
            _move(xfer_id, user_id, StatusEnum.DONE)
            assert _figure(xfer_id) == Decimal("120.00")
