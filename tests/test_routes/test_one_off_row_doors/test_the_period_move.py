"""The period move on a rule-less row: is_override is not flipped, a day given stays and a row
given none follows its paycheck, and only money set aside is refused a paycheck that has some.
"""

from datetime import timedelta
from decimal import Decimal

import pytest

from app.extensions import db
from app.services import transaction_service
from app.services.one_off import place_row_of
from app.services.template_amount_service import states_no_price
from tests._test_helpers import (
    derived_span,
    generate_row_of,
    make_expense_template,
    resolved_amount,
    row_to_place,
)
from tests.test_routes._row_cards import placed_one_off, submit_row_card

from ._helpers import _one_off, _recurring, _rendered_companion


class TestTheOverrideFlip:
    """``mutations._apply_field_updates``: the MOVE half keys on ``recurs``."""

    def test_a_period_move_does_not_flip_a_rule_less_definitions_row(
        self, app, auth_client, seed_user, seed_periods_today,
    ):
        """A moved one-off keeps hearing its definition.

        The flag is what keeps the maintain and generate passes off a row the
        owner placed elsewhere; a rule-less definition runs no pass, and the
        flag would only hide the row from ``propagate_to_unruled_definition``
        (the twin's defect **BAL-493** on this table).
        """
        with app.app_context():
            one_off = _one_off(seed_user, seed_periods_today)
            target = seed_periods_today[1]
            resp = auth_client.patch(f"/transactions/{one_off.id}", data={
                "pay_period_id": str(target.id),
                "version_id": one_off.version_id,
            })
            assert resp.status_code == 200, resp.data
            db.session.refresh(one_off)
            assert one_off.pay_period_id == target.id
            assert one_off.is_override is False

    def test_a_period_move_still_flips_a_recurring_definitions_row(
        self, app, auth_client, seed_user, seed_periods_today,
    ):
        """THE CONTROL: the flip the regeneration relies on is untouched."""
        with app.app_context():
            recurring = _recurring(seed_user, seed_periods_today)
            target = seed_periods_today[1]
            resp = auth_client.patch(f"/transactions/{recurring.id}", data={
                "pay_period_id": str(target.id),
                "version_id": recurring.version_id,
            })
            assert resp.status_code == 200, resp.data
            db.session.refresh(recurring)
            assert recurring.pay_period_id == target.id
            assert recurring.is_override is True

    def test_a_typed_figure_is_the_rows_own_and_does_not_flip(
        self, app, auth_client, seed_user, seed_periods_today,
    ):
        """Kayla's Kindle, `$162.25` planned, `$170.00` typed: its own, and no mark (step#6532).

        Its item never said what it costs, so nothing was changed away from its item.
        """
        with app.app_context():
            row = placed_one_off(seed_user, seed_periods_today[0])
            companion = _rendered_companion(auth_client, row)
            assert companion == "162.25"
            resp = submit_row_card(
                auth_client, row, estimated_amount="170.00",
            )
            assert resp.status_code == 200, resp.data
            db.session.refresh(row)
            assert row.estimated_amount == Decimal("170.00")
            assert row.amount_source_id is None
            assert row.is_override is False
            assert resolved_amount(row) == Decimal("170.00")
            assert states_no_price(row.template)


class TestAPeriodMoveAndTheDate:
    """What the popover's period move leaves a one-off due (step#6536)."""

    def test_a_one_off_given_no_day_takes_the_target_paychecks_start(
        self, app, auth_client, seed_user, seed_periods_today,
    ):
        """The card posts the day it shows, which is none given: the row states none still.

        The flag stays off (R-BAL28's move half), and the price is unchanged (a
        flat series).
        """
        with app.app_context():
            row = placed_one_off(seed_user, seed_periods_today[0])
            target = seed_periods_today[1]
            target_start = derived_span(target).start_date
            assert row.due_date == derived_span(seed_periods_today[0]).start_date
            resp = submit_row_card(auth_client, row, pay_period_id=str(target.id))
            assert resp.status_code == 200, resp.data
            assert resp.headers["HX-Trigger"] == "gridRefresh"
            db.session.refresh(row)
            assert row.pay_period_id == target.id
            assert row.due_date == target_start
            assert row.stated_due_date is None
            assert row.is_override is False
            assert resolved_amount(row) == Decimal("162.25")

    @pytest.mark.parametrize("days_in", [0, 6])
    def test_an_owner_dated_one_off_keeps_its_day(
        self, app, auth_client, seed_user, seed_periods_today, days_in,
    ):
        """A day the owner gave stays, a payday or any other."""
        with app.app_context():
            source_start = derived_span(seed_periods_today[0]).start_date
            stated = source_start + timedelta(days=days_in)
            row = placed_one_off(seed_user, seed_periods_today[0], due_date=stated)
            target = seed_periods_today[1]
            resp = submit_row_card(auth_client, row, pay_period_id=str(target.id))
            assert resp.status_code == 200, resp.data
            db.session.refresh(row)
            assert row.pay_period_id == target.id
            assert row.due_date == stated
            assert row.stated_due_date == stated

    def test_a_date_typed_beside_the_move_is_the_owners(
        self, app, auth_client, seed_user, seed_periods_today,
    ):
        """One save, both controls touched: the typed day wins over the default."""
        with app.app_context():
            row = placed_one_off(seed_user, seed_periods_today[0])
            target = seed_periods_today[1]
            typed = derived_span(target).start_date + timedelta(days=4)
            resp = submit_row_card(
                auth_client, row,
                pay_period_id=str(target.id), due_date=typed.isoformat(),
            )
            assert resp.status_code == 200, resp.data
            db.session.refresh(row)
            assert row.pay_period_id == target.id
            assert row.due_date == typed
            assert row.stated_due_date == typed


class TestAMoveWhereTheItemAlreadyHasOne:
    """Bills of one item share a paycheck; money set aside is one open amount there (step#6532)."""

    @staticmethod
    def _beside(seed_user, row, period, amount):
        """Another of *row*'s item in *period*, at *amount*, committed."""
        sibling = place_row_of(
            row.template, derived_span(period), row_to_place(amount),
            scenario_id=seed_user["scenario"].id,
        )
        db.session.commit()
        return sibling

    def test_a_bill_moves_in_beside_another(
        self, app, auth_client, seed_user, seed_periods_today,
    ):
        """$40.00 moved to the paycheck holding $25.00 of the same item: each keeps its own."""
        with app.app_context():
            row = placed_one_off(
                seed_user, seed_periods_today[0], amount="40.00",
            )
            sibling = self._beside(seed_user, row, seed_periods_today[1], "25.00")

            resp = submit_row_card(
                auth_client, row, pay_period_id=str(seed_periods_today[1].id),
            )

            assert resp.status_code == 200, resp.data
            db.session.expire_all()
            assert [
                (one.pay_period_id, one.due_date, resolved_amount(one))
                for one in (row, sibling)
            ] == [
                (seed_periods_today[1].id, seed_periods_today[1].start_date, Decimal(amount))
                for amount in ("40.00", "25.00")
            ]

    def test_money_set_aside_is_not_moved_onto_an_open_amount(
        self, app, auth_client, seed_user, seed_periods_today,
    ):
        """The paycheck already has some for this item: change that amount instead."""
        with app.app_context():
            row = placed_one_off(
                seed_user, seed_periods_today[0],
                amount="40.00", name="Amazon", is_envelope=True,
            )
            sibling = self._beside(seed_user, row, seed_periods_today[1], "25.00")

            resp = submit_row_card(
                auth_client, row, pay_period_id=str(seed_periods_today[1].id),
            )

            assert resp.status_code == 400
            assert b"already has money set aside for Amazon" in resp.data
            db.session.expire_all()
            assert row.pay_period_id == seed_periods_today[0].id
            assert row.due_date == derived_span(seed_periods_today[0]).start_date
            assert sibling.pay_period_id == seed_periods_today[1].id

    def test_one_added_beside_a_schedules_amount_is_not_moved_onto_the_next(
        self, app, auth_client, seed_user, seed_periods_today,
    ):
        """An item that repeats holds one open amount too, and the same words say so."""
        with app.app_context():
            template = make_expense_template(
                db.session, seed_user, amount="100.00", name="Groceries",
                category_key="Groceries", is_envelope=True,
            )
            planned, there = (
                generate_row_of(template, period) for period in seed_periods_today[:2]
            )
            db.session.commit()
            added = self._beside(seed_user, planned, seed_periods_today[0], "40.00")
            assert there.tracks_purchases and added.tracks_purchases

            resp = submit_row_card(
                auth_client, added, pay_period_id=str(seed_periods_today[1].id),
            )

            assert resp.status_code == 400
            assert b"already has money set aside for" in resp.data
            db.session.refresh(added)
            assert added.pay_period_id == seed_periods_today[0].id

    def test_a_closed_amount_there_stops_nothing(
        self, app, auth_client, seed_user, seed_periods_today,
    ):
        """The $25.00 there is paid, so the $40.00 is the paycheck's one open amount."""
        with app.app_context():
            row = placed_one_off(
                seed_user, seed_periods_today[0], amount="40.00", is_envelope=True,
            )
            sibling = self._beside(seed_user, row, seed_periods_today[1], "25.00")
            transaction_service.settle_transaction(sibling)
            db.session.commit()

            resp = submit_row_card(
                auth_client, row, pay_period_id=str(seed_periods_today[1].id),
            )

            assert resp.status_code == 200, resp.data
            db.session.refresh(row)
            assert row.pay_period_id == seed_periods_today[1].id
            assert resolved_amount(row) == Decimal("40.00")

    def test_a_date_another_is_due_on_is_taken(
        self, app, auth_client, seed_user, seed_periods_today,
    ):
        """Dated by hand on the day one in the next paycheck is due: both are due then."""
        with app.app_context():
            row = placed_one_off(
                seed_user, seed_periods_today[0], amount="40.00", is_envelope=True,
            )
            sibling = self._beside(seed_user, row, seed_periods_today[1], "25.00")
            day = sibling.due_date

            resp = submit_row_card(auth_client, row, due_date=day.isoformat())

            assert resp.status_code == 200, resp.data
            db.session.refresh(row)
            assert (row.due_date, row.stated_due_date) == (day, day)
            assert row.pay_period_id == seed_periods_today[0].id

    def test_a_move_onto_an_empty_paycheck_beside_a_sibling_still_lands(
        self, app, auth_client, seed_user, seed_periods_today,
    ):
        """THE CONTROL: only the paycheck holding an open amount is refused."""
        with app.app_context():
            row = placed_one_off(
                seed_user, seed_periods_today[0], amount="40.00", is_envelope=True,
            )
            self._beside(seed_user, row, seed_periods_today[1], "25.00")
            target = seed_periods_today[2]
            resp = submit_row_card(auth_client, row, pay_period_id=str(target.id))
            assert resp.status_code == 200, resp.data
            db.session.refresh(row)
            assert row.pay_period_id == target.id
            assert row.due_date == derived_span(target).start_date
