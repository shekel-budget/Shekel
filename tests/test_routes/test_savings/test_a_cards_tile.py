"""
Shekel Budget App -- a credit card's tile on the Accounts page

Step#1035's task#5551, ruling#5672 (direction B): under what the card owes,
its tile draws a credit-used meter, then "20% used · $4,000 left" and
"Next payment Dec 24 · $1,000.00", in place of the type line and the horizon
every other cash account's caption states.  A card with no limit draws no
meter and no credit line; a card with no next payment draws no payment line.

**The example**: this package's frozen day, Fri Mar 20 2026, in the Mar 13
paycheck (``seed_periods``: Jan 2 and every 14 days, this paycheck ending Thu
Mar 26).  The card opens owing $0.00 on Jan 2, closes on the 5th and falls due
on the 27th, and has $800.00 of groceries planned Mar 16 and $200.00 Mar 24,
both in this paycheck.  So its tile owes 800 + 200 = $1,000.00 as of Mar 26,
and its payoff row each payday (when it has one) asks on Mar 27 what it owes
at the end of Mar 26: $1,000.00.
"""

import re
from datetime import date
from decimal import Decimal

from app.extensions import db
from app.services.card_terms import set_terms
from tests.test_routes.test_savings._helpers import _card_tile
from tests.test_services.test_card_payment_follows_what_is_owed import _payoff
from tests.test_services.test_card_payment_price import _dormant_card, _spend
from tests.test_services.test_due_date_repeat_read_pass import _TERMS_FROM, _terms

#: The Mar 13 paycheck (Mar 13 - Mar 26), the one holding the frozen day.
_THIS_PAYCHECK = 5


def _card(seed_user, seed_periods, credit_limit):
    """The example's card, *credit_limit* its terms' limit, its two purchases planned.

    Args:
        seed_user: The owner.
        seed_periods: Their paychecks.
        credit_limit: The limit its terms state, or ``None`` for none.

    Returns:
        The card, committed.
    """
    card = _dormant_card(seed_user)
    set_terms(card.id, card.user_id, _TERMS_FROM, {
        **_terms(27, 22), "credit_limit": credit_limit,
    })
    db.session.flush()
    _spend(seed_user, card, seed_periods[_THIS_PAYCHECK], "800.00", date(2026, 3, 16))
    _spend(seed_user, card, seed_periods[_THIS_PAYCHECK], "200.00", date(2026, 3, 24))
    return card


def _tile(auth_client, card):
    """*card*'s tile, read off the Accounts page."""
    response = auth_client.get("/savings")
    assert response.status_code == 200
    return _card_tile(response.get_data(as_text=True), card.id)


def test_credit_used_and_the_next_payment(app, auth_client, seed_user, seed_periods):
    """A $5,000.00 limit: the meter at 20.00, "20% used · $4,000 left", Mar 27 pays $1,000.00.

    1,000 / 5,000 = 20.00% used, 5,000 - 1,000 = $4,000.00 left (drawn without
    cents, as the tile's captions are).  No type line and no horizon.
    """
    with app.app_context():
        card = _card(seed_user, seed_periods, Decimal("5000.00"))
        _payoff(seed_user, card)

        assert _tile(auth_client, card) == (
            ("20.00", False),
            "20% used \u00b7 $4,000 left Next payment Mar 27 \u00b7 $1,000.00",
        )


def test_the_meter_says_what_it_shows(app, auth_client, seed_user, seed_periods):
    """The meter is a meter, 0 to 100 at 20.00, and names the share and the limit."""
    with app.app_context():
        card = _card(seed_user, seed_periods, Decimal("5000.00"))

        html = auth_client.get("/savings").get_data(as_text=True)

        tag = re.search(f'<div [^>]*id="acct-credit-{card.id}"[^>]*>', html).group(0)
        assert dict(re.findall(r'([a-z-]+)="([^"]*)"', tag)) == {
            "class": "progress progress-h-8 acct-cell__credit",
            "id": f"acct-credit-{card.id}",
            "role": "meter",
            "aria-valuenow": "20.00",
            "aria-valuemin": "0",
            "aria-valuemax": "100",
            "aria-label": "Visa: 20% of the $5,000 credit limit used",
        }


def test_over_the_limit(app, auth_client, seed_user, seed_periods):
    """A $600.00 limit: the meter full and drawn over, "100% used · $400 over the limit".

    1,000 owed against 600 is 166.67%, which the one percent contract clamps
    to 100.00; 600 - 1,000 = -$400.00 left, so it is $400.00 over.
    """
    with app.app_context():
        card = _card(seed_user, seed_periods, Decimal("600.00"))
        _payoff(seed_user, card)

        assert _tile(auth_client, card) == (
            ("100.00", True),
            "100% used \u00b7 $400 over the limit Next payment Mar 27 \u00b7 $1,000.00",
        )


def test_no_limit_draws_no_meter(app, auth_client, seed_user, seed_periods):
    """Terms that state no limit: no meter and no credit line, the payment line alone."""
    with app.app_context():
        card = _card(seed_user, seed_periods, None)
        _payoff(seed_user, card)

        assert _tile(auth_client, card) == (
            None, "Next payment Mar 27 \u00b7 $1,000.00",
        )


def test_no_payment_draws_no_payment_line(app, auth_client, seed_user, seed_periods):
    """A card no payment names: the meter and its line, and no payment line."""
    with app.app_context():
        card = _card(seed_user, seed_periods, Decimal("5000.00"))

        assert _tile(auth_client, card) == (
            ("20.00", False), "20% used \u00b7 $4,000 left",
        )


def test_a_half_percent_rounds_up(app, auth_client, seed_user, seed_periods):
    """An $8,000.00 limit: 1,000 / 8,000 = 12.50%, so "13% used", as the card's page reads.

    The meter is drawn at 12.50, and its words and its label say 13%, which
    half to even read 12% (task#5764); 8,000 - 1,000 = $7,000 left.
    """
    with app.app_context():
        card = _card(seed_user, seed_periods, Decimal("8000.00"))

        html = auth_client.get("/savings").get_data(as_text=True)

        assert _card_tile(html, card.id) == (("12.50", False), "13% used \u00b7 $7,000 left")
        tag = re.search(f'<div [^>]*id="acct-credit-{card.id}"[^>]*>', html).group(0)
        assert 'aria-label="Visa: 13% of the $8,000 credit limit used"' in tag
