"""
Shekel Budget App -- the card page's Interest section (step#1247, task#6726)

ruling#6717 and ruling#6786: "Each charge gets a line with its day, its amount, and
whether the figure is the app's or your bank's", between Cash back and Card terms; with
none, one line saying so.  Which charges have a line and which are added up in a sentence,
and what is said of one this app cannot work out, are step#1247's Decisions.  What each
close charges is ``test_card_interest_is_owed.py``'s subject and
``test_what_the_bank_shows_replaces_interest.py``'s; this module grades that the section
says each, in full sentences, on the day the page is read.

**The calendar** is ``seed_periods``': ten paychecks from Jan 2 2026, the last ending May
21.  **The card** is ``test_card_interest_for_a_cycle.py``'s: $800.00 bought Jan 3 at 29%,
closing on the 5th and due on the 27th, its minimum the greater of 2% and $25.00.  With Jan
27's payment cancelled Feb 5 charges 800 x 0.024925941 = $19.94, and paid in full from Feb
27 on, Mar 5 charges $13.87 (worked in ``test_what_raises_a_card_payment.py``) and no later
close anything.  Every other figure is worked beside its test.
"""

import html
import re
from datetime import date
from decimal import Decimal

import pytest

from app.enums import CardItemKindEnum, CardPaymentModeEnum
from app.extensions import db
from app.models.pay_period import PayPeriod
from app.services.card_apr import set_apr
from tests._card_charges import post_charge, visa_at_29_owing_800
from tests._card_items import charged_under
from tests._card_payments import cancel_payment_due, worked_out_payment
from tests._card_terms import a_visa, a_visa_with_no_terms, at_29_percent, visa_opened_owing
from tests._test_helpers import freeze_today
from tests._typed_balances import true_up_card
from tests.test_routes.test_the_cards_own_page import _HX, _get, _page, _words

_JAN_3 = date(2026, 1, 3)
_JAN_10 = date(2026, 1, 10)
_JAN_27 = date(2026, 1, 27)
_FEB_4 = date(2026, 2, 4)
_FEB_5 = date(2026, 2, 5)
_FEB_6 = date(2026, 2, 6)
_FEB_10 = date(2026, 2, 10)
_FEB_11 = date(2026, 2, 11)
_MAR_6 = date(2026, 3, 6)
_MAR_7 = date(2026, 3, 7)
_MAY_6 = date(2026, 5, 6)

_MINIMUM = CardPaymentModeEnum.MINIMUM_PAYMENT
_STATEMENT = CardPaymentModeEnum.STATEMENT_BALANCE

#: The rows' second column: whose figure each is.
_THE_APPS = "worked out by this app"
_THE_BANKS = "from your bank"
_TO_COME = "to come, as planned"
_NO_APR = "no APR recorded"
_EARLIER = "depends on an earlier statement"

_PAID_IN_FULL_AFTER_MAR_5 = (
    "None after Mar 5 through May 21, 2026, as long as each statement is paid in full "
    "by its due date."
)


@pytest.fixture(name="frozen_on")
def _frozen_on():
    """The day today is held at; a test reading another parametrizes it."""
    return _FEB_6


@pytest.fixture(autouse=True)
def _frozen(monkeypatch, frozen_on):
    """Hold every clock the page and its passes read at *frozen_on*, before sign-in."""
    freeze_today(monkeypatch, frozen_on)


def _section(client, card):
    """The section's rows and sentences, as the redraw's fragment draws them.

    Returns:
        ``(rows, sentences)``: each row ``(its day, whose figure, the amount)``, and each
        paragraph's words by its id.
    """
    drawn = _get(client, f"/accounts/{card.id}/card/interest", **_HX)
    rows = [
        tuple(
            _words(part)
            for part in re.fullmatch(
                r"\s*<span>(.*?)<span[^>]*>(.*?)</span></span>\s*(<span.*?</span>)\s*",
                row, re.DOTALL,
            ).groups()
        )
        for row in re.findall(r"data-interest-on=[^>]*>(.*?)</div>", drawn, re.DOTALL)
    ]
    sentences = {
        name: _words(words) for name, words in re.findall(
            r'<p[^>]* id="card-interest-([a-z-]+)">(.*?)</p>', drawn, re.DOTALL,
        )
    }
    return rows, sentences


def _paying_in_full_from_february(seed_user, card):
    """The statement balance on each due date from Feb 27, Jan 27's row cancelled."""
    cancel_payment_due(worked_out_payment(seed_user, card, _STATEMENT, on_due_dates=True), _JAN_27)


@pytest.fixture(name="card")
def _missed(seed_user, seed_periods):
    """The module's card, January's statement missed and the rest paid in full."""
    card = visa_at_29_owing_800(seed_user, seed_periods)
    _paying_in_full_from_february(seed_user, card)
    return card


class TestNoInterest:
    """One line, whose reason is said only where it is the reason."""

    @pytest.mark.parametrize("frozen_on", [_JAN_10])
    def test_a_plan_that_pays_every_statement_in_full(
        self, auth_client, seed_user, seed_periods,
    ):
        """ruling#6786's line, word for word: Jan 27 pays the $800.00 and nothing follows."""
        card = visa_at_29_owing_800(seed_user, seed_periods)
        worked_out_payment(seed_user, card, _STATEMENT, on_due_dates=True)

        assert _section(auth_client, card) == ([], {"ahead": (
            "None charged, and none to come by May 21, 2026: the plan pays each statement "
            "in full by its due date."
        )})

    def test_a_rate_of_zero_is_not_said_to_be_paid_in_full(
        self, auth_client, seed_user, seed_periods,
    ):
        """0% and nothing paid: none is charged, and the plan pays no statement."""
        card = a_visa(seed_user)
        set_apr(card.id, date(2025, 1, 1), Decimal("0.00000"))
        post_charge(seed_user, card, seed_periods[0], "800.00", _JAN_3)

        assert _section(auth_client, card) == ([], {"ahead": (
            "None charged, and none to come by May 21, 2026, as the plan stands."
        )})


class TestChargesTheAppWorksOut:
    """The last three gone by and the next one have a line; the rest are added up."""

    def test_one_gone_by_and_one_to_come(self, auth_client, card):
        """Read Feb 6: Feb 5's is the app's figure, which no record shows yet."""
        assert _section(auth_client, card) == (
            [
                ("Feb 5, 2026", _THE_APPS, "$19.94"),
                ("Mar 5, 2026", _TO_COME, "$13.87"),
            ],
            {
                "ahead": _PAID_IN_FULL_AFTER_MAR_5,
                "unrecorded": (
                    "The card charged $19.94 of interest on Feb 5, as this app works it "
                    "out, and no record here shows it. It is already in what the card owes. "
                    "If the statement that shows it is already imported, its line waits on "
                    "Reconcile. If not, import that statement: your bank's own figure takes "
                    "this one's place."
                ),
            },
        )

    @pytest.mark.parametrize("frozen_on", [_FEB_4, _FEB_5], ids=["the day before", "the close"])
    def test_the_closing_day_is_the_first_it_has_been_charged(
        self, auth_client, card, frozen_on,
    ):
        """Read Feb 4 it is still to come and Mar 5's is added up; read Feb 5 it is charged."""
        rows, sentences = _section(auth_client, card)

        if frozen_on == _FEB_4:
            assert rows == [("Feb 5, 2026", _TO_COME, "$19.94")]
            assert sentences == {
                "ahead": "Then 1 more by May 21, 2026, $13.87, as the plan stands.",
            }
        else:
            assert rows[0] == ("Feb 5, 2026", _THE_APPS, "$19.94")
            assert sentences["ahead"] == _PAID_IN_FULL_AFTER_MAR_5

    def test_a_card_paid_at_its_minimum_adds_up_those_after_the_next(
        self, auth_client, seed_user, seed_periods,
    ):
        """$2,000.00 missed, then 2% a month: $49.85, $45.87, and two more of $100.37.

        Feb 5 and Mar 5 are worked in ``test_what_raises_a_card_payment.py``, which leaves
        2,054.72.  Apr 5: 21 days, x 0.016818166 = 34.556622; the 10 left on 2,054.72 -
        41.09 + 34.556622, x 0.007973673 = 16.331570: $50.89, leaving 2,064.52.  May 5: 21
        days, 34.721440; the 9 left on 2,064.52 - 41.29 + 34.721440, x 0.007173453 =
        14.762617: $49.48.  50.89 + 49.48 = $100.37.
        """
        card = at_29_percent(a_visa(seed_user))
        post_charge(seed_user, card, seed_periods[0], "2000.00", _JAN_3)
        cancel_payment_due(
            worked_out_payment(seed_user, card, _MINIMUM, on_due_dates=True), _JAN_27,
        )

        rows, sentences = _section(auth_client, card)

        assert rows == [
            ("Feb 5, 2026", _THE_APPS, "$49.85"), ("Mar 5, 2026", _TO_COME, "$45.87"),
        ]
        assert sentences["ahead"] == (
            "Then 2 more by May 21, 2026, $100.37 in all, as the plan stands."
        )

    @pytest.mark.parametrize("frozen_on", [_MAY_6])
    def test_four_gone_by_add_up_the_first(self, auth_client, seed_user, seed_periods):
        """Never paid, read May 6: Feb 5's $19.94 is added up, and all four wait for a record.

        Mar 5: 819.94 x 0.022486844 = $18.44.  Apr 5: 838.38 x 0.024925941 = $20.90.  May
        5: 859.28 x 0.024112263 = $20.72.  Together $80.00.  No statement falls due from
        May 6 to May 21, so none to come is not put down to the plan paying them.
        """
        card = visa_at_29_owing_800(seed_user, seed_periods)

        assert _section(auth_client, card) == (
            [
                ("Mar 5, 2026", _THE_APPS, "$18.44"),
                ("Apr 5, 2026", _THE_APPS, "$20.90"),
                ("May 5, 2026", _THE_APPS, "$20.72"),
            ],
            {
                "earlier": "Before those, the card charged $19.94 of interest on Feb 5.",
                "ahead": "None to come by May 21, 2026, as the plan stands.",
                "unrecorded": (
                    "The card charged $80.00 of interest on 4 closing dates from Feb 5 to "
                    "May 5, as this app works it out, and no record here shows it. It is "
                    "already in what the card owes. If the statements that show it are "
                    "already imported, their lines wait on Reconcile. If not, import those "
                    "statements: your bank's own figures take the place of these."
                ),
            },
        )

    def test_the_bold_figures_are_those_charged(self, auth_client, card):
        """Feb 5's is charged, so its figure is bold; Mar 5's is to come, so it is not."""
        drawn = _get(auth_client, f"/accounts/{card.id}/card/interest", **_HX)

        assert '<span class="font-mono fw-semibold">$19.94</span>' in drawn
        assert '<span class="font-mono">$13.87</span>' in drawn


class TestWhatTheBankCharged:
    """Its figure takes the app's place, and nothing more is asked of him for it."""

    def test_the_line_is_the_banks_and_no_record_is_missing(
        self, auth_client, seed_user, seed_periods, card,
    ):
        """$20.10 recorded, dated Feb 6 for Feb 5's close: Mar 5 charges $13.87 all the same.

        820.10 x 0.016818166 = 13.792578, and x 0.005574918 = 0.076892: 13.869470.
        """
        charged_under(
            seed_user, seed_periods, card, CardItemKindEnum.INTEREST,
            ("20.10", _FEB_6, _FEB_6),
        )

        assert _section(auth_client, card) == (
            [
                ("Feb 5, 2026", _THE_BANKS, "$20.10"),
                ("Mar 5, 2026", _TO_COME, "$13.87"),
            ],
            {"ahead": _PAID_IN_FULL_AFTER_MAR_5},
        )


class TestWhatTheAppCannotWorkOut:
    """Said, with what to do, for as long as what the card owes leaves it out."""

    @pytest.fixture(name="unpriced")
    def _no_apr(self, seed_user, seed_periods):
        """The module's card with no APR recorded."""
        card = a_visa(seed_user)
        post_charge(seed_user, card, seed_periods[0], "800.00", _JAN_3)
        _paying_in_full_from_february(seed_user, card)
        return card

    def test_no_apr_is_recorded(self, auth_client, unpriced):
        """Feb 5 charged and Mar 5 will: neither amount is known, and Feb 5's is asked about."""
        assert _section(auth_client, unpriced) == (
            [
                ("Feb 5, 2026", _NO_APR, "not known"),
                ("Mar 5, 2026", _NO_APR, "not known"),
            ],
            {
                "ahead": _PAID_IN_FULL_AFTER_MAR_5,
                "no-apr": (
                    "The card charged interest on Feb 5, and this app cannot say how much: "
                    "no APR is recorded for it. What the card owes leaves it out, so it is "
                    "too low. Add the APR under Card terms."
                ),
            },
        )

    @pytest.mark.parametrize("frozen_on", [_FEB_11])
    def test_a_balance_typed_since_holds_the_one_gone_by(self, auth_client, unpriced):
        """$800.00 typed Feb 10: Feb 5's is no longer missing, and Mar 5's is asked about."""
        true_up_card(unpriced, "800.00", _FEB_10)

        rows, sentences = _section(auth_client, unpriced)

        assert rows == [("Mar 5, 2026", _NO_APR, "not known")]
        assert sentences["no-apr"] == (
            "The card charges interest on Mar 5, and this app cannot say how much: no APR is "
            "recorded for it. What the card owes from then leaves it out, so it is too low. "
            "Add the APR under Card terms."
        )

    def test_its_link_opens_the_form_the_page_draws(self, auth_client, unpriced):
        """Add the APR opens Card terms' own form, which the card's page holds once."""
        page = _page(auth_client, unpriced)

        (link,) = re.findall(r"<a [^>]*>Add the APR</a>", page)
        assert 'href="#card-terms-edit"' in link
        assert 'data-bs-toggle="collapse"' in link
        assert page.count('id="card-terms-edit"') == 1

    def test_a_statement_from_before_the_books(self, auth_client, seed_user, seed_periods):
        """Opened Jan 10 owing $500.00: Feb 5 rests on December's close, Mar 5 on January's.

        Neither is known to have charged anything, and the card may owe more than it says.
        """
        assert seed_periods
        card = visa_opened_owing(seed_user, "500.00", _JAN_10)
        worked_out_payment(seed_user, card, _STATEMENT, on_due_dates=True)

        assert _section(auth_client, card) == (
            [
                ("Feb 5, 2026", _EARLIER, "not known"),
                ("Mar 5, 2026", _EARLIER, "not known"),
            ],
            {
                "ahead": _PAID_IN_FULL_AFTER_MAR_5,
                "unseen": (
                    "This app cannot work out the interest for Feb 5 and Mar 5: it depends "
                    "on a statement that closed before this card's books opened. If your "
                    "bank charges some, what the card owes here is too low until you import "
                    "the statement that shows it or type the card's balance."
                ),
            },
        )

    @pytest.mark.parametrize("frozen_on", [_MAR_7])
    def test_once_a_balance_is_typed_it_claims_none_only_since(
        self, auth_client, seed_user, seed_periods,
    ):
        """$0.00 typed Mar 6 holds both, whatever they were: none is claimed since Mar 5 alone."""
        assert seed_periods
        card = visa_opened_owing(seed_user, "500.00", _JAN_10)
        worked_out_payment(seed_user, card, _STATEMENT, on_due_dates=True)
        true_up_card(card, "0.00", _MAR_6)

        assert _section(auth_client, card) == ([], {"ahead": (
            "None charged since Mar 5, 2026, and none to come by May 21, 2026: the plan pays "
            "each statement in full by its due date."
        )})


class TestNoSavedPaycheckPastToday:
    """Nothing to come is worked out, and the section says that and never "none"."""

    _NONE_SAVED = (
        "Interest to come is worked out through your last saved paycheck, and none is saved "
        "past today."
    )

    def test_a_schedule_that_has_ended_still_lists_what_was_charged(
        self, auth_client, seed_user,
    ):
        """$800.00 owed from Jan 3 and never paid: Feb 5's $19.94, and nothing said of March."""
        card = at_29_percent(a_visa(seed_user))
        true_up_card(card, "800.00", _JAN_3)

        rows, sentences = _section(auth_client, card)

        assert rows == [("Feb 5, 2026", _THE_APPS, "$19.94")]
        assert sentences["ahead"] == self._NONE_SAVED

    def test_an_owner_with_none_at_all(self, auth_client, seed_user):
        """No paycheck is saved, so no close is worked out: that is all it says."""
        card = at_29_percent(a_visa(seed_user))
        true_up_card(card, "800.00", _JAN_3)
        db.session.query(PayPeriod).filter_by(user_id=seed_user["user"].id).delete()
        db.session.commit()

        assert _section(auth_client, card) == ([], {"ahead": self._NONE_SAVED})


class TestTheSectionOnThePage:
    """The page draws the fragment's own markup, and a card with no terms draws none."""

    def test_the_page_draws_what_a_redraw_does(self, auth_client, card):
        """The fragment is a partial, and the page holds it byte for byte."""
        path = f"/accounts/{card.id}/card/interest"

        fragment = _get(auth_client, path, **_HX)

        assert "<html" not in fragment
        assert fragment.strip() in _page(auth_client, card)
        (link,) = re.findall(r'<a href="([^"]*)">Reconcile</a>', fragment)
        assert auth_client.get(html.unescape(link)).status_code == 200

    def test_a_balance_typed_moves_the_next_charge_in_the_redraw(self, auth_client, card):
        """$700.00 typed Feb 6: Mar 5 charges 21 days of it, not of $819.94.

        700 x 0.016818166 = 11.772716, and x 0.005574918 = 0.065632: 11.838348, $11.84.
        Feb 5's stays the app's own: the figure typed holds it and no record shows it.
        """
        assert _section(auth_client, card)[0][1] == ("Mar 5, 2026", _TO_COME, "$13.87")

        true_up_card(card, "700.00", _FEB_6)

        assert _section(auth_client, card)[0] == [
            ("Feb 5, 2026", _THE_APPS, "$19.94"), ("Mar 5, 2026", _TO_COME, "$11.84"),
        ]

    def test_without_htmx_it_goes_to_the_page(self, auth_client, card):
        """A plain GET of the section is sent to the page it belongs to."""
        response = auth_client.get(f"/accounts/{card.id}/card/interest")

        assert response.status_code == 302
        assert response.headers["Location"].endswith(f"/accounts/{card.id}/card")

    @pytest.mark.usefixtures("seed_periods")
    def test_a_card_with_no_terms_has_no_section(self, auth_client, seed_user):
        """It closes no statement: the page draws no Interest card and the fragment is 404."""
        card = a_visa_with_no_terms(seed_user)
        db.session.commit()

        assert 'id="card-interest"' not in _page(auth_client, card)
        refused = auth_client.get(f"/accounts/{card.id}/card/interest", headers=_HX)
        assert refused.status_code == 404
