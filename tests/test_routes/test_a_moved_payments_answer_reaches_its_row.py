"""
Shekel Budget App -- which payments an answer about a moved date reaches

Plan step **credit_card:CC-6**, its task plan#4963.  A change of a card's terms asks
about each payment its owner typed over on a date the change takes away.  The page's
Apply takes the answers first, for the rows the save's one pass would hold back, and
then runs that pass.  Pinned here, at the terms door:

* an answer reaches only a row the page asks about: a post naming one whose date did
  not move, or one in a paycheck already over, changes nothing about it;
* every payment into the card is answered, not the first alone;
* a payment left over from a paycheck that has ended, answered "Move", drops the
  typed figure and stays where its owner put it.

What the page asks, and what "Move" and "Keep" leave, are
``test_a_terms_change_moves_the_payments``'s, with the calendar and the card: $200.00
from checking on each 27th from Jan 27, the due day corrected to the 20th.
"""

from datetime import date
from decimal import Decimal

import pytest

from app.extensions import db
from app.models.transfer import Transfer
from app.services import transfer_service
from tests._test_helpers import freeze_today
from tests.test_routes.test_a_terms_change_moves_the_payments import (
    _DUE_ON_20,
    _DUE_ON_20_FORM,
    _apply,
    _card_with_payment,
    _figure,
    _generated,
    _live_dates,
    _read_chooser,
    _typed_over,
)
from tests.test_services.test_due_date_repeat_read_pass import _payment

_JAN_27 = date(2026, 1, 27)
_FEB_14 = date(2026, 2, 14)
_FEB_27 = date(2026, 2, 27)
_MAR_20 = date(2026, 3, 20)
_MAR_27 = date(2026, 3, 27)


@pytest.fixture(name="on_jan_8")
def _on_jan_8(monkeypatch):
    """Today is Jan 8, in the first paycheck: the pass reaches every row."""
    freeze_today(monkeypatch, date(2026, 1, 8))


@pytest.fixture(name="on_feb_14")
def _on_feb_14(monkeypatch):
    """Today is Feb 14, in Feb 13's paycheck: Jan 27's, Jan 16 to 29, has ended."""
    freeze_today(monkeypatch, _FEB_14)


def _asked(auth_client, card, **typed):
    """Correct the due day to the 20th, *typed* over the form; the page it stops on."""
    return _read_chooser(auth_client.post(
        f"/accounts/{card.id}/card/terms", data={**_DUE_ON_20_FORM, **typed},
    ))


def _answer_move(auth_client, page, *row_ids):
    """Apply *page* with "Move" for each of *row_ids*, asked about or not."""
    response = _apply(
        auth_client, page, {f"conflict_decision_{row_id}": "use" for row_id in row_ids},
    )
    assert response.status_code == 302


class TestAnAnswerReachesOnlyTheRowsAskedAbout:
    """The pass holds back rows the page never asks about; their figures stand."""

    @pytest.mark.usefixtures("on_jan_8", "seed_periods")
    def test_one_whose_date_did_not_move_keeps_its_figure(
        self, app, auth_client, seed_user,
    ):
        """From Mar 1: Feb 27 is still a due date and still typed over, so $300.00 stands."""
        with app.app_context():
            card, template = _card_with_payment(seed_user)
            stands = _typed_over(seed_user, template, _FEB_27)
            moves = _typed_over(seed_user, template, _MAR_27)
            page = _asked(auth_client, card, effective_date="2026-03-01")
            assert page.radio_names == {f"conflict_decision_{moves}"}

            _answer_move(auth_client, page, stands, moves)

            assert _live_dates(template) == [
                _JAN_27, _FEB_27, _MAR_20, date(2026, 4, 20), date(2026, 5, 20),
            ]
            assert db.session.get(Transfer, stands).is_override is True
            assert _figure(stands, seed_user) == Decimal("300.00")

    @pytest.mark.usefixtures("on_feb_14", "seed_periods")
    def test_one_in_a_paycheck_already_over_keeps_its_figure(
        self, app, auth_client, seed_user,
    ):
        """Feb 14: Jan 27's payment is where it was made, and no pass reaches it there."""
        with app.app_context():
            card, template = _card_with_payment(seed_user)
            over = _typed_over(seed_user, template, _JAN_27)
            moves = _typed_over(seed_user, template, _FEB_27)
            page = _asked(auth_client, card)
            assert page.radio_names == {f"conflict_decision_{moves}"}

            _answer_move(auth_client, page, over, moves)

            # Jan 20's paycheck is over too, so nothing is written there.
            assert _live_dates(template) == [_JAN_27, *_DUE_ON_20[1:]]
            assert db.session.get(Transfer, over).is_override is True
            assert _figure(over, seed_user) == Decimal("300.00")


class TestEveryRowAskedAboutIsAnswered:
    """Each payment into the card, and one whose own paycheck has ended."""

    @pytest.mark.usefixtures("on_jan_8", "seed_periods")
    def test_each_payment_into_the_card_leaves_the_old_date(
        self, app, auth_client, seed_user,
    ):
        """Two payments on Feb 27, both answered "Move": neither leaves a row there."""
        with app.app_context():
            card, first = _card_with_payment(seed_user)
            second = _payment(seed_user, card, name="Second payment")
            _generated(seed_user, second)
            moves = [
                _typed_over(seed_user, template, _FEB_27)
                for template in (first, second)
            ]

            _answer_move(auth_client, _asked(auth_client, card), *moves)

            assert _live_dates(first) == _DUE_ON_20
            assert _live_dates(second) == _DUE_ON_20

    @pytest.mark.usefixtures("on_feb_14")
    def test_one_left_over_from_an_ended_paycheck_keeps_its_place(
        self, app, auth_client, seed_user, seed_periods,
    ):
        """Feb 14: Jan 27's payment, put in Feb 13's paycheck, drops its figure and stays.

        Its own paycheck ended Jan 29, so no pass writes that statement's payment
        again and this row is it (ruling plan#4960).  It is dated the day it was
        moved, Feb 14: handed back without its hold, the pass would date it Jan 27,
        inside any true-up since.
        """
        with app.app_context():
            card, template = _card_with_payment(seed_user)
            left_over = _typed_over(seed_user, template, _JAN_27)
            transfer_service.update_transfer(
                left_over, seed_user["user"].id,
                pay_period_id=seed_periods[3].id, is_override=True,
            )
            db.session.commit()

            _answer_move(auth_client, _asked(auth_client, card), left_over)

            db.session.expire_all()
            stays = db.session.get(Transfer, left_over)
            assert stays.due_date == _FEB_14
            assert stays.pay_period_id == seed_periods[3].id
            assert stays.is_override is True
            assert _figure(left_over, seed_user) == Decimal("200.00")
