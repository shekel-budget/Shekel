"""The settled half: a paid leg's money through one loader, and the one answer to what a movement's
parent is.
"""

from datetime import date
from decimal import Decimal

from app.extensions import db
from app.models.financial_event import EventSide
from app.models.transfer import Transfer
from app.services.money_moved import moved_on, payment_of
from app.services.transfer_legs import (
    TransferLeg,
    movement_parent,
    recorded_transfer_legs,
)
from tests._test_helpers import (
    create_settled_cash_transaction,
    create_settled_transfer,
    create_transfer,
    side_records_by_key,
)

from ._helpers import _AMOUNT, _savings


class TestTheSettledHalfReadsTheLegOffItsTransfer:
    """Leaf ``balance:X-bi-6-4a`` (ruling **R-BAL106**): a paid leg's money through ONE loader."""

    def test_recorded_legs_carry_their_transfer_side_and_movement(
        self, app, seed_user, seed_periods,
    ):
        """One leg per covering movement: the side is the link's, the account its endpoint.

        What a leg moved is its transfer's settled figure, said once by the event both sides
        are of.
        """
        with app.app_context():
            checking = seed_user["account"]
            savings = _savings(seed_user)
            settled = create_settled_transfer(
                seed_user, checking, savings, seed_periods[2],
                amount=_AMOUNT, settled_amount=Decimal("240.00"),
                settled_on=date(2026, 2, 3),
            )
            create_transfer(
                seed_user, checking, savings, seed_periods[3],
                amount=_AMOUNT,
            )
            db.session.commit()

            legs = recorded_transfer_legs(Transfer.from_account_id == checking.id)

            assert [
                (leg.transfer.id, leg.account_id, leg.is_income,
                 leg.record.account_id, leg.transfer.settled_figure,
                 payment_of(leg).side.bank_day.civil)
                for leg in legs
            ] == [
                (settled.id, checking.id, False, checking.id,
                 Decimal("240.00"), date(2026, 2, 3)),
                (settled.id, savings.id, True, savings.id,
                 Decimal("240.00"), date(2026, 2, 3)),
            ]
            assert all(leg.pay_period_id == settled.pay_period_id for leg in legs)

    def test_a_legs_fact_names_its_transfer_and_a_rows_names_none(
        self, app, seed_user, seed_periods,
    ):
        """The fold's two arms: a side's share names its transfer, signed by its side."""
        with app.app_context():
            checking = seed_user["account"]
            savings = _savings(seed_user)
            settled = create_settled_transfer(
                seed_user, checking, savings, seed_periods[2],
                amount=_AMOUNT, settled_on=date(2026, 2, 3),
            )
            db.session.commit()
            scenario_id = seed_user["scenario"].id

            [out_fact] = moved_on(checking.id, scenario_id)
            [in_fact] = moved_on(savings.id, scenario_id)

            assert (
                out_fact.plan.transfer.id, out_fact.plan.is_income, out_fact.amount,
            ) == (
                settled.id, False, -_AMOUNT,
            )
            assert (
                in_fact.plan.transfer.id, in_fact.plan.is_income, in_fact.amount,
            ) == (
                settled.id, True, _AMOUNT,
            )
            assert out_fact.plan.pay_period_id == settled.pay_period_id


class TestAMovementsParentIsTheLeg:
    """Leaf ``balance:X-bi-6-4a``'s second half: a movement's parent resolution.

    A reader holding a loaded movement asks ONE function what its parent is
    (``movement_parent``): ``money_moved`` does, for every door.
    """

    def test_a_rows_movement_answers_its_row_and_a_transfers_its_leg(
        self, app, seed_user, seed_periods,
    ):
        """A plan row's movement is booked under the row; a transfer's under its LEG."""
        with app.app_context():
            checking = seed_user["account"]
            savings = _savings(seed_user)
            settled = create_settled_transfer(
                seed_user, checking, savings, seed_periods[2],
                amount=_AMOUNT, settled_on=date(2026, 2, 3),
            )
            row = create_settled_cash_transaction(
                seed_user, seed_periods[2], Decimal("30.00"),
                account=checking, name="a row",
            )
            db.session.commit()
            [row_movement] = row.payments[0].event.sides
            out_movement = side_records_by_key(settled)[
                (settled.id, checking.id)
            ]

            assert movement_parent(row_movement) is row
            leg = movement_parent(out_movement)
            assert leg == TransferLeg(
                transfer=settled, account_id=checking.id, is_income=False,
            )
            assert leg.record is out_movement
            assert leg.user_id == seed_user["user"].id

    def test_each_side_of_a_transfer_answers_its_own_leg(self, app, seed_user, seed_periods):
        """Two settled ``$250.00`` Checking -> Savings transfers: four sides, four legs.

        Which leg each side is of is told by its account, which the answer does not read.
        """
        with app.app_context():
            checking = seed_user["account"]
            savings = _savings(seed_user)
            for period, day in (
                (seed_periods[2], date(2026, 2, 3)), (seed_periods[3], date(2026, 2, 17)),
            ):
                create_settled_transfer(
                    seed_user, checking, savings, period, amount=_AMOUNT, settled_on=day,
                )
            db.session.commit()
            db.session.expire_all()

            sides = db.session.query(EventSide).all()
            legs = [movement_parent(side) for side in sides]

            assert len(sides) == 4
            assert [(leg.transfer.id, leg.is_income) for leg in legs] == [
                (side.event.transfer_id, side.account_id == savings.id) for side in sides
            ]
            assert all(leg.record is side for side, leg in zip(sides, legs, strict=True))
