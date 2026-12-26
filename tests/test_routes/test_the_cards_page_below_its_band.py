"""
Shekel Budget App -- a credit card's own page below its band

Step#1035's task#5696 (rulings #5671 and #5674): below the band, this cycle's
purchases beside the Payment and Card terms summaries, each summary's button
opening its form and the history links opening their lists.  The purchases are
the producer's (:func:`app.services.card_page.cycle_purchases`,
graded charge by charge in ``tests/test_services/test_card_page_figures.py``);
this module grades that the page draws them where and as the picked direction
says, and that the summaries state the terms and the payment the forms they
fold would save.  The band, the gates and the regions' order are
``test_the_cards_own_page.py``'s.

**The calendar** is ``seed_periods``': paychecks every 14 days from Fri Jan 2
2026.  **The card** closes on the 5th and falls due on the 27th, its minimum 2%
of the balance with a $25.00 floor, cash back 1.5% redeemed by hand, no credit
limit, from Dec 1 2025 (``_TERMS_FROM``), unless a test states other terms.
**Today is held at Thu Jan 8**, so the open cycle runs Jan 6 to Feb 5, the
day it closes.
"""

import re
from datetime import date
from decimal import Decimal

import pytest

from app.extensions import db
from app.services.card_apr import set_apr
from app.services.card_terms import set_terms
from tests._events import event, events_of, shown
from tests._test_helpers import freeze_today
from tests.test_routes._card_terms_page import first_match, terms_form, whole_div
from tests.test_routes.test_the_card_payment_door import _card
from tests.test_routes.test_the_cards_own_page import (
    _HX,
    _get,
    _page,
    _paid_by_payoff,
    _words,
)
from tests.test_services.test_card_page_figures import (
    _bill,
    _bought_this_cycle,
    _envelope,
    _Item,
    _swipe,
    _terms_from,
)
from tests.test_services.test_card_payment_follows_what_is_owed import _true_up
from tests.test_services.test_card_payment_price import _dormant_card, _spend
from tests.test_services.test_card_reconcile_tick_keeps_its_date import (
    _statement,
    _tick,
)
from tests.test_services.test_due_date_repeat_read_pass import _TERMS_FROM

_JAN_3 = date(2026, 1, 3)
_JAN_6 = date(2026, 1, 6)
_JAN_7 = date(2026, 1, 7)
_JAN_8 = date(2026, 1, 8)
_JAN_12 = date(2026, 1, 12)

#: The Card terms box and the Payment box, as each opens.
_TERMS = '<div class="card" id="card-terms">'
_PAYMENT = '<div class="card" id="card-payment">'


@pytest.fixture(autouse=True)
def _frozen(monkeypatch):
    """Hold every clock the page and its passes read at Thu Jan 8, before sign-in."""
    freeze_today(monkeypatch, _JAN_8)


def _purchases(page):
    """This cycle's purchases: each row's cells as ``(classes, words)``, and its markup."""
    table = re.search(
        r'<table [^>]*id="card-purchases-table">.*?<tbody>(.*?)</tbody>', page, re.DOTALL,
    )
    assert table is not None, "no purchases table on the page"
    rows = re.findall(r"<tr>(.*?)</tr>", table.group(1), re.DOTALL)
    return [
        (
            [
                (classes, _words(cell))
                for classes, cell in re.findall(
                    r'<td(?: class="([^"]*)")?>(.*?)</td>', row, re.DOTALL,
                )
            ],
            row,
        )
        for row in rows
    ]


def _summary(page):
    """The Card terms summary: each term's ``(name, words)``."""
    summary = re.search(r'<dl [^>]*id="card-terms-summary">(.*?)</dl>', page, re.DOTALL)
    assert summary is not None, "no terms summary on the page"
    return [
        (_words(name), _words(value))
        for name, value in re.findall(
            r"<dt[^>]*>(.*?)</dt>\s*<dd[^>]*>(.*?)</dd>", summary.group(1), re.DOTALL,
        )
    ]


def _toggle(page, panel):
    """The control that opens *panel*: its tag's attributes, and its words."""
    match = re.search(
        rf'<(?:button|a)\b([^>]*data-bs-target="#{panel}"[^>]*|[^>]*href="#{panel}"[^>]*)>'
        r"(.*?)</(?:button|a)>",
        page, re.DOTALL,
    )
    assert match is not None, f"nothing opens #{panel}"
    return match.group(1), _words(match.group(2))


class TestThisCyclesPurchases:
    """One table of Day, Purchase and Owed, its header naming the cycle (ruling#5671)."""

    def test_recorded_in_primary_ink_with_a_check_the_rest_in_secondary(
        self, auth_client, seed_user, seed_periods,
    ):
        """Gas posted Jan 6; Groceries Jan 12 and Books Feb 5 planned; the cycle Jan 6 - Feb 5.

        The open cycle ends on its closing day: the header says "Jan 6 - Feb 5,
        closes Feb 5".  Jan 3's $800 is the Jan 5 statement's, Feb 6's Dinner
        the next cycle's, and the refund no charge, so three rows, by day.
        Gas is recorded: primary ink, a check, and "posted" for a screen
        reader.  The planned two are in secondary ink, every cell, with no
        check.
        """
        card = _bought_this_cycle(seed_user, seed_periods)

        page = _page(auth_client, card)

        cycle = re.search(r'id="card-purchases-cycle">(.*?)</span>', page, re.DOTALL)
        assert _words(cycle.group(1)) == "Jan 6 - Feb 5, closes Feb 5"
        rows = _purchases(page)
        secondary = "text-body-secondary"
        assert [cells for cells, _row in rows] == [
            [("text-nowrap", "Tue, Jan 6"), ("", "Gas, posted"),
             ("text-end font-mono", "$40.00")],
            [(f"text-nowrap {secondary}", "Mon, Jan 12"), (secondary, "Groceries"),
             (f"text-end font-mono {secondary}", "$100.00")],
            [(f"text-nowrap {secondary}", "Thu, Feb 5"), (secondary, "Books"),
             (f"text-end font-mono {secondary}", "$20.00")],
        ]
        assert ["bi-check2" in row for _cells, row in rows] == [True, False, False]
        key = re.search(
            r'id="card-purchases-table">.*?</table>\s*<p[^>]*>(.*?)</p>', page, re.DOTALL,
        )
        assert _words(key.group(1)) == (
            "posted. The rest are planned, or bought and not posted yet."
        )

    def test_one_ticked_before_its_line_is_on_the_day_it_posted(
        self, auth_client, seed_user, seed_periods,
    ):
        """Kroger of Jan 6, ticked in that day's $55.00 and posted Jan 8, is under Jan 7's Shell.

        It counts from Jan 6, the balance that had it, and the page says the day its card's
        own page does (step#6891).
        """
        card = _card(seed_user)
        groceries = _envelope(seed_user, seed_periods[0], "200.00")
        _swipe(seed_user, groceries, card, _Item("Kroger", "55.00", _JAN_6))
        [kroger] = events_of(groceries)
        _true_up(card, "55.00", _JAN_6)
        assert _tick(_statement(seed_user, card), purchases={kroger.ref}) == 1
        shown(event(kroger.ref), Decimal("-55.00"), _JAN_8, account=card)
        _swipe(
            seed_user, groceries, card, _Item("Shell", "25.00", _JAN_7), posted_on=_JAN_7,
        )
        db.session.commit()

        page = _page(auth_client, card)

        assert [[words for _, words in cells][:2] for cells, _ in _purchases(page)] == [
            ["Wed, Jan 7", "Shell, posted"], ["Thu, Jan 8", "Kroger, posted"],
        ]

    def test_a_cycle_with_nothing_on_it_says_so(self, auth_client, seed_user, seed_periods):
        """$800 Jan 3 is the Jan 5 statement's: nothing this cycle, no table, a sentence."""
        card = _card(seed_user)
        _spend(seed_user, card, seed_periods[0], "800.00", _JAN_3)

        page = _page(auth_client, card)

        region = whole_div('<div id="card-purchases-region"', page)
        assert 'id="card-purchases-table"' not in region
        assert "Nothing bought or planned on the card this cycle yet." in _words(region)

    def test_its_fragment_draws_the_list_from_a_fresh_pass(
        self, auth_client, seed_user, seed_periods,
    ):
        """The fragment is the page's own list; a charge added since is in the next draw.

        The page's region holds the fragment byte for byte.  Then Books, $20
        Feb 4, is planned on the card, and the fragment lists it after Jan
        12's Groceries, as ``balanceChanged`` would redraw it.
        """
        card = _card(seed_user)
        _spend(seed_user, card, seed_periods[0], "100.00", _JAN_12)
        path = f"/accounts/{card.id}/card/purchases"

        fragment = _get(auth_client, path, **_HX)

        assert "<html" not in fragment
        assert fragment.strip() in _page(auth_client, card)
        _bill(seed_user, card, seed_periods[2], _Item("Books", "20.00", date(2026, 2, 4)))
        redrawn = _get(auth_client, path, **_HX)
        assert [cells[1][1] for cells, _row in _purchases(redrawn)] == ["Groceries", "Books"]

    @pytest.mark.usefixtures("seed_periods")
    def test_without_htmx_it_goes_to_the_page(self, auth_client, seed_user):
        """A plain GET of the list is sent to the page it belongs to."""
        card = _card(seed_user)
        db.session.commit()

        response = auth_client.get(f"/accounts/{card.id}/card/purchases")

        assert response.status_code == 302
        assert response.headers["Location"].endswith(f"/accounts/{card.id}/card")


class TestADormantCard:
    """No terms, no cycle: no purchases, and the Card terms lead the row with the form open."""

    @pytest.mark.usefixtures("seed_periods")
    def test_the_terms_form_is_open_in_the_wide_column(self, auth_client, seed_user):
        """No list; the Card terms before the Payment, its form drawn, nothing folded.

        Saving the terms is the one thing to do on a dormant card, so the box
        is no summary: no Edit, no panel, the form in the page.
        """
        card = _dormant_card(seed_user)
        db.session.commit()

        page = _page(auth_client, card)

        assert 'id="card-purchases-region"' not in page
        assert page.index(_TERMS) < page.index(_PAYMENT)
        terms = whole_div(_TERMS, page)
        assert "No terms recorded yet." in _words(terms)
        assert '<form id="card-terms-form"' in terms
        assert "collapse" not in terms
        assert 'id="card-terms-summary"' not in terms
        assert ">Edit<" not in re.sub(r"\s+", "", terms)

    @pytest.mark.usefixtures("seed_periods")
    def test_its_fragment_draws_nothing(self, auth_client, seed_user):
        """A dormant card has no cycle, so its list's fragment is empty."""
        card = _dormant_card(seed_user)
        db.session.commit()

        assert _get(auth_client, f"/accounts/{card.id}/card/purchases", **_HX).strip() == ""


class TestThePaymentSummary:
    """The payment stated, its form folded behind Change (ruling#5674)."""

    def test_change_opens_todays_form(self, auth_client, seed_user, seed_periods):
        """The payoff rows from Checking, said in a sentence; the form folded, Change opens it.

        The extra-payment note stays beside the summary, outside the fold.
        """
        card, template = _paid_by_payoff(seed_user, seed_periods)

        page = _page(auth_client, card)

        payment = whole_div(_PAYMENT, page)
        now = re.search(r'id="card-payment-now">(.*?)</p>', payment, re.DOTALL)
        assert _words(now.group(1)) == (
            f"{template.name}, from {seed_user['account'].name}: "
            "everything on the card, each payday."
        )
        attributes, words = _toggle(payment, "card-payment-change")
        assert words == "Change"
        assert 'aria-expanded="false"' in attributes
        folded = whole_div('<div class="collapse" id="card-payment-change">', payment)
        assert f'action="/accounts/{card.id}/card/payment"' in folded
        assert 'id="card-payment-payoff" value="payoff"' in re.sub(r"\s+", " ", folded)
        assert 'id="card-payment-extras"' not in folded
        assert 'id="card-payment-extras"' in payment

    @pytest.mark.usefixtures("seed_periods")
    def test_no_payment_has_nothing_to_change(self, auth_client, seed_user):
        """A card no payment names says so, with no Change and no form."""
        card = _card(seed_user)
        db.session.commit()

        payment = whole_div(_PAYMENT, _page(auth_client, card))

        assert "This card has no payment of its own." in _words(payment)
        assert "card-payment-change" not in payment
        assert "<form" not in payment

    def test_an_archived_card_has_nothing_to_change(
        self, auth_client, seed_user, seed_periods,
    ):
        """Archived, its payment is archived with it: no Change, no form."""
        card, _template = _paid_by_payoff(seed_user, seed_periods)
        auth_client.post(f"/accounts/{card.id}/archive")

        payment = whole_div(_PAYMENT, _page(auth_client, card))

        assert "This card is archived, and its payment with it." in _words(payment)
        assert "card-payment-change" not in payment
        assert "<form" not in payment


class TestTheTermsSummary:
    """The terms in force and the APR in effect; Edit and the history links open the rest."""

    @pytest.mark.usefixtures("seed_periods")
    def test_the_terms_in_force_and_the_apr_since_its_day(self, auth_client, seed_user):
        """Read Jan 8: the Dec 1 terms, the next statement, the 28.990% APR from Dec 15.

        A second version, from Jan 10 (due the 15th, 26 days, a $5,000.00
        limit), is not in force yet, so the summary is the Dec 1 terms': 2% with
        a $25.00 floor, no limit, 1.50% cash back redeemed by hand.  The open
        statement is dated by the version in force the day it closes, which is
        the second: Feb 15 less 26 is Jan 20, where the Dec 1 terms alone would
        have closed it Feb 5.  Two APR rows: 24.990% from Nov 1 and 28.990% from
        Dec 15, the one in effect.
        """
        card = _card(seed_user)
        _terms_from(card, date(2026, 1, 10), due_day=15, days=26,
                    credit_limit=Decimal("5000.00"))
        set_apr(card.id, date(2025, 11, 1), Decimal("0.2499"))
        set_apr(card.id, date(2025, 12, 15), Decimal("0.2899"))
        db.session.commit()

        page = _page(auth_client, card)

        assert _summary(page) == [
            ("Statement", "next closes Jan 20, 2026, due Feb 15, 2026"),
            ("Minimum", "2.00%, at least $25.00"),
            ("Credit limit", "not tracked"),
            ("APR", "28.990% since Dec 15, 2025"),
            ("Cash back", "1.50%, redeemed by hand"),
        ]
        assert _toggle(page, "card-terms-history-panel")[1] == "Terms history (2)"
        assert _toggle(page, "card-apr-history-panel")[1] == "APR history (2)"

    @pytest.mark.usefixtures("seed_periods")
    def test_a_limit_and_an_automatic_redemption(self, auth_client, seed_user):
        """Terms with a $5,000.00 limit redeemed at $25.00; an APR only from next month.

        Due the 27th, 22 days, read Jan 8: the open statement closes Feb 5.
        The one APR row is dated Feb 1, after today: none is in effect, and
        the summary says so rather than "none recorded"; its history holds it.
        """
        card = _dormant_card(seed_user)
        set_terms(card.id, card.user_id, _TERMS_FROM, {
            "payment_due_day": 27, "days_from_close_to_due": 22,
            "min_payment_percent": Decimal("0.0250"),
            "min_payment_floor": Decimal("35.00"),
            "cashback_rate": Decimal("0.0200"),
            "auto_redeem_threshold": Decimal("25.00"),
            "credit_limit": Decimal("5000.00"),
        })
        set_apr(card.id, date(2026, 2, 1), Decimal("0.2999"))
        db.session.commit()

        page = _page(auth_client, card)

        assert _summary(page) == [
            ("Statement", "next closes Feb 5, 2026, due Feb 27, 2026"),
            ("Minimum", "2.50%, at least $35.00"),
            ("Credit limit", "$5,000.00"),
            ("APR", "none in effect today"),
            ("Cash back", "2.00%, redeemed automatically at $25.00"),
        ]
        assert _toggle(page, "card-apr-history-panel")[1] == "APR history (1)"

    @pytest.mark.usefixtures("seed_periods")
    def test_edit_opens_the_forms_and_the_links_open_the_lists(self, auth_client, seed_user):
        """Each folded panel and what it holds; each version's Edit fills the folded form.

        Edit opens the terms form (from today's terms, its date blank) and the
        APR's.  Terms history opens the versions, each with its Edit, whose
        fragment replaces ``#card-terms-form`` inside the Edit panel (which
        ``card_terms.js`` opens).  APR history opens the rates.
        """
        card = _card(seed_user)
        _terms_from(card, date(2026, 1, 10), due_day=15, days=26)
        set_apr(card.id, date(2025, 12, 15), Decimal("0.2899"))
        db.session.commit()

        page = _page(auth_client, card)

        terms = whole_div(_TERMS, page)
        attributes, words = _toggle(terms, "card-terms-edit")
        assert words == "Edit"
        assert 'aria-expanded="false"' in attributes
        edit = whole_div('<div class="collapse" id="card-terms-edit">', terms)
        assert edit.count("<form") == 2
        assert '<form id="card-terms-form"' in edit
        assert f'action="/accounts/{card.id}/card/rate"' in edit
        day = first_match(r'<input[^>]*name="effective_date"[^>]*>', terms_form(page))
        assert 'value=""' in day and "required" in day
        versions = whole_div('<div class="collapse" id="card-terms-history-panel">', terms)
        assert versions.count('hx-target="#card-terms-form"') == 2
        assert versions.count("In effect today") == 1
        rates = whole_div('<div class="collapse" id="card-apr-history-panel">', terms)
        assert "28.990%" in rates
        assert f"/accounts/{card.id}/card/rate/" in rates
        assert terms.count('id="card-terms-form"') == 1
