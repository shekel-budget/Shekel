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
* a submit naming no effective date is refused and writes nothing;
* the statement's closing day and due day are entered as the two dates one
  statement prints (**ruling#6321**) and stored as the due day and the days
  from the close to it, and each refusal of them is on the page in its own
  words (step#6149);
* a nullable term stated once and blanked next is CLEARED (the "clearable
  from the UI" contract every nullable form field in this app holds);
* a refused payload writes nothing: a card with no row stays dormant, and
  one with a row keeps every stored value;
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
  the band gaining only the statement figures the terms decide;
* the remove door (developer **ruling#2587**): this card's version is
  removed and the other stands; the card's only version is refused in plain
  words, kept, and offered no Remove button on the page, while each of two
  versions is offered one posting to its own row; another owner's card,
  another owner's row named through this card, a checking account and a
  dormant card are each 404, paired with this card's row routing; and two
  tabs each removing one of the card's two versions, raced as two real
  requests, leave one -- the second waits on the owner's write lock, counts
  after the first commits, and is refused in words;
* the edit fragment (step#2331's review, task#2576): each version's Edit
  button fetches the form filled from THAT version and its date, so the
  review's worked example -- January's floor corrected while March's terms
  are in force today -- posted exactly as the fragment's form emits it,
  changes January's floor and nothing else; a request without HTMX is sent
  to the page; another owner's card, another owner's row named through this
  card, a checking account and a dormant card are each 404, paired with
  this card's row serving.
"""

import html
import re
from datetime import date, timedelta
from decimal import Decimal

import pytest

from app.extensions import db
from app.models.credit_card_params import CreditCardParams
from app.utils.dates import display_today
from tests._csrf_tokens import without_csrf_tokens
from tests._request_race import race_two_requests, signed_in_clients
from tests._test_helpers import create_account_of_type, freeze_today

#: A whole valid form, as the browser posts it.  Its statement closed Feb 20 and
#: is due Mar 15: 8 days left of February and 15 of March, 23.
_FORM = {
    "effective_date": "2026-01-01",
    "statement_closes_on": "2026-02-20",
    "payment_due_on": "2026-03-15",
    "min_payment_percent": "2.5",
    "min_payment_floor": "25.00",
    "cashback_rate": "1.5",
    "auto_redeem_threshold": "25.00",
    "credit_limit": "5000.00",
}

#: What :data:`_FORM` stores.
_STORED = {
    "effective_date": date(2026, 1, 1),
    "payment_due_day": 15,
    "days_from_close_to_due": 23,
    "min_payment_percent": Decimal("0.0250"),
    "min_payment_floor": Decimal("25.00"),
    "cashback_rate": Decimal("0.0150"),
    "auto_redeem_threshold": Decimal("25.00"),
    "credit_limit": Decimal("5000.00"),
}


@pytest.fixture(name="on_mar_10")
def _on_mar_10(monkeypatch):
    """Hold every clock at Tue Mar 10 2026, before the paychecks and the sign-in.

    The form shows the latest statement closed by today, so a case asserting
    which one states its day.  Named by ``usefixtures``, which runs it first.
    """
    freeze_today(monkeypatch, date(2026, 3, 10))


def _card(owner, name="Visa"):
    """A Credit Card account of *owner*'s (a ``seed_user``-shaped dict), no terms."""
    account = create_account_of_type(owner, db.session, "Credit Card", name)
    db.session.commit()
    return account


def _terms_of(account):
    """The account's terms versions, earliest first (a list, so a duplicate shows)."""
    db.session.expire_all()
    return db.session.query(CreditCardParams).filter_by(
        account_id=account.id,
    ).order_by(CreditCardParams.effective_date).all()


def _rendered_values(page):
    """Each terms control's rendered ``value``, keyed by its ``name``.

    Read off the control itself (``name=... value=...`` inside one tag), so
    an assertion is tied to the control rather than to a substring anywhere
    on the page.
    """
    return {
        name: value
        for name, value in re.findall(
            r'name="([a-z_]+)"\s+value="([^"]*)"', page,
        )
        if name in _FORM
    }


def _first(pattern, page):
    """The first match of *pattern* on *page* (across lines), or ``None`` with none."""
    match = re.search(pattern, page, re.DOTALL)
    return None if match is None else match.group(0)


def _whole_div(opening, page):
    """The ``div`` that *opening* starts on *page*, through its own closing tag.

    *opening* occurs once on *page*.  The element ends where its ``div`` tags
    balance, so a region is read whole wherever the page's layout puts it.
    """
    assert page.count(opening) == 1, opening
    start = page.index(opening)
    depth = 0
    for tag in re.finditer(r"<div\b|</div>", page[start:]):
        depth += 1 if tag.group(0) == "<div" else -1
        if depth == 0:
            return page[start:start + tag.end()]
    raise AssertionError(f"{opening} is never closed")


def _post(client, account_id, **overrides):
    """POST the form with *overrides* applied (``None`` drops a key)."""
    form = {**_FORM, **overrides}
    form = {k: v for k, v in form.items() if v is not None}
    return client.post(f"/accounts/{account_id}/card/terms", data=form)


class TestTheDoorWritesTheRow:
    """Create on the first submit; correct on the same date, add on a later one."""

    def test_a_whole_form_creates_the_row(self, auth_client, seed_user):
        """The first submit stores every column, as fractions, owned by the account's owner."""
        account = _card(seed_user)
        assert _terms_of(account) == []

        response = _post(auth_client, account.id)

        assert response.status_code == 302
        assert response.headers["Location"].endswith(
            f"/accounts/{account.id}/card",
        )
        rows = _terms_of(account)
        assert len(rows) == 1
        for column, value in _STORED.items():
            assert getattr(rows[0], column) == value, column
        assert rows[0].user_id == seed_user["user"].id

    def test_a_same_date_submit_corrects_that_version(self, auth_client, seed_user):
        """The repeat on the same date changes every column in place: one row, the same id.

        Closed Jan 5 and due Feb 1: 26 days left of January and 1 of February, 27.
        """
        account = _card(seed_user)
        _post(auth_client, account.id)
        first_id = _terms_of(account)[0].id

        response = _post(
            auth_client, account.id,
            statement_closes_on="2026-01-05", payment_due_on="2026-02-01",
            min_payment_percent="1", min_payment_floor="35.00",
            cashback_rate="2", auto_redeem_threshold="50.00",
            credit_limit="12000.00",
        )

        assert response.status_code == 302
        rows = _terms_of(account)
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
        account = _card(seed_user)
        _post(auth_client, account.id)
        first_id = _terms_of(account)[0].id

        response = _post(
            auth_client, account.id, effective_date="2026-03-01",
            statement_closes_on="2026-03-05", payment_due_on="2026-03-30",
            cashback_rate="1",
        )

        assert response.status_code == 302
        rows = _terms_of(account)
        assert [r.effective_date for r in rows] == [
            date(2026, 1, 1), date(2026, 3, 1),
        ]
        assert rows[0].id == first_id
        for column, value in _STORED.items():
            assert getattr(rows[0], column) == value, column
        assert (rows[1].payment_due_day, rows[1].days_from_close_to_due) == (30, 25)
        assert rows[1].cashback_rate == Decimal("0.0100")

    def test_a_blanked_nullable_term_is_cleared(self, auth_client, seed_user):
        """Stated once, blank next: the threshold and the limit go back to NULL."""
        account = _card(seed_user)
        _post(auth_client, account.id)
        assert _terms_of(account)[0].credit_limit == Decimal("5000.00")

        _post(auth_client, account.id, auto_redeem_threshold="", credit_limit="")

        row = _terms_of(account)[0]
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
        account = _card(seed_user)
        _post(auth_client, account.id)
        assert _terms_of(account)[0].cashback_rate == Decimal("0.0150")

        response = _post(auth_client, account.id, cashback_rate="")

        assert response.status_code == 302
        assert _terms_of(account)[0].cashback_rate == Decimal("0.0150")

    def test_a_typed_zero_cashback_is_stored(self, auth_client, seed_user):
        """``0`` typed in the cash-back box is a value: stored as zero (E-12)."""
        account = _card(seed_user)
        _post(auth_client, account.id)

        _post(auth_client, account.id, cashback_rate="0")

        assert _terms_of(account)[0].cashback_rate == Decimal("0")


class TestARefusalWritesNothing:
    """A bad payload leaves the card exactly as it was."""

    def test_a_submit_naming_no_date_is_refused(self, auth_client, seed_user):
        """No effective date, no version: a change of terms must name its day."""
        account = _card(seed_user)

        response = _post(auth_client, account.id, effective_date=None)

        assert response.status_code == 302
        assert _terms_of(account) == []

    def test_a_refused_first_submit_keeps_the_card_dormant(
        self, auth_client, seed_user,
    ):
        """No row is created from a form missing a required term."""
        account = _card(seed_user)

        response = _post(auth_client, account.id, min_payment_percent="")

        assert response.status_code == 302
        assert _terms_of(account) == []

    def test_a_refused_rewrite_keeps_every_stored_value(
        self, auth_client, seed_user,
    ):
        """Two dates that are not one statement's refuse the whole submit; nothing moves."""
        account = _card(seed_user)
        _post(auth_client, account.id)

        response = _post(
            auth_client, account.id,
            statement_closes_on="2026-01-20", min_payment_floor="99.00",
        )

        assert response.status_code == 302
        rows = _terms_of(account)
        assert len(rows) == 1
        for column, value in _STORED.items():
            assert getattr(rows[0], column) == value, column

    def test_the_refusal_is_heard(self, auth_client, seed_user, seed_periods_today):
        """The redirect lands with the validation flash on the page."""
        account = _card(seed_user)

        response = _post(auth_client, account.id, min_payment_percent="101")

        assert response.status_code == 302
        assert "Please correct the highlighted errors" in _page(auth_client, account)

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
    def test_each_refusal_of_the_statement_dates_is_heard_in_its_own_words(
        self, auth_client, seed_user, seed_periods_today, typed, heard,
    ):
        """What each wrong or missing date is answered with, on the page, nothing written.

        Jan 20 to Mar 15 is 11 days left of January, 28 of February and 15 of
        March: 54.
        """
        account = _card(seed_user)

        response = _post(auth_client, account.id, **typed)

        assert response.status_code == 302
        assert _terms_of(account) == []
        assert heard in _page(auth_client, account)


class TestTheGates:
    """404 for not-yours and not-a-card, paired with the route that serves."""

    def test_another_owners_card_is_404_and_untouched(
        self, auth_client, second_user,
    ):
        """The victim's card gains no row and the response names nothing."""
        victim = _card(second_user, name="Other Visa")

        response = _post(auth_client, victim.id)

        assert response.status_code == 404
        assert b"Other Visa" not in response.data
        assert _terms_of(victim) == []

    def test_another_owners_stored_terms_are_untouched(
        self, auth_client, second_user,
    ):
        """A rewrite aimed at the victim's row is refused before it reads the form.

        The victim's row is written directly rather than through a second
        authenticated client, so the case grades the attacker's refusal alone.
        """
        victim = _card(second_user, name="Other Visa")
        db.session.add(CreditCardParams(
            account_id=victim.id, user_id=victim.user_id, **_STORED,
        ))
        db.session.commit()
        before = _terms_of(victim)[0]
        before_values = {c: getattr(before, c) for c in _STORED}

        response = _post(auth_client, victim.id, credit_limit="1.00")

        assert response.status_code == 404
        after = _terms_of(victim)
        assert len(after) == 1
        assert {c: getattr(after[0], c) for c in _STORED} == before_values

    def test_a_checking_account_is_404(self, auth_client, seed_user):
        """The kind gate: a card door reached with a non-card id is refused."""
        checking = seed_user["account"]

        response = _post(auth_client, checking.id)

        assert response.status_code == 404
        assert _terms_of(checking) == []

    def test_a_missing_account_is_404(self, auth_client, seed_user):
        """Not-found and not-yours are one answer."""
        response = _post(auth_client, 999999)
        assert response.status_code == 404

    def test_the_url_routes_for_a_real_card(self, auth_client, seed_user):
        """The pair for every 404 above: the same URL, a real card, serves.

        A 404 from the URL map and a 404 from the gate are indistinguishable
        to the three cases above; this is what tells them apart.
        """
        account = _card(seed_user)
        response = _post(auth_client, account.id)
        assert response.status_code == 302


class TestThePageShowsTheCard:
    """The card's page's Card terms card, in each of its states."""

    def test_a_dormant_card_renders_the_card_blank(
        self, auth_client, seed_user, seed_periods_today,
    ):
        """No row: the card renders, says so, and the form posts to the door."""
        account = _card(seed_user)

        response = auth_client.get(f"/accounts/{account.id}/card")

        assert response.status_code == 200
        assert b"Card terms" in response.data
        assert b"No terms recorded yet" in response.data
        assert f"/accounts/{account.id}/card/terms".encode() in response.data
        # The interest-bearing Parameters card is NOT the one rendered.
        assert b"update_interest_params" not in response.data
        assert b"APY (Annual Percentage Yield)" not in response.data

    @pytest.mark.usefixtures("on_mar_10")
    def test_a_saved_card_renders_its_terms_in_percents(
        self, auth_client, seed_user, seed_periods_today,
    ):
        """After a save the controls carry the stored terms, rates as percents.

        On Mar 10 the latest statement closed is Feb 20's, due Mar 15.
        """
        account = _card(seed_user)
        _post(auth_client, account.id)

        response = auth_client.get(f"/accounts/{account.id}/card")

        assert response.status_code == 200
        assert b"No terms recorded yet" not in response.data
        page = response.data.decode()
        assert _rendered_values(page) == {
            "statement_closes_on": "2026-02-20",
            "payment_due_on": "2026-03-15",
            "min_payment_percent": "2.50",
            "min_payment_floor": "25.00",
            "cashback_rate": "1.50",
            "auto_redeem_threshold": "25.00",
            "credit_limit": "5000.00",
        }

    @pytest.mark.usefixtures("on_mar_10")
    def test_the_form_fills_from_the_terms_in_force_today(
        self, auth_client, seed_user, seed_periods_today,
    ):
        """A change still to come is listed, but today's terms fill the form.

        Two versions around Mar 10: one 30 days back (due the 15th, 23 days),
        one 30 days ahead (due the 30th, 25 days).  The newest is the future
        one, so a form filled from the newest would read Mar 5 and Mar 30; the
        history lists both, newest first, and marks only the one in force today.
        """
        account = _card(seed_user)
        today = display_today()
        past, future = today - timedelta(days=30), today + timedelta(days=30)
        _post(auth_client, account.id, effective_date=past.isoformat())
        _post(
            auth_client, account.id, effective_date=future.isoformat(),
            statement_closes_on="2026-03-05", payment_due_on="2026-03-30",
        )

        response = auth_client.get(f"/accounts/{account.id}/card")

        assert response.status_code == 200
        page = response.data.decode()
        assert _rendered_values(page)["statement_closes_on"] == "2026-02-20"
        assert _rendered_values(page)["payment_due_on"] == "2026-03-15"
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

    def test_a_checking_account_shows_no_card_terms(
        self, auth_client, seed_user, seed_periods_today,
    ):
        """The card is gated by the one card predicate; checking never sees it."""
        checking = seed_user["account"]

        response = auth_client.get(f"/accounts/{checking.id}/details")

        assert response.status_code == 200
        assert b"Card terms" not in response.data
        assert b"/card/terms" not in response.data

    def test_saving_the_terms_moves_no_balance_the_page_shows(
        self, auth_client, seed_user, seed_periods_today,
    ):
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
        account = _card(seed_user)

        dormant = without_csrf_tokens(
            auth_client.get(f"/accounts/{account.id}/card").data.decode(),
        )
        _post(auth_client, account.id)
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
            assert _first(region, dormant) == _first(region, saved), region
        # The Payment card, whole: the row it sits in is laid out by the
        # terms (beside the Card terms on a dormant card, above them beside
        # the purchases on a configured one), the card itself is not.
        payment = '<div class="card" id="card-payment">'
        assert _whole_div(payment, dormant) == _whole_div(payment, saved)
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
        assert _whole_div(terms, dormant) != _whole_div(terms, saved)


def _remove(client, account_id, row_id, **kwargs):
    """POST the Remove of terms version *row_id* on card *account_id*."""
    return client.post(
        f"/accounts/{account_id}/card/terms/{row_id}/delete", **kwargs,
    )


def _add_version(account, effective_date, **overrides):
    """Store a version of :data:`_STORED`'s terms dated *effective_date*, committed.

    Written directly, not through a client, so a case about another owner's
    card grades the attacker's request alone.

    Returns:
        The version's id.
    """
    version = CreditCardParams(
        account_id=account.id, user_id=account.user_id,
        **{**_STORED, "effective_date": effective_date, **overrides},
    )
    db.session.add(version)
    db.session.commit()
    return version.id


def _two_versions(account):
    """Jan 1 (due the 15th) and Mar 1 (due the 30th) on *account*: their ids, in that order."""
    january = _add_version(account, date(2026, 1, 1))
    march = _add_version(
        account, date(2026, 3, 1), payment_due_day=30, days_from_close_to_due=25,
    )
    return january, march


def _page(client, account):
    """The card's own page of *account*, as text with entities decoded."""
    response = client.get(f"/accounts/{account.id}/card")
    assert response.status_code == 200
    return html.unescape(response.data.decode())


#: The refusal of the card's only version, dated Mar 1, 2026, as the page shows it.
_ONLY_MARCH_REFUSED = (
    "The terms from Mar 1, 2026 are this card's only terms, so they were not "
    "removed: a card always keeps one set. To change their date, save the "
    "terms again dated the right day, then remove these."
)


class TestTheRemoveDoor:
    """A version goes; the only one is refused in words; every other request is 404."""

    def test_this_cards_version_is_removed_and_the_other_stands(
        self, auth_client, seed_user, seed_periods_today,
    ):
        """Jan 1 removed: Mar 1 alone remains, unchanged, and the page says so.

        Also the pair for every 404 below: the same URL, this card's own row,
        serves -- so a 404 from the URL map cannot pass for one from the gate.
        """
        account = _card(seed_user)
        january, march = _two_versions(account)

        response = _remove(auth_client, account.id, january)

        assert response.status_code == 302
        assert response.headers["Location"].endswith(
            f"/accounts/{account.id}/card",
        )
        rows = _terms_of(account)
        assert [r.id for r in rows] == [march]
        assert (rows[0].payment_due_day, rows[0].days_from_close_to_due) == (30, 25)
        assert "Card terms removed." in _page(auth_client, account)

    def test_the_only_version_is_refused_in_words_and_kept(
        self, auth_client, seed_user, seed_periods_today,
    ):
        """One version: the redirect lands with the plain-words refusal, not a 404."""
        account = _card(seed_user)
        only = _add_version(account, date(2026, 3, 1))

        response = _remove(auth_client, account.id, only)

        assert response.status_code == 302
        assert [r.id for r in _terms_of(account)] == [only]
        assert _ONLY_MARCH_REFUSED in _page(auth_client, account)

    def test_another_owners_card_is_404_and_its_versions_survive(
        self, auth_client, second_user,
    ):
        """The victim's card URL: refused by the gate, both versions kept, nothing named."""
        victim = _card(second_user, name="Other Visa")
        january, march = _two_versions(victim)

        response = _remove(auth_client, victim.id, january)

        assert response.status_code == 404
        assert b"Other Visa" not in response.data
        assert [r.id for r in _terms_of(victim)] == [january, march]

    def test_another_owners_row_named_through_this_card_is_404(
        self, auth_client, seed_user, second_user,
    ):
        """This card's URL, the victim's row id: not this card's, so 404, and it survives.

        This card holds two versions, so the answer cannot be the
        only-version refusal, and the victim holds two, so a remove scoped by
        the row id alone would have deleted one.
        """
        account = _card(seed_user)
        mine = _two_versions(account)
        victim = _card(second_user, name="Other Visa")
        theirs = _two_versions(victim)

        response = _remove(auth_client, account.id, theirs[0])

        assert response.status_code == 404
        assert [r.id for r in _terms_of(victim)] == list(theirs)
        assert [r.id for r in _terms_of(account)] == list(mine)

    def test_a_checking_account_is_404_and_its_versions_survive(
        self, auth_client, seed_user,
    ):
        """The kind gate: a checking account holding versions is refused, both kept.

        The rows outlive a re-type (the model's docstring), so a checking
        account CAN hold two versions; the remove would find this one among
        them, and only the kind gate stands between the request and it.
        """
        checking = seed_user["account"]
        january, march = _two_versions(checking)

        response = _remove(auth_client, checking.id, january)

        assert response.status_code == 404
        assert [r.id for r in _terms_of(checking)] == [january, march]

    def test_a_dormant_card_is_404(self, auth_client, seed_user):
        """No version: every row is missing for it, another card's real row included."""
        dormant = _card(seed_user)
        other = _card(seed_user, name="Other")
        january, _march = _two_versions(other)

        response = _remove(auth_client, dormant.id, january)

        assert response.status_code == 404
        assert _terms_of(dormant) == []
        assert len(_terms_of(other)) == 2


class TestThePageOffersRemove:
    """A Remove per version while the card holds two or more; none for the only one."""

    def test_each_of_two_versions_has_a_remove_posting_to_its_row(
        self, auth_client, seed_user, seed_periods_today,
    ):
        """Newest first, each history item's Remove posts to its own row's URL."""
        account = _card(seed_user)
        january, march = _two_versions(account)

        page = _page(auth_client, account)

        history = page.split('id="card-terms-history"', 1)[1].split("</ul>", 1)[0]
        items = history.split("<li")[1:]
        assert len(items) == 2
        assert re.findall(r"/card/terms/(\d+)/delete", items[0]) == [str(march)]
        assert re.findall(r"/card/terms/(\d+)/delete", items[1]) == [str(january)]
        assert "Remove the terms effective Mar 1, 2026" in items[0]
        assert "Remove the terms effective Jan 1, 2026" in items[1]

    def test_the_only_version_has_no_remove(
        self, auth_client, seed_user, seed_periods_today,
    ):
        """One version: listed, and offered no Remove anywhere on the page."""
        account = _card(seed_user)
        _add_version(account, date(2026, 1, 1))

        page = _page(auth_client, account)

        assert 'id="card-terms-history"' in page
        assert re.findall(r"/card/terms/\d+/delete", page) == []
        assert "Remove the terms effective" not in page


class TestTwoTabsRemovingBothVersions:
    """Two tabs each remove one of two versions at once: one goes, the other is refused."""

    def test_the_second_waits_counts_one_and_is_refused(
        self, app, seed_user, seed_periods_today,
    ):
        """Raced as two real requests: the card keeps March, and the second tab hears why.

        The first tab's Remove of January is held at its commit, still holding
        the owner's write lock; the second tab's Remove of March is seen
        waiting on that lock, so it reads the versions only after January's
        removal commits, counts one, and is refused.  Without the lock the
        second would count two, delete March beside the first's delete of
        January, and leave the card with no terms -- and ``waited`` is what
        fails first, since the second would not wait.
        """
        with app.app_context():
            account = _card(seed_user)
            january, march = _two_versions(account)
            # Read here: each request runs on a thread with no app context, where
            # an expired instance cannot refresh itself.
            account_id, owner_id = account.id, seed_user["user"].id
            one, two = signed_in_clients(app)

            first, second = race_two_requests(
                app, owner_id,
                lambda: _remove(one, account_id, january),
                lambda: _remove(two, account_id, march),
            )

            assert second.waited
            assert first.response.status_code == 302
            assert second.response.status_code == 302
            assert [r.id for r in _terms_of(account)] == [march]
            assert "Card terms removed." in _page(one, account)
            assert _ONLY_MARCH_REFUSED in _page(two, account)


def _edit(client, account_id, row_id, htmx=True):
    """GET the Edit fragment of terms version *row_id* on card *account_id*."""
    headers = {"HX-Request": "true"} if htmx else {}
    return client.get(
        f"/accounts/{account_id}/card/terms/{row_id}/edit", headers=headers,
    )


def _emitted_form(fragment):
    """Every control the fragment's one form submits: name to value.

    Read off each ``<input>`` tag of the form, its ``value`` decoded and an
    absent one read as empty, so a POST built from this is the browser's
    submit and not a hand-picked payload.
    """
    form = fragment.split("<form", 1)[1].split("</form>", 1)[0]
    controls = {}
    for tag in re.findall(r"<input\b[^>]*>", form):
        name = re.search(r'name="([^"]+)"', tag)
        value = re.search(r'value="([^"]*)"', tag)
        controls[name.group(1)] = html.unescape(value.group(1)) if value else ""
    return controls


class TestTheEditFragment:
    """Each version's Edit fills the form from that version; every other request is 404."""

    def test_it_fills_the_form_from_that_version_and_its_date(
        self, auth_client, seed_user,
    ):
        """January's Edit: January's seven terms and its date, and the form says so.

        The two dates are the last statement January's terms closed before
        March's took over: Feb 20, due Mar 15.
        Also the pair for every 404 below: the same URL, this card's own row,
        serves -- so a 404 from the URL map cannot pass for one from the gate.
        """
        account = _card(seed_user)
        january, _march = _two_versions(account)

        response = _edit(auth_client, account.id, january)

        assert response.status_code == 200
        fragment = html.unescape(response.data.decode())
        assert _rendered_values(fragment) == {
            "effective_date": "2026-01-01",
            "statement_closes_on": "2026-02-20",
            "payment_due_on": "2026-03-15",
            "min_payment_percent": "2.50",
            "min_payment_floor": "25.00",
            "cashback_rate": "1.50",
            "auto_redeem_threshold": "25.00",
            "credit_limit": "5000.00",
        }
        assert "Editing the terms from Jan 1, 2026." in fragment
        assert 'id="card-terms-form"' in fragment

    @pytest.mark.usefixtures("on_mar_10")
    def test_a_correction_posted_from_it_changes_only_what_the_owner_changed(
        self, auth_client, seed_user, seed_periods_today,
    ):
        """The review's example: January's floor to $30.00, March in force today.

        Jan 1 (due the 15th, 23 days, 2.5% / $25.00, 1.5% back) and Mar 1 (due
        the 30th, 25 days, 1.0% back); today's terms, which fill the page's
        form, are March's: closed Mar 5, due Mar 30.  The fragment's form,
        posted as it renders with only the floor retyped, writes January with a
        $30.00 floor and every other term its own: still due the 15th, 23 days,
        and paying 1.5%, so a $600.00 Feb 10 purchase keeps $9.00 back (600 x
        0.015), where March's 1.0% would have made it $6.00.
        """
        account = _card(seed_user)
        january = _add_version(account, date(2026, 1, 1))
        march = _add_version(
            account, date(2026, 3, 1), payment_due_day=30,
            days_from_close_to_due=25, cashback_rate=Decimal("0.0100"),
        )
        # The page's own form starts from March's terms today, which is the
        # state a correction from it would have written over January.
        assert _rendered_values(_page(auth_client, account))[
            "payment_due_on"] == "2026-03-30"
        form = _emitted_form(
            html.unescape(_edit(auth_client, account.id, january).data.decode()),
        )
        assert set(form) == {"csrf_token", *_FORM}

        response = auth_client.post(
            f"/accounts/{account.id}/card/terms",
            data={**form, "min_payment_floor": "30.00"},
        )

        assert response.status_code == 302
        first, second = _terms_of(account)
        assert first.id == january
        assert {column: getattr(first, column) for column in _STORED} == {
            **_STORED, "min_payment_floor": Decimal("30.00"),
        }
        assert second.id == march
        assert (second.payment_due_day, second.days_from_close_to_due,
                second.cashback_rate, second.min_payment_floor) == (
            30, 25, Decimal("0.0100"), Decimal("25.00"))

    def test_without_htmx_it_sends_the_owner_to_the_page(
        self, auth_client, seed_user,
    ):
        """A plain GET is a fragment fetched outside its page: redirected there."""
        account = _card(seed_user)
        january, _march = _two_versions(account)

        response = _edit(auth_client, account.id, january, htmx=False)

        assert response.status_code == 302
        assert response.headers["Location"].endswith(
            f"/accounts/{account.id}/card",
        )

    def test_another_owners_card_is_404(self, auth_client, second_user):
        """The victim's card URL: refused by the gate, its terms not shown."""
        victim = _card(second_user, name="Other Visa")
        january, _march = _two_versions(victim)

        response = _edit(auth_client, victim.id, january)

        assert response.status_code == 404
        assert b"Other Visa" not in response.data
        assert b"Editing the terms" not in response.data

    def test_another_owners_row_named_through_this_card_is_404(
        self, auth_client, seed_user, second_user,
    ):
        """This card's URL, the victim's row id: not this card's, so 404."""
        account = _card(seed_user)
        _two_versions(account)
        victim = _card(second_user, name="Other Visa")
        theirs = _two_versions(victim)

        response = _edit(auth_client, account.id, theirs[0])

        assert response.status_code == 404
        assert b"Editing the terms" not in response.data

    def test_a_checking_account_is_404(self, auth_client, seed_user):
        """The kind gate: a checking account's surviving version is not offered."""
        checking = seed_user["account"]
        january, _march = _two_versions(checking)

        response = _edit(auth_client, checking.id, january)

        assert response.status_code == 404

    def test_a_dormant_card_is_404(self, auth_client, seed_user):
        """No version: every row is missing for it, another card's real row included."""
        dormant = _card(seed_user)
        other = _card(seed_user, name="Other")
        january, _march = _two_versions(other)

        response = _edit(auth_client, dormant.id, january)

        assert response.status_code == 404


class TestThePageOffersEdit:
    """An Edit per version, fetching its own row's fragment into the form."""

    def test_each_version_has_an_edit_fetching_its_row(
        self, auth_client, seed_user, seed_periods_today,
    ):
        """Newest first, each history item's Edit fetches its own row into ``#card-terms-form``."""
        account = _card(seed_user)
        january, march = _two_versions(account)

        page = _page(auth_client, account)

        history = page.split('id="card-terms-history"', 1)[1].split("</ul>", 1)[0]
        items = history.split("<li")[1:]
        assert re.findall(r"/card/terms/(\d+)/edit", items[0]) == [str(march)]
        assert re.findall(r"/card/terms/(\d+)/edit", items[1]) == [str(january)]
        assert 'hx-target="#card-terms-form"' in items[0]
        assert "Edit the terms effective Mar 1, 2026" in items[0]
        assert page.count('id="card-terms-form"') == 1
        assert "Filled in with the terms in effect today." in page

    def test_the_only_version_has_an_edit(
        self, auth_client, seed_user, seed_periods_today,
    ):
        """One version: no Remove, but an Edit, the way to correct its terms."""
        account = _card(seed_user)
        only = _add_version(account, date(2026, 1, 1))

        page = _page(auth_client, account)

        assert re.findall(r"/card/terms/(\d+)/edit", page) == [str(only)]
