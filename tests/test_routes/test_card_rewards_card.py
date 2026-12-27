"""
Shekel Budget App -- the card page's Cash back card (step#1038, task#5576)

A card's own page, once it has terms, draws its cash back through the
seam (:func:`app.services.balance_at.card_rewards`): what it has earned and not
yet redeemed today, and the next redemption the card makes by itself, or that
it is redeemed by hand.  A card with no terms derives none, which its terms
card says, and checking has no cash back, so neither draws the card.  Every
figure is computed by hand where it is asserted, and the days are the page's
own (``display_today``), so the case holds on any day it runs.
"""

import html
from datetime import timedelta
from decimal import Decimal
from uuid import uuid4

import pytest

from app.extensions import db
from app.services.balance_at import BalanceContext
from app.services.card_cash_back import redeem_by_hand
from app.services.card_terms import set_terms
from app.services.cash_ledger import account_opening_fact
from app.services.opening_service import BooksOpening, apply_opening_restatement
from app.utils.dates import display_today
from tests._events import bought
from tests._test_helpers import add_txn, create_account_of_type
from tests.test_routes.test_a_card_says_what_counts_on_top import (
    _editor,
    _tick_all,
)
from tests.test_routes._card_terms_page import whole_div
from tests.test_routes.test_the_cards_own_page import _HX

_ZERO = Decimal("0.00")

#: The card's opening tag, which the page draws once for a card with terms.
_MARKER = 'id="card-rewards"'


def _card(seed_user, *, threshold, opening):
    """A Visa with terms from 60 days back at 1.50%, committed.

    *threshold* is its automatic redemption (``None``: by hand), and *opening*
    the cash back its books opened holding (``None``: not stated).
    """
    card = create_account_of_type(
        seed_user, db.session, "Credit Card", "Visa", anchor_balance=_ZERO,
    )
    db.session.flush()
    set_terms(card.id, card.user_id, display_today() - timedelta(days=60), {
        "payment_due_day": 27, "days_from_close_to_due": 22,
        "min_payment_percent": Decimal("0.0200"),
        "min_payment_floor": Decimal("25.00"),
        "cashback_rate": Decimal("0.0150"), "auto_redeem_threshold": threshold,
        "credit_limit": None,
    })
    db.session.commit()
    if opening is not None:
        standing = account_opening_fact(card.id)
        apply_opening_restatement(account=card, opening=BooksOpening(
            standing.opened_on, standing.opening_equity, rewards=Decimal(opening),
        ))
        db.session.commit()
    return card


def _period(periods, day):
    """The saved paycheck holding *day*: the last to start by it."""
    return [period for period in periods if period.start_date <= day][-1]


def _posted(seed_user, periods, card, amount, day):
    """A purchase of *amount* on *card*, made and posted on *day*, committed.

    Its envelope is budgeted at the same *amount*, so nothing of it is left unspent.
    It is filed under Groceries, so it never shares a report's Uncategorized line with a
    redemption, which has no category until the owner picks one.
    """
    row = add_txn(
        db.session, seed_user, _period(periods, day), "Groceries",
        Decimal(amount), due_date=day, category_key="Groceries", account=card,
        is_envelope=True,
    )
    bought(row, Decimal(amount), day, bank_day=day)
    db.session.commit()


def _page(client, account):
    """The card page of *account*, entities decoded."""
    response = client.get(f"/accounts/{account.id}/card")
    assert response.status_code == 200
    return html.unescape(response.data.decode())


def _figures(client, account):
    """The figures' fragment for *account*, as the region's redraw asks for it."""
    response = client.get(f"/accounts/{account.id}/card/cash-back", headers=_HX)
    assert response.status_code == 200
    return html.unescape(response.data.decode())


def _the_card(page):
    """The Cash back card's markup, from its opening tag to the end of the page."""
    assert page.count(_MARKER) == 1
    return page.split(_MARKER, 1)[1]


class TestTheCardDrawsTheSeamsFigures:
    """Today's cash back, and the next redemption or how it is redeemed."""

    def test_the_balance_and_the_next_automatic_redemption(
        self, auth_client, seed_user, seed_periods_today,
    ):
        """$3.00 at opening, $1,000 posted 3 days ago, $500 planned 5 days on.

        Today: 3.00 + 1,000 x 1.5% = 3.00 + 15.00 = $18.00.  In 5 days $500
        earns 7.50: $25.50, at or above $25.00, so the card redeems $25.00 the
        day after, 6 days on.
        """
        today = display_today()
        card = _card(seed_user, threshold=Decimal("25.00"), opening="3.00")
        _posted(seed_user, seed_periods_today, card, "1000.00", today - timedelta(days=3))
        add_txn(
            db.session, seed_user, _period(seed_periods_today, today + timedelta(days=5)),
            "Insurance", Decimal("500.00"),
            due_date=today + timedelta(days=5), account=card,
        )
        db.session.commit()

        drawn = _the_card(_page(auth_client, card))

        assert 'font-mono fw-semibold mb-2" id="card-rewards-balance">$18.00</dd>' in drawn
        redeems_on = (today + timedelta(days=6)).strftime("%b %-d, %Y")
        _before, next_redemption = drawn.split('id="card-rewards-next">', 1)
        assert f'<span class="font-mono">$25.00</span> on {redeems_on}' in next_redemption
        assert "The card redeems $25.00 by itself" in drawn
        assert 'id="card-rewards-opening"' not in drawn

    def test_a_card_redeemed_by_hand_with_its_opening_unstated(
        self, auth_client, seed_user, seed_periods_today,
    ):
        """No threshold and no opening figure: $15.00, by hand, and where to state it.

        1,000 x 1.5% = $15.00, counted from $0.00 because the opening says
        nothing; the note links to the books opening form on the account's edit
        page.
        """
        today = display_today()
        card = _card(seed_user, threshold=None, opening=None)
        _posted(seed_user, seed_periods_today, card, "1000.00", today - timedelta(days=3))

        drawn = _the_card(_page(auth_client, card))

        assert 'id="card-rewards-balance">$15.00</dd>' in drawn
        assert "None: you redeem by hand" in drawn
        assert "The card's terms set no automatic redemption" in drawn
        assert "is not stated, so this counts from $0.00." in drawn
        assert f'href="/accounts/{card.id}/edit#books-opening"' in drawn


class TestOneTheCardMadeByItselfIsSaid:
    """A redemption whose day has passed with no record of it (task#6167)."""

    def test_one_is_named_with_its_day_and_where_its_line_waits(
        self, auth_client, seed_user, seed_periods_today,
    ):
        """$3.00 and $1,500 posted 3 days ago: 3.00 + 22.50 = $25.50, so $25.00 the day after.

        $0.50 is left today, none is next, and the way to record it starts at
        Reconcile, where a line already imported waits.  Recorded, it is said no
        more and the figure stands.
        """
        today = display_today()
        card = _card(seed_user, threshold=Decimal("25.00"), opening="3.00")
        _posted(seed_user, seed_periods_today, card, "1500.00", today - timedelta(days=3))
        made_on = today - timedelta(days=2)

        said = " ".join(_figures(auth_client, card).split())

        assert 'id="card-rewards-balance">$0.50</dd>' in said
        assert (
            f"The card redeemed $25.00 by itself on {made_on:%b} {made_on.day}, "
            f"{made_on.year}, as this app works it out, and no redemption recorded "
            f"here shows it. It is already taken off what the card owes. If the "
            f"statement that shows it is already imported, its line waits on "
            f'<a href="/accounts/{card.id}/statements/reconcile">Reconcile</a>. '
            f"If not, import that statement, or record it with Redeem."
        ) in said

        redeem_by_hand(
            card, BalanceContext.build(card.user_id),
            on=made_on, amount=Decimal("25.00"), form_key=uuid4(),
        )
        db.session.commit()

        said = " ".join(_figures(auth_client, card).split())
        assert 'id="card-rewards-balance">$0.50</dd>' in said
        assert 'id="card-rewards-unrecorded"' not in said

    def test_more_than_one_are_summed(
        self, auth_client, seed_user, seed_periods_today,
    ):
        """$3.00 and $3,500 posted 3 days ago: 3.00 + 52.50 = $55.50, so $25.00 on each of 2 days.

        $50.00 together, and $5.50 is left.
        """
        today = display_today()
        card = _card(seed_user, threshold=Decimal("25.00"), opening="3.00")
        _posted(seed_user, seed_periods_today, card, "3500.00", today - timedelta(days=3))
        first, last = (
            f"{day:%b} {day.day}, {day.year}"
            for day in (today - timedelta(days=2), today - timedelta(days=1))
        )

        said = " ".join(_figures(auth_client, card).split())

        assert 'id="card-rewards-balance">$5.50</dd>' in said
        assert (
            f"The card redeemed $50.00 by itself in 2 redemptions from {first} to "
            f"{last}, as this app works them out, and no redemptions recorded here "
            f"show them. They are already taken off what the card owes."
        ) in said


class TestTheFiguresAreRedrawn:
    """The figures are their own region, redrawn on ``balanceChanged``; the forms are not in it."""

    def test_a_purchase_ticked_posted_earns_in_the_redraw(
        self, auth_client, seed_user, seed_periods_today,
    ):
        """$15.00 before the tick, $18.00 after: the redraw says what the page then says.

        $3.00 at opening and $800 posted 3 days ago: 3.00 + 12.00 = $15.00.  A
        $200.00 purchase made yesterday, nobody has seen post, earns nothing
        yet.  The owner states today's balance and ticks it: it posted by
        today, and earns 200 x 1.5% = $3.00, so $18.00.
        """
        today = display_today()
        card = _card(seed_user, threshold=None, opening="3.00")
        _posted(seed_user, seed_periods_today, card, "800.00", today - timedelta(days=3))
        bought(
            add_txn(
                db.session, seed_user, _period(seed_periods_today, today), "Shoes",
                Decimal("200.00"), due_date=today, account=card, is_envelope=True,
            ),
            Decimal("200.00"), today - timedelta(days=1),
        )
        db.session.commit()
        # As the window over the balance form saves it, nothing ticked there.
        stated = auth_client.patch(
            f"/accounts/{card.id}/true-up",
            data={
                **_editor(auth_client, card, today, "800.00"), "payments_shown": "true",
            },
        )
        assert stated.status_code == 200
        assert 'id="card-rewards-balance">$15.00</dd>' in _page(auth_client, card)
        assert 'id="card-rewards-balance">$15.00</dd>' in _figures(auth_client, card)

        ticked = _tick_all(auth_client, card)

        assert ticked.status_code == 200
        assert ticked.headers["HX-Trigger"] == "balanceChanged, itemsChanged"
        redrawn = _figures(auth_client, card)
        assert 'id="card-rewards-balance">$18.00</dd>' in redrawn
        region = whole_div('<div id="card-rewards-region"', _page(auth_client, card))
        assert " ".join(redrawn.split()) in " ".join(region.split())

    @pytest.mark.usefixtures("seed_periods_today")
    def test_the_region_holds_no_form(self, auth_client, seed_user):
        """A redraw drops nothing typed: both forms are folded, outside what it swaps."""
        card = _card(seed_user, threshold=None, opening="3.00")

        page = _page(auth_client, card)

        box = whole_div('<div class="card" id="card-rewards">', page)
        region = whole_div('<div id="card-rewards-region"', page)
        assert "<form" not in region and "<input" not in region
        for form, panel in (
            ("card-rewards-redeem", "card-rewards-redeem-panel"),
            ("card-rewards-reading", "card-rewards-reading-panel"),
        ):
            folded = whole_div(f'<div class="collapse" id="{panel}">', box)
            assert f'id="{form}"' in folded, form
            assert box.count(f'aria-expanded="false" aria-controls="{panel}"') == 1, panel

    @pytest.mark.usefixtures("seed_periods_today")
    def test_without_htmx_it_goes_to_the_page(self, auth_client, seed_user):
        """A fragment asked for as a page sends the owner to the card's page."""
        card = _card(seed_user, threshold=None, opening="3.00")

        response = auth_client.get(f"/accounts/{card.id}/card/cash-back")

        assert response.status_code == 302
        assert response.headers["Location"].endswith(f"/accounts/{card.id}/card")

    @pytest.mark.usefixtures("seed_periods_today")
    def test_a_card_with_no_terms_is_404(self, auth_client, seed_user):
        """It derives no cash back, so its page draws no region to redraw."""
        card = create_account_of_type(seed_user, db.session, "Credit Card", "Visa")
        db.session.commit()

        response = auth_client.get(
            f"/accounts/{card.id}/card/cash-back", headers=_HX,
        )

        assert response.status_code == 404


class TestNoCardWithoutCashBack:
    """A card with no terms and an account that is no card draw no Cash back card."""

    @pytest.mark.usefixtures("seed_periods_today")
    def test_a_dormant_card_draws_none(self, auth_client, seed_user):
        """No terms: the terms card says nothing is derived, and no Cash back card is drawn."""
        card = create_account_of_type(seed_user, db.session, "Credit Card", "Visa")
        db.session.commit()

        page = _page(auth_client, card)

        assert "No terms recorded yet" in page
        assert _MARKER not in page

    @pytest.mark.usefixtures("seed_periods_today")
    def test_checking_draws_none(self, auth_client, seed_user):
        """Checking is no card, so its own page, the cash detail page, holds none."""
        response = auth_client.get(
            f"/accounts/{seed_user['account'].id}/details",
        )
        assert response.status_code == 200
        assert _MARKER not in response.data.decode()
