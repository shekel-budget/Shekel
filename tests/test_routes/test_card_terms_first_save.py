"""
Shekel Budget App -- a card's first terms, and what a save says back (ruling#6321)

The Card terms form of a card with no terms asks for two dates off its latest
statement and no "Effective from" (step#6149).  What is pinned:

* a card's first save, posted as the page's own form emits it, names no
  effective date and stores none: the card's starting terms (**ruling#6358**,
  step#6149's Decision 13).  The same form sent again corrects them, from a tab
  left open too, and leaves every dated change as it was; one off a statement
  still to come is refused in words and writes nothing;
* a change entered afterwards from ANY earlier day governs from that day on,
  graded on the card's cash back and what it owes, which a date worked out for
  the first save got wrong (the review's finding 1);
* the starting terms' own Edit asks for no date and corrects them alone;
* a save says when the next statement closes and falls due (**ruling#6321**).
"""

import html
from datetime import date
from decimal import Decimal

import pytest

from app.extensions import db
from app.services.balance_at import BalanceContext, card_rewards, cash_balance_at
from app.services.cash_ledger import account_opening_fact
from app.services.opening_service import BooksOpening, apply_opening_restatement
from tests._empty import EMPTY_LIST
from tests._test_helpers import create_account_of_type, freeze_today
from tests.test_routes._card_terms_page import (
    TERMS_FORM,
    a_card,
    card_page,
    emitted_form,
    first_match,
    terms_form,
    terms_of,
)
from tests.test_services.test_card_rewards import _bought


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


class TestTheFirstSave:
    """ruling#6321: no "Effective from", and the page says the next statement back."""

    @staticmethod
    def _posted(client, account, **typed):
        """Fill the page's own form as the owner would, post it, and return the answer.

        The controls are the ones the page emits for the card as it stands, so
        a control the form does not draw is not posted.
        """
        form = emitted_form(terms_form(card_page(client, account)))
        assert set(typed) <= set(form)
        return client.post(
            f"/accounts/{account.id}/card/terms", data={**form, **typed},
        )

    @classmethod
    def _saved(cls, client, account, **typed):
        """Save the page's own form as the owner fills it; the page after."""
        assert cls._posted(client, account, **typed).status_code == 302
        return card_page(client, account)

    @classmethod
    def _refused(cls, client, account, **typed):
        """Send the page's own form, which is refused; the page that answers it."""
        response = cls._posted(client, account, **typed)
        assert response.status_code == 422
        return html.unescape(response.text)

    @pytest.mark.usefixtures("on_dec_23", "seed_periods_today")
    def test_it_asks_for_no_date_and_stores_none(self, auth_client, seed_user):
        """Dec 13 and Jan 7 typed: starting terms, due the 7th, 25 days.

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
        ] == [(None, 7, 25)]
        history = first_match(r'<ul[^>]*id="card-terms-history".*?</ul>', page)
        assert history is not None and "<span>Starting terms</span>" in history

    @pytest.mark.usefixtures("on_dec_23", "seed_periods_today")
    def test_the_form_asks_for_the_date_once_the_card_has_terms(self, auth_client, seed_user):
        """The page's own form after the save: "Effective from", drawn blank and required."""
        account = a_card(seed_user)

        form = terms_form(self._saved(auth_client, account, **_FIRST_SAVE))

        assert "Effective from" in form
        assert emitted_form(form)["effective_date"] == ""
        control = first_match(r'<input[^>]*name="effective_date"[^>]*>', form)
        assert control is not None and "required" in control

    @pytest.mark.usefixtures("on_dec_23", "seed_periods_today")
    def test_sent_twice_it_corrects_the_terms_it_made(self, auth_client, seed_user):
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
        ] == [(first_id, None, Decimal("35.00"))]

    @pytest.mark.usefixtures("on_dec_23", "seed_periods_today")
    def test_sent_again_after_a_change_it_corrects_the_starting_terms_alone(
        self, auth_client, seed_user,
    ):
        """Dec 10 saved and a change from Dec 20, then Dec 13 from a tab left blank.

        Dec 10 to Jan 7 is 28 days and Dec 13 to Jan 7 is 25: the starting terms
        take the 25, and the change keeps its own 28.
        """
        account = a_card(seed_user)
        form = {
            **emitted_form(terms_form(card_page(auth_client, account))), **_FIRST_SAVE,
        }
        url = f"/accounts/{account.id}/card/terms"
        wrong = {**form, "statement_closes_on": "2026-12-10"}
        auth_client.post(url, data=wrong)
        auth_client.post(url, data={**wrong, "effective_date": "2026-12-20"})

        assert auth_client.post(url, data=form).status_code == 302

        assert [
            (row.effective_date, row.days_from_close_to_due)
            for row in terms_of(account)
        ] == [(None, 25), (date(2026, 12, 20), 28)]

    @pytest.mark.usefixtures("on_dec_23", "seed_periods_today")
    def test_a_change_with_its_date_left_blank_is_refused_in_words(self, auth_client, seed_user):
        """The page's own form after the save, posted as it renders: nothing is corrected.

        The browser asks for the date first (``required``), so this is what the
        server says to a post that got past it.
        """
        account = a_card(seed_user)
        self._saved(auth_client, account, **_FIRST_SAVE)

        page = self._refused(auth_client, account, cashback_rate="1.00")

        assert 'Enter the day these terms took effect in "Effective from".' in page
        assert [(row.effective_date, row.cashback_rate) for row in terms_of(account)] == [
            (None, Decimal("0.0150")),
        ]

    @pytest.mark.usefixtures("on_dec_23", "seed_periods_today")
    def test_the_starting_terms_are_edited_without_a_date(self, auth_client, seed_user):
        """Their Edit, posted as it renders but for the floor: that alone changes.

        The change from Jan 1, 2027 stands, and each entry's buttons name it.
        """
        account = a_card(seed_user)
        self._saved(auth_client, account, **_FIRST_SAVE)
        page = self._saved(auth_client, account, effective_date="2027-01-01")
        starting, change = terms_of(account)
        for act in ("Edit", "Remove"):
            assert f'aria-label="{act} the starting terms"' in page
            assert f'aria-label="{act} the terms effective Jan 1, 2027"' in page

        fragment = html.unescape(auth_client.get(
            f"/accounts/{account.id}/card/terms/{starting.id}/edit",
            headers={"HX-Request": "true"},
        ).data.decode())
        form = emitted_form(fragment)

        assert "Editing the starting terms. Saving corrects them." in fragment
        assert set(form) == {"csrf_token", *TERMS_FORM} - {"effective_date"}
        assert auth_client.post(
            f"/accounts/{account.id}/card/terms",
            data={**form, "min_payment_floor": "35.00"},
        ).status_code == 302
        assert [
            (row.id, row.effective_date, row.payment_due_day,
             row.days_from_close_to_due, row.min_payment_floor)
            for row in terms_of(account)
        ] == [
            (starting.id, None, 7, 25, Decimal("35.00")),
            (change.id, date(2027, 1, 1), 7, 25, Decimal("25.00")),
        ]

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
    @pytest.mark.usefixtures("on_dec_23", "seed_periods_today")
    def test_a_wrong_year_on_both_dates_is_heard_and_writes_nothing(
        self, auth_client, seed_user, typed, heard,
    ):
        """The two dates are 25 days apart either way, so nothing else would notice."""
        account = a_card(seed_user)

        page = self._refused(auth_client, account, **{**_FIRST_SAVE, **typed})

        assert heard in page
        assert "No terms recorded yet" in page
        assert terms_of(account) == EMPTY_LIST

    @pytest.mark.usefixtures("on_dec_23", "seed_periods_today")
    def test_a_change_to_come_says_the_statement_it_closes(self, auth_client, seed_user):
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
            None, date(2027, 1, 1),
        ]


@pytest.fixture(name="on_may_10")
def _on_may_10(monkeypatch):
    """Hold every clock at May 10 2026, after the Apr 12 statement the first save copies."""
    freeze_today(monkeypatch, date(2026, 5, 10))


@pytest.mark.usefixtures("on_may_10")
class TestAChangeEnteredAfterFromAnEarlierDay:
    """The first save, then a change dated before the statement it was copied from."""

    def test_the_change_governs_from_its_day_on(
        self, auth_client, seed_user, seed_periods,
    ):
        """By hand, then automatic at $25.00 from Feb 1: $16.00 back, $4,350.00 owed.

        1.5% of $1,200 on Jan 10, $1,200 on Jan 20 and $2,000 on Apr 28 is
        18.00 + 18.00 + 30.00.  By hand through January; on Feb 1 the $36.00
        held is past $25.00, so Feb 2 redeems it: 11.00.  Apr 28 makes it 41.00
        and Apr 29 redeems again: 16.00.  Owed: 4,400.00 less two 25.00s.

        The first save is copied off the statement closing Apr 12.  Dated that
        day it became a change back to redeeming by hand, and the days before
        Feb 1 took the automatic terms: $41.00 back and $4,375.00 owed.
        """
        card = create_account_of_type(
            seed_user, db.session, "Credit Card", "Visa",
            anchor_balance=Decimal("0.00"), observed_on=date(2026, 1, 2),
        )
        db.session.flush()
        opened = account_opening_fact(card.id)
        apply_opening_restatement(account=card, opening=BooksOpening(
            opened.opened_on, opened.opening_equity, rewards=Decimal("0.00"),
        ))
        db.session.commit()
        for amount, on in (
            ("1200.00", date(2026, 1, 10)), ("1200.00", date(2026, 1, 20)),
            ("2000.00", date(2026, 4, 28)),
        ):
            _bought(seed_user, seed_periods, card, (amount, on, on))
        url = f"/accounts/{card.id}/card/terms"

        first = emitted_form(terms_form(card_page(auth_client, card)))
        auth_client.post(url, data={
            **first, **_FIRST_SAVE,
            "statement_closes_on": "2026-04-12", "payment_due_on": "2026-05-07",
        })
        change = emitted_form(terms_form(card_page(auth_client, card)))
        auth_client.post(url, data={
            **change, "effective_date": "2026-02-01", "auto_redeem_threshold": "25.00",
        })

        assert [
            (row.effective_date, row.auto_redeem_threshold) for row in terms_of(card)
        ] == [(None, None), (date(2026, 2, 1), Decimal("25.00"))]
        ctx = BalanceContext.build(seed_user["user"].id, as_of=date(2026, 5, 10))
        assert card_rewards(card, ctx).balance == Decimal("16.00")
        assert cash_balance_at(card, ctx, date(2026, 5, 10)) == Decimal("-4350.00")
