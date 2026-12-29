"""
Shekel Budget App -- a card's next payment where no saved row is left to be it

Step#4601's task#7051 (finding#5105): a card's next payment is the first of its payment's
rows still planned, and where the saved paychecks hold no such row, the first the app
estimates past them.  Read May 10 with the last saved paycheck ending May 21, the Recurring
page said $0.00 and no day while the calendar drew the $800.00 it pays on May 22.  The
Recurring page, the card's tile and the card's page read the one answer
(:func:`app.services.balance_at.next_card_payment` and
:func:`~app.services.balance_at.card_payments_through`), so each case asks all three.

**The calendar.**  Paydays every 14 days from Fri Jan 2 2026: Apr 24, May 8, May 22, Jun 5.
Ten paychecks are saved, the last covering May 8 to 21, and then thirteen, whose rows run to
Jul 2.  **A case given both reads the same figures in each**: that is the control, whose
answers held before this task.

**The card** opens owing $0.00 on Jan 2, closes on the 5th and falls due on the 27th.  Each
figure is worked by hand in the test that asserts it.
"""

from datetime import date
from decimal import Decimal

import pytest

from app import ref_cache
from app.enums import StatusEnum
from app.extensions import db
from app.services import (
    recurring_view,
    savings_dashboard_service,
    transfer_service,
)
from app.services.balance_at import BalanceContext, card_payments_through
from app.services.card_page import card_page_figures
from app.services.card_terms import load_card_term_versions
from app.utils.dates import display_today
from tests._card_charges import plan_charge
from tests._card_payments import due_date_payment, payday_payoff, payment_due
from tests._card_terms import a_visa
from tests._recurring_items import monthly_bill, monthly_transfer
from tests._the_only import the_only
from tests._test_helpers import freeze_today, rebuild_calendar

_MAY_3 = date(2026, 5, 3)
_MAY_8 = date(2026, 5, 8)
_MAY_9 = date(2026, 5, 9)
_MAY_10 = date(2026, 5, 10)
_MAY_22 = date(2026, 5, 22)
_MAY_25 = date(2026, 5, 25)
_MAY_27 = date(2026, 5, 27)
_JUN_1 = date(2026, 6, 1)
_JUN_5 = date(2026, 6, 5)
#: The paycheck covering May 8 to 21, the last of ten.
_LAST_OF_TEN = 9


@pytest.fixture(name="paychecks", params=[10, 13], ids=["ten_saved", "thirteen_saved"])
def _paychecks(request, seed_user, monkeypatch):
    """The owner's saved paychecks, ten and then thirteen of them, the clock on May 3."""
    freeze_today(monkeypatch, _MAY_3)
    return rebuild_calendar(
        seed_user["user"].id, date(2026, 1, 2), request.param, 14,
    )


def _pass(seed_user, as_of):
    """A fresh read pass held at *as_of*."""
    return BalanceContext.build(seed_user["user"].id, as_of=as_of)


def _recurring(seed_user, payment, as_of):
    """The payment's Next and Amount on the Recurring page read on *as_of*."""
    view = recurring_view.build_view([], [], [payment], _pass(seed_user, as_of))
    [row] = view.transfers.rows
    return row.next_date, row.amount


def _tile(seed_user, card, as_of):
    """The next payment on the card's Accounts tile read on *as_of*."""
    data = savings_dashboard_service.compute_dashboard_data(_pass(seed_user, as_of))
    [tile] = [ad.card for ad in data["account_data"] if ad.account.id == card.id]
    return tile.next_payment.dated_on, tile.next_payment.amount


def _page(seed_user, card, as_of):
    """The card's page read on *as_of*: its lines above the last, then the one that pays."""
    lines = card_page_figures(
        card, _pass(seed_user, as_of), load_card_term_versions(card.id),
    ).payments
    return (
        [(line.dated_on, line.amount) for line in lines.taken_off],
        (lines.pays_it.dated_on, lines.pays_it.amount),
    )


def _paid_each_payday(seed_user, paychecks):
    """$800 bought on the card May 9, a $60 bill on it each month from Jun 1, a payoff each payday.

    Returns:
        ``(card, payment)``.
    """
    card = a_visa(seed_user)
    plan_charge(seed_user, card, paychecks[_LAST_OF_TEN], "800.00", _MAY_9)
    monthly_bill(seed_user, card, _JUN_1, price="60.00")
    return card, payday_payoff(seed_user, card)


class TestPaidEachPayday:
    """A payoff each payday, read in the last saved paycheck and past it."""

    def test_in_the_last_saved_paycheck(self, seed_user, paychecks):
        """Read May 10: May 22 pays the $800.00 owed at the end of May 21, everywhere.

        The Recurring page said $0.00 and no day, and the tile and the card's page
        drew no payment, until this task.
        """
        card, payment = _paid_each_payday(seed_user, paychecks)
        pays = (_MAY_22, Decimal("800.00"))

        assert _recurring(seed_user, payment, _MAY_10) == pays
        assert _tile(seed_user, card, _MAY_10) == pays
        assert _page(seed_user, card, _MAY_10) == ([], pays)

    def test_past_it_a_payment_already_dated_is_passed_over(self, seed_user, paychecks):
        """Read May 25: Jun 5 pays Jun 1's $60.00, May 22's $800.00 still to be sent.

        May 22's is dated before today, so it is not next (as a saved row left unmarked
        is not).  It lands tomorrow and takes the card to 800 - 800 = $0.00; Jun 1's bill
        makes it $60.00 at the end of Jun 4, which Jun 5 pays.
        """
        card, payment = _paid_each_payday(seed_user, paychecks)
        pays = (_JUN_5, Decimal("60.00"))

        assert _recurring(seed_user, payment, _MAY_25) == pays
        assert _tile(seed_user, card, _MAY_25) == pays
        assert _page(seed_user, card, _MAY_25) == ([], pays)

    def test_on_a_payday_past_it_todays_payment_is_next(self, seed_user, paychecks):
        """Read on payday May 22: today's $800.00 is next, and Jun 5's $60.00 pays what is left.

        The card takes today's in tomorrow, so by the end of Jun 4 it holds it and owes
        800 - 800 + 60 = $60.00, which Jun 5 pays.
        """
        card, payment = _paid_each_payday(seed_user, paychecks)
        today = (_MAY_22, Decimal("800.00"))

        assert _recurring(seed_user, payment, _MAY_22) == today
        assert _tile(seed_user, card, _MAY_22) == today
        split = card_payments_through(
            payment, _pass(seed_user, _MAY_22), date(2026, 6, 4),
        )
        assert [(day.dated_on, day.amount) for day in split.held] == [today]
        assert (split.after.dated_on, split.after.amount) == (_JUN_5, Decimal("60.00"))

    def test_the_cards_page_past_it_is_as_of_today(self, seed_user, seed_periods):
        """Read on payday May 22, ten paychecks saved: $800.00 owed today, which today's pays.

        No saved paycheck holds May 22, so what the card owes is as of the day itself, and
        today's payment, taken in tomorrow, is not yet off it.
        """
        card, _payment = _paid_each_payday(seed_user, seed_periods)

        assert _page(seed_user, card, _MAY_22) == ([], (_MAY_22, Decimal("800.00")))

    def test_a_saved_payment_is_next_and_an_estimated_one_pays_the_rest(
        self, seed_user, paychecks,
    ):
        """Read on payday May 8, $100 bought May 3: today's saved $100.00, then May 22's $800.00.

        $100.00 is owed at the end of May 7, so today's row pays it.  At the end of May 21
        the card owes 100 - 100 + 800 = $800.00, which the payday past the last of ten
        paychecks pays; the page drew no line for it until this task.
        """
        card, payment = _paid_each_payday(seed_user, paychecks)
        plan_charge(seed_user, card, paychecks[_LAST_OF_TEN - 1], "100.00", _MAY_3)
        today = (_MAY_8, Decimal("100.00"))

        assert _recurring(seed_user, payment, _MAY_8) == today
        assert _tile(seed_user, card, _MAY_8) == today
        assert _page(seed_user, card, _MAY_8) == ([today], (_MAY_22, Decimal("800.00")))


    def test_the_last_saved_payment_cancelled_hands_on_to_the_estimated_one(
        self, seed_user, paychecks,
    ):
        """May 8's payment cancelled, read May 8: May 22, $800.00.

        A cancelled row is none (ruling#3854's way to skip one), and with ten paychecks
        saved it was the last row there was.
        """
        card, payment = _paid_each_payday(seed_user, paychecks)
        row = payment_due(payment, _MAY_8)
        transfer_service.update_transfer(
            row.id, row.user_id, status_id=ref_cache.status_id(StatusEnum.CANCELLED),
        )
        db.session.commit()
        pays = (_MAY_22, Decimal("800.00"))

        assert _recurring(seed_user, payment, _MAY_8) == pays
        assert _tile(seed_user, card, _MAY_8) == pays
        assert _page(seed_user, card, _MAY_8) == ([], pays)


class TestPaidOnItsDueDates:
    """The statement paid on each due date: $800 bought May 3, closed May 5, due May 27."""

    def test_another_transfer_into_the_card_is_not_its_next_payment(
        self, seed_user, paychecks,
    ):
        """$100 is sent to the card each month from May 23; read May 10: May 27, $700.00.

        The other transfer lowers what May 27 pays, 800 - 100 = $700.00, and is no payment
        of this one's: naming it would say May 23 and $100.00.
        """
        card = a_visa(seed_user)
        plan_charge(seed_user, card, paychecks[_LAST_OF_TEN - 1], "800.00", _MAY_3)
        monthly_transfer(seed_user, card, date(2026, 5, 23), price="100.00")
        payment = due_date_payment(seed_user, card)
        pays = (_MAY_27, Decimal("700.00"))

        assert _recurring(seed_user, payment, _MAY_10) == pays
        assert _tile(seed_user, card, _MAY_10) == pays
        assert _page(seed_user, card, _MAY_10) == ([], pays)

    def test_a_saved_payment_dated_later_does_not_hide_an_earlier_estimated_one(
        self, seed_user, paychecks,
    ):
        """Apr 27's payment dated Jun 1 in the last of ten paychecks; read May 10: May 27, $800.00.

        A saved row, and yet not the next: May 27's comes first and pays the statement.
        What the row dated Jun 1 asks for beside it is step#7077's.
        """
        card = a_visa(seed_user)
        plan_charge(seed_user, card, paychecks[_LAST_OF_TEN - 1], "800.00", _MAY_3)
        payment = due_date_payment(seed_user, card)
        row = payment_due(payment, date(2026, 4, 27))
        transfer_service.update_transfer(
            row.id, row.user_id,
            pay_period_id=paychecks[_LAST_OF_TEN].id, due_date=_JUN_1,
        )
        db.session.commit()
        pays = (_MAY_27, Decimal("800.00"))

        assert _recurring(seed_user, payment, _MAY_10) == pays
        assert _tile(seed_user, card, _MAY_10) == pays
        assert _page(seed_user, card, _MAY_10) == ([], pays)


def test_an_archived_payment_has_none_to_come(seed_user, seed_periods):
    """Archived, read May 25: $0.00 in the Archived drawer, as before; nothing repeats from it."""
    card = a_visa(seed_user)
    plan_charge(seed_user, card, seed_periods[_LAST_OF_TEN], "800.00", _MAY_9)
    payment = payday_payoff(seed_user, card)
    payment.archive(display_today())
    db.session.commit()

    row = the_only(recurring_view.build_archived_rows([payment], _pass(seed_user, _MAY_25)))

    assert row.amount == Decimal("0.00")
