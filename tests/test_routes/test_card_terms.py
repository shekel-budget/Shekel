"""
Shekel Budget App -- the card's terms door and its card (plan step credit_card:CC-2)

``POST /accounts/<id>/card/terms`` (developer ruling **R-CC24**: one door,
one schema) and the "Card terms" card a card's own page shows (**R-CC25**,
which put it on the cash detail page until step#1035).  Since step#2331
(developer **ruling#2333**) the terms are a dated series: each submit states a
whole version from the date it names.  What is pinned:

* the door CREATES a version from a whole form, storing fractions and the
  ACCOUNT's owner; a second submit on the SAME date corrects that version
  (same id, one row) -- the second time, because a producer right on the
  first write can be wrong on the repeat -- and one on a LATER date adds a
  version and leaves the first as it was (the done-when of step#2331 at the
  door: a change of terms leaves the terms before it standing);
* the statement's closing day and due day are entered as the two dates one
  statement prints (**ruling#6321**) and stored as the due day and the days
  from the close to it, and each refusal of them is on the page in its own
  words (step#6149);
* a nullable term stated once and blanked next is CLEARED (the "clearable
  from the UI" contract every nullable form field in this app holds);
* a refused payload writes nothing: a card with no row stays dormant, and
  one with a row keeps every stored value (what the page then holds is
  ``test_a_refused_card_terms_save.py``'s);
* the door is ownership-gated (404 for another owner's card) and kind-gated
  (404 for a checking account), and both are paired with the case that the
  URL routes for a real card, so a 404 from the map cannot pass for a 404
  from the gate;
* the page renders the card blank for a dormant card, filled (in percents)
  after a save from the version in force on the page's day -- not the newest,
  when the newest is a change still to come -- and not at all for a non-card;
  the terms history lists every version newest first and marks the one in
  force; and saving terms moves NO balance the page shows -- dormancy and its
  end are one render apart, and the hero, the Payment card, the reconcile
  panel, the difference card and the history are byte-identical across them,
  the band gaining only the statement figures the terms decide.

A card's first save is ``test_card_terms_first_save.py``'s, and its versions'
Remove and Edit ``test_card_terms_versions.py``'s.
"""

import html
from datetime import date, timedelta
from decimal import Decimal

import pytest

from app.extensions import db
from app.models.credit_card_params import CreditCardParams
from app.utils.dates import display_today
from tests._csrf_tokens import without_csrf_tokens
from tests._empty import EMPTY_LIST
from tests._test_helpers import freeze_today
from tests.test_routes._card_terms_page import (
    TERMS_STORED,
    a_card,
    first_match,
    post_terms,
    rendered_values,
    terms_form,
    terms_of,
    whole_div,
)


@pytest.fixture(name="on_mar_10")
def _on_mar_10(monkeypatch):
    """Hold every clock at Tue Mar 10 2026, before the paychecks and the sign-in.

    The form shows the latest statement closed by today, so a case asserting
    which one states its day.  Named by ``usefixtures``, which runs it first.
    """
    freeze_today(monkeypatch, date(2026, 3, 10))


class TestTheDoorWritesTheRow:
    """Create on the first submit; correct on the same date, add on a later one."""

    def test_a_whole_form_creates_the_row(self, auth_client, seed_user):
        """The first submit stores every column, as fractions, owned by the account's owner."""
        account = a_card(seed_user)
        assert terms_of(account) == EMPTY_LIST

        response = post_terms(auth_client, account.id)

        assert response.status_code == 302
        assert response.headers["Location"].endswith(
            f"/accounts/{account.id}/card",
        )
        rows = terms_of(account)
        assert len(rows) == 1
        for column, value in TERMS_STORED.items():
            assert getattr(rows[0], column) == value, column
        assert rows[0].user_id == seed_user["user"].id

    def test_a_same_date_submit_corrects_that_version(self, auth_client, seed_user):
        """The repeat on the same date changes every column in place: one row, the same id.

        Closed Jan 5 and due Feb 1: 26 days left of January and 1 of February, 27.
        """
        account = a_card(seed_user)
        post_terms(auth_client, account.id)
        first_id = terms_of(account)[0].id

        response = post_terms(
            auth_client, account.id,
            statement_closes_on="2026-01-05", payment_due_on="2026-02-01",
            min_payment_percent="1", min_payment_floor="35.00",
            cashback_rate="2", auto_redeem_threshold="50.00",
            credit_limit="12000.00",
        )

        assert response.status_code == 302
        rows = terms_of(account)
        assert len(rows) == 1
        row = rows[0]
        assert row.id == first_id
        assert row.payment_due_day == 1
        assert row.days_from_close_to_due == 27
        assert row.min_payment_percent == Decimal("0.0100")
        assert row.min_payment_floor == Decimal("35.00")
        assert row.cashback_rate == Decimal("0.0200")
        assert row.auto_redeem_threshold == Decimal("50.00")
        assert row.credit_limit == Decimal("12000.00")

    def test_a_later_date_adds_a_version_and_the_first_stands(
        self, auth_client, seed_user,
    ):
        """Mar 1's change is a second version; January's terms are untouched.

        ruling#2333's example at the door: the statement closing Mar 5 is due
        Mar 30, 25 days, and cash back is 1.0% from Mar 1, and the version every
        statement before Mar 1 reads keeps its 15th, 23 days and 1.5%.
        """
        account = a_card(seed_user)
        post_terms(auth_client, account.id)
        first_id = terms_of(account)[0].id

        response = post_terms(
            auth_client, account.id, effective_date="2026-03-01",
            statement_closes_on="2026-03-05", payment_due_on="2026-03-30",
            cashback_rate="1",
        )

        assert response.status_code == 302
        rows = terms_of(account)
        assert [r.effective_date for r in rows] == [
            date(2026, 1, 1), date(2026, 3, 1),
        ]
        assert rows[0].id == first_id
        for column, value in TERMS_STORED.items():
            assert getattr(rows[0], column) == value, column
        assert (rows[1].payment_due_day, rows[1].days_from_close_to_due) == (30, 25)
        assert rows[1].cashback_rate == Decimal("0.0100")

    def test_a_blanked_nullable_term_is_cleared(self, auth_client, seed_user):
        """Stated once, blank next: the threshold and the limit go back to NULL."""
        account = a_card(seed_user)
        post_terms(auth_client, account.id)
        assert terms_of(account)[0].credit_limit == Decimal("5000.00")

        post_terms(auth_client, account.id, auto_redeem_threshold="", credit_limit="")

        row = terms_of(account)[0]
        assert row.auto_redeem_threshold is None
        assert row.credit_limit is None

    def test_a_blank_cashback_is_refused_and_the_stated_rate_stands(
        self, auth_client, seed_user,
    ):
        """A submit carrying no cash-back value rewrites nothing (R-CC24: five required).

        The form pre-fills the control with ``0.00`` and marks it required, so
        a browser never posts it empty; a POST that does is crafted or
        truncated, and the stated rate is not silently zeroed by it.
        """
        account = a_card(seed_user)
        post_terms(auth_client, account.id)
        assert terms_of(account)[0].cashback_rate == Decimal("0.0150")

        response = post_terms(auth_client, account.id, cashback_rate="")

        assert response.status_code == 422
        assert terms_of(account)[0].cashback_rate == Decimal("0.0150")

    def test_a_typed_zero_cashback_is_stored(self, auth_client, seed_user):
        """``0`` typed in the cash-back box is a value: stored as zero (E-12)."""
        account = a_card(seed_user)
        post_terms(auth_client, account.id)

        post_terms(auth_client, account.id, cashback_rate="0")

        assert terms_of(account)[0].cashback_rate == Decimal("0")


class TestARefusalWritesNothing:
    """A bad payload leaves the card exactly as it was."""

    def test_a_change_of_terms_naming_no_date_is_refused(self, auth_client, seed_user):
        """A card with terms from Jan 1: a change must name its day, and nothing moves."""
        account = a_card(seed_user)
        post_terms(auth_client, account.id)

        response = post_terms(
            auth_client, account.id, effective_date="", min_payment_floor="99.00",
        )

        assert response.status_code == 422
        rows = terms_of(account)
        assert len(rows) == 1
        for column, value in TERMS_STORED.items():
            assert getattr(rows[0], column) == value, column

    def test_a_refused_first_submit_keeps_the_card_dormant(
        self, auth_client, seed_user,
    ):
        """No row is created from a form missing a required term."""
        account = a_card(seed_user)

        response = post_terms(auth_client, account.id, min_payment_percent="")

        assert response.status_code == 422
        assert terms_of(account) == EMPTY_LIST

    def test_a_refused_rewrite_keeps_every_stored_value(
        self, auth_client, seed_user,
    ):
        """Two dates that are not one statement's refuse the whole submit; nothing moves."""
        account = a_card(seed_user)
        post_terms(auth_client, account.id)

        response = post_terms(
            auth_client, account.id,
            statement_closes_on="2026-01-20", min_payment_floor="99.00",
        )

        assert response.status_code == 422
        rows = terms_of(account)
        assert len(rows) == 1
        for column, value in TERMS_STORED.items():
            assert getattr(rows[0], column) == value, column

    @pytest.mark.usefixtures("seed_periods_today")
    def test_the_refusal_is_heard(self, auth_client, seed_user):
        """The page answers the save, its form saying that something on it is wrong."""
        account = a_card(seed_user)

        response = post_terms(auth_client, account.id, min_payment_percent="101")

        assert response.status_code == 422
        assert "Please correct the highlighted errors" in terms_form(response.text)

    @pytest.mark.parametrize(
        ("typed", "heard"),
        [
            (
                {"statement_closes_on": ""},
                "Enter the last day of the billing cycle from your latest card statement.",
            ),
            (
                {"payment_due_on": ""},
                "Enter the payment due date from your latest card statement.",
            ),
            (
                {"statement_closes_on": "2026-01-20"},
                "The last day of the billing cycle, Jan 20, 2026, is 54 days before the "
                "payment due date, Mar 15, 2026, and it can be at most 28. If your "
                "statement shows \"Nov 13 - Dec 13\", copy the second date, not the "
                "first, and check the year on both dates.",
            ),
            (
                {"statement_closes_on": "2026-03-20"},
                "The last day of the billing cycle, Mar 20, 2026, has to be before the "
                "payment due date, Mar 15, 2026. If your statement shows \"Nov 13 - "
                "Dec 13\", copy the second date, not the next closing date, and check "
                "the year on both dates.",
            ),
            (
                {"statement_closes_on": "2026-02-05", "payment_due_on": "2026-02-28"},
                "Feb 28, 2026 is the last day of its month, so it doesn't show whether "
                "your payments are due on day 28 or on the last day of every month. Copy "
                "both dates from the statement before or after this one instead.",
            ),
        ],
        ids=["no closing date", "no due date", "the first date", "the next close",
             "a due date in doubt"],
    )
    @pytest.mark.usefixtures("seed_periods_today")
    def test_each_refusal_of_the_statement_dates_is_heard_in_its_own_words(
        self, auth_client, seed_user, typed, heard,
    ):
        """What each wrong or missing date is answered with, on the page, nothing written.

        Jan 20 to Mar 15 is 11 days left of January, 28 of February and 15 of
        March: 54.
        """
        account = a_card(seed_user)

        response = post_terms(auth_client, account.id, **typed)

        assert response.status_code == 422
        assert terms_of(account) == EMPTY_LIST
        assert heard in html.unescape(terms_form(response.text))


class TestTheGates:
    """404 for not-yours and not-a-card, paired with the route that serves."""

    def test_another_owners_card_is_404_and_untouched(
        self, auth_client, second_user,
    ):
        """The victim's card gains no row and the response names nothing."""
        victim = a_card(second_user, name="Other Visa")

        response = post_terms(auth_client, victim.id)

        assert response.status_code == 404
        assert b"Other Visa" not in response.data
        assert terms_of(victim) == EMPTY_LIST

    def test_another_owners_stored_terms_are_untouched(
        self, auth_client, second_user,
    ):
        """A rewrite aimed at the victim's row is refused before it reads the form.

        The victim's row is written directly rather than through a second
        authenticated client, so the case grades the attacker's refusal alone.
        """
        victim = a_card(second_user, name="Other Visa")
        db.session.add(CreditCardParams(
            account_id=victim.id, user_id=victim.user_id, **TERMS_STORED,
        ))
        db.session.commit()
        before = terms_of(victim)[0]
        before_values = {c: getattr(before, c) for c in TERMS_STORED}

        response = post_terms(auth_client, victim.id, credit_limit="1.00")

        assert response.status_code == 404
        after = terms_of(victim)
        assert len(after) == 1
        assert {c: getattr(after[0], c) for c in TERMS_STORED} == before_values

    def test_a_checking_account_is_404(self, auth_client, seed_user):
        """The kind gate: a card door reached with a non-card id is refused."""
        checking = seed_user["account"]

        response = post_terms(auth_client, checking.id)

        assert response.status_code == 404
        assert terms_of(checking) == EMPTY_LIST

    def test_a_missing_account_is_404(self, auth_client):
        """Not-found and not-yours are one answer."""
        response = post_terms(auth_client, 999999)
        assert response.status_code == 404

    def test_the_url_routes_for_a_real_card(self, auth_client, seed_user):
        """The pair for every 404 above: the same URL, a real card, serves.

        A 404 from the URL map and a 404 from the gate are indistinguishable
        to the three cases above; this is what tells them apart.
        """
        account = a_card(seed_user)
        response = post_terms(auth_client, account.id)
        assert response.status_code == 302


class TestThePageShowsTheCard:
    """The card's page's Card terms card, in each of its states."""

    @pytest.mark.usefixtures("seed_periods_today")
    def test_a_dormant_card_renders_the_card_blank(self, auth_client, seed_user):
        """No row: the card renders, says so, and the form posts to the door."""
        account = a_card(seed_user)

        response = auth_client.get(f"/accounts/{account.id}/card")

        assert response.status_code == 200
        assert b"Card terms" in response.data
        assert b"No terms recorded yet" in response.data
        assert f"/accounts/{account.id}/card/terms".encode() in response.data
        # The interest-bearing Parameters card is NOT the one rendered.
        assert b"update_interest_params" not in response.data
        assert b"APY (Annual Percentage Yield)" not in response.data

    @pytest.mark.usefixtures("on_mar_10", "seed_periods_today")
    def test_a_saved_card_renders_its_terms_in_percents(self, auth_client, seed_user):
        """After a save the controls carry the stored terms, rates as percents.

        On Mar 10 the latest statement closed is Feb 20's, due Mar 15.
        """
        account = a_card(seed_user)
        post_terms(auth_client, account.id)

        response = auth_client.get(f"/accounts/{account.id}/card")

        assert response.status_code == 200
        assert b"No terms recorded yet" not in response.data
        page = response.data.decode()
        assert rendered_values(page) == {
            "statement_closes_on": "2026-02-20",
            "payment_due_on": "2026-03-15",
            "min_payment_percent": "2.50",
            "min_payment_floor": "25.00",
            "cashback_rate": "1.50",
            "auto_redeem_threshold": "25.00",
            "credit_limit": "5000.00",
        }

    @pytest.mark.usefixtures("on_mar_10", "seed_periods_today")
    def test_the_form_fills_from_the_terms_in_force_today(self, auth_client, seed_user):
        """A change still to come is listed, but today's terms fill the form.

        Two versions around Mar 10: one 30 days back (due the 15th, 23 days),
        one 30 days ahead (due the 30th, 25 days).  The newest is the future
        one, so a form filled from the newest would read Mar 5 and Mar 30; the
        history lists both, newest first, and marks only the one in force today.
        """
        account = a_card(seed_user)
        today = display_today()
        past, future = today - timedelta(days=30), today + timedelta(days=30)
        post_terms(auth_client, account.id, effective_date=past.isoformat())
        post_terms(
            auth_client, account.id, effective_date=future.isoformat(),
            statement_closes_on="2026-03-05", payment_due_on="2026-03-30",
        )

        response = auth_client.get(f"/accounts/{account.id}/card")

        assert response.status_code == 200
        page = response.data.decode()
        assert rendered_values(page)["statement_closes_on"] == "2026-02-20"
        assert rendered_values(page)["payment_due_on"] == "2026-03-15"
        history = page.split('id="card-terms-history"', 1)[1].split("</ul>", 1)[0]
        items = history.split("<li")[1:]
        assert len(items) == 2
        assert future.strftime("%b %-d, %Y") in items[0]
        assert "Payment due on the 30th, statement closes 25 days before" in items[0]
        assert "In effect today" not in items[0]
        assert past.strftime("%b %-d, %Y") in items[1]
        assert "Payment due on the 15th, statement closes 23 days before" in items[1]
        assert "minimum 2.50%, at least $25.00" in items[1]
        assert "cash back 1.50%" in items[1]
        assert "auto-redeem at $25.00" in items[1]
        assert "limit $5,000.00" in items[1]
        assert "In effect today" in items[1]

    @pytest.mark.usefixtures("seed_periods_today")
    def test_a_checking_account_shows_no_card_terms(self, auth_client, seed_user):
        """The card is gated by the one card predicate; checking never sees it."""
        checking = seed_user["account"]

        response = auth_client.get(f"/accounts/{checking.id}/details")

        assert response.status_code == 200
        assert b"Card terms" not in response.data
        assert b"/card/terms" not in response.data

    @pytest.mark.usefixtures("seed_periods_today")
    def test_saving_the_terms_moves_no_balance_the_page_shows(self, auth_client, seed_user):
        """Dormancy pinned: a terms row moves no balance on the card's page.

        Rendered twice -- before and after a save -- the page is byte-identical
        (CSRF tokens blanked) but in four places, each the terms': the Card
        terms card, which the save fills; the Cash back card, which a card with
        no terms derives none for (step#1038, task#5576); the band's statement figures
        (ruling#5543, step#1035): a dormant card has no statement, so its band
        says where the terms are saved, and a configured one draws its latest
        statement's chips and day path; and this cycle's purchases, which a
        dormant card has no cycle for, so the row they sit in holds the Card
        terms and the Payment card instead (card/dashboard.html).  So the row
        moves no figure in the header and warnings, the hero, its caption and
        payment line, the Payment card, the reconcile panel, the difference
        card or the history.  What this does NOT grade is the page BEFORE CC-2
        against the page after it; that is the full suite's.
        """
        account = a_card(seed_user)

        dormant = without_csrf_tokens(
            auth_client.get(f"/accounts/{account.id}/card").data.decode(),
        )
        post_terms(auth_client, account.id)
        # The save's flash is consumed by this render, so the pair compared
        # below differs by the terms row alone.
        auth_client.get(f"/accounts/{account.id}/card")
        saved = without_csrf_tokens(
            auth_client.get(f"/accounts/{account.id}/card").data.decode(),
        )

        # The header and the warnings, everything above the band.
        band = 'id="card-band-region"'
        assert dormant.split(band)[0] == saved.split(band)[0]
        # The band's hero, its caption and its payment line.
        for region in (
            r'<div id="card-balance-hero".*?</div>',
            r'<div class="nw-hero__cap">.*?</div>',
            r'<div class="cardp-pays".*?</div>',
        ):
            assert first_match(region, dormant) == first_match(region, saved), region
        # The Payment card, whole: the row it sits in is laid out by the
        # terms (beside the Card terms on a dormant card, above them beside
        # the purchases on a configured one), the card itself is not.
        payment = '<div class="card" id="card-payment">'
        assert whole_div(payment, dormant) == whole_div(payment, saved)
        # Outstanding purchases and everything below it: the difference, the
        # history and the scripts.
        reconcile = '<i class="bi bi-list-check" aria-hidden="true"></i> Outstanding purchases'
        assert dormant.count(reconcile) == 1
        assert saved.count(reconcile) == 1
        assert dormant.split(reconcile)[1] == saved.split(reconcile)[1]
        # The band's statement figures are the terms' (ruling#5543).
        assert 'id="card-no-statement"' in dormant
        assert 'id="card-chip-statement"' not in dormant
        assert 'id="card-no-statement"' not in saved
        assert 'id="card-chip-statement"' in saved
        # So is this cycle's purchases: a dormant card has no cycle.
        assert 'id="card-purchases-region"' not in dormant
        assert 'id="card-purchases-region"' in saved
        # And the Cash back card: a dormant card derives none.
        cash_back = '<div class="card" id="card-rewards">'
        assert cash_back not in dormant
        assert saved.count(cash_back) == 1
        # The Card terms card DOES differ, or the comparison graded nothing.
        terms = '<div class="card" id="card-terms">'
        assert whole_div(terms, dormant) != whole_div(terms, saved)
