"""
Shekel Budget App -- a credit card's tile figures, the card page's own

Step#1035's task#5551, ruling#5672: a card's /savings tile states its credit
used and its next payment under what it owes, from the producers the card's
own page reads, off the same read pass, so the two screens state one percent,
one figure left and one next payment.

**The example** is the card page's (``tests/test_services/test_card_page_figures.py``):
``seed_periods``' paychecks from Fri Jan 2 2026, the card closing on the 5th
and due on the 27th with a $5,000.00 limit, $800 bought Jan 3 and $100 Jan 12,
both in the Jan 2 paycheck, which ends Jan 15, and a payoff row each payday.
Read Jan 8.
"""

from datetime import date
from decimal import Decimal

import pytest

from app.extensions import db
from app.services import savings_dashboard_service
from app.services.balance_at import BalanceContext
from app.services.card_figures import CardNextPayment, CreditUsed
from app.services.card_page import card_page_figures
from app.services.card_terms import load_card_term_versions, set_terms
from tests._empty import EMPTY_DICT, EMPTY_TUPLE
from tests.test_services.test_card_page_figures import _bought
from tests.test_services.test_card_payment_follows_what_is_owed import _payoff
from tests.test_services.test_card_payment_price import _dormant_card
from tests.test_services.test_due_date_repeat_read_pass import _TERMS_FROM, _terms

_JAN_8 = date(2026, 1, 8)
_JAN_16 = date(2026, 1, 16)


def _projections(seed_user, as_of):
    """Every active account's projection, by id, off a fresh pass held at *as_of*."""
    data = savings_dashboard_service.compute_dashboard_data(
        BalanceContext.build(seed_user["user"].id, as_of=as_of),
    )
    return {ad.account.id: ad for ad in data["account_data"]}


def _page(card, as_of):
    """*card*'s page figures off a fresh pass held at *as_of*."""
    return card_page_figures(
        card, BalanceContext.build(card.user_id, as_of=as_of),
        load_card_term_versions(card.id),
    )


def _limited_card(seed_user, seed_periods):
    """The example's card: its terms with a $5,000.00 limit, its purchases, its payoff."""
    card = _dormant_card(seed_user)
    set_terms(card.id, card.user_id, _TERMS_FROM, {
        **_terms(27, 22), "credit_limit": Decimal("5000.00"),
    })
    db.session.flush()
    _bought(seed_user, card, seed_periods)
    _payoff(seed_user, card)
    return card


class TestTheCardArm:
    """A card's projection carries its tile figures; no other account's does."""

    def test_credit_used_and_the_next_payment(self, seed_user, seed_periods):
        """Owed $900.00 as of Jan 15: 18.00% of $5,000.00, $4,100.00 left, Jan 16 pays $900.00.

        800 + 100 = $900.00 owed at the end of the Jan 2 paycheck (Jan 15);
        900 / 5,000 = 18.00%; 5,000 - 900 = $4,100.00.  The Jan 16 payoff row
        pays what the card owes at the end of Jan 15, $900.00, from checking,
        on a payday.  The tile's figure is the held -900.00.
        """
        card = _limited_card(seed_user, seed_periods)

        tile = _projections(seed_user, _JAN_8)[card.id]

        assert tile.current_balance == Decimal("-900.00")
        assert tile.card.credit_used == CreditUsed(
            limit=Decimal("5000.00"), owed=Decimal("900.00"),
            left=Decimal("4100.00"), percent=Decimal("18.00"),
        )
        assert tile.card.next_payment == CardNextPayment(
            dated_on=date(2026, 1, 16), amount=Decimal("900.00"),
            leaves=seed_user["account"].name, on_paydays=True,
        )

    def test_the_card_page_states_the_same_figures(self, seed_user, seed_periods):
        """The page's owed, credit used, and its one payment line the tile's next payment.

        Read Jan 8, the Jan 16 row is both: the next row, and the first the
        card takes in after Jan 15, the day the figure is as of.
        """
        card = _limited_card(seed_user, seed_periods)

        tile = _projections(seed_user, _JAN_8)[card.id]
        page = _page(card, _JAN_8)

        assert tile.owed == page.owed
        assert tile.card.credit_used == page.statement.credit_used
        assert page.payments.taken_off == EMPTY_TUPLE
        assert tile.card.next_payment == page.payments.pays_it

    def test_on_a_payday_the_tile_names_todays_payment(self, seed_user, seed_periods):
        """Read on payday Jan 16: the tile's next payment is the page's line above, today's.

        ruling#5787: the tile keeps "Next payment", the Jan 16 row at $900.00,
        what the card owed at the end of Jan 15.  The page's figure is as of
        Jan 29 and net of it (the card takes it in Jan 17, ruling R-G), so on
        the page it is the line above the one that pays the figure, the Jan 30
        row's.
        """
        card = _limited_card(seed_user, seed_periods)

        tile = _projections(seed_user, _JAN_16)[card.id]
        page = _page(card, _JAN_16)

        assert tile.card.next_payment == CardNextPayment(
            dated_on=_JAN_16, amount=Decimal("900.00"),
            leaves=seed_user["account"].name, on_paydays=True,
        )
        assert page.payments.taken_off == (tile.card.next_payment,)
        assert page.payments.pays_it.dated_on == date(2026, 1, 30)

    def test_a_card_projects_no_horizon(self, seed_user, seed_periods):
        """Its caption is its card figures, so it carries no horizon; checking still does."""
        card = _limited_card(seed_user, seed_periods)

        tiles = _projections(seed_user, _JAN_8)

        assert tiles[card.id].projected == EMPTY_DICT
        assert tiles[card.id].loan is None
        checking = tiles[seed_user["account"].id]
        assert checking.card is None
        assert checking.projected != EMPTY_DICT

    @pytest.mark.usefixtures("seed_periods")
    def test_a_dormant_card_with_no_payment(self, seed_user):
        """No terms and no payment: the card arm is there, and holds neither figure."""
        card = _dormant_card(seed_user)
        db.session.commit()

        tile = _projections(seed_user, _JAN_8)[card.id]

        assert tile.card is not None
        assert tile.card.credit_used is None
        assert tile.card.next_payment is None
