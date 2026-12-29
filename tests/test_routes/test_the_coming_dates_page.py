"""
Shekel Budget App -- what the list of coming dates says, offers and refuses to show

Step#5216, its task#5690 (**ruling#5860**, **ruling#6161**).  That the list's dates are the
save's is ``test_the_coming_dates.py``'s; this file holds the rest of the fragment: the
line above it, the dots it offers, what it folds away, how it reads a half-filled form, and
whose definition and accounts it answers for.

Paydays are Jan 2, Jan 16, Jan 30, Feb 13, Feb 27, Mar 13, Mar 27, Apr 10, Apr 24 and May 8,
whose paycheck ends May 21; today is Feb 16.  Each case is monthly on the 25th from Feb 25
unless it says otherwise: Feb 25 (the 1st place), Mar 25 (2nd) and Apr 25 (3rd).
"""

from datetime import date
from decimal import Decimal

import pytest

from app import ref_cache
from app.enums import TxnTypeEnum
from app.extensions import db
from tests._definition_edits import edit_door, save_edit
from tests._held_clock import held_at
from tests._recurring_items import empty_savings, monthly_item, monthly_transfer, row_answering
from tests._test_helpers import create_savings_account
from tests.test_routes._coming_dates_list import asked_of, listed_by, listing_of
from tests.test_routes.test_a_line_re_dated import _pay
from tests.test_routes.test_a_loans_start_keeps_each_place import _loan
from tests.test_routes.test_an_edit_keeps_a_leftover_row import _live_dates
from tests.test_routes.test_card_repeating_row_dated_when_it_came_on import (
    _EVERY_PAYCHECK,
    _EVERY_WEEK,
    _set_up,
)
from tests.test_routes.test_card_repeating_row_moved import _move

_FEB_15 = date(2026, 2, 15)
_FEB_25 = date(2026, 2, 25)
_MAR_25 = date(2026, 3, 25)
_APR_25 = date(2026, 4, 25)

#: What a form that does not say how it repeats is answered with.
_NOTHING_TO_PREVIEW = "No preview for this cadence"

pytestmark = pytest.mark.usefixtures("seed_periods")


@pytest.fixture(name="on_feb_16", autouse=True)
def _on_feb_16():
    """Today is Feb 16, inside Feb 13's paycheck."""
    with held_at(date(2026, 2, 16)):
        yield


@pytest.fixture(name="kind", params=["bill", "transfer"])
def _kind(request):
    """Which edit page the case is over."""
    return request.param


def _asked(client, definition, **question):
    """What the route answers to *question*, sent as it is."""
    return client.get(f"{edit_door(definition)}/coming-dates", query_string=question)


class TestTheLineAboveTheList:
    """It says what the dates below it are."""

    def test_nothing_changed(self, auth_client, seed_user, kind):
        """One date a line, and no columns to compare."""
        listed = listed_by(auth_client, monthly_item(seed_user, kind, _FEB_25))

        assert listed.title == "Due next:"
        assert "After you save" not in listed.text

    def test_a_date_typed_ahead(self, auth_client, seed_user, kind):
        """It asks which one the date is for, and the dots answer."""
        listed = listed_by(
            auth_client, monthly_item(seed_user, kind, _FEB_25), starts_on="2026-03-20",
        )

        assert listed.title == f"Which {kind} is due Mar 20, 2026?"
        assert "Due now After you save" in listed.text

    def test_income_is_not_called_a_bill(self, auth_client, seed_user):
        """A paycheck from a side job is "one"."""
        income = monthly_item(seed_user, "bill", _FEB_25)
        income.transaction_type_id = ref_cache.txn_type_id(TxnTypeEnum.INCOME)
        db.session.commit()

        listed = listed_by(auth_client, income, starts_on="2026-03-20")

        assert listed.title == "Which one is due Mar 20, 2026?"

    def test_a_date_gone_by(self, auth_client, seed_user, kind):
        """Feb 10 on Feb 16: the day alone, so there is nothing to pick."""
        listed = listed_by(
            auth_client, monthly_item(seed_user, kind, _FEB_25), starts_on="2026-02-10",
        )

        assert listed.title == (
            "Feb 10, 2026 has already passed, so it only sets which day this repeats on."
        )
        assert not listed.dots

    def test_a_change_of_how_often(self, auth_client, seed_user, kind):
        """Every second month, no date typed: February's is still due, so it starts in March.

        March's bill stays Mar 25 and May's, due May 25 already, stays May 25
        (**ruling#5684**); April's is due no more.  The new schedule can start with
        February's instead, so both have a dot.
        """
        listed = listed_by(
            auth_client, monthly_item(seed_user, kind, _FEB_25), interval_n="2",
        )

        assert listed.title == f"Which {kind} does the new schedule start with?"
        assert [(one.due_now, one.due_after) for one in listed.dates[:3]] == [
            (_FEB_25, _FEB_25), (_MAR_25, _MAR_25),
            (date(2026, 5, 25), date(2026, 5, 25)),
        ]
        assert (listed.dots, listed.marked) == ([1, 2], [2])

    def test_a_past_date_with_nothing_after_it(self, auth_client, seed_user, kind):
        """Stopping on Feb 20 with Feb 10 typed: the save says it changed no date."""
        paying = monthly_item(seed_user, kind, _FEB_25)
        _pay(auth_client, row_answering(paying, _FEB_25))

        listed = listed_by(
            auth_client, paying, starts_on="2026-02-10",
            recurrence_end_mode="on_date", end_date="2026-02-28",
        )

        assert "The next due date was not changed: Feb 10, 2026 has already passed" in (
            listed.text
        )
        assert "Nothing more is due." in listed.text


class TestTheDotsOffered:
    """Each is one the save would go ahead with, and the app's own choice is among them."""

    def test_a_day_another_one_holds_is_no_other_ones(
        self, auth_client, seed_user, seed_periods, kind,
    ):
        """April's put in Apr 10's paycheck by hand: Apr 25 is its day, so no other's.

        February's or March's picked for Apr 25 would leave two due that day, which the
        save refuses.
        """
        paying = monthly_item(seed_user, kind, _FEB_25)
        _move(auth_client, row_answering(paying, _APR_25), seed_periods[7])

        listed = listed_by(auth_client, paying, starts_on="2026-04-25")

        assert (listed.marked, listed.dots) == ([3], [3])

    def test_the_apps_choice_when_the_line_is_out_of_order(
        self, auth_client, seed_user, seed_periods, kind,
    ):
        """April's put by hand stays on Apr 25 while March's follows February's to Apr 28.

        Apr 26 is then nearest April's, though March's, due after that day, is ahead of it in
        the line.  The save gives it to April's, so the list marks April's and the dot posts.
        The list is in the order they are due: Mar 28, April's Apr 26, March's Apr 28.
        """
        paying = monthly_item(seed_user, kind, _FEB_25)
        _move(auth_client, row_answering(paying, _APR_25), seed_periods[7])
        save_edit(auth_client, paying, starts_on="2026-03-28", next_due_taken_by="1")
        assert _live_dates(paying) == [date(2026, 3, 28), _APR_25, date(2026, 4, 28)]

        listed = listed_by(auth_client, paying, starts_on="2026-04-26")
        assert (listed.marked, listed.dots) == ([3], [1, 3, 2])

        save_edit(auth_client, paying, starts_on="2026-04-26", next_due_taken_by="3")
        assert _live_dates(paying)[:3] == [
            date(2026, 3, 28), date(2026, 4, 26), date(2026, 4, 28),
        ]

    def test_a_pick_that_is_no_longer_possible(self, auth_client, seed_user, kind):
        """February's is paid in another tab after its dot was pressed: March's is marked."""
        paying = monthly_item(seed_user, kind, _FEB_25)
        _pay(auth_client, row_answering(paying, _FEB_25))

        listed = listed_by(
            auth_client, paying, starts_on="2026-03-20", next_due_taken_by="1",
        )

        assert listed.refusal is None
        assert listed.marked == [2]


class TestADateFarAhead:
    """The one it is for is seen in place, with the unchanged ones before it folded away."""

    def test_the_middle_is_folded(self, auth_client, seed_user):
        """Weekly from Wed Feb 18, Thu Apr 9 typed: the 8th, Apr 8's, takes it.

        Feb 18 and Feb 25 are shown, Mar 4 to Mar 25 folded, then Apr 1, Apr 9 and the two
        after it.
        """
        weekly = _set_up(
            auth_client, seed_user, seed_user["account"], _EVERY_WEEK,
            starts_on="2026-02-18",
        )

        listed = listed_by(auth_client, weekly, starts_on="2026-04-09")

        assert listed.marked == [8]
        assert listed.fold == "4 more, Mar 4, 2026 to Mar 25, 2026, not changed. Show them"
        assert [one.due_after for one in listed.dates] == [
            date(2026, 2, 18), date(2026, 2, 25),
            date(2026, 3, 4), date(2026, 3, 11), date(2026, 3, 18), date(2026, 3, 25),
            date(2026, 4, 1), date(2026, 4, 9), date(2026, 4, 16), date(2026, 4, 23),
        ]

    def test_a_short_list_folds_nothing(self, auth_client, seed_user):
        """The 5th of them is among the five the page always shows."""
        weekly = _set_up(
            auth_client, seed_user, seed_user["account"], _EVERY_WEEK,
            starts_on="2026-02-18",
        )

        listed = listed_by(auth_client, weekly, starts_on="2026-03-19")

        assert (listed.marked, listed.fold) == ([5], None)


class TestATransferMovedOntoALoan:
    """The save gives it the loan's dates, so the list shows them."""

    def test_its_dates_are_the_loans(self, auth_client, seed_user):
        """From Feb 15 to savings, February's paid, moved onto a loan due the 1st.

        March's payment is due Mar 1 and April's Apr 1; there is no date to type and no dot.
        """
        extra = monthly_transfer(seed_user, empty_savings(seed_user), _FEB_15, price="100.00")
        loan = _loan(seed_user, date(2025, 12, 10))
        _pay(auth_client, row_answering(extra, _FEB_15))
        moved = {"to_account_id": str(loan.id)}

        listed = listed_by(auth_client, extra, **moved)

        dates = [one.due_after for one in listed.dates]
        assert dates[:3] == [date(2026, 3, 1), date(2026, 4, 1), date(2026, 5, 1)]
        assert not listed.dots

        save_edit(auth_client, extra, **moved)
        assert _live_dates(extra) == [_FEB_15, *dates[:3]]


class TestAHalfFilledForm:
    """It is read as the save reads it."""

    def test_an_end_with_no_date_yet(self, auth_client, seed_user, kind):
        """"On a date" just chosen: one quiet line, as a create form shows."""
        paying = monthly_item(seed_user, kind, _FEB_25)

        listed = listed_by(
            auth_client, paying, recurrence_end_mode="on_date", end_date="",
        )

        assert (listed.text, listed.dates) == (_NOTHING_TO_PREVIEW, [])

    def test_a_cleared_limit_a_month(self, auth_client, seed_user):
        """Every paycheck, at most 1 a month: the box emptied, the save drops the limit.

        March is paid the 13th and the 27th, April the 10th and the 24th.
        """
        each = _set_up(
            auth_client, seed_user, seed_user["account"], _EVERY_PAYCHECK,
            starts_on="2026-03-13", max_per_month="1",
        )
        assert [one.due_after.day for one in listed_by(auth_client, each).dates[:3]] == [
            13, 10, 8,
        ]

        listed = listed_by(auth_client, each, max_per_month="")

        assert [one.due_after.day for one in listed.dates[:3]] == [13, 27, 10]

    def test_an_emptied_date_box(self, auth_client, seed_user, kind):
        """An empty box leaves the dates alone, so the list is the one it opened on."""
        paying = monthly_item(seed_user, kind, _FEB_25)

        assert listed_by(auth_client, paying, starts_on="") == listed_by(auth_client, paying)


class TestWhichFormsAskForIt:
    """An edit form whose definition has dates, and no other."""

    @pytest.mark.parametrize("door", ["/templates/new", "/transfers/new"])
    def test_a_create_form_keeps_its_preview(self, auth_client, door):
        """It describes a definition that is not there yet."""
        page = auth_client.get(door).data.decode()

        assert "data-preview-url=" in page
        assert "data-coming-dates-url" not in page

    def test_a_transfer_that_does_not_repeat_keeps_it_too(self, auth_client, seed_user):
        """It has no dates to list, and its route says so."""
        once = monthly_item(seed_user, "transfer", _FEB_25)
        question = asked_of(auth_client, once)
        db.session.delete(once.recurrence_rule)
        db.session.commit()

        assert "data-coming-dates-url" not in (
            auth_client.get(f"{edit_door(once)}/edit").data.decode()
        )
        answer = _asked(auth_client, once, **question)
        assert listing_of(answer.data.decode()).text == _NOTHING_TO_PREVIEW


class TestWhoseItIs:
    """Another owner's definition and another owner's account are both not found."""

    def test_another_owners_definition(
        self, auth_client, second_auth_client, seed_user, kind,
    ):
        """The same question is answered for its owner."""
        paying = monthly_item(seed_user, kind, _FEB_25)
        question = asked_of(auth_client, paying)

        assert _asked(second_auth_client, paying, **question).status_code == 404
        assert _asked(auth_client, paying, **question).status_code == 200

    def test_another_owners_account(
        self, auth_client, seed_user, seed_second_user, kind,
    ):
        """Named in each account box the form has."""
        paying = monthly_item(seed_user, kind, _FEB_25)
        question = asked_of(auth_client, paying)
        theirs = create_savings_account(
            seed_second_user, db.session, "Theirs", Decimal("1.00"),
        )
        db.session.commit()
        fields = ["account_id"] if kind == "bill" else ["from_account_id", "to_account_id"]

        for field in fields:
            asked = question | {field: str(theirs.id)}
            assert _asked(auth_client, paying, **asked).status_code == 404, field
        assert _asked(auth_client, paying, **question).status_code == 200
