"""
Shekel Budget App -- which payments an answer about a switched payment reaches

Plan step **credit_card:CC-6**, its task#4963, and step#5216's task#6248.  Switching a
card's payment between payoff rows each payday and a payment scheduled with the card
company asks about each payment its owner typed over that the switch moves.  The page's
Apply takes the answers first, for the rows the save's one pass would hold back, and then
runs that pass.  Pinned here:

* an answer reaches only a row the page asks about: a post naming one on a date both
  repeats have changes nothing about it;
* one the switch leaves in the old repeat, because its paycheck is over, is not asked
  about, wherever its owner has since put it, and keeps its amount.

What the page asks, and what "Move" and "Keep" leave, are ``test_the_card_payment_door``'s,
with the calendar and the card: everything on the card each payday from Jan 2, $800.00
bought Jan 3, and a switch to its due dates, Jan 27, Feb 27, Mar 27 and Apr 27.
"""

from datetime import date
from decimal import Decimal

import pytest

from app.extensions import db
from app.models.transfer import Transfer
from app.services import transfer_service
from tests._test_helpers import freeze_today
from tests.test_routes.test_a_terms_change_moves_the_payments import (
    _figure,
    _live_dates,
    _typed_over,
)
from tests.test_routes.test_the_card_payment_door import (
    _apply,
    _card,
    _read_chooser,
    _switch,
    _with_its_payoff,
)
from tests.test_services.test_card_payment_follows_what_is_owed import _scheduled
from tests.test_services.test_due_date_repeat_read_pass import _DUE_ON_27

_JAN_16 = date(2026, 1, 16)
_JAN_27 = date(2026, 1, 27)
_FEB_13 = date(2026, 2, 13)
_FEB_14 = date(2026, 2, 14)
_FEB_27 = date(2026, 2, 27)


@pytest.fixture(name="on_jan_8")
def _on_jan_8(monkeypatch):
    """Today is Jan 8, in the first paycheck: the pass reaches every row."""
    freeze_today(monkeypatch, date(2026, 1, 8))


@pytest.fixture(name="on_feb_14")
def _on_feb_14(monkeypatch):
    """Today is Feb 14, in Feb 13's paycheck: Jan 16's, Jan 16 to 29, has ended."""
    freeze_today(monkeypatch, _FEB_14)


def _answer_move(auth_client, page, *row_ids):
    """Apply *page* with "Move" for each of *row_ids*, asked about or not."""
    response = _apply(
        auth_client, page, {f"conflict_decision_{row_id}": "use" for row_id in row_ids},
    )
    assert response.status_code == 302


class TestAnAnswerReachesOnlyTheRowsAskedAbout:
    """The pass holds back rows the page never asks about; their figures stand."""

    @pytest.mark.usefixtures("on_jan_8")
    def test_one_on_a_date_both_repeats_have_keeps_its_figure(
        self, app, auth_client, seed_user, seed_periods,
    ):
        """Feb 27 is a payday and a due date: named in the post, its $300.00 stands."""
        with app.app_context():
            card = _card(seed_user)
            template = _with_its_payoff(seed_user, seed_periods, card)
            stands = _typed_over(seed_user, template, _FEB_27)
            moves = _typed_over(seed_user, template, _JAN_16)
            page = _read_chooser(_switch(auth_client, card, "statement"))
            assert page.radio_names == {f"conflict_decision_{moves}"}

            _answer_move(auth_client, page, stands, moves)

            assert _live_dates(template) == _DUE_ON_27
            assert db.session.get(Transfer, stands).is_override is True
            assert _figure(stands, seed_user) == Decimal("300.00")

    @pytest.mark.usefixtures("on_feb_14")
    def test_one_in_a_paycheck_already_over_keeps_its_figure(
        self, app, auth_client, seed_user, seed_periods,
    ):
        """Feb 14: Jan 16's payment is where it was made, and no switch reaches it there."""
        with app.app_context():
            card = _card(seed_user)
            template = _with_its_payoff(seed_user, seed_periods, card)
            over = _typed_over(seed_user, template, _JAN_16)
            moves = _typed_over(seed_user, template, _FEB_13)
            page = _read_chooser(_switch(auth_client, card, "statement"))
            assert page.radio_names == {f"conflict_decision_{moves}"}

            _answer_move(auth_client, page, over, moves)

            assert db.session.get(Transfer, over).is_override is True
            assert _figure(over, seed_user) == Decimal("300.00")
            assert db.session.get(Transfer, moves) is None


class TestOneTheSwitchLeavesInTheOldRepeat:
    """A payment of an ended paycheck, put in today's: the switch does not move it."""

    @pytest.mark.usefixtures("on_feb_14")
    def test_it_is_not_asked_about_and_keeps_its_place_and_figure(
        self, app, auth_client, seed_user, seed_periods,
    ):
        """Feb 14: Jan 27's $300.00, put in Feb 13's paycheck, is still in it.

        Scheduled on each due date, then switched to payoff rows.  Its own paycheck ended
        Jan 29, so the old repeat keeps it (ruling#4960) though Jan 27 is no payday.  It
        is dated the day it was moved, Feb 14 (ruling#2965), before the switch and after.
        """
        with app.app_context():
            card = _card(seed_user)
            template = _scheduled(seed_user, card)
            left_over = _typed_over(seed_user, template, _JAN_27)
            transfer_service.update_transfer(
                left_over, seed_user["user"].id,
                pay_period_id=seed_periods[3].id, is_override=True,
            )
            db.session.commit()
            assert db.session.get(Transfer, left_over).due_date == _FEB_14

            assert _switch(auth_client, card, "payoff").status_code == 302

            db.session.expire_all()
            stays = db.session.get(Transfer, left_over)
            assert stays.due_date == _FEB_14
            assert stays.pay_period_id == seed_periods[3].id
            assert _figure(left_over, seed_user) == Decimal("300.00")
            assert _FEB_13 in _live_dates(template)
