"""
Shekel Budget App -- a refused save of the card's terms keeps what was typed

step#6149, its Decisions 14 and 15 (the review's findings 2 and 3).  A save the
door refuses answers with the card's own page, its terms form open and holding
exactly what was sent.  What is pinned, on forms posted as the page emits them:

* for a card's first save, a change of terms, and the correction of a dated set
  and of the starting terms alike: every control holds the text typed, the form
  is on show, and it still says what its save will do, so the one mistake put
  right and the form sent again as it now stands saves everything typed;
* each refusal is beside the control at fault, marked, in the form's own units,
  and no other control is marked;
* what was typed is text, never markup;
* the sentence over the two statement dates: copy them from the latest statement
  where the form is blank, and leave them alone where they were filled in from
  saved terms.

That a refusal writes nothing is ``test_card_terms.py``'s, and that a payment the
change cannot move is refused the same way is
``test_a_terms_change_moves_the_payments.py``'s.
"""

import html
import re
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
    post_terms,
    terms_form,
    terms_of,
    whole_div,
)

#: The sentences over the two statement dates.
_COPY = "Copy these two dates from your latest card statement."
_LEAVE = (
    "These two dates are already filled in, from a statement under these terms. "
    "Change them only if your bank moves your dates, or to fix one that was copied "
    "wrong."
)

#: Everything a person might type over, each unlike what any form here starts
#: with and none spelled as the app would spell it back ("3", not "3.00").
_TYPED = {
    "payment_due_on": "2026-03-16",
    "min_payment_percent": "3",
    "min_payment_floor": "41.5",
    "cashback_rate": "2.1",
    "auto_redeem_threshold": "30",
    "credit_limit": "7500",
}

#: The closing date copied wrong, the next statement's, and put right: Feb 20 to
#: Mar 16 is 8 days left of February and 16 of March, 24.
_WRONG_CLOSE = {"statement_closes_on": "2026-03-20"}
_RIGHT_CLOSE = {"statement_closes_on": "2026-02-20"}

#: What :data:`_TYPED` with :data:`_RIGHT_CLOSE` stores.
_STORED = {
    "payment_due_day": 16,
    "days_from_close_to_due": 24,
    "min_payment_percent": Decimal("0.0300"),
    "min_payment_floor": Decimal("41.50"),
    "cashback_rate": Decimal("0.0210"),
    "auto_redeem_threshold": Decimal("30.00"),
    "credit_limit": Decimal("7500.00"),
}


@pytest.fixture(autouse=True)
def _on_mar_10(monkeypatch):
    """Hold every clock at Tue Mar 10 2026: the latest statement closed Feb 20."""
    freeze_today(monkeypatch, date(2026, 3, 10))


def _words(markup):
    """The text of *markup* as a person reads it: no tags, one space between words."""
    return " ".join(html.unescape(re.sub(r"<[^>]+>", " ", markup)).split())


def _the_edit_form(client, account, version):
    """The form *version*'s Edit button opens."""
    response = client.get(
        f"/accounts/{account.id}/card/terms/{version.id}/edit",
        headers={"HX-Request": "true"},
    )
    assert response.status_code == 200
    return response.text


def _sent(client, account, form):
    """POST *form*, every control it holds."""
    return client.post(f"/accounts/{account.id}/card/terms", data=form)


def _refused(client, account, form):
    """POST *form*, which the door refuses; the page that answers it."""
    response = _sent(client, account, form)
    assert response.status_code == 422
    return response.text


def _held(form):
    """What the terms controls of *form* hold, the CSRF token left out."""
    return {
        name: text for name, text in emitted_form(form).items() if name in TERMS_FORM
    }


def _marked(form):
    """Each control of *form* marked as at fault, with the sentence beside it.

    The sentence is found by the id the control's ``aria-describedby`` names, so
    one drawn beside no control, or a control marked with none, fails here.
    """
    marked = {}
    for tag in re.findall(r"<input\b[^>]*>", form):
        if 'aria-invalid="true"' not in tag:
            continue
        assert "is-invalid" in tag
        name = re.search(r'name="([^"]+)"', tag).group(1)
        assert f"{name}-error" in re.search(
            r'aria-describedby="([^"]*)"', tag,
        ).group(1).split()
        marked[name] = _words(first_match(rf'<div id="{name}-error".*?</div>', form))
    return marked


def _stored(version):
    """The seven terms *version* holds."""
    return {column: getattr(version, column) for column in _STORED}


class TestWhatWasTypedComesBack:
    """Each way the form is opened: refused once, put right as it stands, saved."""

    def _comes_back_and_saves(self, client, account, form, **typed):
        """Send *form* with *typed* and a wrong closing date, then only that put right.

        Returns the refused form, after checking what it holds and marks.
        """
        filled = {**emitted_form(form), **_TYPED, **typed}
        page = _refused(client, account, {**filled, **_WRONG_CLOSE})
        again = terms_form(page)

        assert _held(again) == {
            name: text for name, text in {**filled, **_WRONG_CLOSE}.items()
            if name in TERMS_FORM
        }
        assert list(_marked(again)) == ["statement_closes_on"]
        assert "Mar 20, 2026, has to be before the payment due date, Mar 16, 2026" in (
            _marked(again)["statement_closes_on"]
        )
        box = whole_div(first_match(r'<div[^>]*id="card-terms-refused"[^>]*>', again), again)
        assert _words(box) == (
            "Nothing was saved. Please correct the highlighted errors and try again."
        )
        assert "autofocus" in box and 'tabindex="-1"' in box

        assert _sent(
            client, account, {**emitted_form(again), **_RIGHT_CLOSE},
        ).status_code == 302
        return page

    @pytest.mark.usefixtures("seed_periods_today")
    def test_a_first_save(self, auth_client, seed_user):
        """No terms yet: the blank form comes back filled, still asking for no day."""
        account = a_card(seed_user)

        page = self._comes_back_and_saves(
            auth_client, account, terms_form(card_page(auth_client, account)),
        )

        assert "No terms recorded yet" in page
        assert "Effective from" not in terms_form(page)
        assert _COPY in _words(terms_form(page))
        (saved,) = terms_of(account)
        assert (saved.effective_date, _stored(saved)) == (None, _STORED)

    @pytest.mark.usefixtures("seed_periods_today")
    def test_a_change_of_terms(self, auth_client, seed_user):
        """A change from Mar 1 beside terms from Jan 1: its day is kept, its panel open.

        The form no longer says it holds today's terms, since it holds what was typed.
        """
        account = a_card(seed_user)
        post_terms(auth_client, account.id)
        (january,) = terms_of(account)
        before = _stored(january)
        opened = card_page(auth_client, account)
        assert "Filled in with the terms in effect today." in _words(terms_form(opened))
        assert '<div class="collapse" id="card-terms-edit">' in opened

        page = self._comes_back_and_saves(
            auth_client, account, terms_form(opened), effective_date="2026-03-01",
        )

        assert 'id="card-terms-form"' in whole_div(
            '<div class="collapse show" id="card-terms-edit">', page,
        )
        toggle = first_match(
            r'<button[^>]*data-bs-target="#card-terms-edit"[^>]*>', page,
        )
        assert 'aria-expanded="true"' in toggle
        assert "Filled in with the terms in effect today." not in _words(page)
        assert "Editing the" not in _words(page)
        assert [(each.effective_date, _stored(each)) for each in terms_of(account)] == [
            (date(2026, 1, 1), before), (date(2026, 3, 1), _STORED),
        ]

    @pytest.mark.usefixtures("seed_periods_today")
    def test_the_correction_of_an_older_set(self, auth_client, seed_user):
        """January's Edit with March in force: it comes back as January's, and corrects it."""
        account = a_card(seed_user)
        post_terms(auth_client, account.id)
        post_terms(auth_client, account.id, effective_date="2026-03-01")
        january, march = terms_of(account)
        in_march = _stored(march)

        page = self._comes_back_and_saves(
            auth_client, account, _the_edit_form(auth_client, account, january),
        )

        assert "Editing the terms from Jan 1, 2026." in _words(terms_form(page))
        assert [
            (each.id, each.effective_date, _stored(each)) for each in terms_of(account)
        ] == [
            (january.id, date(2026, 1, 1), _STORED),
            (march.id, date(2026, 3, 1), in_march),
        ]

    @pytest.mark.usefixtures("seed_periods_today")
    def test_the_correction_of_the_starting_terms(self, auth_client, seed_user):
        """Their Edit asks for no day, and nor does the form sent back."""
        account = a_card(seed_user)
        post_terms(auth_client, account.id, effective_date=None)
        post_terms(auth_client, account.id, effective_date="2026-03-01")
        starting, march = terms_of(account)
        in_march = _stored(march)

        page = self._comes_back_and_saves(
            auth_client, account, _the_edit_form(auth_client, account, starting),
        )

        words = _words(terms_form(page))
        assert "Editing the starting terms. Saving corrects them." in words
        assert "Effective from" not in words
        assert [
            (each.id, each.effective_date, _stored(each)) for each in terms_of(account)
        ] == [(starting.id, None, _STORED), (march.id, date(2026, 3, 1), in_march)]

    @pytest.mark.usefixtures("seed_periods_today")
    def test_a_correction_moved_to_another_day_says_no_more_that_it_corrects(
        self, auth_client, seed_user,
    ):
        """January's Edit, its day retyped as Feb 1: the save adds a set, and none is edited."""
        account = a_card(seed_user)
        post_terms(auth_client, account.id)
        (january,) = terms_of(account)
        before = _stored(january)

        page = self._comes_back_and_saves(
            auth_client, account, _the_edit_form(auth_client, account, january),
            effective_date="2026-02-01",
        )

        assert "Editing the" not in _words(page)
        assert [(each.effective_date, _stored(each)) for each in terms_of(account)] == [
            (date(2026, 1, 1), before), (date(2026, 2, 1), _STORED),
        ]


class TestEachRefusalIsBesideItsControl:
    """The control at fault is marked, and says in plain words what it takes."""

    @pytest.mark.parametrize(
        ("control", "typed", "heard"),
        [
            ("effective_date", "", 'Enter the day these terms took effect in "Effective from".'),
            # "26" typed for the year.
            ("effective_date", "0026-03-01", "Check the year, and type all four digits of it."),
            ("statement_closes_on", "",
             "Enter the last day of the billing cycle from your latest card statement."),
            ("payment_due_on", "", "Enter the payment due date from your latest card statement."),
            ("payment_due_on", "2026-02-28",
             "Feb 28, 2026 is the last day of its month, so it doesn't show whether your "
             "payments are due on day 28 or on the last day of every month. Copy both dates "
             "from the statement before or after this one instead."),
            ("min_payment_percent", "100.01", "Enter a percent from 0 to 100."),
            ("cashback_rate", "-1", "Enter a percent from 0 to 100."),
            ("min_payment_floor", "10000000.01",
             "Enter an amount from $0.00 to $10,000,000.00."),
            ("auto_redeem_threshold", "10000000.01",
             "Enter an amount from $0.01 to $10,000,000.00, or leave the box blank."),
            ("credit_limit", "0",
             "Enter an amount from $0.01 to $10,000,000.00, or leave the box blank."),
        ],
    )
    @pytest.mark.usefixtures("seed_periods_today")
    def test_the_one_at_fault_is_marked_alone(self, auth_client, seed_user, control, typed, heard):
        """One control typed wrong, every other as the card's own form: it alone is marked."""
        account = a_card(seed_user)
        post_terms(auth_client, account.id)
        form = {
            **emitted_form(terms_form(card_page(auth_client, account))),
            "effective_date": "2026-03-01", "statement_closes_on": "2026-02-10",
            "payment_due_on": "2026-03-07",
        }

        again = terms_form(_refused(auth_client, account, {
            **form,
            **({"statement_closes_on": "2026-02-03"} if typed == "2026-02-28" else {}),
            control: typed,
        }))

        assert _marked(again) == {control: heard}
        assert emitted_form(again)[control] == typed

    @pytest.mark.usefixtures("seed_periods_today")
    def test_every_control_at_fault_is_marked_at_once(self, auth_client, seed_user):
        """A day forgotten and a limit over the ceiling are both said, not one per press."""
        account = a_card(seed_user)
        post_terms(auth_client, account.id)
        form = emitted_form(terms_form(card_page(auth_client, account)))

        again = terms_form(_refused(
            auth_client, account, {**form, "credit_limit": "99999999"},
        ))

        assert set(_marked(again)) == {"effective_date", "credit_limit"}

    @pytest.mark.usefixtures("seed_periods_today")
    def test_a_form_not_yet_sent_marks_nothing(self, auth_client, seed_user):
        """The page's own form, blank and filled in: no box, no mark, nothing takes the focus."""
        account = a_card(seed_user)
        blank = terms_form(card_page(auth_client, account))
        post_terms(auth_client, account.id)
        filled = terms_form(card_page(auth_client, account))

        for form in (blank, filled):
            assert not _marked(form)
            assert "is-invalid" not in form
            assert "Nothing was saved" not in form
            assert "autofocus" not in form

    @pytest.mark.usefixtures("seed_periods_today")
    def test_what_was_typed_is_text_and_never_markup(self, auth_client, seed_user):
        """A crafted post's tag comes back inside its control's value, escaped."""
        account = a_card(seed_user)
        crafted = '"><script>alert(1)</script>'

        page = _refused(auth_client, account, {**TERMS_FORM, "credit_limit": crafted})

        assert "<script>alert(1)" not in page
        assert emitted_form(terms_form(page))["credit_limit"] == crafted


class TestWhatTheTwoDatesAreSaidToBe:
    """Blank, they are copied from a statement; filled in, they are left alone."""

    @pytest.mark.usefixtures("seed_periods_today")
    def test_a_blank_form_says_where_to_copy_them_from(self, auth_client, seed_user):
        """No terms saved: ruling#6321's sentence, and not the other."""
        words = _words(terms_form(card_page(auth_client, a_card(seed_user))))

        assert _COPY in words
        assert _LEAVE not in words

    @pytest.mark.usefixtures("seed_periods_today")
    def test_every_form_filled_from_saved_terms_says_to_leave_them(self, auth_client, seed_user):
        """A change of terms, an older set's Edit and the starting terms' Edit."""
        account = a_card(seed_user)
        post_terms(auth_client, account.id, effective_date=None)
        post_terms(auth_client, account.id)
        starting, january = terms_of(account)

        for form in (
            terms_form(card_page(auth_client, account)),
            _the_edit_form(auth_client, account, january),
            _the_edit_form(auth_client, account, starting),
        ):
            assert _LEAVE in _words(form)
            assert _COPY not in _words(form)
