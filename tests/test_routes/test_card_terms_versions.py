"""
Shekel Budget App -- a card's terms versions on its page: Remove and Edit

Each version the Terms history lists (step#2331, **ruling#2333**) can be
corrected, and removed while it is not the only one.  What is pinned:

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
from datetime import date
from decimal import Decimal

import pytest

from app.extensions import db
from app.models.credit_card_params import CreditCardParams
from tests._empty import EMPTY_LIST
from tests._request_race import race_two_requests, signed_in_clients
from tests._test_helpers import freeze_today
from tests.test_routes._card_terms_page import (
    TERMS_FORM,
    TERMS_STORED,
    a_card,
    card_page,
    emitted_form,
    rendered_values,
    terms_of,
)


@pytest.fixture(name="on_mar_10")
def _on_mar_10(monkeypatch):
    """Hold every clock at Tue Mar 10 2026, before the paychecks and the sign-in.

    The form shows the latest statement closed by today, so a case asserting
    which one states its day.  Named by ``usefixtures``, which runs it first.
    """
    freeze_today(monkeypatch, date(2026, 3, 10))


def _remove(client, account_id, row_id, **kwargs):
    """POST the Remove of terms version *row_id* on card *account_id*."""
    return client.post(
        f"/accounts/{account_id}/card/terms/{row_id}/delete", **kwargs,
    )


def _add_version(account, effective_date, **overrides):
    """Store a version of :data:`TERMS_STORED`'s terms dated *effective_date*, committed.

    Written directly, not through a client, so a case about another owner's
    card grades the attacker's request alone.

    Returns:
        The version's id.
    """
    version = CreditCardParams(
        account_id=account.id, user_id=account.user_id,
        **{**TERMS_STORED, "effective_date": effective_date, **overrides},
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


#: The refusal of the card's only version, dated Mar 1, 2026, as the page shows it.
_ONLY_MARCH_REFUSED = (
    "The terms from Mar 1, 2026 are this card's only terms, so they were not "
    "removed: a card always keeps one set. To change their date, save the "
    "terms again dated the right day, then remove these."
)


class TestTheRemoveDoor:
    """A version goes; the only one is refused in words; every other request is 404."""

    @pytest.mark.usefixtures("seed_periods_today")
    def test_this_cards_version_is_removed_and_the_other_stands(self, auth_client, seed_user):
        """Jan 1 removed: Mar 1 alone remains, unchanged, and the page says so.

        Also the pair for every 404 below: the same URL, this card's own row,
        serves -- so a 404 from the URL map cannot pass for one from the gate.
        """
        account = a_card(seed_user)
        january, march = _two_versions(account)

        response = _remove(auth_client, account.id, january)

        assert response.status_code == 302
        assert response.headers["Location"].endswith(
            f"/accounts/{account.id}/card",
        )
        rows = terms_of(account)
        assert [r.id for r in rows] == [march]
        assert (rows[0].payment_due_day, rows[0].days_from_close_to_due) == (30, 25)
        assert "Card terms removed." in card_page(auth_client, account)

    @pytest.mark.usefixtures("seed_periods_today")
    def test_the_only_version_is_refused_in_words_and_kept(self, auth_client, seed_user):
        """One version: the redirect lands with the plain-words refusal, not a 404."""
        account = a_card(seed_user)
        only = _add_version(account, date(2026, 3, 1))

        response = _remove(auth_client, account.id, only)

        assert response.status_code == 302
        assert [r.id for r in terms_of(account)] == [only]
        assert _ONLY_MARCH_REFUSED in card_page(auth_client, account)

    def test_another_owners_card_is_404_and_its_versions_survive(
        self, auth_client, second_user,
    ):
        """The victim's card URL: refused by the gate, both versions kept, nothing named."""
        victim = a_card(second_user, name="Other Visa")
        january, march = _two_versions(victim)

        response = _remove(auth_client, victim.id, january)

        assert response.status_code == 404
        assert b"Other Visa" not in response.data
        assert [r.id for r in terms_of(victim)] == [january, march]

    def test_another_owners_row_named_through_this_card_is_404(
        self, auth_client, seed_user, second_user,
    ):
        """This card's URL, the victim's row id: not this card's, so 404, and it survives.

        This card holds two versions, so the answer cannot be the
        only-version refusal, and the victim holds two, so a remove scoped by
        the row id alone would have deleted one.
        """
        account = a_card(seed_user)
        mine = _two_versions(account)
        victim = a_card(second_user, name="Other Visa")
        theirs = _two_versions(victim)

        response = _remove(auth_client, account.id, theirs[0])

        assert response.status_code == 404
        assert [r.id for r in terms_of(victim)] == list(theirs)
        assert [r.id for r in terms_of(account)] == list(mine)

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
        assert [r.id for r in terms_of(checking)] == [january, march]

    def test_a_dormant_card_is_404(self, auth_client, seed_user):
        """No version: every row is missing for it, another card's real row included."""
        dormant = a_card(seed_user)
        other = a_card(seed_user, name="Other")
        january, _march = _two_versions(other)

        response = _remove(auth_client, dormant.id, january)

        assert response.status_code == 404
        assert terms_of(dormant) == EMPTY_LIST
        assert len(terms_of(other)) == 2


class TestThePageOffersRemove:
    """A Remove per version while the card holds two or more; none for the only one."""

    @pytest.mark.usefixtures("seed_periods_today")
    def test_each_of_two_versions_has_a_remove_posting_to_its_row(self, auth_client, seed_user):
        """Newest first, each history item's Remove posts to its own row's URL."""
        account = a_card(seed_user)
        january, march = _two_versions(account)

        page = card_page(auth_client, account)

        history = page.split('id="card-terms-history"', 1)[1].split("</ul>", 1)[0]
        items = history.split("<li")[1:]
        assert len(items) == 2
        assert re.findall(r"/card/terms/(\d+)/delete", items[0]) == [str(march)]
        assert re.findall(r"/card/terms/(\d+)/delete", items[1]) == [str(january)]
        assert "Remove the terms effective Mar 1, 2026" in items[0]
        assert "Remove the terms effective Jan 1, 2026" in items[1]

    @pytest.mark.usefixtures("seed_periods_today")
    def test_the_only_version_has_no_remove(self, auth_client, seed_user):
        """One version: listed, and offered no Remove anywhere on the page."""
        account = a_card(seed_user)
        _add_version(account, date(2026, 1, 1))

        page = card_page(auth_client, account)

        assert 'id="card-terms-history"' in page
        assert re.findall(r"/card/terms/\d+/delete", page) == EMPTY_LIST
        assert "Remove the terms effective" not in page


class TestTwoTabsRemovingBothVersions:
    """Two tabs each remove one of two versions at once: one goes, the other is refused."""

    @pytest.mark.usefixtures("seed_periods_today")
    def test_the_second_waits_counts_one_and_is_refused(self, app, seed_user):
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
            account = a_card(seed_user)
            january, march = _two_versions(account)
            # Read here: each request runs on a thread with no app context, where
            # an expired instance cannot refresh itself.
            account_id, owner_id = account.id, seed_user["user"].id
            one, two = signed_in_clients(app)

            first, second = race_two_requests(
                owner_id,
                lambda: _remove(one, account_id, january),
                lambda: _remove(two, account_id, march),
            )

            assert second.waited
            assert first.response.status_code == 302
            assert second.response.status_code == 302
            assert [r.id for r in terms_of(account)] == [march]
            assert "Card terms removed." in card_page(one, account)
            assert _ONLY_MARCH_REFUSED in card_page(two, account)


def _edit(client, account_id, row_id, htmx=True):
    """GET the Edit fragment of terms version *row_id* on card *account_id*."""
    headers = {"HX-Request": "true"} if htmx else {}
    return client.get(
        f"/accounts/{account_id}/card/terms/{row_id}/edit", headers=headers,
    )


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
        account = a_card(seed_user)
        january, _march = _two_versions(account)

        response = _edit(auth_client, account.id, january)

        assert response.status_code == 200
        fragment = html.unescape(response.data.decode())
        assert rendered_values(fragment) == {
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

    @pytest.mark.usefixtures("on_mar_10", "seed_periods_today")
    def test_a_correction_posted_from_it_changes_only_what_the_owner_changed(
        self, auth_client, seed_user,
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
        account = a_card(seed_user)
        january = _add_version(account, date(2026, 1, 1))
        march = _add_version(
            account, date(2026, 3, 1), payment_due_day=30,
            days_from_close_to_due=25, cashback_rate=Decimal("0.0100"),
        )
        # The page's own form starts from March's terms today, which is the
        # state a correction from it would have written over January.
        assert rendered_values(card_page(auth_client, account))[
            "payment_due_on"] == "2026-03-30"
        form = emitted_form(
            html.unescape(_edit(auth_client, account.id, january).data.decode()),
        )
        assert set(form) == {"csrf_token", *TERMS_FORM}

        response = auth_client.post(
            f"/accounts/{account.id}/card/terms",
            data={**form, "min_payment_floor": "30.00"},
        )

        assert response.status_code == 302
        first, second = terms_of(account)
        assert first.id == january
        assert {column: getattr(first, column) for column in TERMS_STORED} == {
            **TERMS_STORED, "min_payment_floor": Decimal("30.00"),
        }
        assert second.id == march
        assert (second.payment_due_day, second.days_from_close_to_due,
                second.cashback_rate, second.min_payment_floor) == (
            30, 25, Decimal("0.0100"), Decimal("25.00"))

    def test_without_htmx_it_sends_the_owner_to_the_page(
        self, auth_client, seed_user,
    ):
        """A plain GET is a fragment fetched outside its page: redirected there."""
        account = a_card(seed_user)
        january, _march = _two_versions(account)

        response = _edit(auth_client, account.id, january, htmx=False)

        assert response.status_code == 302
        assert response.headers["Location"].endswith(
            f"/accounts/{account.id}/card",
        )

    def test_another_owners_card_is_404(self, auth_client, second_user):
        """The victim's card URL: refused by the gate, its terms not shown."""
        victim = a_card(second_user, name="Other Visa")
        january, _march = _two_versions(victim)

        response = _edit(auth_client, victim.id, january)

        assert response.status_code == 404
        assert b"Other Visa" not in response.data
        assert b"Editing the terms" not in response.data

    def test_another_owners_row_named_through_this_card_is_404(
        self, auth_client, seed_user, second_user,
    ):
        """This card's URL, the victim's row id: not this card's, so 404."""
        account = a_card(seed_user)
        _two_versions(account)
        victim = a_card(second_user, name="Other Visa")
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
        dormant = a_card(seed_user)
        other = a_card(seed_user, name="Other")
        january, _march = _two_versions(other)

        response = _edit(auth_client, dormant.id, january)

        assert response.status_code == 404


class TestThePageOffersEdit:
    """An Edit per version, fetching its own row's fragment into the form."""

    @pytest.mark.usefixtures("seed_periods_today")
    def test_each_version_has_an_edit_fetching_its_row(self, auth_client, seed_user):
        """Newest first, each history item's Edit fetches its own row into ``#card-terms-form``."""
        account = a_card(seed_user)
        january, march = _two_versions(account)

        page = card_page(auth_client, account)

        history = page.split('id="card-terms-history"', 1)[1].split("</ul>", 1)[0]
        items = history.split("<li")[1:]
        assert re.findall(r"/card/terms/(\d+)/edit", items[0]) == [str(march)]
        assert re.findall(r"/card/terms/(\d+)/edit", items[1]) == [str(january)]
        assert 'hx-target="#card-terms-form"' in items[0]
        assert "Edit the terms effective Mar 1, 2026" in items[0]
        assert page.count('id="card-terms-form"') == 1
        assert "Filled in with the terms in effect today." in page

    @pytest.mark.usefixtures("seed_periods_today")
    def test_the_only_version_has_an_edit(self, auth_client, seed_user):
        """One version: no Remove, but an Edit, the way to correct its terms."""
        account = a_card(seed_user)
        only = _add_version(account, date(2026, 1, 1))

        page = card_page(auth_client, account)

        assert re.findall(r"/card/terms/(\d+)/edit", page) == [str(only)]
