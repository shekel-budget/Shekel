"""
Shekel Budget App -- the card page's cash back reading (step#1038, task#5578)

ruling#5570: "a rewards balance read off the issuer's site is stored as a check
beside the walk's figure, never a reset".  The Cash back card on a card's own
page posts the figure the card company's site showed and its day to
``card.record_cash_back_reading``, which stores a reading
(``card_cash_back_reading.record_reading``); the card then sets the newest
reading beside the figure the walk works out for its day, with their
difference and what can cause one.  The walk's own figure never moves.

**The one card**: a Visa with terms from 60 days back at 1.50%, its books
restated to open 10 days back holding $3.00 of cash back, and $1,000 made and
posted 3 days ago, which earns 15.00: $3.00 through 4 days ago, $18.00 from 3
days ago.  **Today is the read pass's day** (:func:`_today`), the one the page
draws and the door judges by, so each case holds on any day and in any process
timezone it runs.  The figures are invented, none the owner's.  Each case
posts the form as the page draws it.
"""

from datetime import timedelta
from decimal import Decimal

import pytest
from werkzeug.datastructures import MultiDict

from app.extensions import db
from app.models.card_cash_back_reading import CardCashBackReading
from app.services.balance_at import BalanceContext
from app.services.cash_ledger import account_opening_fact
from app.services.opening_service import BooksOpening, apply_opening_restatement
from tests._empty import EMPTY_LIST
from tests._test_helpers import create_account_of_type
from tests.test_routes._statement_forms import form_fields
from tests.test_routes.test_card_cash_back_redeem import (
    _cash_back,
    _visa,
    _words,
)
from tests.test_routes.test_card_payment_doors import _flashes
from tests.test_routes.test_card_rewards_card import _page

#: How every refusal ends.
_UNCHANGED = "  Nothing was changed."

#: The five causes the card names under a difference, in its order.
_REMEDIES = 5


def _today(seed_user):
    """The day a read pass built now holds: the page's day and the reading door's."""
    return BalanceContext.build(seed_user["user"].id).as_of


def _door(card_id):
    """The reading door's path for the card *card_id*."""
    return f"/accounts/{card_id}/card/cash-back/reading"


def _card(seed_user, periods):
    """The module's card, committed, and the day its books open: 10 days back."""
    today = _today(seed_user)
    card = _visa(seed_user, periods, opening=None, today=today)
    opened_on = today - timedelta(days=10)
    apply_opening_restatement(account=card, opening=BooksOpening(
        opened_on, account_opening_fact(card.id).opening_equity,
        rewards=Decimal("3.00"),
    ))
    db.session.commit()
    return card, opened_on


def _read(client, card, cash_back, on=None):
    """Record a reading on *card*'s page: every control as drawn, *cash_back* typed, *on* if given.

    Returns:
        The response, its redirect not followed.
    """
    fields = MultiDict(form_fields(_page(client, card), _door(card.id)))
    fields["cash_back"] = cash_back
    if on is not None:
        fields["read_on"] = on.isoformat()
    return client.post(_door(card.id), data=fields)


def _readings(card):
    """*card*'s stored readings as ``(day, figure)``, oldest recorded first."""
    return [
        (row.read_on, row.cash_back)
        for row in db.session.query(CardCashBackReading)
        .filter(CardCashBackReading.account_id == card.id)
        .order_by(CardCashBackReading.id)
    ]


def _check(client, card):
    """The Cash back card's check section on *card*'s page, its whitespace collapsed."""
    page = _page(client, card)
    start = page.index('id="card-rewards-check"')
    return " ".join(page[start:page.index("</section>", start)].split())


def _refused(client, card, response, sentence):
    """Assert *response* refused in *sentence* alone and *card* holds no reading."""
    assert response.status_code == 302
    assert response.headers["Location"].endswith(f"/accounts/{card.id}/card")
    assert _flashes(client) == [sentence]
    assert _readings(card) == EMPTY_LIST


class TestAReadingIsSetBesideTheWalk:
    """The newest reading beside the walk's figure for its day, and their difference."""

    def test_two_dollars_more_than_the_walk_today(
        self, auth_client, seed_user, seed_periods_today,
    ):
        """$20.00 read today against $18.00: $2.00 more, the five causes named, $18.00 kept.

        20.00 - (3.00 + 15.00) = $2.00.  The card's own figure still reads
        $18.00: a reading is a check, never a reset.
        """
        today = _today(seed_user)
        card, _opened = _card(seed_user, seed_periods_today)

        resp = _read(auth_client, card, "20.00")

        assert resp.status_code == 302
        assert resp.headers["Location"].endswith(f"/accounts/{card.id}/card")
        assert _flashes(auth_client) == [
            f"Recorded $20.00 as Visa's cash back on {_words(today)}, as the "
            f"card company's site showed it.  The Cash back card sets it "
            f"beside what this app works out for that day.",
        ]
        assert _readings(card) == [(today, Decimal("20.00"))]
        check = _check(auth_client, card)
        assert (
            f"On the card company's site, {_words(today)}</dt> "
            f'<dd class="col-5 text-end font-mono mb-1" id="card-rewards-check-read">$20.00</dd>'
        ) in check
        assert 'font-mono mb-0" id="card-rewards-check-worked-out">$18.00</dd>' in check
        assert (
            "The card company shows $2.00 more than this app works out. This "
            "app's figure stays as it is; what can cause the difference:"
        ) in check
        remedies = check[check.index('id="card-rewards-check-remedies"'):]
        assert remedies.count("<li>") == _REMEDIES
        assert "They agree." not in check
        assert 'id="card-rewards-balance">$18.00</dd>' in _page(auth_client, card)
        assert _cash_back(card) == Decimal("18.00")

    def test_an_earlier_day_is_set_beside_that_days_figure(
        self, auth_client, seed_user, seed_periods_today,
    ):
        """$2.50 read 5 days back, before the purchase posted: $3.00 then, so $0.50 less.

        3.00 - 2.50 = $0.50 less: the walk's figure for the reading's day,
        not today's $18.00.
        """
        five_back = _today(seed_user) - timedelta(days=5)
        card, _opened = _card(seed_user, seed_periods_today)

        _read(auth_client, card, "2.50", five_back)

        check = _check(auth_client, card)
        assert f"On the card company's site, {_words(five_back)}</dt>" in check
        assert 'id="card-rewards-check-read">$2.50</dd>' in check
        assert 'id="card-rewards-check-worked-out">$3.00</dd>' in check
        assert "The card company shows $0.50 less than this app works out." in check

    @pytest.mark.parametrize(
        ("days_back", "figure"),
        [(0, "18.00"), (10, "3.00")],
        ids=["today", "the-books-opening-day"],
    )
    def test_a_reading_that_agrees(
        self, auth_client, seed_user, seed_periods_today, days_back, figure,
    ):
        """$18.00 today, or $3.00 on the opening day (the opening's own figure): they agree."""
        day = _today(seed_user) - timedelta(days=days_back)
        card, opened_on = _card(seed_user, seed_periods_today)
        assert days_back == 0 or day == opened_on

        _read(auth_client, card, figure, day)

        check = _check(auth_client, card)
        assert f'id="card-rewards-check-read">${figure}</dd>' in check
        assert f'id="card-rewards-check-worked-out">${figure}</dd>' in check
        assert "They agree." in check
        assert "card-rewards-check-remedies" not in check

    def test_a_reading_below_zero_is_taken(
        self, auth_client, seed_user, seed_periods_today,
    ):
        """-$0.95 read today: stored as read, and $18.95 less than the walk's $18.00.

        18.00 - (-0.95) = $18.95.  The site can show a negative balance where a
        refund takes back more than is left, as the walk can.
        """
        today = _today(seed_user)
        card, _opened = _card(seed_user, seed_periods_today)

        _read(auth_client, card, "-0.95")

        assert _flashes(auth_client)[0].startswith(
            f"Recorded -$0.95 as Visa's cash back on {_words(today)}",
        )
        assert _readings(card) == [(today, Decimal("-0.95"))]
        check = _check(auth_client, card)
        assert 'id="card-rewards-check-read">-$0.95</dd>' in check
        assert "The card company shows $18.95 less than this app works out." in check


class TestTheNewestReadingIsShown:
    """The newest day's reading, and of a day's several, the last recorded."""

    def test_the_newest_day_and_then_the_days_last_reading(
        self, auth_client, seed_user, seed_periods_today,
    ):
        """Today's $20.00, then $2.50 for 5 days back: today's stays shown.

        Then $18.00 today again: it is the one shown, and they agree.  All
        three stay stored: a reading is never edited.
        """
        today = _today(seed_user)
        five_back = today - timedelta(days=5)
        card, _opened = _card(seed_user, seed_periods_today)

        _read(auth_client, card, "20.00")
        _read(auth_client, card, "2.50", five_back)
        assert 'id="card-rewards-check-read">$20.00</dd>' in _check(auth_client, card)

        _read(auth_client, card, "18.00")

        check = _check(auth_client, card)
        assert 'id="card-rewards-check-read">$18.00</dd>' in check
        assert "They agree." in check
        assert _readings(card) == [
            (today, Decimal("20.00")),
            (five_back, Decimal("2.50")),
            (today, Decimal("18.00")),
        ]


class TestTheForm:
    """What the card draws before any reading, and what its form posts."""

    def test_before_the_first_reading(
        self, auth_client, seed_user, seed_periods_today,
    ):
        """A sentence asking for one, and a form posting a figure and today's day."""
        card, _opened = _card(seed_user, seed_periods_today)

        check = _check(auth_client, card)
        drawn = form_fields(_page(auth_client, card), _door(card.id))

        assert (
            "Read the cash back on the card company's site and record it here."
        ) in check
        assert "card-rewards-check-figures" not in check
        assert [name for name, _value in drawn] == [
            "csrf_token", "cash_back", "read_on",
        ]
        assert dict(drawn)["read_on"] == _today(seed_user).isoformat()
        assert dict(drawn)["cash_back"] == ""


class TestTheDoorRefuses:
    """Each refusal is a sentence, and nothing is written."""

    def test_a_day_after_today(self, auth_client, seed_user, seed_periods_today):
        """Tomorrow: no site has shown it yet."""
        today = _today(seed_user)
        card, _opened = _card(seed_user, seed_periods_today)

        resp = _read(auth_client, card, "18.00", today + timedelta(days=1))

        _refused(
            auth_client, card, resp,
            f"A reading is what the card company's site showed, so it is dated "
            f"{_words(today)} or earlier, and "
            f"{_words(today + timedelta(days=1))} is later.{_UNCHANGED}",
        )

    def test_a_day_before_the_books_open(
        self, auth_client, seed_user, seed_periods_today,
    ):
        """The day before the opening: the walk holds no figure for it."""
        card, opened_on = _card(seed_user, seed_periods_today)
        before = opened_on - timedelta(days=1)

        resp = _read(auth_client, card, "3.00", before)

        _refused(
            auth_client, card, resp,
            f"Visa's books open on {_words(opened_on)}, and this app works out "
            f"its cash back from that day on, so a reading dated {_words(before)} "
            f"has no figure to be set beside.  Date it {_words(opened_on)} or "
            f"later.{_UNCHANGED}",
        )

    def test_a_blank_figure_is_refused_by_the_form(
        self, auth_client, seed_user, seed_periods_today,
    ):
        """The figure box left empty: the form's own refusal, and nothing written."""
        card, _opened = _card(seed_user, seed_periods_today)

        resp = _read(auth_client, card, "")

        _refused(
            auth_client, card, resp,
            "Please correct the highlighted errors and try again.",
        )


class TestAReadingTheBooksNoLongerHold:
    """A reading the books' opening was later restated past."""

    def test_the_card_says_it_has_no_figure_for_it(
        self, auth_client, seed_user, seed_periods_today,
    ):
        """$3.00 read 5 days back, then the books restated to open 4 days back.

        The walk starts on the new opening day, so it holds no figure for the
        reading's: the card says so rather than setting the opening's figure
        beside it.
        """
        today = _today(seed_user)
        five_back, four_back = today - timedelta(days=5), today - timedelta(days=4)
        card, _opened = _card(seed_user, seed_periods_today)
        _read(auth_client, card, "3.00", five_back)
        apply_opening_restatement(account=card, opening=BooksOpening(
            four_back, account_opening_fact(card.id).opening_equity,
            rewards=Decimal("3.00"),
        ))
        db.session.commit()

        check = _check(auth_client, card)

        assert (
            f"Your newest reading, $3.00 on {_words(five_back)}, is dated before "
            f"this card's books open on {_words(four_back)}, so this app has no "
            f"figure to set beside it. Record one dated then or later."
        ) in check
        assert "card-rewards-check-figures" not in check


class TestTheGate:
    """Not a card, not the owner's, or a card with no terms: 404, and nothing written."""

    @pytest.mark.usefixtures("seed_periods_today")
    def test_checking_is_404(self, auth_client, seed_user):
        """The door at Checking's id."""
        checking = seed_user["account"]

        resp = auth_client.post(
            _door(checking.id),
            data={"cash_back": "1.00", "read_on": _today(seed_user).isoformat()},
        )

        assert resp.status_code == 404
        assert _readings(checking) == EMPTY_LIST

    def test_another_owners_card_is_404(
        self, auth_client, second_auth_client, seed_user, seed_periods_today,
    ):
        """The second owner posts to the first owner's card, as its page would."""
        card, _opened = _card(seed_user, seed_periods_today)
        fields = form_fields(_page(auth_client, card), _door(card.id))

        resp = second_auth_client.post(
            _door(card.id), data={**dict(fields), "cash_back": "1.00"},
        )

        assert resp.status_code == 404
        assert _readings(card) == EMPTY_LIST

    @pytest.mark.usefixtures("seed_periods_today")
    def test_a_card_with_no_terms_is_404(self, auth_client, seed_user):
        """A dormant card works out no cash back, and its page draws no form."""
        card = create_account_of_type(seed_user, db.session, "Credit Card", "Amex")
        db.session.commit()

        resp = auth_client.post(
            _door(card.id),
            data={"cash_back": "1.00", "read_on": _today(seed_user).isoformat()},
        )

        assert resp.status_code == 404
        assert _door(card.id) not in _page(auth_client, card)
        assert _readings(card) == EMPTY_LIST
