"""A one-time transfer's doors: its date, a move's effect on it, and a date typed."""

import re
from datetime import date, timedelta
from decimal import Decimal

import pytest

from app.extensions import db
from app.models.transfer_template import TransferTemplate
from app.services import transfer_service
from tests._test_helpers import (
    generate_transfer_of,
    make_cadence_rule,
    state_template_price,
    transfer_amount,
)
from tests._test_helpers import clear_the_schedule
from tests.oracles.recurrence_baseline import MONTHLY_FIRST
from tests.test_routes._row_cards import one_time_transfer, submit_transfer_card, transfer_card
from tests.test_routes._undo_button import said

from ._helpers import _savings, _survivors, _recurring, _future


class TestAPeriodMoveAndTheDate:
    """What a move leaves one due, inside the service door (step#6536, R-BAL96)."""

    def test_a_transfer_given_no_day_takes_the_target_paychecks_start(
        self, app, auth_client, seed_user, seed_periods_today,
    ):
        """The card posts the day it shows, which is none given: it states none still.

        The price is unchanged (a flat series).  Each side's due date is the
        transfer's, projected.
        """
        with app.app_context():
            savings = _savings(seed_user)
            future = _future(seed_periods_today)
            xfer = one_time_transfer(auth_client, seed_user, savings, future[0])
            assert xfer.due_date == future[0].start_date
            resp = submit_transfer_card(auth_client, xfer, pay_period_id=str(future[1].id))
            assert resp.status_code == 200, resp.data
            db.session.refresh(xfer)
            assert xfer.pay_period_id == future[1].id
            assert xfer.due_date == future[1].start_date
            assert xfer.stated_due_date is None
            assert xfer.occurs_on is None
            assert transfer_amount(xfer) == Decimal("500.00")

    @pytest.mark.parametrize("days_in", [6, 0])
    def test_an_owner_dated_transfer_keeps_its_day(
        self, app, auth_client, seed_user, seed_periods_today, days_in,
    ):
        """A day the owner gave stays, a payday or any other.

        The card shows the payday where none was given, so a payday is typed over
        another day: posted as shown, it would say nothing.
        """
        with app.app_context():
            savings = _savings(seed_user)
            future = _future(seed_periods_today)
            xfer = one_time_transfer(auth_client, seed_user, savings, future[0])
            stated = future[0].start_date + timedelta(days=days_in)
            for typed in (future[0].start_date + timedelta(days=3), stated):
                resp = submit_transfer_card(auth_client, xfer, due_date=typed.isoformat())
                assert resp.status_code == 200, resp.data
                db.session.refresh(xfer)
            assert (xfer.due_date, xfer.occurs_on) == (stated, stated)
            resp = submit_transfer_card(auth_client, xfer, pay_period_id=str(future[1].id))
            assert resp.status_code == 200, resp.data
            db.session.refresh(xfer)
            assert xfer.pay_period_id == future[1].id
            assert (xfer.due_date, xfer.occurs_on) == (stated, stated)

    def test_a_date_typed_beside_the_move_is_the_owners(
        self, app, auth_client, seed_user, seed_periods_today,
    ):
        """Moved to the next paycheck with a day typed beside it, it takes that day."""
        with app.app_context():
            savings = _savings(seed_user)
            future = _future(seed_periods_today)
            xfer = one_time_transfer(auth_client, seed_user, savings, future[0])
            typed = future[1].start_date + timedelta(days=4)
            resp = submit_transfer_card(
                auth_client, xfer,
                pay_period_id=str(future[1].id), due_date=typed.isoformat(),
            )
            assert resp.status_code == 200, resp.data
            db.session.refresh(xfer)
            assert xfer.pay_period_id == future[1].id
            assert (xfer.due_date, xfer.occurs_on) == (typed, typed)

    def test_a_recurring_transfers_move_leaves_its_date_and_occurrence_alone(
        self, app, auth_client, seed_user, seed_periods_today,
    ):
        """THE CONTROL: the engine's occurrence is not the paycheck's."""
        with app.app_context():
            savings = _savings(seed_user)
            future = _future(seed_periods_today)
            xfer = _recurring(seed_user, savings, future[0])
            before = (xfer.due_date, xfer.occurs_on)
            resp = submit_transfer_card(auth_client, xfer, pay_period_id=str(future[1].id))
            assert resp.status_code == 200, resp.data
            db.session.refresh(xfer)
            assert (xfer.due_date, xfer.occurs_on) == before

    def test_a_service_callers_bare_move_does_the_same(
        self, app, auth_client, seed_user, seed_periods_today,
    ):
        """The rule lives in the door, so a bare ``pay_period_id`` takes it too."""
        with app.app_context():
            savings = _savings(seed_user)
            future = _future(seed_periods_today)
            xfer = one_time_transfer(auth_client, seed_user, savings, future[0])
            transfer_service.update_transfer(
                xfer.id, seed_user["user"].id, pay_period_id=future[2].id,
            )
            db.session.commit()
            db.session.refresh(xfer)
            assert (xfer.due_date, xfer.occurs_on) == (future[2].start_date, None)
            assert xfer.is_override is False


class TestTheDueDateGate:
    """``_reject_generated_due_date_edit``'s three arms, and the form's input."""

    def test_the_card_offers_an_empty_input_on_a_one_time_transfer(
        self, app, auth_client, seed_user, seed_periods_today,
    ):
        """Nobody gave it a day, so the box is empty and may stay so.

        It held the transfer's payday and was ``required`` until step#6885
        (ruling#6884).
        """
        with app.app_context():
            savings = _savings(seed_user)
            xfer = one_time_transfer(
                auth_client, seed_user, savings, _future(seed_periods_today)[0],
            )
            html = transfer_card(auth_client, xfer)
            match = re.search(r'<input type="date" name="due_date"[^>]*>', html)
            assert match is not None
            assert "required" not in match.group(0)
            assert 'value=""' in match.group(0)

    def test_the_card_renders_text_on_a_recurring_transfer(
        self, app, auth_client, seed_user, seed_periods_today,
    ):
        """A recurring transfer's window says its due date, with no box to type in."""
        with app.app_context():
            savings = _savings(seed_user)
            xfer = _recurring(seed_user, savings, _future(seed_periods_today)[0])
            html = transfer_card(auth_client, xfer)
            assert 'name="due_date"' not in html
            assert f"Due {xfer.due_date:%b %-d}" in said(html)
            assert "Change how it repeats" in html

    def test_moving_the_date_lands_on_the_transfer(
        self, app, auth_client, seed_user, seed_periods_today,
    ):
        """A moved date is the transfer's due date and its occurrence.

        Named ``test_moving_the_date_lands_on_all_three_rows`` until plan
        step ``balance:X-bi-6-4d-2``, which births no twin: its read of the
        two twins' dates ran over an empty list (see the module docstring).
        """
        with app.app_context():
            savings = _savings(seed_user)
            future = _future(seed_periods_today)
            xfer = one_time_transfer(auth_client, seed_user, savings, future[0])
            moved = future[0].start_date + timedelta(days=3)
            resp = submit_transfer_card(auth_client, xfer, due_date=moved.isoformat())
            assert resp.status_code == 200, resp.data
            db.session.refresh(xfer)
            assert (xfer.due_date, xfer.occurs_on) == (moved, moved)
            assert xfer.is_override is False

    def test_clearing_the_date_takes_it_back(
        self, app, auth_client, seed_user, seed_periods_today,
    ):
        """Given a day and emptied, it is due on its payday again and answers no day.

        It was refused until step#6885, whose spec is ruling#6884: an emptied box goes
        back to no date.
        """
        with app.app_context():
            savings = _savings(seed_user)
            future = _future(seed_periods_today)
            xfer = one_time_transfer(auth_client, seed_user, savings, future[0])
            given = future[0].start_date + timedelta(days=3)
            assert submit_transfer_card(
                auth_client, xfer, due_date=given.isoformat(),
            ).status_code == 200
            db.session.refresh(xfer)
            assert (xfer.stated_due_date, xfer.occurs_on) == (given, given)

            resp = submit_transfer_card(auth_client, xfer, due_date="")

            assert resp.status_code == 200, resp.data
            db.session.refresh(xfer)
            assert (xfer.stated_due_date, xfer.occurs_on) == (None, None)
            assert xfer.due_date == future[0].start_date

    def test_a_recurring_transfer_still_refuses_the_field(
        self, app, auth_client, seed_user, seed_periods_today,
    ):
        """A due date posted for a recurring transfer is refused, 400, and the date stays."""
        with app.app_context():
            savings = _savings(seed_user)
            xfer = _recurring(seed_user, savings, _future(seed_periods_today)[0])
            before = xfer.due_date
            resp = auth_client.patch(f"/transfers/instance/{xfer.id}", data={
                "due_date": (before + timedelta(days=2)).isoformat(),
                "due_date_as_rendered": before.isoformat(),
                "version_id": xfer.version_id,
            })
            assert resp.status_code == 400, resp.data
            assert b"comes from its recurring transfer" in resp.data
            db.session.refresh(xfer)
            assert xfer.due_date == before


class TestTheOccurrenceFollowsOnlyAMovedDate:
    """R-BAL94's writer fires on a date that MOVES, never on a re-posted one.

    Found by X-ci-1's adversarial review: the full-edit form posts
    ``due_date`` on every save, so the first cut re-keyed ``occurs_on`` onto
    the due date on a notes-only save.  A cleared cadence's survivor is where
    the two differ -- here a first-of-month rule, whose occurrence is the 1st
    and whose due day is its paycheck's start -- and a cadence re-added later
    that names the 1st adopts the row only while ``occurs_on`` still says so.
    ``seed_periods`` is a fixed schedule (2026-01-02, biweekly); the 2026-02-01
    occurrence is placed in the paycheck starting on or after it, 02-13, and
    is due on that payday.
    """

    def _first_of_month_survivor(self, seed_user, savings, seed_periods):
        """A transfer due 2026-02-13 for 2026-02-01, its schedule cleared since."""
        template = TransferTemplate(
            user_id=seed_user["user"].id,
            newest_from_account_id=seed_user["account"].id,
            newest_to_account_id=savings.id,
            name="First of month",
        )
        db.session.add(template)
        db.session.flush()
        state_template_price(template, Decimal("200.00"))
        make_cadence_rule(template, MONTHLY_FIRST, starts_on=date(2026, 2, 1))
        xfer = generate_transfer_of(template, seed_periods[3])
        clear_the_schedule(template)
        db.session.commit()
        assert xfer.is_placed is True
        assert (xfer.occurs_on, xfer.due_date) == (date(2026, 2, 1), date(2026, 2, 13))
        return xfer

    def test_a_save_that_re_posts_the_date_re_keys_nothing(
        self, app, auth_client, seed_user, seed_periods,
    ):
        """A save that posts the same due date back keeps both of its days, and saves the note."""
        with app.app_context():
            xfer = self._first_of_month_survivor(seed_user, _savings(seed_user), seed_periods)
            resp = submit_transfer_card(auth_client, xfer, notes="a note")
            assert resp.status_code == 200, resp.data
            db.session.refresh(xfer)
            assert xfer.notes == "a note"
            assert (xfer.occurs_on, xfer.due_date) == (date(2026, 2, 1), date(2026, 2, 13))

    def test_a_moved_date_carries_the_occurrence(
        self, app, auth_client, seed_user, seed_periods,
    ):
        """THE CONTROL: the writer still fires when the date moves."""
        with app.app_context():
            xfer = self._first_of_month_survivor(seed_user, _savings(seed_user), seed_periods)
            resp = submit_transfer_card(auth_client, xfer, due_date="2026-02-16")
            assert resp.status_code == 200, resp.data
            db.session.refresh(xfer)
            assert (xfer.occurs_on, xfer.due_date) == (date(2026, 2, 16), date(2026, 2, 16))


class TestADayASiblingHolds:
    """A cleared cadence's transfers may share a day (ruling#5996).

    Each is a payment of its own, so a date typed or a paycheck chosen for one leaves
    the other as it is.  The date index refused a second until task#5915, and these
    doors refused it in words (**R-BAL96**).
    """

    def test_a_date_typed_onto_a_siblings_day_is_saved(
        self, app, auth_client, seed_user, seed_periods_today,
    ):
        """One given the other's day takes it and keeps its paycheck; the other keeps its day."""
        with app.app_context():
            savings = _savings(seed_user)
            future = _future(seed_periods_today)
            first, second = _survivors(seed_user, savings, future[:2])
            day = second.occurs_on
            assert day == second.due_date == future[1].start_date
            resp = submit_transfer_card(auth_client, first, due_date=day.isoformat())
            assert resp.status_code == 200, resp.data
            for xfer in (first, second):
                db.session.refresh(xfer)
                assert (xfer.occurs_on, xfer.due_date) == (day, day)
                assert xfer.is_deleted is False
            assert first.pay_period_id == future[0].id
            assert second.stated_due_date is None

    def test_a_period_move_onto_a_siblings_day_is_saved(
        self, app, auth_client, seed_user, seed_periods_today,
    ):
        """Given no day, it follows onto the paycheck's first day, which the other holds.

        It answers no occurrence there, and the other goes on answering that day.
        """
        with app.app_context():
            savings = _savings(seed_user)
            future = _future(seed_periods_today)
            first, second = _survivors(seed_user, savings, future[:2])
            day = future[1].start_date
            assert second.occurs_on == day
            assert first.due_date == future[0].start_date
            resp = submit_transfer_card(auth_client, first, pay_period_id=str(future[1].id))
            assert resp.status_code == 200, resp.data
            for xfer in (first, second):
                db.session.refresh(xfer)
                assert xfer.pay_period_id == future[1].id
                assert xfer.due_date == day
            assert (first.occurs_on, second.occurs_on) == (None, day)

    def test_an_untouched_save_moves_nothing(
        self, app, auth_client, seed_user, seed_periods_today,
    ):
        """THE CONTROL: the form re-submits the day the transfer already has."""
        with app.app_context():
            savings = _savings(seed_user)
            future = _future(seed_periods_today)
            first, _ = _survivors(seed_user, savings, future[:2])
            day = first.occurs_on
            resp = submit_transfer_card(auth_client, first)
            assert resp.status_code == 200, resp.data
            db.session.refresh(first)
            assert (first.occurs_on, first.due_date) == (day, day)
