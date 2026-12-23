"""
Shekel Budget App -- a card's first terms, and what a save says back (ruling#6321)

The Card terms form of a card with no terms asks for two dates off its latest
statement and no "Effective from" (step#6149).  What is pinned:

* a card's first save names no effective date and starts on the closing date
  typed, posted as the page's own form emits it; the same form sent again
  corrects those terms; and one naming no date for a card with other terms, or
  a statement still to come, is refused in words and writes nothing
  (**ruling#6321**, step#6149's Decisions 7 and 11);
* a save says when the next statement closes and falls due (**ruling#6321**).

Which day a save is for is graded case by case in
``tests/test_services/test_card_terms.py``; here, that the page's own form
reaches it.
"""

from datetime import date
from decimal import Decimal

import pytest

from tests._test_helpers import freeze_today
from tests.test_routes._card_terms_page import (
    TERMS_FORM,
    a_card,
    card_page,
    emitted_form,
    first_match,
    terms_form,
    terms_of,
)


@pytest.fixture(name="on_dec_23")
def _on_dec_23(monkeypatch):
    """Hold every clock at Wed Dec 23 2026, the day ruling#6321's example is saved."""
    freeze_today(monkeypatch, date(2026, 12, 23))


#: What the first save's form is filled with in ruling#6321's example, and the
#: terms its other controls state.
_FIRST_SAVE = {
    "statement_closes_on": "2026-12-13", "payment_due_on": "2027-01-07",
    "min_payment_percent": "1", "min_payment_floor": "25.00",
    "cashback_rate": "1.5",
}


@pytest.mark.usefixtures("on_dec_23")
class TestTheFirstSave:
    """ruling#6321: no "Effective from", and the page says the next statement back."""

    @staticmethod
    def _saved(client, account, **typed):
        """Fill the page's own form as the owner would, post it, and return the page after.

        The controls are the ones the page emits for the card as it stands, so
        a control the form does not draw is not posted.
        """
        form = emitted_form(terms_form(card_page(client, account)))
        assert set(typed) <= set(form)
        response = client.post(
            f"/accounts/{account.id}/card/terms", data={**form, **typed},
        )
        assert response.status_code == 302
        return card_page(client, account)

    def test_it_asks_for_no_date_and_starts_on_the_closing_date(
        self, auth_client, seed_user, seed_periods_today,
    ):
        """Dec 13 and Jan 7 typed: terms from Dec 13, due the 7th, 25 days.

        The next close is 25 days before Feb 7, 2027: 7 days of February and 18
        of January's 31, so Jan 13.
        """
        account = a_card(seed_user)
        blank = card_page(auth_client, account)
        assert set(emitted_form(terms_form(blank))) == {
            "csrf_token", *TERMS_FORM,
        } - {"effective_date"}
        assert "Effective from" not in terms_form(blank)

        page = self._saved(auth_client, account, **_FIRST_SAVE)

        assert (
            "Card terms saved. Your next statement closes Jan 13, 2027 and is due "
            "Feb 7, 2027."
        ) in page
        assert "next closes Jan 13, 2027, due Feb 7, 2027" in page
        assert [
            (row.effective_date, row.payment_due_day, row.days_from_close_to_due)
            for row in terms_of(account)
        ] == [(date(2026, 12, 13), 7, 25)]

    def test_the_form_asks_for_the_date_once_the_card_has_terms(
        self, auth_client, seed_user, seed_periods_today,
    ):
        """The page's own form after the save: "Effective from", drawn blank and required."""
        account = a_card(seed_user)

        form = terms_form(self._saved(auth_client, account, **_FIRST_SAVE))

        assert "Effective from" in form
        assert emitted_form(form)["effective_date"] == ""
        control = first_match(r'<input[^>]*name="effective_date"[^>]*>', form)
        assert control is not None and "required" in control

    def test_sent_twice_it_corrects_the_terms_it_made(
        self, auth_client, seed_user, seed_periods_today,
    ):
        """A press sent twice, then a second tab's own minimum: one version, the last figure."""
        account = a_card(seed_user)
        form = {
            **emitted_form(terms_form(card_page(auth_client, account))), **_FIRST_SAVE,
        }
        url = f"/accounts/{account.id}/card/terms"
        assert auth_client.post(url, data=form).status_code == 302
        first_id = terms_of(account)[0].id

        assert auth_client.post(url, data=form).status_code == 302
        assert auth_client.post(
            url, data={**form, "min_payment_floor": "35.00"},
        ).status_code == 302

        assert [
            (row.id, row.effective_date, row.min_payment_floor)
            for row in terms_of(account)
        ] == [(first_id, date(2026, 12, 13), Decimal("35.00"))]
        assert "Nothing was saved" not in card_page(auth_client, account)

    def test_sent_again_with_another_closing_date_it_is_refused(
        self, auth_client, seed_user, seed_periods_today,
    ):
        """Dec 10 saved, then Dec 13 from a tab left blank: no second version cuts December."""
        account = a_card(seed_user)
        form = {
            **emitted_form(terms_form(card_page(auth_client, account))), **_FIRST_SAVE,
        }
        url = f"/accounts/{account.id}/card/terms"
        auth_client.post(url, data={**form, "statement_closes_on": "2026-12-10"})

        response = auth_client.post(url, data=form)

        assert response.status_code == 302
        assert [
            (row.effective_date, row.days_from_close_to_due)
            for row in terms_of(account)
        ] == [(date(2026, 12, 10), 28)]
        assert (
            "Nothing was saved: this card already has terms, starting Dec 10, 2026. "
            "To correct them, open Terms history under Card terms and press Edit "
            "there. To add a change, press Edit at the top of Card terms and fill "
            "in \"Effective from\"."
        ) in card_page(auth_client, account)

    @pytest.mark.parametrize(
        ("typed", "heard"),
        [
            (
                {"statement_closes_on": "2027-12-13", "payment_due_on": "2028-01-07"},
                "The last day of the billing cycle, Dec 13, 2027, hasn't come yet. "
                "Copy both dates from your latest statement, not the next one, and "
                "check the year on both dates.",
            ),
            (
                {"statement_closes_on": "0026-12-13", "payment_due_on": "0027-01-07"},
                "Check the year on both dates from your card statement, and type all "
                "four digits of it.",
            ),
        ],
        ids=["next year", "the year 26"],
    )
    def test_a_wrong_year_on_both_dates_is_heard_and_writes_nothing(
        self, auth_client, seed_user, seed_periods_today, typed, heard,
    ):
        """The two dates are 25 days apart either way, so nothing else would notice."""
        account = a_card(seed_user)

        page = self._saved(auth_client, account, **{**_FIRST_SAVE, **typed})

        assert heard in page
        assert "No terms recorded yet" in page
        assert terms_of(account) == []

    def test_a_change_to_come_says_the_statement_it_closes(
        self, auth_client, seed_user, seed_periods_today,
    ):
        """Due the 27th, 22 days, from Jan 1: the save says Jan 5, due Jan 27.

        The dates copied are the first the bank's notice gives, still to come on
        Dec 23, which a save naming its day may do.  The open statement would
        have closed Jan 13; from Jan 1 the new terms are in force and close it
        22 days before Jan 27, on Jan 5.
        """
        account = a_card(seed_user)
        self._saved(auth_client, account, **_FIRST_SAVE)

        page = self._saved(
            auth_client, account, effective_date="2027-01-01",
            statement_closes_on="2027-01-05", payment_due_on="2027-01-27",
        )

        assert (
            "Card terms saved. Your next statement closes Jan 5, 2027 and is due "
            "Jan 27, 2027."
        ) in page
        assert [row.effective_date for row in terms_of(account)] == [
            date(2026, 12, 13), date(2027, 1, 1),
        ]
