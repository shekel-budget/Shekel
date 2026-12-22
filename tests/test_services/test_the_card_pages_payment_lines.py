"""
Shekel Budget App -- the payments a card's page states under what it owes

Step#1035's task#5767 (ruling#5787 and ruling#5817): what the card owes is as
of the end of a day, the paycheck holding today's last, so it is already net
of each payment the card takes in by then.  The line under it names the first
payment the card takes in after that day, the one that pays the figure, and
each payment from today already off the figure has a line of its own above
(:func:`app.services.card_figures.payment_lines`).  The split is by the day the
card's running total takes a payment in, never the day it is dated
(:func:`app.services.balance_at.card_payments_through`).  Each figure is
computed by hand in the test that asserts it; the page's drawing of them is
``tests/test_routes/test_the_cards_own_page.py``'s.

**The calendar** is ``seed_periods``': paychecks every 14 days from Fri Jan 2
2026, so the Jan 16 paycheck covers Jan 16-29 and Jan 30's Jan 30-Feb 12.
**The card** opens owing $0.00 on Jan 2 and closes on the 5th, falling due on
the 27th unless a test states otherwise.
"""

from datetime import date
from decimal import Decimal

from app.extensions import db
from app.services import transfer_service
from app.services.balance_at import BalanceContext
from app.services.card_figures import CardNextPayment, CardPaymentLines
from app.services.card_page import card_page_figures
from app.services.card_terms import load_card_term_versions
from tests._test_helpers import freeze_today
from tests.test_services.test_card_payment_follows_what_is_owed import (
    _payoff,
    _scheduled,
    _true_up,
)
from tests.test_services.test_card_payment_price import (
    _card,
    _row,
    _spend,
    _type_over,
)

_JAN_3 = date(2026, 1, 3)
_JAN_12 = date(2026, 1, 12)
_JAN_16 = date(2026, 1, 16)
_JAN_18 = date(2026, 1, 18)
_JAN_20 = date(2026, 1, 20)
_JAN_27 = date(2026, 1, 27)
_JAN_29 = date(2026, 1, 29)
_JAN_30 = date(2026, 1, 30)
_FEB_27 = date(2026, 2, 27)
_FEB_28 = date(2026, 2, 28)


def _figures(card, as_of):
    """What a fresh pass held at *as_of* states on *card*'s page."""
    return card_page_figures(
        card, BalanceContext.build(card.user_id, as_of=as_of),
        load_card_term_versions(card.id),
    )


def _payment(seed_user, dated_on, amount, *, on_paydays):
    """One of the card's payments from checking, as its page states it."""
    return CardNextPayment(
        dated_on=dated_on, amount=Decimal(amount),
        leaves=seed_user["account"].name, on_paydays=on_paydays,
    )


def _bought(seed_user, card, seed_periods):
    """$800 on *card* Jan 3 and $100 Jan 12, both in the Jan 2 paycheck."""
    _spend(seed_user, card, seed_periods[0], "800.00", _JAN_3)
    _spend(seed_user, card, seed_periods[0], "100.00", _JAN_12)


class TestOnAPayday:
    """Payoff rows each payday, read on payday Jan 16 (the review's finding M2)."""

    def test_todays_payment_is_above_the_payday_that_pays_the_figure(
        self, seed_user, seed_periods,
    ):
        """$300.00 owed as of Jan 29: net of today's $900.00, paid by Jan 30's $300.00.

        Today's row pays what the card owed at the end of Jan 15, 800 + 100 =
        $900.00, and reaches the card tomorrow, Jan 17 (ruling R-G), inside
        the Jan 16 paycheck.  So at the end of Jan 29, with $300 bought Jan
        20, the card owes 900 - 900 + 300 = $300.00, which the Jan 30 row pays:
        what the card owes at the end of Jan 29.
        """
        card = _card(seed_user)
        _bought(seed_user, card, seed_periods)
        _spend(seed_user, card, seed_periods[1], "300.00", _JAN_20)
        _payoff(seed_user, card)

        figures = _figures(card, _JAN_16)

        assert (figures.owed, figures.owed_on) == (Decimal("300.00"), _JAN_29)
        assert figures.payments == CardPaymentLines(
            taken_off=(_payment(seed_user, _JAN_16, "900.00", on_paydays=True),),
            pays_it=_payment(seed_user, _JAN_30, "300.00", on_paydays=True),
        )


class TestOnTheCardsDueDates:
    """A payment scheduled on each due date, read on an ordinary day (ruling#5817)."""

    def test_a_due_date_inside_the_paycheck_is_above_the_next(
        self, seed_user, seed_periods,
    ):
        """Read Sun Jan 18: $100.00 owed as of Jan 29, net of Jan 27's $800.00; Feb 27 pays it.

        The statement balance on each due date: Jan 27's payment pays the Jan
        5 statement, $800.00 (the end of Jan 4), and the card takes it in on
        Jan 27, inside the Jan 16 paycheck.  So at the end of Jan 29 it owes
        800 + 100 - 800 = $100.00.  Feb 27's pays the Feb 5 statement, what
        the card owed at the end of Feb 4: the same $100.00.
        """
        card = _card(seed_user)
        _bought(seed_user, card, seed_periods)
        _scheduled(seed_user, card)

        figures = _figures(card, _JAN_18)

        assert (figures.owed, figures.owed_on) == (Decimal("100.00"), _JAN_29)
        assert figures.payments == CardPaymentLines(
            taken_off=(_payment(seed_user, _JAN_27, "800.00", on_paydays=False),),
            pays_it=_payment(seed_user, _FEB_27, "100.00", on_paydays=False),
        )


class TestTheDayTheCardTakesItIn:
    """The split is the fold's own day a payment is taken in, not its date nor R-G's."""

    def test_a_typed_payment_a_true_up_holds_today_is_off_the_figure(
        self, seed_user, seed_periods,
    ):
        """Due on the 29th, read Jan 29, the paycheck's last day: today's typed $800 is inside.

        $800 bought Jan 3 is the Jan 5 statement, due Jan 29.  Its payment is
        typed at $800.00, and the card is trued up to $0.00 owed that day: a
        balance read off the card's website holds money sent by its day
        (ruling#2963), so the card holds the payment from Jan 29 itself, not
        from tomorrow as an untyped row dated today would land (ruling R-G).
        So what the card owes at the end of today, $0.00, is net of it, and
        the payment that pays that figure is the next, Feb 28's (the 29th
        clamped into February): the Feb 5 statement, what the card owed at
        the end of Feb 4, $0.00.
        """
        card = _card(seed_user, due_day=29)
        _spend(seed_user, card, seed_periods[0], "800.00", _JAN_3)
        template = _scheduled(seed_user, card)
        _type_over(_row(template, _JAN_29), "800.00")
        _true_up(card, "0.00", _JAN_29)

        figures = _figures(card, _JAN_29)

        assert (figures.owed, figures.owed_on) == (Decimal("0.00"), _JAN_29)
        assert figures.payments == CardPaymentLines(
            taken_off=(_payment(seed_user, _JAN_29, "800.00", on_paydays=False),),
            pays_it=_payment(seed_user, _FEB_28, "0.00", on_paydays=False),
        )

    def test_two_rows_dated_today_part_where_the_card_does(
        self, seed_user, seed_periods, monkeypatch,
    ):
        """$300 typed for today and inside today's true-up; the $500.00 left pays the figure.

        Due on the 29th, read Jan 29, the paycheck's last day.  $800 bought
        Jan 3 is the Jan 5 statement.  Its payment is typed at $300.00, and
        the card trued up to $500.00 owed that day, which holds the $300
        (ruling#2963).  Feb 28's payment is moved into this paycheck today, so
        it is dated today too (ruling#4823) and pays what is left of the
        statement, 800 - 300 = $500.00; it reaches the card tomorrow (ruling
        R-G).  So the $500.00 owed at the end of today is net of the $300.00
        and not of the $500.00, which pays it.  Taken together the day reads
        $800.00, which the figure is neither net of nor paid by.
        """
        freeze_today(monkeypatch, _JAN_29)
        card = _card(seed_user, due_day=29)
        _spend(seed_user, card, seed_periods[0], "800.00", _JAN_3)
        template = _scheduled(seed_user, card)
        _type_over(_row(template, _JAN_29), "300.00")
        moved = _row(template, _FEB_28)
        transfer_service.update_transfer(
            moved.id, moved.user_id, pay_period_id=seed_periods[1].id,
        )
        db.session.commit()
        _true_up(card, "500.00", _JAN_29)

        figures = _figures(card, _JAN_29)

        assert moved.due_date == _JAN_29
        assert (figures.owed, figures.owed_on) == (Decimal("500.00"), _JAN_29)
        assert figures.payments == CardPaymentLines(
            taken_off=(_payment(seed_user, _JAN_29, "300.00", on_paydays=False),),
            pays_it=_payment(seed_user, _JAN_29, "500.00", on_paydays=False),
        )
