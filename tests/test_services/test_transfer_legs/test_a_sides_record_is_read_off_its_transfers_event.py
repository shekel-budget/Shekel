"""A transfer side's record is read off its transfer's event, and stored nowhere else.

**ruling#1984** (finding **BAL-649**, finding#1780): ``TransferLeg.record``
was a field the loader filled, so ``None`` meant both "this side holds no
record" and "the loader did not ask".  It is a property over the transfer's
event since, so "not asked" is not a state a leg can hold: a read finds the
event a loader pre-loaded or loads it.  These cases pin that, the
one-statement pre-load, and the fill a leg built from its own side makes.
"""

from datetime import date

from sqlalchemy import inspect

from app.extensions import db
from app.models.financial_event import EventSide
from app.models.transfer import Transfer
from app.services.transfer_legs import (
    TransferLeg,
    leg_of,
    movement_parent,
    preload_side_records,
    recorded_transfer_legs,
    transfer_side_leg,
)
from tests._empty import EMPTY_LIST
from tests._test_helpers import (
    capture_sql_statements,
    create_settled_transfer,
    create_transfer,
    transfer_side_record,
)

from ._helpers import _AMOUNT, _savings


class TestASideReadsItsRecordOffItsTransfer:
    """No loader can hand a reader a side whose record it never asked for."""

    def test_a_side_holding_none_reads_none(self, app, seed_user, seed_periods):
        """A planned transfer's side holds no record: ``None``, not a refusal or a guess."""
        with app.app_context():
            checking = seed_user["account"]
            savings = _savings(seed_user)
            planned = create_transfer(
                seed_user, checking, savings, seed_periods[2],
                amount=_AMOUNT,
            )
            db.session.commit()

            assert leg_of(planned, checking.id).record is None
            assert leg_of(planned, savings.id).record is None


class TestThePreloadReadsEverySideInOneStatement:
    """``preload_side_records``: the batch form of one side's lazy read."""

    def test_two_transfers_four_sides_one_statement(self, app, seed_user, seed_periods):
        """What moved for both loads in ONE statement; every read after it issues none.

        Two transfers -- one settled (a record on each side), one planned
        (none) -- after the session forgot them.  The pre-load is one
        SELECT; reading all four sides' records, and what each transfer moved,
        is then zero, and each record is the one the independent SQL finds
        (``None`` for the planned ones).
        """
        with app.app_context():
            checking = seed_user["account"]
            savings = _savings(seed_user)
            settled = create_settled_transfer(
                seed_user, checking, savings, seed_periods[2],
                amount=_AMOUNT, settled_on=date(2026, 2, 3),
            )
            planned = create_transfer(
                seed_user, checking, savings, seed_periods[3],
                amount=_AMOUNT,
            )
            db.session.commit()
            db.session.expire_all()
            transfers = [settled, planned]
            for xfer in transfers:
                assert xfer.id is not None  # refresh the expired rows first

            _none, statements = capture_sql_statements(
                lambda: preload_side_records(transfers),
            )
            assert len(statements) == 1

            legs = [
                leg_of(xfer, account.id)
                for xfer in transfers for account in (checking, savings)
            ]
            records, statements = capture_sql_statements(
                lambda: [leg.record for leg in legs],
            )
            assert statements == EMPTY_LIST
            assert records == [
                transfer_side_record(db.session, leg.transfer.id, leg.account_id)
                for leg in legs
            ]
            assert [record is None for record in records] == [
                False, False, True, True,
            ]
            figures, statements = capture_sql_statements(
                lambda: [xfer.settled_figure for xfer in transfers],
            )
            assert statements == EMPTY_LIST
            assert figures == [_AMOUNT, None]

    def test_a_loaded_event_is_left_as_the_session_holds_it(self, app, seed_user, seed_periods):
        """An event already loaded is the session's truth, and the pre-load leaves it.

        The writer takes a payment off its transfer before a flush removes it.
        The pre-load finds the event loaded, as nothing, and issues no
        statement, so it cannot bring back what the act took away.
        """
        with app.app_context():
            checking = seed_user["account"]
            savings = _savings(seed_user)
            settled = create_settled_transfer(
                seed_user, checking, savings, seed_periods[2],
                amount=_AMOUNT, settled_on=date(2026, 2, 3),
            )
            db.session.commit()
            with db.session.no_autoflush:
                assert settled.event is not None
                settled.event = None

                _none, statements = capture_sql_statements(
                    lambda: preload_side_records([settled]),
                )

                assert statements == EMPTY_LIST
                assert transfer_side_leg(settled, is_income=False).record is None
            db.session.rollback()


class TestALegBuiltFromItsMovementHoldsIt:
    """``recorded_transfer_legs`` and ``movement_parent`` fill the event with the one in hand."""

    def test_the_settled_half_reads_its_legs_records_with_no_query(
        self, app, seed_user, seed_periods,
    ):
        """Each leg the settled half builds reads its movement with no statement of its own."""
        with app.app_context():
            checking = seed_user["account"]
            savings = _savings(seed_user)
            for period in (seed_periods[2], seed_periods[3]):
                create_settled_transfer(
                    seed_user, checking, savings, period,
                    amount=_AMOUNT, settled_on=period.start_date,
                )
            db.session.commit()
            db.session.expire_all()

            legs = recorded_transfer_legs(EventSide.account_id == checking.id)
            records, statements = capture_sql_statements(
                lambda: [leg.record for leg in legs],
            )

            assert len(legs) == 2
            assert statements == EMPTY_LIST
            assert records == [
                transfer_side_record(db.session, leg.transfer.id, checking.id)
                for leg in legs
            ]

    def test_a_movement_staged_for_delete_fills_nothing(self, app, seed_user, seed_periods):
        """The fill states only what the database would answer, so a staged delete leaves the
        event to load.

        The event is staged for delete while the transfer's own is unloaded.
        ``movement_parent`` still answers the side's leg, but the transfer's
        stays unloaded: filled, it would answer a payment the next flush
        removes, where a read that loads it lands the delete first (its
        autoflush) and answers what is stored.
        """
        with app.app_context():
            checking = seed_user["account"]
            savings = _savings(seed_user)
            settled = create_settled_transfer(
                seed_user, checking, savings, seed_periods[2],
                amount=_AMOUNT, settled_on=date(2026, 2, 3),
            )
            db.session.commit()
            db.session.expire_all()
            movement = transfer_side_record(db.session, settled.id, checking.id)
            db.session.delete(movement.event)

            leg = movement_parent(movement)

            assert leg == TransferLeg(
                transfer=settled, account_id=checking.id, is_income=False,
            )
            assert Transfer.event.key in inspect(settled).unloaded
            db.session.rollback()
