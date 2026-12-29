"""
Shekel Budget App -- a card's line sent on the very day a balance was typed for

Plan step **step#6768**, its task#6938.  The card's own line says the day a payment was sent and
not the hour, so on the balance's own day it cannot say which came first: matching it leaves the
payment where the books had it.  Sent before that day, the balance had it (ruling#6700).

**The example**, made up: $1,000.00 bought on the card on Jan 3, $800.00 typed for Jan 17, and a
$200.00 payment marked Paid after it, so the card owes 800 - 200 = $600.00.  Its own line says it
was sent on Jan 17 and posted Jan 19.  By hand it still owes $600.00.

**The failing control** is the tree before the task: $800.00 as soon as the line was matched, and
a payoff of the whole balance came back as owed.
"""

from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Any

import pytest

from app.extensions import db
from app.services import transfer_service
from app.services.statement_match import release_match
from tests._card_charges import post_charge
from tests._card_payments import one_off_payment, payday_payoff, payment_price, settle_payment
from tests._card_terms import a_visa
from tests._events import event_of, side_on
from tests._review_pass import accepted_acts
from tests._statement_rows import a_sighting, an_import
from tests._test_helpers import freeze_today
from tests._typed_balances import true_up_card
from tests.test_routes.test_card_repeating_row_moved import _row_of
from tests.test_services.test_cash_walk.test_a_payment_by_the_day_it_was_sent import (
    _JAN,
    _line,
    _matched,
    _owes,
)

_OUT = ["800.00", "600.00"]
_IN = ["800.00", "800.00"]


@dataclass(frozen=True)
class _Owner:
    """The example's owner, and what they do.

    Attributes:
        seed: The seeded owner.
        periods: Their paychecks.
        card: The card, $1,000.00 bought on it on Jan 3.
        clock: What holds today for a press.
    """

    seed: dict
    periods: list
    card: Any
    clock: pytest.MonkeyPatch

    def plans(self, day):
        """The $200.00 planned for *day*."""
        return one_off_payment(self.seed, self.card, self.periods[1], "200.00", _JAN[day])

    def presses_paid(self, payment, day):
        """Press Paid on *payment* on *day*, typing nothing."""
        with self.clock.context() as clock:
            freeze_today(clock, _JAN[day])
            transfer_service.settle_transfer(payment.id, payment.user_id)
        db.session.commit()
        assert side_on(event_of(payment), self.seed["account"]).bank_day.day == _JAN[day]

    def matches(self, payment, *, sent, posted=19, amount="200.00"):
        """Match *payment* to a line of the card's own, and return the line."""
        line = _line(self.seed, self.card, sent=sent, posted=posted, amount=amount)
        _matched(line, payment)
        return line

    def undoes(self):
        """Undo the one match there is."""
        (act,) = accepted_acts(self.seed, self.card)
        release_match(act.match_id, self.card.user_id, self.card.id)
        db.session.commit()
        db.session.expire_all()

    def is_shown(self, line, *, sent):
        """A later file of the card's says *line* was sent on another day."""
        a_sighting(self.seed, an_import(self.seed, self.card), line, transaction_on=_JAN[sent])
        db.session.commit()
        db.session.expire_all()

    def owes(self, *days):
        """What the card owes at the end of each of *days*, read on Jan 22."""
        return _owes(self.seed, self.card, *days)


@pytest.fixture(name="owner")
def _the_owner(seed_user, seed_periods, monkeypatch):
    """The example before anything is typed or paid."""
    card = a_visa(seed_user)
    post_charge(seed_user, card, seed_periods[0], "1000.00", _JAN[3])
    return _Owner(seed_user, seed_periods, card, monkeypatch)


@pytest.fixture(name="later")
def _a_payment_still_to_come(owner):
    """The $200.00 planned for Jan 20, and $800.00 typed for Jan 17."""
    payment = owner.plans(20)
    true_up_card(owner.card, "800.00", _JAN[17])
    return payment


class TestALineOfTheBalancesDayMovesNothing:
    """Marked Paid, then its line of Jan 17 matched."""

    @pytest.mark.parametrize("typed", [False, True], ids=["pressed", "its day typed"])
    def test_a_payoff_marked_paid_the_next_day(self, owner, typed):
        """$1,000.00 owed and typed, paid off that evening: $0.00, and Feb 13 asks $0.00.

        The Jan 16 payoff clears the first $1,000.00 and $1,000.00 more is bought that day,
        so 1,000 - 1,000 + 1,000 = $1,000.00 is typed for Jan 17.  The Jan 30 payoff of it
        is marked Paid on Jan 18.
        """
        template = payday_payoff(owner.seed, owner.card)
        settle_payment(_row_of(template, _JAN[16]), _JAN[16])
        post_charge(owner.seed, owner.card, owner.periods[1], "1000.00", _JAN[16])
        true_up_card(owner.card, "1000.00", _JAN[17])
        payoff = _row_of(template, _JAN[30])
        if typed:
            settle_payment(payoff, _JAN[18])
        else:
            owner.presses_paid(payoff, 18)
        assert owner.owes(17, 22) == ["1000.00", "0.00"]

        owner.matches(payoff, sent=17, amount="1000.00")

        assert owner.owes(17, 19, 22) == ["1000.00", "0.00", "0.00"]
        assert payment_price(template, date(2026, 2, 13), _JAN[22]) == Decimal("0.00")

    @pytest.mark.parametrize("pressed_on", [17, 18, 19])
    @pytest.mark.parametrize("planned", [18, 20])
    def test_one_still_to_come_when_the_balance_was_typed(self, owner, planned, pressed_on):
        """800 - 200 = $600.00 from the press, whichever day he pressed Paid."""
        payment = owner.plans(planned)
        true_up_card(owner.card, "800.00", _JAN[17])
        owner.presses_paid(payment, pressed_on)
        assert owner.owes(pressed_on, 22) == ["600.00", "600.00"]

        owner.matches(payment, sent=17)

        assert owner.owes(17, 22) == _OUT

    def test_one_paid_before_the_balance_was_typed(self, owner):
        """Planned Jan 20, paid early on Jan 17, and $800.00 typed that evening has it."""
        payment = owner.plans(20)
        owner.presses_paid(payment, 17)
        true_up_card(owner.card, "800.00", _JAN[17])
        assert owner.owes(17, 22) == _IN

        owner.matches(payment, sent=17)

        assert owner.owes(17, 22) == _IN

    @pytest.mark.parametrize(("typed", "owes"), [
        pytest.param(17, _IN, id="the balance's day, so in it"),
        pytest.param(18, _OUT, id="the day after, so not in it"),
    ])
    def test_a_day_he_typed_for_the_card(self, owner, later, typed, owes):
        """What his day said of the $800.00 stands: the line of Jan 17 says no more."""
        settle_payment(later, _JAN[typed])
        assert owner.owes(17, 22) == owes

        owner.matches(later, sent=17)

        assert owner.owes(17, 22) == owes

    @pytest.mark.parametrize(("sent", "owes"), [
        pytest.param(16, _IN, id="the day before the balance"),
        pytest.param(18, _OUT, id="the day after"),
    ])
    def test_another_day_says_which(self, owner, later, sent, owes):
        """Sent Jan 16 the $800.00 had it, whatever the plan said; sent Jan 18 it did not."""
        owner.presses_paid(later, 18)
        owner.matches(later, sent=sent)

        assert owner.owes(17, 22) == owes


@pytest.mark.parametrize("wrongly_sent", [16, 18])
def test_a_wrong_line_undone_leaves_no_day_of_his(owner, wrongly_sent):
    """Paid Jan 17 and in the $800.00 typed that evening, as its own line of Jan 17 finds it.

    The wrong line's posting day, Jan 19, is left on the payment by the undo.  It is not his
    and does not say the payment came after the $800.00.
    """
    payment = owner.plans(17)
    owner.presses_paid(payment, 17)
    true_up_card(owner.card, "800.00", _JAN[17])
    owner.matches(payment, sent=wrongly_sent)
    owner.undoes()

    owner.matches(payment, sent=17, posted=20)

    assert owner.owes(17, 22) == _IN


@pytest.mark.parametrize("paid_first", [True, False], ids=["marked paid", "the line pays it"])
class TestTheAnswerIsTheLinesAlone:
    """The right line gives one answer, whatever was matched or said before it: $600.00."""

    @pytest.mark.parametrize("wrongly_sent", [16, 18])
    def test_a_wrong_line_undone(self, owner, later, paid_first, wrongly_sent):
        """Another line matched by mistake and undone, then its own of Jan 17."""
        if paid_first:
            owner.presses_paid(later, 18)
        owner.matches(later, sent=wrongly_sent)
        owner.undoes()

        owner.matches(later, sent=17, posted=20)

        assert owner.owes(17, 22) == _OUT

    def test_a_later_file_lowers_the_day(self, owner, later, paid_first):
        """Jan 18 by the first file and Jan 17 by the next: $600.00.  Jan 16: $800.00."""
        if paid_first:
            owner.presses_paid(later, 18)
        line = owner.matches(later, sent=18)
        assert owner.owes(17, 22) == _OUT

        owner.is_shown(line, sent=17)
        assert owner.owes(17, 22) == _OUT

        owner.is_shown(line, sent=16)
        assert owner.owes(17, 22) == _IN
