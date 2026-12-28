"""
Shekel Budget App -- a transfer's popup asks whether an opening balance already had its money

step#7251, task#7395.  An account starts from the balance typed as it was added, and money moved
into it or out of it by that day was in that balance or was not, which only its owner can say.

**The example** is the one he was shown, made up.  Savings is opened with $1,000.00 on Jan 16 and
$200.00 is planned to go to it from checking that day.  Today is Jan 19.  Already in it: savings
reads $1,000.00.  Not in it: 1,000 + 200 = $1,200.00 from the day it is Paid.

* **ruling#7408**, the words; **ruling#7409**, the question is there as the popup opens and only
  Paid waits for it; **ruling#7411**, what he said shows afterwards, with a Change button.
* The Decisions: a Yes marks the transfer Paid, and a No on an unpaid one is kept.

Every press sends what the popup drew.  What each answer does to every figure is graded in
:mod:`tests.test_services.test_an_opening_asks`.
"""

import re
from datetime import date, timedelta
from decimal import Decimal
from html import unescape

import pytest

from app import ref_cache
from app.enums import StatusEnum
from app.extensions import db
from app.services import transfer_service
from app.services.balance_at import BalanceContext, balance_at
from app.services.cash_ledger import account_opening_fact
from app.services.transfer_service import BalanceAnswer, SideDay
from app.utils.balance_predicates import is_projected
from tests._form_controls import BrowserHoldsThePress, press
from tests._settle_days import as_paid_before_it_asked
from tests._test_helpers import (
    an_entered_day,
    an_observed_day,
    create_account_via_service,
    create_transfer,
)
from tests.test_routes.test_card_row_with_no_date import _held_at

_JAN_16, _JAN_17, _JAN_19 = date(2026, 1, 16), date(2026, 1, 17), date(2026, 1, 19)

_INTO = "Is this transfer already in the $1,000.00 you opened Savings with on Jan 16?"
_OUT_OF = "Was it already out of the $1,000.00 you opened Savings with on Jan 16?"


@pytest.fixture(name="today", autouse=True)
def _on_jan_19():
    """Today is Jan 19, from before the client signs in."""
    with _held_at(_JAN_19):
        yield


class _Popup:
    """One transfer of $200.00, and its popup on the page."""

    def __init__(self, client, seed_user, paychecks):
        """Savings is opened with $1,000.00 on Jan 16, a paycheck's first day."""
        self.client, self.seed_user, self.paychecks = client, seed_user, paychecks
        self.checking = seed_user["account"]
        self.savings = self.open("Savings")
        self.row = None

    def open(self, name):
        """Add a savings account opened with $1,000.00 on Jan 16."""
        account = create_account_via_service(
            self.seed_user, db.session, "Savings", name, Decimal("1000.00"), _JAN_16,
        )
        db.session.commit()
        return account

    def plan(self, from_account, to_account, on=_JAN_16):
        """Plan the $200.00 for a day."""
        paycheck = [one for one in self.paychecks if one.start_date <= on][-1]
        self.row = create_transfer(
            self.seed_user, from_account, to_account, paycheck,
            amount=Decimal("200.00"), due_date=on,
        )
        db.session.commit()

    def drawn(self, query=""):
        """The popup's page."""
        response = self.client.get(f"/transfers/{self.row.id}/full-edit{query}")
        assert response.status_code == 200
        return response.get_data(as_text=True)

    def says(self, query=""):
        """The popup's words, a question shut behind its Change button left out."""
        page = re.sub(
            r"<fieldset[^>]*\bhidden\b.*?</fieldset>", "", self.drawn(query), flags=re.S,
        )
        return _words(page)

    def press(self, button, *, query="", **put):
        """Press *button* with *put* in its boxes, and read the transfer again."""
        response = press(self.drawn(query), button, **put).send(self.client)
        db.session.expire_all()
        return response

    def pays(self, *said, side_days=()):
        """Mark it Paid with what was said, through no page."""
        transfer_service.update_transfer(
            self.row.id, self.row.user_id, status_id=_id(StatusEnum.DONE),
            side_days=side_days, opening_answers=said,
        )
        db.session.commit()

    def reads(self, account, on):
        """What *account* holds at the end of a day."""
        db.session.expire_all()
        return balance_at(account, BalanceContext.build(self.seed_user["user"].id), on)


def _words(page):
    """The words of *page*, its tags gone and its spaces as a browser shows them."""
    return " ".join(unescape(re.sub(r"<[^>]+>", " ", page)).split()).replace(" .", ".")


def _id(member):
    """A status's id."""
    return ref_cache.status_id(member)


def _said(account, already):
    """An answer about what *account* was opened with."""
    return BalanceAnswer(account_opening_fact(account.id).balance_id, already)


@pytest.fixture(name="popup")
def _the_popup(auth_client, seed_user, seed_periods):
    """An owner with a savings account opened Jan 16."""
    return _Popup(auth_client, seed_user, seed_periods)


@pytest.fixture(name="into")
def _into_savings(popup):
    """The $200.00 from checking to savings."""
    popup.plan(popup.checking, popup.savings)
    return popup


@pytest.fixture(name="out_of")
def _out_of_savings(popup):
    """The $200.00 from savings to checking."""
    popup.plan(popup.savings, popup.checking)
    return popup


class TestItAsksAsItOpens:
    """Planned for the day savings opened, and not Paid."""

    def test_money_coming_in(self, into):
        """His words, neither answer chosen."""
        words = into.says()

        assert f"{_INTO} Yes, it is already in it No, not in it" in words
        assert " checked" not in into.drawn()

    def test_money_going_out(self, out_of):
        """The other side's words."""
        assert f"{_OUT_OF} Yes, it was already out No, not yet" in out_of.says()

    def test_both_accounts_opened_that_day(self, popup):
        """One question each, the account it leaves first."""
        popup.plan(popup.savings, popup.open("Spare"))
        words = popup.says()

        assert words.index(_OUT_OF) < words.index(_INTO.replace("Savings", "Spare"))

    def test_one_planned_the_day_after_asks_nothing(self, popup):
        """By ruling#7410; and unpaid, nothing is counted yet for the page to speak of."""
        popup.plan(popup.checking, popup.savings, _JAN_17)

        assert "you opened Savings with" not in popup.says()

    def test_a_note_saves_without_an_answer(self, into):
        """Only Paid waits, and the question is there again."""
        response = into.press("Save", notes="For the roof")

        assert response.status_code == 200
        assert is_projected(into.row) and into.row.notes == "For the roof"
        assert _INTO in into.says()

    @pytest.mark.parametrize("button, put", [
        ("Paid", {}), ("Save", {"status_id": StatusEnum.DONE}),
    ])
    def test_paid_waits_in_the_browser(self, into, button, put):
        """By its button or by Status, the press is held and nothing is sent."""
        with pytest.raises(BrowserHoldsThePress, match="opening_answer_to"):
            into.press(button, **{name: str(_id(member)) for name, member in put.items()})

    def test_a_yes_for_one_account_waits_for_the_other(self, popup):
        """A Yes is a Paid."""
        spare = popup.open("Spare")
        popup.plan(popup.savings, spare)

        with pytest.raises(BrowserHoldsThePress, match="opening_answer_from"):
            popup.press("Save", opening_answer_to=_said(spare, True).posted)


class TestWhatAnAnswerDoes:
    """Pressed from the popup, not yet Paid."""

    @pytest.mark.parametrize("button", ["Save", "Paid"])
    def test_a_yes_marks_it_paid(self, into, button):
        """Savings had it: $1,000.00 then and now, and checking is $200.00 lower."""
        before = into.reads(into.checking, _JAN_19)

        response = into.press(button, opening_answer_to=_said(into.savings, True).posted)

        assert response.status_code == 200
        assert response.headers["HX-Trigger"] == "gridRefresh"
        assert into.row.status_id == _id(StatusEnum.DONE)
        assert into.reads(into.savings, _JAN_16) == Decimal("1000.00")
        assert into.reads(into.savings, _JAN_19) == Decimal("1000.00")
        assert into.reads(into.checking, _JAN_19) == before - Decimal("200.00")

    def test_no_and_paid(self, into):
        """1,000 + 200 = $1,200.00 from today."""
        into.press("Paid", opening_answer_to=_said(into.savings, False).posted)

        assert into.reads(into.savings, _JAN_16) == Decimal("1000.00")
        assert into.reads(into.savings, _JAN_19) == Decimal("1200.00")

    @pytest.mark.parametrize("account, field, said", [
        ("into", "opening_answer_to", "Not in the $1,000.00 you opened Savings with on Jan 16."),
        (
            "out_of", "opening_answer_from",
            "Not yet out of the $1,000.00 you opened Savings with on Jan 16.",
        ),
    ])
    def test_a_no_is_kept_and_paid_asks_no_more(self, request, account, field, said):
        """Saved unpaid it says so with Change, and the one-click Paid goes straight through."""
        popup = request.getfixturevalue(account)

        popup.press("Save", **{field: _said(popup.savings, False).posted})

        assert is_projected(popup.row)
        assert f"{said} Change this answer for Savings" in popup.says()
        response = popup.client.post(f"/transfers/instance/{popup.row.id}/mark-done")
        assert response.status_code == 200
        db.session.expire_all()
        assert popup.row.status_id == _id(StatusEnum.DONE)

    def test_a_no_changed_to_a_yes_before_it_is_paid(self, into):
        """Change opens the question on the No."""
        into.press("Save", opening_answer_to=_said(into.savings, False).posted)

        into.press("Save", opening_answer_to=_said(into.savings, True).posted)

        assert into.row.status_id == _id(StatusEnum.DONE)
        assert into.reads(into.savings, _JAN_19) == Decimal("1000.00")

    def test_a_yes_beside_cancelled(self, into):
        """Refused in the popup, which says what to do."""
        response = into.press(
            "Save", opening_answer_to=_said(into.savings, True).posted,
            status_id=str(_id(StatusEnum.CANCELLED)),
        )

        assert response.status_code == 400
        assert "Answer No to cancel it." in _words(response.get_data(as_text=True))
        assert is_projected(into.row)

    def test_an_answer_about_an_opening_since_typed_again(self, into):
        """The page was drawn before it, so what it says is no answer about the new one."""
        response = into.press(
            "Save", opening_answer_to=_said(into.savings, False).posted,
        )
        assert response.status_code == 200
        stale = press(
            into.drawn(), "Save", opening_answer_to=_said(into.savings, True).posted,
        )
        stale.posted["opening_answer_to"] = [
            BalanceAnswer(account_opening_fact(into.savings.id).balance_id + 9999, True).posted,
        ]

        refused = stale.send(into.client)

        assert refused.status_code == 400
        assert "What the account was opened with has changed since it asked." in _words(
            refused.get_data(as_text=True),
        )
        db.session.expire_all()
        assert is_projected(into.row)


class TestPaidPressedElsewhere:
    """The grid's tick, the phone's Mark Paid, the palette and the Transfers page."""

    def test_it_opens_the_popup_on_the_question(self, into):
        """Nothing is saved; the popup has Status at Paid and says what it waits for."""
        response = into.client.post(f"/transfers/instance/{into.row.id}/mark-done")
        assert response.status_code == 400
        assert "askBeforePaid" in response.headers["HX-Trigger"]
        db.session.expire_all()
        assert is_projected(into.row)

        words = into.says("?paid_waits=1")
        assert (
            "Not marked Paid yet. Say whether this money was already in the $1,000.00 you "
            "opened Savings with on Jan 16."
        ) in words
        assert _INTO in words
        with pytest.raises(BrowserHoldsThePress, match="opening_answer_to"):
            into.press("Save", query="?paid_waits=1")

    def test_the_save_that_answers_does_what_was_pressed(self, into):
        """A No with Save marks it Paid, since Paid is what he pressed."""
        into.press(
            "Save", query="?paid_waits=1", opening_answer_to=_said(into.savings, False).posted,
        )

        assert into.row.status_id == _id(StatusEnum.DONE)
        assert into.reads(into.savings, _JAN_19) == Decimal("1200.00")

    def test_the_first_answer_is_required_as_it_is_drawn(self, into):
        """No script has run on a popup just opened, so the page itself says so."""
        assert "required data-held-by-paid" in into.drawn("?paid_waits=1")
        assert "required data-held-by-paid" not in into.drawn()

    def test_answered_on_another_page_since(self, into):
        """The popup opens as it would for anyone, Status where it is."""
        into.press("Save", opening_answer_to=_said(into.savings, False).posted)

        assert "Not marked Paid yet" not in into.says("?paid_waits=1")


class TestASaveThePopupWasNotDrawnFor:
    """Planned for Jan 19, so it asks nothing, until a day typed beside Paid is Jan 16."""

    def test_the_question_comes_with_what_he_typed_left_alone(self, popup):
        """Only the reason and the question are sent: the date he typed stays in its box."""
        popup.plan(popup.checking, popup.savings, _JAN_19)

        response = popup.press("Paid", due_date=_JAN_16.isoformat())

        assert response.status_code == 400
        assert response.headers["HX-Retarget"] == "#popup-refusal"
        assert response.headers["HX-Reswap"] == "innerHTML show:.txn-full-edit-content:top"
        page = response.get_data(as_text=True)
        assert f'hx-swap-oob="beforeend:#opening-questions-{popup.row.id}"' in page
        assert f'id="opening-questions-{popup.row.id}"' in popup.drawn()
        assert _INTO in _words(page) and "required data-held-by-paid" in page
        assert "due_date" not in page
        assert is_projected(popup.row)

    def test_one_already_on_the_page_is_not_sent_twice(self, into):
        """A press no script held: the question stands there, so only the reason is sent."""
        sent = press(into.drawn(), "Save")
        sent.posted["status_id"] = [str(_id(StatusEnum.DONE))]

        response = sent.send(into.client)

        assert response.status_code == 400
        page = response.get_data(as_text=True)
        assert "Not marked Paid yet." in page and "hx-swap-oob" not in page


class TestWhatShowsAfterwards:
    """Paid.  Under each account's day stands what its opening is said to have had."""

    @pytest.mark.parametrize("account, already, says", [
        ("into", True, "Already in the $1,000.00 you opened Savings with on Jan 16."),
        ("into", False, "Came in after you opened Savings with $1,000.00 on Jan 16."),
        ("out_of", True, "Already out of the $1,000.00 you opened Savings with on Jan 16."),
        ("out_of", False, "Went out after you opened Savings with $1,000.00 on Jan 16."),
    ])
    def test_what_he_said(self, request, account, already, says):
        """In plain words, with Change, and the question itself put away."""
        popup = request.getfixturevalue(account)
        popup.pays(_said(popup.savings, already))

        shows = popup.says()
        assert f"{says} Change this answer for Savings" in shows
        assert "with on Jan 16?" not in shows

    @pytest.mark.parametrize("arrives, says", [
        (True, "Counted on top of the $1,000.00 you opened Savings with on Jan 16."),
        (False, "Taken off the $1,000.00 you opened Savings with on Jan 16."),
    ])
    def test_one_never_asked_about(self, popup, arrives, says):
        """Planned for Jan 17: the page says how it counts, and he can say otherwise."""
        accounts = (popup.checking, popup.savings)
        popup.plan(*(accounts if arrives else reversed(accounts)), _JAN_17)
        popup.pays()
        assert f"{says} Change this answer for Savings" in popup.says()

        field = "opening_answer_to" if arrives else "opening_answer_from"
        popup.press("Save", **{field: _said(popup.savings, True).posted})

        assert popup.reads(popup.savings, _JAN_19) == Decimal("1000.00")
        assert says not in popup.says()

    def test_a_yes_has_no_guessed_day(self, into):
        """The money counts from the opening, so no other day is worked out for it."""
        into.pays(_said(into.savings, False))
        assert "01-19 (a guess)" in into.says()
        into.press("Save", opening_answer_to=_said(into.savings, True).posted)

        words = into.says()
        assert "Already in the $1,000.00" in words
        assert words.count("(a guess)") == 1

    @pytest.mark.parametrize("already", [True, False])
    @pytest.mark.parametrize("account, field", [
        ("into", "opening_answer_to"), ("out_of", "opening_answer_from"),
    ])
    def test_undone_with_the_question_open(self, request, account, field, already):
        """Change, an answer, then Undo: the payment goes, and what was said over it with it.

        Every button posts the open question.  Heard, a Yes would mark it Paid again.
        """
        popup = request.getfixturevalue(account)
        popup.pays(_said(popup.savings, True))

        response = popup.press(
            "Undo payment", **{field: _said(popup.savings, already).posted},
        )

        assert response.status_code == 200
        assert is_projected(popup.row)
        assert (popup.row.after_balance_id, popup.row.paying_after_balance_id) == (None, None)

    def test_a_yes_shows_beside_the_line_its_bank_posted_later(self, into):
        """Savings' own line of Jan 17: it was in the $1,000.00 all the same, and he may say no."""
        into.pays(_said(into.savings, True))
        transfer_service.update_transfer(into.row.id, into.row.user_id, side_days=(
            SideDay(into.savings.id, an_observed_day(_JAN_17)),
        ))
        db.session.commit()
        assert into.reads(into.savings, _JAN_19) == Decimal("1000.00")
        assert "Already in the $1,000.00 you opened Savings with" in into.says()

        into.press("Save", opening_answer_to=_said(into.savings, False).posted)

        assert into.reads(into.savings, _JAN_16) == Decimal("1000.00")
        assert into.reads(into.savings, _JAN_17) == Decimal("1200.00")

    def test_a_save_that_changes_nothing_says_nothing(self, into):
        """Shut, the question posts no answer."""
        into.pays(_said(into.savings, True))

        assert "opening_answer_to" not in press(into.drawn(), "Save").posted
        assert into.press("Save", notes="Moved").status_code == 200
        assert into.reads(into.savings, _JAN_19) == Decimal("1000.00")

    def test_a_day_typed_for_the_other_account_waits_for_the_answer(self, into):
        """Paid before the app asked, it still asks, and that day needs to know."""
        into.pays(_said(into.savings, False))
        as_paid_before_it_asked(into.row, into.savings)
        db.session.commit()
        assert _INTO in into.says()

        response = into.press("Save", settled_on_from=_JAN_17.isoformat())

        assert response.status_code == 400
        assert (
            "Nothing was saved. Say whether this money was already in the $1,000.00"
        ) in _words(response.get_data(as_text=True))
        assert into.press("Save", notes="No day").status_code == 200

    def test_the_account_whose_day_he_gave_says_nothing(self, into):
        """Jan 17 typed for savings is the answer, so nothing is asked of it."""
        into.pays(side_days=(SideDay(into.savings.id, an_entered_day(_JAN_17)),))

        assert "you opened Savings with" not in into.says()


def test_an_opening_of_another_year_says_which(popup):
    """The year stands beside the day once it is not this one."""
    popup.plan(popup.checking, popup.savings)
    with _held_at(_JAN_19 + timedelta(days=365)):
        question, = transfer_service.opening_questions(
            popup.row, BalanceContext.build(popup.row.user_id).calendar(),
        )
        assert question.opened_on_in_words == "Jan 16, 2026"
