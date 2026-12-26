"""
Shekel Budget App -- a card payment moved off its due date is one the owner sends himself

step#6885, its task#7021.  A payment repeating on each statement's due date is taken by the
card company on that date (ruling#2889), so Paid records the date, and a balance typed since
holds it.  One the owner moved is not: he sends it, so it leaves checking on the day he
presses Paid and, at the amount the card worked out from its balance, comes after that
balance (ruling#4906).

**The example.**  Checking opens at $1,000.00.  $800.00 is bought on the card Jan 3, on the
statement closing Jan 5 and due Jan 27, whose balance is scheduled on each due date.  $800.00
is typed for the card on Jan 14, and that day the Jan 27 payment is moved into Jan 2's
paycheck, to pay early.  Unpaid, the plan reads, by hand: checking 1,000 - 800 = $200.00 and
the card 800 - 800 = $0.00 on Jan 30, and Feb 27 asks $0.00.  Paid makes the plan come true,
so it reads the same.

**The failing control**: the payment read as inside the $800.00 it was worked out from, so the
card owed $800.00 and Feb 27 asked for it again, in one save and in two.
"""

from datetime import date
from decimal import Decimal

import pytest

from app import ref_cache
from app.enums import StatusEnum
from app.extensions import db
from app.services import transfer_service
from app.services.settle_day import recorded_settle_day
from app.services.transfer_legs import transfer_sides
from app.utils.balance_predicates import is_projected
from tests.test_routes._not_in_the_balance import not_in_it
from tests.test_routes.test_a_typed_payoff_asks_about_the_balance import (
    _answer,
    _typed,
    _words,
)
from tests.test_routes.test_card_repeating_row_moved import _row_of, _save
from tests.test_routes.test_card_row_with_no_date import _held_at
from tests.test_services.test_card_payment_follows_what_is_owed import (
    _balances,
    _scheduled,
)
from tests.test_services.test_card_payment_price import _card, _price, _row, _spend
from tests.test_services.test_due_date_repeat_read_pass import _generate, _payment

_JAN_3 = date(2026, 1, 3)
_JAN_13 = date(2026, 1, 13)
_JAN_14 = date(2026, 1, 14)
_JAN_15 = date(2026, 1, 15)
_JAN_27 = date(2026, 1, 27)
_JAN_30 = date(2026, 1, 30)
_FEB_27 = date(2026, 2, 27)

_ZERO = Decimal("0.00")

#: ``(checking, what the card owes, what Feb 27 asks)`` on Jan 30, by hand above.
_CAME_TRUE = (Decimal("200.00"), _ZERO, _ZERO)

_UNANSWERED = (
    "Nothing was saved. Say whether this payment is already in the balance you typed for "
    "this card for Jan 14."
)


@pytest.fixture(name="today")
def _today():
    """The day every request is held at; a class may restate it."""
    return _JAN_14


@pytest.fixture(name="held", autouse=True)
def _held(today):
    """Today, from before the client signs in."""
    with _held_at(today):
        yield


@pytest.fixture(name="client")
def _client(held, request):  # pylint: disable=unused-argument
    """The signed-in client.

    Pylint: ``unused-argument`` -- *held* orders the clock before the sign-in.
    """
    return request.getfixturevalue("auth_client")


@pytest.fixture(name="card")
def _the_card(seed_user, seed_periods):
    """The module's card: $800.00 bought on it Jan 3."""
    card = _card(seed_user)
    _spend(seed_user, card, seed_periods[0], "800.00", _JAN_3)
    return card


@pytest.fixture(name="due")
def _due(seed_user, card):
    """The card's statement balance, scheduled on each due date."""
    return _scheduled(seed_user, card)


def _paid():
    """Paid, as the Status menu posts it."""
    return {"status_id": str(ref_cache.status_id(StatusEnum.DONE))}


def _early(seed_periods):
    """The move into Jan 2's paycheck, as the card's Pay Period menu posts it."""
    return {"pay_period_id": str(seed_periods[0].id)}


def _ends_at(seed_user, card, due, today=_JAN_14):
    """:data:`_CAME_TRUE`'s three figures, read on *today*."""
    db.session.expire_all()
    checking, held = _balances(seed_user, card, today, _JAN_30)
    return checking, -held, _price(due, _FEB_27, today)


def _days(row):
    """``(checking's recorded day, the card's)`` of *row*."""
    db.session.expire_all()
    return tuple(recorded_settle_day(leg.record).day for leg in transfer_sides(row))


class TestPaidMakesThePlanComeTrue:
    """At the amount the card worked out, what is read before Paid is read after it."""

    @pytest.mark.parametrize("dated", [None, _JAN_13], ids=["by the move", "Jan 13 typed"])
    @pytest.mark.parametrize("in_one", [True, False], ids=["one save", "two saves"])
    def test_moved_and_paid(  # pylint: disable=too-many-arguments,too-many-positional-arguments
        self, client, seed_user, seed_periods, card, due, dated, in_one,
    ):
        """Dated today by the move, or Jan 13 by him: it leaves both accounts Jan 14.

        The date box opens once the move is saved (``card_today.date_left_by_a_move``), so
        he types the day in a later save.

        Pylint: ``too-many-arguments``, ``too-many-positional-arguments`` (8/5) -- the
        scenario's fixtures, and the two ways the change is made.
        """
        _typed(card, "800.00", _JAN_14)
        row = _row_of(due, _JAN_27)
        change = _early(seed_periods)
        if dated is not None:
            assert _save(client, row, **change).status_code == 200
            change = {"due_date": dated.isoformat()}
        if not in_one:
            assert _save(client, row, **change).status_code == 200
            assert _ends_at(seed_user, card, due) == _CAME_TRUE
            change = {}

        response = _save(client, row, **change, **_paid())

        assert response.status_code == 200, response.data[:400]
        db.session.expire_all()
        assert row.due_date == (_JAN_14 if dated is None else dated)
        assert _days(row) == (_JAN_14, _JAN_14)
        assert _ends_at(seed_user, card, due) == _CAME_TRUE


class TestThePressIsTheDayItLeaves:
    """Moved Jan 14 and Paid the day after: the card company took nothing on Jan 14."""

    @pytest.fixture(name="today")
    def _jan_15(self):
        """The day after the move."""
        return _JAN_15

    def _moved(self, row, period):
        """*row* moved into *period* on Jan 14, before today's sign-in."""
        with _held_at(_JAN_14):
            transfer_service.update_transfer(
                row.id, row.user_id, pay_period_id=period.id, is_override=True,
            )
            db.session.commit()
        db.session.expire_all()
        assert row.due_date == _JAN_14

    def test_a_balance_typed_since_the_move_does_not_hold_it(
        self, client, seed_user, seed_periods, card, due,
    ):
        """$800.00 typed Jan 15, then Paid: he had not sent it, so it comes off that."""
        row = _row_of(due, _JAN_27)
        self._moved(row, seed_periods[0])
        _typed(card, "800.00", _JAN_15)
        assert _ends_at(seed_user, card, due, _JAN_15) == _CAME_TRUE

        response = _save(client, row, **_paid())

        assert response.status_code == 200, response.data[:400]
        assert _days(row) == (_JAN_15, _JAN_15)
        assert _ends_at(seed_user, card, due, _JAN_15) == _CAME_TRUE

    def test_no_balance_typed_the_card_keeps_its_date(
        self, client, seed_user, seed_periods, card, due,
    ):
        """Checking on the press, the card on the payment's own date (ruling#4906)."""
        row = _row_of(due, _JAN_27)
        self._moved(row, seed_periods[0])

        assert _save(client, row, **_paid()).status_code == 200

        assert _days(row) == (_JAN_15, _JAN_14)
        assert _ends_at(seed_user, card, due, _JAN_15) == _CAME_TRUE

    def test_a_set_amount_leaves_on_the_press_too(
        self, client, seed_user, seed_periods, card,
    ):
        """A plain $200.00 transfer on each due date, moved: he sends that one as well.

        On Jan 30 checking holds 1,000 - 200 = $800.00 and the card owes 800 - 200 =
        $600.00.
        """
        fixed = _payment(seed_user, card)
        _generate(seed_user, fixed)
        db.session.commit()
        row = _row(fixed, _JAN_27)
        self._moved(row, seed_periods[0])

        assert _save(client, row, **_paid(), **not_in_it(row)).status_code == 200

        assert _days(row) == (_JAN_15, _JAN_14)
        checking, held = _balances(seed_user, card, _JAN_15, _JAN_30)
        assert (checking, -held) == (Decimal("800.00"), Decimal("600.00"))


class TestAnAmountHeTypes:
    """$300.00 sent early: the $800.00 could hold it or not, so he is asked."""

    def test_beside_the_move_and_paid_he_is_asked(
        self, client, seed_user, seed_periods, card, due,
    ):
        """Refused whole and asked; No in the same save leaves 800 - 300 = $500.00.

        Planned for the paycheck after Jan 14's, the popup asks before the move as well
        (ruling#7164).  Checking holds 1,000 - 300 = $700.00 and Feb 27 asks the $500.00 left.
        """
        balance = _typed(card, "800.00", _JAN_14)
        row = _row_of(due, _JAN_27)
        change = {"amount": "300.00", **_early(seed_periods)}

        response = _save(client, row, **change, **_paid())

        assert response.status_code == 400
        assert _UNANSWERED in _words(response)
        db.session.expire_all()
        assert is_projected(row)
        assert (row.amount, row.due_date) == (None, _JAN_27)

        response = _save(client, row, **change, **_answer(balance, False), **_paid())
        assert response.status_code == 200, response.data[:400]
        assert _ends_at(seed_user, card, due) == (
            Decimal("700.00"), Decimal("500.00"), Decimal("500.00"),
        )
