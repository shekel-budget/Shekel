"""
Shekel Budget App -- a redemption a card's cash back does not cover (task#6168)

What a card pays out is the card company's to say, so no door refuses a
redemption for being more than this app works the cash back out to.  Redeem's
answer is :mod:`tests.test_routes.test_card_cash_back_redeem`'s; these are the
edit and the delete in the redemption list, and the Cash back card, which says
it for as long as a redemption is left short, whatever left it so.

**The card** is that module's: $3.00 of cash back at the opening and $15.00
earned on $1,000 posted 3 days ago, $18.00.  The figures are invented, none the
owner's.  Each edit posts its form as the list draws it.
"""

from datetime import timedelta
from decimal import Decimal
import html

import pytest
from werkzeug.datastructures import MultiDict

from app.extensions import db
from app.services.balance_at import BalanceContext, cash_balance_at
from app.utils.dates import display_today
from tests._events import all_events, event
from tests.test_routes._statement_forms import form_fields
from tests.test_routes.test_card_cash_back_redeem import (
    _cash_back,
    _redeem,
    _redemptions,
    _row_of,
    _short,
    _visa,
    _words,
)
from tests.test_routes.test_card_rewards_card import _figures

_HX = {"HX-Request": "true"}


@pytest.fixture(name="redeemed")
def _redeemed(auth_client, seed_user, seed_periods_today):
    """The card with $5.00 redeemed on it today, by hand: $13.00 left."""
    card = _visa(seed_user, seed_periods_today)
    _redeem(auth_client, card, "5.00")
    assert _cash_back(card) == Decimal("13.00")
    return card


def _owed(card):
    """What *card* owes today, on a fresh pass; a card is held below zero."""
    ctx = BalanceContext.build(card.user_id)
    return -cash_balance_at(card, ctx, ctx.as_of)


def _edit(client, redemption, **typed):
    """Open *redemption*'s edit form in its list and Save, *typed* over what it draws.

    Returns:
        The list the save answers with, entities decoded, its spaces single.
    """
    entries = f"/transactions/{_row_of(redemption).id}/entries"
    drawn = client.get(f"{entries}?editing={redemption.ref}", headers=_HX)
    door = f"{entries}/{redemption.ref}"
    fields = MultiDict(form_fields(
        drawn.get_data(as_text=True), f"{door}?host=", attribute="hx-patch",
    ))
    for name, value in typed.items():
        assert name in fields
        fields[name] = value
    response = client.patch(door, data=fields, headers=_HX)
    assert response.status_code == 200, response.get_data(as_text=True)
    db.session.expire_all()
    return _text(response)


def _text(response):
    """*response*'s body with its entities decoded and its runs of space single."""
    return " ".join(html.unescape(response.get_data(as_text=True)).split())


def _said(day, by):
    """:func:`_short`'s sentence with its runs of space single, as :func:`_text` gives it."""
    return " ".join(_short(day, by).split())


class TestTheEditOfARedemption:
    """What the owner says the card paid is saved, and the list says what is short."""

    def test_raised_past_what_the_card_holds(self, auth_client, redeemed):
        """$5.00 made $500.00: 18.00 - 500.00 = -$482.00, and $495.00 less is owed."""
        (redemption,) = _redemptions(redeemed)
        owed = _owed(redeemed)

        answered = _edit(auth_client, redemption, amount="500.00")

        assert _said(display_today(), "482.00") in answered
        assert event(redemption.ref).amount == Decimal("-500.00")
        assert _cash_back(redeemed) == Decimal("-482.00")
        assert owed - _owed(redeemed) == Decimal("495.00")

    @pytest.mark.parametrize("amount, left", [("18.00", "0.00"), ("4.00", "14.00")])
    def test_one_it_covers_says_nothing(self, auth_client, redeemed, amount, left):
        """$18.00 is all the card holds, and $4.00 less than it did: neither is short."""
        (redemption,) = _redemptions(redeemed)

        answered = _edit(auth_client, redemption, amount=amount)

        assert "below zero" not in answered
        assert event(redemption.ref).amount == -Decimal(amount)
        assert _cash_back(redeemed) == Decimal(left)

    def test_lowered_back_to_what_was_paid(self, auth_client, redeemed):
        """$500.00 put right to $5.00: the sentence goes with the save."""
        (redemption,) = _redemptions(redeemed)
        _edit(auth_client, redemption, amount="500.00")

        answered = _edit(auth_client, redemption, amount="5.00")

        assert "below zero" not in answered
        assert _cash_back(redeemed) == Decimal("13.00")

    def test_re_dated_to_before_the_purchase_posted(self, auth_client, redeemed):
        """$5.00 moved to 4 days ago, when $3.00 was held: that day ends at -$2.00.

        Today still reads 3.00 - 5.00 + 15.00 = $13.00.
        """
        (redemption,) = _redemptions(redeemed)
        before = display_today() - timedelta(days=4)

        answered = _edit(auth_client, redemption, purchased_on=before.isoformat())

        assert _said(before, "2.00") in answered
        assert event(redemption.ref).happened_on == before
        assert _cash_back(redeemed) == Decimal("13.00")

    def test_one_of_two_deleted(self, auth_client, redeemed):
        """$5.00 and $20.00: -$7.00.  $5.00 deleted leaves -$2.00, said; then $20.00, nothing."""
        _redeem(auth_client, redeemed, "20.00")
        five, twenty = _redemptions(redeemed)
        assert _cash_back(redeemed) == Decimal("-7.00")

        def delete(redemption):
            response = auth_client.delete(
                f"/transactions/{_row_of(redemption).id}/entries/{redemption.ref}",
                headers=_HX,
            )
            assert response.status_code == 200
            return _text(response)

        assert _said(display_today(), "2.00") in delete(five)
        assert "below zero" not in delete(twenty)
        assert _cash_back(redeemed) == Decimal("18.00")


class TestTheCashBackCardSaysIt:
    """For as long as a redemption is left short, with what can cause it."""

    def test_a_covered_one_draws_nothing(self, auth_client, redeemed):
        """$5.00 of $18.00."""
        assert 'id="card-rewards-short"' not in _figures(auth_client, redeemed)

    def test_it_names_the_day_and_what_can_cause_it(self, auth_client, redeemed):
        """$14.00 more: 13.00 - 14.00 = -$1.00."""
        _redeem(auth_client, redeemed, "14.00")

        said = " ".join(_figures(auth_client, redeemed).split())

        assert 'id="card-rewards-balance">-$1.00</dd>' in said
        note = said.split('id="card-rewards-short"', 1)[1].split("</ul>", 1)[0]
        assert (
            f"Visa's cash back ends {_words(display_today())} $1.00 below zero, as "
            f"this app works it out. What can cause it:"
        ) in note
        assert [cause.split("</li>")[0].strip() for cause in note.split("<li>")[1:]] == [
            "A purchase no statement has shown yet: it earns its cash back once it posts.",
            "A purchase or refund missing here, or recorded at another amount or day.",
            "The cash back the card held when its books opened is not stated, or is "
            f'wrong: <a href="/accounts/{redeemed.id}/edit#books-opening">restate it</a>.',
            "A change of the card's cash back rate not entered under Card terms.",
            "A redemption recorded twice, or at another amount or day than the card "
            "made it.",
        ]

    def test_the_purchase_that_earned_it_deleted(self, auth_client, redeemed):
        """No door that writes a redemption is asked: $1,000 deleted takes back its $15.00.

        3.00 - 5.00 = -$2.00 today, said on the page though the redemption was
        covered when it was recorded.
        """
        (purchase,) = [
            one for one in all_events()
            if one.side.account_id == redeemed.id and one.amount == Decimal("1000.00")
        ]
        row = f"/transactions/{_row_of(purchase).id}"
        # Then its row: the $1,000 is planned on the card until that goes too,
        # and earns.
        for door in (f"{row}/entries/{purchase.ref}", row):
            response = auth_client.delete(door, headers=_HX)
            assert response.status_code == 200, _text(response)
        db.session.expire_all()
        assert _cash_back(redeemed) == Decimal("-2.00")

        said = " ".join(_figures(auth_client, redeemed).split())

        assert (
            f"Visa's cash back ends {_words(display_today())} $2.00 below zero, as "
            f"this app works it out."
        ) in said
