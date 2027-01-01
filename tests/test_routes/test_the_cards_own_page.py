"""
Shekel Budget App -- a credit card's own page, its band, and the doors around it

Step#1035's task#5550 (rulings #5541, #5542, #5543, #5671 and #5673): the card's
page at its own address (``card.dashboard``, ``/accounts/<id>/card``), the
loan dashboard's shape.  Its band draws what the card owes, the payment that
pays it, each payment already off it on a line above (task#5767, ruling#5787
and ruling#5817), and the latest statement's five chips beside it, over the
day-by-day path from that statement to a due date; the band redraws from a
fragment of its own, and the hero the anchor editor reverts to is the card
page's.  Below the band sit the boxes the cash page showed a card until then,
each redrawn on ``balanceChanged``.  Every figure is the producer's
(:func:`app.services.card_page.card_page_figures`, graded field by field in
``tests/test_services/test_card_page_figures.py``); this module grades that the
page draws each where and as the rulings say, in the page's words (owed, never
a minus sign).

**The calendar** is ``seed_periods``': paychecks every 14 days from Fri Jan 2
2026, so the Jan 2 paycheck covers Jan 2-15, Jan 16's Jan 16-29 and Jan 30's
Jan 30-Feb 12.  **The card** opens owing $0.00 on Jan 2 and closes on the 5th,
falling due on the 27th, its minimum 2% of the balance with a $25.00 floor,
no credit limit unless a test states one.  **Today is held at Thu Jan 8**,
inside the Jan 2 paycheck, unless a class holds another day.

**The common example** (:func:`_paid_by_payoff`): $800 bought Jan 3 and $100
Jan 12, and the card's payoff rows each payday from Checking.  The Jan 5
statement is $800.00 (the end of Jan 5), its minimum 2% of $800 = $16.00, so
the $25.00 floor.  The card owes $800 + $100 = $900.00 at the end of Jan 15,
the paycheck's last day, which the Jan 16 payoff row pays, by the Jan 27 due
date: nothing is left of the statement and grace is kept, as planned.
"""

import html as html_lib
import json
import re
from datetime import date
from decimal import Decimal

import pytest

from app.extensions import db
from tests._card_charges import plan_charge
from tests._card_payments import cancel_payment, due_date_payment, one_off_payment
from tests._card_terms import TERMS_FROM, a_visa_with_no_terms, terms_in_force
from tests._empty import EMPTY_LIST
from tests._test_helpers import freeze_today
from tests._typed_balances import true_up_card
from tests.test_routes.test_a_cards_balance_asks_before_it_is_saved import _answered, _no
from tests.test_routes.test_a_terms_change_moves_the_payments import _row_on
from tests.test_routes.test_anchor_save_answers_its_surface import _open_editor, _save
from tests.test_routes.test_the_card_payment_door import _card, _with_its_payoff

_JAN_3 = date(2026, 1, 3)
_JAN_4 = date(2026, 1, 4)
_JAN_8 = date(2026, 1, 8)
_JAN_12 = date(2026, 1, 12)
_JAN_15 = date(2026, 1, 15)
_JAN_16 = date(2026, 1, 16)
_JAN_17 = date(2026, 1, 17)
_JAN_18 = date(2026, 1, 18)
_JAN_20 = date(2026, 1, 20)
_JAN_29 = date(2026, 1, 29)
_JAN_30 = date(2026, 1, 30)

#: What an htmx request carries; the fragments redirect without it.
_HX = {"HX-Request": "true"}


@pytest.fixture(name="frozen_on")
def _frozen_on():
    """The day the module holds today at; a class needing another overrides it."""
    return _JAN_8


@pytest.fixture(autouse=True)
def _frozen(monkeypatch, frozen_on):
    """Hold every clock the page and its passes read at *frozen_on*, before sign-in."""
    freeze_today(monkeypatch, frozen_on)


def _paid_by_payoff(seed_user, seed_periods):
    """The common example: the card, its payoff rows, $800 Jan 3 and $100 Jan 12.

    Returns:
        ``(card, the payoff's definition)``.
    """
    card = _card(seed_user)
    template = _with_its_payoff(seed_user, seed_periods, card)
    plan_charge(seed_user, card, seed_periods[0], "100.00", _JAN_12)
    return card, template


def _get(client, path, **headers):
    """GET *path*, asserting it rendered, and return its text."""
    response = client.get(path, headers=headers)
    assert response.status_code == 200, response.data[:400]
    return response.get_data(as_text=True)


def _page(client, card):
    """The card's own page, as text."""
    return _get(client, f"/accounts/{card.id}/card")


def _words(text):
    """*text* as one line, tags dropped and entities decoded."""
    text = re.sub(r"<[^>]+>", " ", text)
    return re.sub(r"\s+([,.:)%])", r"\1", " ".join(html_lib.unescape(text).split()))


def _element(page, element_id):
    """The element whose id is *element_id*, up to its first closing ``</div>``."""
    match = re.search(rf'<div[^>]* id="{element_id}"[^>]*>.*?</div>', page, re.DOTALL)
    assert match is not None, f"no #{element_id} on the page"
    return match.group(0)


def _chip(page, chip_id):
    """One of the band's chips: its classes, and its label, value and sub as words.

    A chip is three ``div`` s in one, so it ends at the first closing tag
    followed by another: the sub's, then the chip's.
    """
    match = re.search(
        rf'<div class="([^"]*)" id="{chip_id}">(.*?)</div>\s*</div>', page, re.DOTALL,
    )
    assert match is not None, f"no #{chip_id} on the page"
    return match.group(1).split(), _words(match.group(2))


def _payment_lines(page):
    """The band's payment lines as words, in the order it draws them; empty with none."""
    return [
        _words(line)
        for line in re.findall(r'<div class="cardp-pays">.*?</div>', page, re.DOTALL)
    ]


def _caption(page):
    """The day the hero's figure is as of, as words."""
    match = re.search(r'<div class="nw-hero__cap">(.*?)</div>', page, re.DOTALL)
    assert match is not None, "no caption under the hero"
    return _words(match.group(1))


def _chart(page):
    """The day path's ``data-chart`` JSON, its numbers read as Decimals."""
    match = re.search(r"id=\"card-day-path-canvas\" data-chart='([^']*)'", page)
    assert match is not None, "no day path on the page"
    return json.loads(html_lib.unescape(match.group(1)), parse_float=Decimal)


class TestThePage:
    """The page at its own address, and the regions it hosts, in order."""

    def test_its_regions_in_order_each_redrawn_on_balance_changed(
        self, auth_client, seed_user, seed_periods,
    ):
        """Warnings, band, purchases, payment and terms, then the three anchored-cash cards.

        The picked direction's order (ruling#5671): this cycle's purchases
        beside the Payment, Cash back, Interest and Card terms summaries
        (ruling#5674, ruling#6786), then Outstanding purchases, Outstanding
        difference and Balance history.
        Each region whose figures move with the card's balance names its own
        fragment and redraws on ``balanceChanged`` (the reconcile panel's sits
        on its card body); the summaries are never swapped.
        """
        card, _template = _paid_by_payoff(seed_user, seed_periods)

        page = _page(auth_client, card)

        assert f"<title>{card.name} -- Credit Card -- Shekel</title>" in page
        refreshed = [
            ('id="card-statements-due"', f"/accounts/{card.id}/card/statements-due"),
            ('id="card-band-region"', f"/accounts/{card.id}/card/band"),
            ('id="card-purchases-region"', f"/accounts/{card.id}/card/purchases"),
            ('id="card-rewards-region"', f"/accounts/{card.id}/card/cash-back"),
            ('id="card-interest-region"', f"/accounts/{card.id}/card/interest"),
            ("Outstanding purchases", f"/accounts/{card.id}/reconcile"),
            (f'id="outstanding-difference-{card.id}"',
             f"/accounts/{card.id}/outstanding-difference"),
            (f'id="balance-history-{card.id}"', f"/accounts/{card.id}/balance-history"),
        ]
        for marker, fragment in refreshed:
            assert page.count(marker) == 1, marker
            after = page[page.index(marker) - 400:page.index(marker) + 400]
            assert f'hx-get="{fragment}"' in after, marker
            assert 'hx-trigger="balanceChanged from:body"' in after, marker
        order = [
            'id="card-statements-due"', 'id="card-band-region"',
            'id="card-purchases-region"',
            '<div class="card" id="card-payment">', '<div class="card" id="card-rewards">',
            '<div class="card" id="card-interest">', '<div class="card" id="card-terms">',
            "Outstanding purchases", f'id="outstanding-difference-{card.id}"',
            f'id="balance-history-{card.id}"',
        ]
        positions = [page.index(marker) for marker in order]
        assert positions == sorted(positions)
        for script in (
            "chart_theme.js", "card_page.js", "card_terms.js", "card_statement_warning.js",
        ):
            assert f"/static/js/{script}" in page, script

    def test_it_is_not_the_cash_page(self, auth_client, seed_user, seed_periods):
        """No cash band, hero or horizon chart: the card's band replaces them (ruling#5543)."""
        card, _template = _paid_by_payoff(seed_user, seed_periods)

        page = _page(auth_client, card)

        for cash in ('id="cash-band-region"', 'id="cash-balance-hero"', "account_detail.js"):
            assert cash not in page, cash


class TestTheHero:
    """What the card owes, the word at half size, its day and the payday that pays it."""

    def test_what_it_owes_and_the_payday_that_pays_it(
        self, auth_client, seed_user, seed_periods,
    ):
        """$900.00 owed as of Thu Jan 15, the paycheck's last day; Jan 16 pays it.

        $800 (Jan 3) + $100 (Jan 12) = $900.00 at the end of Jan 15.  The Jan
        16 payoff row pays what the card owes at the end of Jan 15: $900.00.
        """
        card, _template = _paid_by_payoff(seed_user, seed_periods)

        page = _page(auth_client, card)

        assert '<div class="pulse-hero__label">Owed</div>' in page
        hero = _element(page, "card-balance-hero")
        assert _words(hero) == "$900.00 owed"
        # The word at half size beside the figure (ruling#5673), never negative ink.
        assert '$900.00<span class="cardp-hero__word">owed</span>' in hero
        assert "nw-hero__num--neg" not in hero
        assert _caption(page) == "as of Thu, Jan 15, the end of this paycheck"
        assert _payment_lines(page) == [
            f"Your Jan 16 payday pays $900.00 from {seed_user['account'].name}",
        ]

    def test_a_payment_with_the_card_company_names_its_day(
        self, auth_client, seed_user, seed_periods,
    ):
        """The statement balance on each due date: the Jan 27 payment pays $800.00.

        $800 bought Jan 3 is the Jan 5 statement's balance, which the payment
        dated its Jan 27 due date pays.  It falls on a due date, not a payday.
        """
        card = _card(seed_user)
        due_date_payment(seed_user, card)
        plan_charge(seed_user, card, seed_periods[0], "800.00", _JAN_3)

        page = _page(auth_client, card)

        assert _payment_lines(page) == [
            f"Your Jan 27 payment pays $800.00 from {seed_user['account'].name}",
        ]

    def test_no_payment_draws_no_payment_line(
        self, auth_client, seed_user, seed_periods,
    ):
        """A card no payment names: the hero and its caption, and no payment line."""
        card = _card(seed_user)
        plan_charge(seed_user, card, seed_periods[0], "800.00", _JAN_3)

        page = _page(auth_client, card)

        assert _words(_element(page, "card-balance-hero")) == "$800.00 owed"
        assert _payment_lines(page) == EMPTY_LIST

    def test_it_opens_the_editor_whose_cancel_draws_it_back(
        self, auth_client, seed_user, seed_periods,
    ):
        """The hero opens the anchor editor for the ``card`` surface; Cancel redraws it.

        The editor's Cancel GETs the card page's hero (``card.balance_hero``),
        which draws the page's own hero byte for byte.  A save answering with
        that draw is graded in ``test_anchor_save_answers_its_surface``.
        """
        card, _template = _paid_by_payoff(seed_user, seed_periods)
        hero = _element(_page(auth_client, card), "card-balance-hero")
        assert f'hx-get="/accounts/{card.id}/anchor-form?revert=card"' in hero

        editor = _open_editor(auth_client, card.id, "card")

        assert editor.cancel_url == f"/accounts/{card.id}/card/balance-hero"
        assert _element(_get(auth_client, editor.cancel_url, **_HX), "card-balance-hero") == hero

    def test_a_save_answers_with_the_pages_own_hero(
        self, auth_client, seed_user, seed_periods,
    ):
        """$750.00 typed from the hero Jan 8: the save's cell is the page's hero, read after it.

        The save answers with what the card owes alone (task#5763), and the page
        drawn after it states the same figure byte for byte: $750.00 owed at the
        end of Jan 8, plus Jan 12's $100 purchase, is $850.00 owed at the end of
        Jan 15, the paycheck's last day; the Jan 16 payoff is the next
        paycheck's.  $50.00 under the records, so the window asks about that payoff
        (ruling#7165), its box filled in with the $50.00, which he has not sent.
        """
        card, template = _paid_by_payoff(seed_user, seed_periods)
        editor = _open_editor(auth_client, card.id, "card")
        window = _save(auth_client, editor, "750.00").get_data(as_text=True)

        response = _answered(auth_client, window, **_no(_row_on(template, _JAN_16), of="50.00"))

        assert response.status_code == 200, response.data[:300]
        saved = _element(response.get_data(as_text=True), "card-balance-hero")
        assert _words(saved) == "$850.00 owed"
        assert saved == _element(_page(auth_client, card), "card-balance-hero")

    def test_its_fragment_without_htmx_goes_to_the_page(
        self, auth_client, seed_user, seed_periods,
    ):
        """A plain GET of the hero is sent to the page it belongs to."""
        card, _template = _paid_by_payoff(seed_user, seed_periods)

        response = auth_client.get(f"/accounts/{card.id}/card/balance-hero")

        assert response.status_code == 302
        assert response.headers["Location"].endswith(f"/accounts/{card.id}/card")


class TestTheHeroOnThePaychecksLastDay:
    """Read on the paycheck's last day, the figure is as of today."""

    @pytest.fixture(name="frozen_on")
    def _frozen_on(self):
        """Thu Jan 15, the Jan 2 paycheck's last day."""
        return _JAN_15

    def test_the_caption_says_today(self, auth_client, seed_user, seed_periods):
        """$900.00 owed "as of today, Thu, Jan 15": the day the figure is as of is today's."""
        card, _template = _paid_by_payoff(seed_user, seed_periods)

        page = _page(auth_client, card)

        assert _words(_element(page, "card-balance-hero")) == "$900.00 owed"
        assert _caption(page) == "as of today, Thu, Jan 15"


class TestThePaymentLinesOnAPayday:
    """Read on payday Fri Jan 16: today's payment is already off the figure (ruling#5787)."""

    @pytest.fixture(name="frozen_on")
    def _frozen_on(self):
        """Fri Jan 16, the Jan 16 paycheck's first day."""
        return _JAN_16

    def test_todays_payday_is_above_the_one_that_pays_it(
        self, auth_client, seed_user, seed_periods,
    ):
        """$300.00 owed as of Jan 29: today's $900.00 above, Jan 30's $300.00 under it.

        The review's measured case (finding M2): the common example and $300
        bought Jan 20.  Today's row pays the $900.00 owed at the end of Jan 15
        and reaches the card tomorrow, so the card owes 900 - 900 + 300 =
        $300.00 at the end of Jan 29, which the Jan 30 row pays.
        """
        card, _template = _paid_by_payoff(seed_user, seed_periods)
        plan_charge(seed_user, card, seed_periods[1], "300.00", _JAN_20)

        page = _page(auth_client, card)

        checking = seed_user["account"].name
        assert _words(_element(page, "card-balance-hero")) == "$300.00 owed"
        assert _caption(page) == "as of Thu, Jan 29, the end of this paycheck"
        assert _payment_lines(page) == [
            f"Today's payday pays $900.00 from {checking}",
            f"Your Jan 30 payday pays $300.00 from {checking}",
        ]


class TestThePaymentLinesOfAPaymentOnTheDueDate:
    """Read Sun Jan 18, the due date later in the paycheck holding today (ruling#5817)."""

    @pytest.fixture(name="frozen_on")
    def _frozen_on(self):
        """Sun Jan 18, in the Jan 16 paycheck."""
        return _JAN_18

    def test_it_is_above_the_next_due_dates(self, auth_client, seed_user, seed_periods):
        """$100.00 owed as of Jan 29: Jan 27's $800.00 above, Feb 27's $100.00 under it.

        Jan 27's payment pays the Jan 5 statement, $800.00, so the card owes
        800 + 100 - 800 = $100.00 at the end of Jan 29.  Feb 27's pays the Feb
        5 statement, that $100.00.
        """
        card = _card(seed_user)
        due_date_payment(seed_user, card)
        plan_charge(seed_user, card, seed_periods[0], "800.00", _JAN_3)
        plan_charge(seed_user, card, seed_periods[0], "100.00", _JAN_12)

        page = _page(auth_client, card)

        checking = seed_user["account"].name
        assert _words(_element(page, "card-balance-hero")) == "$100.00 owed"
        assert _caption(page) == "as of Thu, Jan 29, the end of this paycheck"
        assert _payment_lines(page) == [
            f"Your Jan 27 payment pays $800.00 from {checking}",
            f"Your Feb 27 payment pays $100.00 from {checking}",
        ]


class TestThePaymentLinesOnThePaychecksLastDay:
    """Read Thu Jan 29, today's payment due and still to reach the card."""

    @pytest.fixture(name="frozen_on")
    def _frozen_on(self):
        """Thu Jan 29, the Jan 16 paycheck's last day."""
        return _JAN_29

    def test_todays_payment_pays_the_figure(self, auth_client, seed_user, seed_periods):
        """Due on the 29th: $800.00 owed as of today, which today's payment pays.

        The row reaches the card tomorrow (ruling R-G), so the $800.00 owed
        at the end of today is not net of it: one line, no payment above it.
        """
        card = a_visa_with_no_terms(seed_user)
        terms_in_force(card, TERMS_FROM, 29, 24)
        due_date_payment(seed_user, card)
        plan_charge(seed_user, card, seed_periods[0], "800.00", _JAN_3)

        page = _page(auth_client, card)

        assert _words(_element(page, "card-balance-hero")) == "$800.00 owed"
        assert _caption(page) == "as of today, Thu, Jan 29"
        assert _payment_lines(page) == [
            f"Today's payment pays $800.00 from {seed_user['account'].name}",
        ]


class TestTheChipsBeforeTheDueDate:
    """Before the due date the minimum and grace are the plan's answer, said so."""

    def test_a_plan_that_pays_it_in_full(self, auth_client, seed_user, seed_periods):
        """The Jan 5 statement: $800.00 owed, due Tue Jan 27, none left, minimum met, grace kept.

        The Jan 16 payoff row pays $900.00, not below the $800.00 balance, by
        Jan 27: $0.00 left; the $25.00 minimum met; grace kept.  All as planned.
        """
        card, _template = _paid_by_payoff(seed_user, seed_periods)

        page = _page(auth_client, card)

        assert _chip(page, "card-chip-statement") == (
            ["pulse-chip"], "Jan 5 statement $800.00 owed closed Jan 5",
        )
        assert _chip(page, "card-chip-due") == (
            ["pulse-chip"], "Due Tue, Jan 27 $0.00 left to pay",
        )
        assert _chip(page, "card-chip-minimum") == (
            ["pulse-chip"], "Minimum $25.00 met, as planned",
        )
        assert _chip(page, "card-chip-grace") == (
            ["pulse-chip"], "Grace period Kept as planned",
        )
        # No limit stated: no credit used chip.
        assert 'id="card-chip-credit"' not in page

    def test_a_plan_short_of_the_minimum(self, auth_client, seed_user, seed_periods):
        """Jan 16's payoff row cancelled: $25.00 of the minimum and all $800.00 left, grace lost.

        Nothing pays the statement by Jan 27 (the Jan 30 row is after it), so
        the $25.00 minimum and the $800.00 balance are still to pay, and the
        plan loses grace.  The next payment is the Jan 30 row: what the card
        owes at the end of Jan 29, $800 + $100 = $900.00.
        """
        card, template = _paid_by_payoff(seed_user, seed_periods)
        cancel_payment(_row_on(template, _JAN_16))

        page = _page(auth_client, card)

        assert _chip(page, "card-chip-due") == (
            ["pulse-chip"], "Due Tue, Jan 27 $800.00 left to pay",
        )
        assert _chip(page, "card-chip-minimum") == (
            ["pulse-chip", "pulse-chip--warning"], "Minimum $25.00 $25.00 still to pay",
        )
        assert _chip(page, "card-chip-grace") == (
            ["pulse-chip", "pulse-chip--warning"], "Grace period Lost as planned",
        )
        assert _payment_lines(page) == [
            f"Your Jan 30 payday pays $900.00 from {seed_user['account'].name}",
        ]


class TestTheChipsAfterTheDueDate:
    """Read Fri Jan 30, after the Jan 27 due date: what was paid by then."""

    @pytest.fixture(name="frozen_on")
    def _frozen_on(self):
        """Fri Jan 30, the Jan 30 paycheck's first day."""
        return _JAN_30

    def test_nothing_paid_misses_the_minimum(self, auth_client, seed_user, seed_periods):
        """$800 bought Jan 3 and nothing paid: the minimum missed, grace lost, $800.00 left.

        The latest statement is still the Jan 5 one: the next closes Feb 5.
        """
        card = _card(seed_user)
        plan_charge(seed_user, card, seed_periods[0], "800.00", _JAN_3)

        page = _page(auth_client, card)

        assert _chip(page, "card-chip-statement") == (
            ["pulse-chip"], "Jan 5 statement $800.00 owed closed Jan 5",
        )
        assert _chip(page, "card-chip-due") == (
            ["pulse-chip"], "Due Tue, Jan 27 $800.00 left to pay",
        )
        assert _chip(page, "card-chip-minimum") == (
            ["pulse-chip", "pulse-chip--danger"], "Minimum $25.00 missed",
        )
        assert _chip(page, "card-chip-grace") == (
            ["pulse-chip", "pulse-chip--warning"],
            "Grace period Lost not paid in full by Jan 27",
        )

    def test_part_paid_meets_the_minimum_and_loses_grace(
        self, auth_client, seed_user, seed_periods,
    ):
        """$300 by Jan 27 and $200 Jan 29: the minimum met, grace lost, $300.00 left.

        $800 - $300 - $200 = $300.00 left, the late payment counted; the $25.00
        minimum was met by Jan 20's $300; $300 by the due date is below $800,
        so grace is lost.  "met" alone: the due date has passed.
        """
        card = _card(seed_user)
        plan_charge(seed_user, card, seed_periods[0], "800.00", _JAN_3)
        one_off_payment(seed_user, card, seed_periods[1], "300.00", _JAN_20)
        one_off_payment(seed_user, card, seed_periods[1], "200.00", _JAN_29)

        page = _page(auth_client, card)

        assert _chip(page, "card-chip-due") == (
            ["pulse-chip"], "Due Tue, Jan 27 $300.00 left to pay",
        )
        assert _chip(page, "card-chip-minimum") == (["pulse-chip"], "Minimum $25.00 met")
        assert _chip(page, "card-chip-grace") == (
            ["pulse-chip", "pulse-chip--warning"],
            "Grace period Lost not paid in full by Jan 27",
        )

    def test_a_payment_made_late_misses_the_minimum(
        self, auth_client, seed_user, seed_periods,
    ):
        """$800 bought Jan 3 and $800 paid Jan 29: nothing left now, the minimum missed.

        The review's measured case (finding M1).  Jan 29's $800 leaves $800 -
        $800 = $0.00 to pay now, but by the end of Jan 27 nothing was paid:
        the $25.00 minimum was missed and grace lost (ruling#5785).
        """
        card = _card(seed_user)
        plan_charge(seed_user, card, seed_periods[0], "800.00", _JAN_3)
        one_off_payment(seed_user, card, seed_periods[1], "800.00", _JAN_29)

        page = _page(auth_client, card)

        assert _chip(page, "card-chip-due") == (
            ["pulse-chip"], "Due Tue, Jan 27 $0.00 left to pay",
        )
        assert _chip(page, "card-chip-minimum") == (
            ["pulse-chip", "pulse-chip--danger"], "Minimum $25.00 missed",
        )
        assert _chip(page, "card-chip-grace") == (
            ["pulse-chip", "pulse-chip--warning"],
            "Grace period Lost not paid in full by Jan 27",
        )
        assert 'id="card-band-true-ups"' not in page


class TestTheChipsBesideATrueUp:
    """Read Sun Jan 18, a true-up of Jan 17 having lowered the card with no payment recorded."""

    @pytest.fixture(name="frozen_on")
    def _frozen_on(self):
        """Sun Jan 18, in the Jan 16 paycheck."""
        return _JAN_18

    def test_one_that_cleared_the_card_keeps_grace_and_is_asked_about(
        self, auth_client, seed_user, seed_periods,
    ):
        """The common example trued up to $0.00 Jan 17, Jan 16's row unmarked.

        The review's measured case (finding H1).  The true-up prices Jan 16's
        unmarked payoff row at $0.00 (ruling#2887), so no payment is recorded,
        but the card owes nothing by Jan 27: $0.00 left, the minimum met and
        grace kept, as planned (ruling#5785).  Under the chips, the question about
        that payment, which the $900 - $0 = $900.00 drop could be (ruling#7208), in
        place of ruling#5786's line; the statement is paid in full, so no warning
        states it above.
        """
        card, _template = _paid_by_payoff(seed_user, seed_periods)
        true_up_card(card, "0.00", _JAN_17)

        page = _page(auth_client, card)

        assert _chip(page, "card-chip-due") == (
            ["pulse-chip"], "Due Tue, Jan 27 $0.00 left to pay",
        )
        assert _chip(page, "card-chip-minimum") == (
            ["pulse-chip"], "Minimum $25.00 met, as planned",
        )
        assert _chip(page, "card-chip-grace") == (
            ["pulse-chip"], "Grace period Kept as planned",
        )
        assert (
            "You typed $0.00 owed for Jan 17. That is $900.00 less than your records come to, "
            "and no payment is recorded for it."
        ) in _words(page)
        assert 'id="card-band-ask"' in page
        assert 'id="card-band-true-ups"' not in page
        assert 'id="card-statement-2026-01-27"' not in page

    def test_none_draws_no_note(self, auth_client, seed_user, seed_periods):
        """The common example with no true-up: nothing lowered the card, so no note."""
        card, _template = _paid_by_payoff(seed_user, seed_periods)

        page = _page(auth_client, card)

        assert _chip(page, "card-chip-grace") == (
            ["pulse-chip"], "Grace period Kept as planned",
        )
        assert 'id="card-band-true-ups"' not in page
        assert 'id="card-band-ask"' not in page


class TestTheCreditUsedChip:
    """What is owed against the limit in force on the day the figure is as of."""

    def _limited(self, seed_user, seed_periods, limit):
        """A card with a *limit* credit limit, $800 Jan 3 and $100 Jan 12 on it."""
        card = a_visa_with_no_terms(seed_user)
        terms_in_force(card, TERMS_FROM, 27, 22, credit_limit=Decimal(limit))
        plan_charge(seed_user, card, seed_periods[0], "800.00", _JAN_3)
        plan_charge(seed_user, card, seed_periods[0], "100.00", _JAN_12)
        return card

    def test_within_the_limit(self, auth_client, seed_user, seed_periods):
        """$900.00 of a $5,000.00 limit: 900 / 5,000 = 18% used, $4,100.00 left."""
        card = self._limited(seed_user, seed_periods, "5000.00")

        assert _chip(_page(auth_client, card), "card-chip-credit") == (
            ["pulse-chip"], "Credit used 18% $4,100.00 of $5,000.00 left",
        )

    def test_over_the_limit(self, auth_client, seed_user, seed_periods):
        """$900.00 of a $500.00 limit: 100% used, $400.00 over it, a warning."""
        card = self._limited(seed_user, seed_periods, "500.00")

        assert _chip(_page(auth_client, card), "card-chip-credit") == (
            ["pulse-chip", "pulse-chip--warning"],
            "Credit used 100% $400.00 over the $500.00 limit",
        )

    @pytest.mark.parametrize(("limit", "words"), [
        ("7200.00", "Credit used 13% $6,300.00 of $7,200.00 left"),
        ("7202.88", "Credit used 12% $6,302.88 of $7,202.88 left"),
    ])
    def test_its_whole_percent_rounds_half_up_once(
        self, auth_client, seed_user, seed_periods, limit, words,
    ):
        """$900.00 of $7,200.00 is 12.50%: 13%, which half to even read 12% (task#5764).

        $900.00 of $7,202.88 is 12.495002%: its two places, 12.50, rounded again
        would read 13%, where the ratio itself rounds to 12%.
        """
        card = self._limited(seed_user, seed_periods, limit)

        assert _chip(_page(auth_client, card), "card-chip-credit") == (["pulse-chip"], words)


class TestACardInCredit:
    """Every figure in the page's words: a credit says so, never with a minus sign."""

    @pytest.mark.usefixtures("seed_periods")
    def test_the_hero_the_statement_and_the_path_say_credit(self, auth_client, seed_user):
        """Trued up to a $50.00 credit Jan 4: the Jan 5 statement is "$50.00 credit".

        The statement's balance is the end of Jan 5, the true-up's $50.00
        credit (``-50.00`` owed), and nothing moves after it, so the hero and
        every point of the path read a $50.00 credit too.  Its minimum is
        $0.00 and nothing is left to pay.
        """
        card = _card(seed_user)
        true_up_card(card, "-50.00", _JAN_4)

        page = _page(auth_client, card)

        assert '<div class="pulse-hero__label">Credit</div>' in page
        assert _words(_element(page, "card-balance-hero")) == "$50.00 credit"
        assert _chip(page, "card-chip-statement") == (
            ["pulse-chip"], "Jan 5 statement $50.00 credit closed Jan 5",
        )
        assert _chip(page, "card-chip-minimum") == (
            ["pulse-chip"], "Minimum $0.00 met, as planned",
        )
        band = page.split('id="card-band-region"', 1)[1].split('id="card-terms"', 1)[0]
        assert "-$" not in _words(band)
        chart = _chart(page)
        assert set(chart["words"]) == {"credit"}
        assert set(chart["figures"]) == {Decimal("50.00")}
        assert set(chart["owed"]) == {Decimal("-50.00")}


class TestTheDayPath:
    """The chart's data: what the card owes each day, its landmarks, today."""

    def test_from_the_statement_to_its_due_date(
        self, auth_client, seed_user, seed_periods,
    ):
        """Jan 5 to Jan 27: $800.00, then $900.00 from Jan 12, then $0.00 from Jan 16.

        The path starts at the end of Jan 5, the last day the Jan 5 statement
        covers, and ends on its Jan 27 due date: 23 days.  The Jan 5 close is
        marked on its own point (index 0), as the due date is (index 22); today,
        Jan 8, is index 3, where the line turns dashed.
        """
        card, _template = _paid_by_payoff(seed_user, seed_periods)

        page = _page(auth_client, card)
        chart = _chart(page)

        assert chart["labels"] == [f"Jan {day}" for day in range(5, 28)]
        owed = (
            [Decimal("800.00")] * 7 + [Decimal("900.00")] * 4 + [Decimal("0.00")] * 12
        )
        assert chart["owed"] == owed
        assert chart["figures"] == owed
        assert chart["words"] == ["owed"] * 23
        assert chart["today_index"] == 3
        assert chart["closes"] == [{"at": 0, "on": "Jan 5"}]
        assert chart["due_dates"] == [{"at": 22, "on": "Jan 27"}]
        caption = re.search(r'<div class="acctd-chart-cap">(.*?)</div>', page, re.DOTALL)
        assert _words(caption.group(1)) == (
            "What the card owes at the end of each day, from Jan 5, when its "
            "latest statement closed, to the Jan 27 due date. Solid up to today, "
            "dashed ahead."
        )
        assert (
            f'aria-label="What {card.name} owes at the end of each day, from Jan '
            f'5, when its latest statement closed, to the Jan 27 due date"'
        ) in page

    def test_money_still_to_reach_the_card_parts_its_line_from_the_statement(
        self, auth_client, seed_user, seed_periods,
    ):
        """$800 bought Jan 3 and $300 sent Jan 4, not marked paid: the statement is $500.00.

        The Jan 5 statement counts the $300 by its date: $800 - $300 = $500.00
        owed, which its chip states.  The card holds the $300 from the day it
        reaches the card, tomorrow (Jan 9, ruling R-G), so the line reads
        $800.00 from Jan 5 through today (four points) and $500.00 from Jan 9
        to Jan 27 (19).  The chart marks the close by its date alone
        (task#5728), so it states no statement figure for its line to
        contradict: the script labelled the close with its own point,
        "Jan 5 statement $800.00 owed", until then.
        """
        card = _card(seed_user)
        plan_charge(seed_user, card, seed_periods[0], "800.00", _JAN_3)
        one_off_payment(seed_user, card, seed_periods[0], "300.00", _JAN_4)

        page = _page(auth_client, card)
        chart = _chart(page)

        assert _chip(page, "card-chip-statement") == (
            ["pulse-chip"], "Jan 5 statement $500.00 owed closed Jan 5",
        )
        assert chart["owed"] == [Decimal("800.00")] * 4 + [Decimal("500.00")] * 19
        assert chart["closes"] == [{"at": 0, "on": "Jan 5"}]

    def test_a_dormant_card_has_no_statement(self, auth_client, seed_user, seed_periods):
        """No terms: the hero, and in place of the chips and the path, where to save them."""
        card = a_visa_with_no_terms(seed_user)
        plan_charge(seed_user, card, seed_periods[0], "800.00", _JAN_3)

        page = _page(auth_client, card)

        assert _words(_element(page, "card-balance-hero")) == "$800.00 owed"
        assert 'id="card-chip-statement"' not in page
        assert 'id="card-day-path-canvas"' not in page
        assert _words(_element(page, "card-no-statement")) == (
            "No statements yet. Save the card's terms below to see its statement, "
            "due date and minimum. Card terms"
        )
        assert '<a href="#card-terms">Card terms</a>' in page


class TestTheBandFragment:
    """The band's refresh: the page's own band, from the page's own builder."""

    def test_it_draws_the_pages_band(self, auth_client, seed_user, seed_periods):
        """The fragment is a partial, and the band the page draws inside its region."""
        card, _template = _paid_by_payoff(seed_user, seed_periods)

        fragment = _get(auth_client, f"/accounts/{card.id}/card/band", **_HX)

        assert "<html" not in fragment
        assert 'id="card-chip-statement"' in fragment
        assert fragment.strip() in _page(auth_client, card)

    def test_without_htmx_it_goes_to_the_page(self, auth_client, seed_user, seed_periods):
        """A plain GET of the band is sent to the page it belongs to."""
        card, _template = _paid_by_payoff(seed_user, seed_periods)

        response = auth_client.get(f"/accounts/{card.id}/card/band")

        assert response.status_code == 302
        assert response.headers["Location"].endswith(f"/accounts/{card.id}/card")


class TestTheGates:
    """404 for not-found, not-yours and not-a-card alike; each paired with a card that routes."""

    @pytest.mark.usefixtures("seed_periods")
    @pytest.mark.parametrize(
        "path",
        [
            "card", "card/band", "card/purchases", "card/cash-back", "card/interest",
            "card/balance-hero",
        ],
    )
    def test_another_owners_card(self, auth_client, seed_user, second_user, path):
        """The victim's card is 404 to the attacker, whose own card is 200."""
        own = _card(seed_user)
        victim = _card(second_user)
        db.session.commit()

        refused = auth_client.get(f"/accounts/{victim.id}/{path}", headers=_HX)
        served = auth_client.get(f"/accounts/{own.id}/{path}", headers=_HX)

        assert refused.status_code == 404
        assert served.status_code == 200

    @pytest.mark.usefixtures("seed_periods")
    @pytest.mark.parametrize(
        "path",
        [
            "card", "card/band", "card/purchases", "card/cash-back", "card/interest",
            "card/balance-hero",
        ],
    )
    def test_a_checking_account(self, auth_client, seed_user, path):
        """Checking has no card page: 404, where a card's is 200."""
        card = _card(seed_user)
        db.session.commit()

        refused = auth_client.get(f"/accounts/{seed_user['account'].id}/{path}", headers=_HX)
        served = auth_client.get(f"/accounts/{card.id}/{path}", headers=_HX)

        assert refused.status_code == 404
        assert served.status_code == 200


def _the_way_back(page):
    """Return where each link of *page* to an account's own page leads, in order."""
    return re.findall(r'<a [^>]*href="(/accounts/\d+/(?:card|details))"', page)


class TestTheLinksThatNamedTheCashPage:
    """Every link that named the cash page for a card names the card's page."""

    @pytest.mark.usefixtures("seed_periods")
    @pytest.mark.parametrize("statements_page", [
        "statements", "statements/reconcile", "statements/merchants",
    ])
    def test_the_statements_pages_go_back_to_the_cards_page(
        self, auth_client, seed_user, statements_page,
    ):
        """Each statements page's way back opens the card's page; checking's its own."""
        card = _card(seed_user)
        db.session.commit()
        checking = seed_user["account"]

        on_card = _get(auth_client, f"/accounts/{card.id}/{statements_page}")
        on_checking = _get(auth_client, f"/accounts/{checking.id}/{statements_page}")

        assert _the_way_back(on_card) == [f"/accounts/{card.id}/card"]
        assert f"/accounts/{card.id}/details" not in on_card
        assert _the_way_back(on_checking) == [f"/accounts/{checking.id}/details"]

    @pytest.mark.usefixtures("seed_periods")
    def test_the_terms_edit_offers_todays_terms_on_the_cards_page(
        self, auth_client, seed_user,
    ):
        """Editing a version, "Start from today's terms instead" opens the card's page form."""
        card = _card(seed_user)
        db.session.commit()
        version = re.search(
            rf"/accounts/{card.id}/card/terms/(\d+)/edit", _page(auth_client, card),
        ).group(1)

        fragment = _get(
            auth_client, f"/accounts/{card.id}/card/terms/{version}/edit", **_HX,
        )

        assert (
            f'<a href="/accounts/{card.id}/card#card-terms-form">'
            "Start from today's terms instead</a>"
        ) in fragment
