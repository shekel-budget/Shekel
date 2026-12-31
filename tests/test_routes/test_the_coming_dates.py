"""
Shekel Budget App -- the list of what is due next is what the save leaves

Step#5216, its task#5690 (**ruling#5860**).  An edit page lists the occurrences still to be
paid with the dates the save would leave them, and names the one that takes the date typed.
Each case states the list by hand and reads it off the fragment the page fetches, then saves
the same form and holds the rows to it: a list that parts from its save fails here, whichever
of the two is wrong.

Paydays are Jan 2, Jan 16, Jan 30, Feb 13, Feb 27, Mar 13, Mar 27, Apr 10, Apr 24 and May 8,
whose paycheck ends May 21; today is Feb 16.  Each case is monthly on the 25th from Feb 25
unless it says otherwise, so its rows are Feb 25 (the 1st place), Mar 25 (2nd) and Apr 25
(3rd), over a $100.00 bill and over a transfer to savings.
"""

from datetime import date

import pytest

from app import ref_cache
from app.enums import (
    LeftoverAnswerEnum,
    PeriodPlacementEnum,
    RecurrenceUnitEnum,
    TxnTypeEnum,
)
from app.extensions import db
from app.services.saved_money_day import money_day_of
from tests._cards import add_card
from tests._definition_edits import delete_by_its_popover, edit_door, save_edit
from tests._held_clock import held_at
from tests._recurring_items import (
    every_row_of,
    monthly_bill,
    monthly_item,
    monthly_transfer,
    row_answering,
)
from tests.test_routes._coming_dates_list import asked_of, listed_by, listing_of
from tests.test_routes.test_a_line_re_dated import _pay
from tests.test_routes.test_a_loans_start_keeps_each_place import _loan
from tests.test_routes.test_card_books_open_inside_a_paycheck import _card_opened
from tests.test_routes.test_card_repeating_row_dated_when_it_came_on import (
    _EVERY_PAYCHECK,
    _set_up,
)
from tests.test_routes.test_card_repeating_row_moved import _move
from tests.test_routes.test_the_next_due_pick import _press

_FEB_25 = date(2026, 2, 25)
_MAR_25 = date(2026, 3, 25)
_APR_25 = date(2026, 4, 25)


@pytest.fixture(name="on_feb_16", autouse=True)
def _on_feb_16():
    """Today is Feb 16, inside Feb 13's paycheck."""
    with held_at(date(2026, 2, 16)):
        yield


@pytest.fixture(name="kind", params=["bill", "transfer"])
def _kind(request):
    """Which edit form the case is over."""
    return request.param


def _short(day):
    """*day* as a case writes it: ``"Feb 25"``."""
    return None if day is None else f"{day:%b %-d}"


def _pairs(listed):
    """The list as ``(due now, due once saved)``."""
    return [(_short(one.due_now), _short(one.due_after)) for one in listed.dates]


def _moves_on(row):
    """The day *row*'s money moves where a closed bank moves it off its due day, or ``None``."""
    return None if money_day_of(row) == row.due_date else money_day_of(row)


def _holds(client, definition, expected, **typed):
    """Assert the list is *expected*, then that saving the same form leaves just those rows.

    The save posts the dot the list marks, as the page does, the app's own choice included.
    *expected* is ``(due now, due once saved)`` pairs.  A date past the saved paychecks has no
    paycheck to sit in, so no row of its own yet: the list holds it and the save cannot.  The
    day the list says each one's money moves is held to the saved row's too (step#1253).
    """
    listed = listed_by(client, definition, **typed)
    assert listed.refusal is None
    assert _pairs(listed) == expected

    posted = {name: value for name, value in typed.items() if name != "next_due_taken_by"}
    if listed.marked:
        posted["next_due_taken_by"] = str(listed.marked[0])
    save_edit(client, definition, **posted)

    assert sorted(
        (
            (row.occurs_on, row.pay_period.start_date, _moves_on(row))
            for row in every_row_of(definition).values()
            if not row.is_deleted and not row.status.is_immutable
        ), key=lambda row: row[:2],
    ) == [
        (one.due_after, one.paycheck, one.moves_on) for one in listed.dates
        if one.paycheck is not None
    ]
    return listed


def _takes_it(listed):
    """The place that takes the date typed, and the ones the owner may pick."""
    return listed.marked, listed.dots


@pytest.mark.usefixtures("seed_periods")
class TestTheDatesAreTheSaves:
    """What each coming one's date becomes, and that the save agrees."""

    def test_nothing_changed(self, auth_client, seed_user, kind):
        """The five next ones, on their own dates; May's and June's have no paycheck yet."""
        listed = _holds(auth_client, monthly_item(seed_user, kind, _FEB_25), [
            ("Feb 25", "Feb 25"), ("Mar 25", "Mar 25"), ("Apr 25", "Apr 25"),
            ("May 25", "May 25"), ("Jun 25", "Jun 25"),
        ])

        assert [one.paycheck is None for one in listed.dates] == [
            False, False, False, True, True,
        ]
        assert _takes_it(listed) == ([], [])

    def test_a_date_months_ahead(self, auth_client, seed_user, kind):
        """Apr 20 typed: the two before it stay, April's takes it, the later ones follow."""
        listed = _holds(auth_client, monthly_item(seed_user, kind, _FEB_25), [
            ("Feb 25", "Feb 25"), ("Mar 25", "Mar 25"), ("Apr 25", "Apr 20"),
            ("May 25", "May 20"), ("Jun 25", "Jun 20"),
        ], starts_on="2026-04-20")

        assert _takes_it(listed) == ([3], [1, 2, 3])

    def test_the_first_one_picked_for_it(self, auth_client, seed_user, kind):
        """The same date for February's: April's is due Jun 20, past the saved paychecks."""
        listed = _holds(auth_client, monthly_item(seed_user, kind, _FEB_25), [
            ("Feb 25", "Apr 20"), ("Mar 25", "May 20"), ("Apr 25", "Jun 20"),
            ("May 25", "Jul 20"), ("Jun 25", "Aug 20"),
        ], starts_on="2026-04-20", next_due_taken_by="1")

        assert _takes_it(listed) == ([1], [1, 2, 3])

    def test_the_day_a_later_one_leaves(self, auth_client, seed_user, kind):
        """Mar 25 typed for February's: March's follows to Apr 25, so Mar 25 is free."""
        listed = _holds(auth_client, monthly_item(seed_user, kind, _FEB_25), [
            ("Feb 25", "Mar 25"), ("Mar 25", "Apr 25"), ("Apr 25", "May 25"),
            ("May 25", "Jun 25"), ("Jun 25", "Jul 25"),
        ], starts_on="2026-03-25", next_due_taken_by="1")

        assert _takes_it(listed) == ([1], [1, 2])

    def test_a_date_gone_by(self, auth_client, seed_user, kind):
        """Feb 10 typed on Feb 16 is "the 10th": February's keeps Feb 25, with no pick."""
        listed = _holds(auth_client, monthly_item(seed_user, kind, _FEB_25), [
            ("Feb 25", "Feb 25"), ("Mar 25", "Mar 10"), ("Apr 25", "Apr 10"),
            ("May 25", "May 10"), ("Jun 25", "Jun 10"),
        ], starts_on="2026-02-10")

        assert _takes_it(listed) == ([], [])

    def test_a_paid_and_a_deleted_one(self, auth_client, seed_user, kind):
        """February is paid and March deleted: neither is listed, and neither comes back."""
        paying = monthly_item(seed_user, kind, _FEB_25)
        _pay(auth_client, row_answering(paying, _FEB_25))
        delete_by_its_popover(auth_client, row_answering(paying, _MAR_25))

        _holds(auth_client, paying, [
            ("Apr 25", "Apr 28"), ("May 25", "May 28"), ("Jun 25", "Jun 28"),
            ("Jul 25", "Jul 28"), ("Aug 25", "Aug 28"),
        ], starts_on="2026-04-28")

    def test_one_moved_by_hand(self, auth_client, seed_user, seed_periods, kind):
        """April put in Apr 10's paycheck stays there, on its own day."""
        paying = monthly_item(seed_user, kind, _FEB_25)
        _move(auth_client, row_answering(paying, _APR_25), seed_periods[7])

        listed = _holds(auth_client, paying, [
            ("Feb 25", "Feb 28"), ("Mar 25", "Mar 28"), ("Apr 25", "Apr 25"),
            ("May 25", "May 28"), ("Jun 25", "Jun 28"),
        ], starts_on="2026-02-28")

        assert listed.dates[2].paycheck == seed_periods[7].start_date

    def test_an_end_date(self, auth_client, seed_user, kind):
        """Stopped on Mar 31 the list ends at March's, and April's row goes."""
        _holds(auth_client, monthly_item(seed_user, kind, _FEB_25), [
            ("Feb 25", "Feb 25"), ("Mar 25", "Mar 25"),
        ], recurrence_end_mode="on_date", end_date="2026-03-31")

    def test_an_end_taken_away(self, auth_client, seed_user, kind):
        """Twice only, then for good: April's was in no plan, so it has no date now."""
        paying = monthly_item(seed_user, kind, _FEB_25)
        save_edit(
            auth_client, paying,
            recurrence_end_mode="after_occurrences", max_occurrences="2",
        )

        _holds(auth_client, paying, [
            ("Feb 25", "Feb 25"), ("Mar 25", "Mar 25"), (None, "Apr 25"),
            (None, "May 25"), (None, "Jun 25"),
        ], recurrence_end_mode="never")

    def test_the_list_goes_on_past_the_one_typed_for(self, auth_client, seed_user, kind):
        """From Jan 25, still unpaid: April's is the 4th, so two after it make six."""
        listed = _holds(auth_client, monthly_item(seed_user, kind, date(2026, 1, 25)), [
            ("Jan 25", "Jan 25"), ("Feb 25", "Feb 25"), ("Mar 25", "Mar 25"),
            ("Apr 25", "Apr 20"), ("May 25", "May 20"), ("Jun 25", "Jun 20"),
        ], starts_on="2026-04-20")

        assert _takes_it(listed) == ([4], [1, 2, 3, 4])

    def test_an_archived_one(self, auth_client, seed_user, kind):
        """Its unpaid rows are hidden and still owed once it is brought back."""
        paying = monthly_item(seed_user, kind, _FEB_25)
        _press(auth_client, paying, "archive")

        listed = listed_by(auth_client, paying, starts_on="2026-03-28")

        assert _pairs(listed) == [
            ("Feb 25", "Feb 25"), ("Mar 25", "Mar 28"), ("Apr 25", "Apr 28"),
            ("May 25", "May 28"), ("Jun 25", "Jun 28"),
        ]

    def test_a_loans_own_payment(self, auth_client, seed_user):
        """Due the 25th into a loan due the 1st: any save of it puts it on the loan's days.

        The loan's next installment is Mar 1, March's; February's 1st has passed, so
        February stays on the 25th.
        """
        paying = monthly_transfer(
            seed_user, _loan(seed_user, date(2025, 12, 10)), _FEB_25, price="100.00",
        )

        _holds(auth_client, paying, [
            ("Feb 25", "Feb 25"), ("Mar 25", "Mar 1"), ("Apr 25", "Apr 1"),
            ("May 25", "May 1"), ("Jun 25", "Jun 1"),
        ], name="Renamed")


class TestABillMovedOntoACard:
    """The page knows whose form it is, so a move is dated from today (finding#4884).

    A bill every paycheck, moved from checking on Jan 22 to a card whose books open Jan 20.
    Jan 16's paycheck keeps its bill either way: it comes onto the card today, after the
    opening, so it is due today (ruling#4836).
    """

    @pytest.mark.parametrize("ended", [False, True], ids=["its row there", "none yet"])
    @pytest.mark.usefixtures("seed_periods")
    def test_the_paycheck_in_progress_is_listed(self, seed_user, request, ended):
        """*ended*: it stopped on Jan 10, and the move starts it again."""
        with held_at(date(2026, 1, 22)):
            client = request.getfixturevalue("auth_client")
            card = _card_opened(seed_user, date(2026, 1, 20))
            bill = _set_up(
                client, seed_user, seed_user["account"], _EVERY_PAYCHECK,
                starts_on="2026-01-02",
            )
            for row in every_row_of(bill).values():
                if row.occurs_on == date(2026, 1, 2):
                    _pay(client, row)
            if ended:
                save_edit(client, bill, recurrence_end_mode="on_date", end_date="2026-01-10")
            moved = {"account_id": str(card.id), "recurrence_end_mode": "never"}

            listed = listed_by(client, bill, **moved)
            assert [_short(one.due_after) for one in listed.dates] == [
                "Jan 22", "Jan 30", "Feb 13", "Feb 27", "Mar 13",
            ]
            assert [one.due_now is None for one in listed.dates] == [ended] * 5

            save_edit(client, bill, **moved)
            assert [
                row.due_date for row in sorted(
                    every_row_of(bill).values(), key=lambda row: row.occurs_on,
                )
                if not row.is_deleted and not row.status.is_immutable
            ][:5] == [one.due_after for one in listed.dates]


@pytest.mark.usefixtures("seed_periods")
class TestASaveThatIsRefused:
    """The list says why, in the save's own words, and shows no dates."""

    def test_a_date_past_the_end(self, auth_client, seed_user, kind):
        """Stopped on Mar 31 with Apr 20 typed."""
        listed = listed_by(
            auth_client, monthly_item(seed_user, kind, _FEB_25), starts_on="2026-04-20",
            recurrence_end_mode="on_date", end_date="2026-04-10",
        )

        assert (listed.refusal, listed.dates) == ((
            "This stops repeating on Apr 10, 2026, before its next due date, "
            "Apr 20, 2026. Choose an earlier due date or a later end date."
        ), [])


#: Feb 28, Mar 28 and Jun 28, 2026 are a Saturday, a Saturday and a Sunday; Apr 28 and May 28
#: are open days.  The day each one's money moves, by which way it goes.
_FROM_FEB_28 = {
    "false": [date(2026, 3, 2), date(2026, 3, 30), None, None, date(2026, 6, 29)],
    "true": [date(2026, 2, 27), date(2026, 3, 27), None, None, date(2026, 6, 26)],
}


@pytest.mark.usefixtures("seed_periods")
class TestWhenAClosedBankTakesIt:
    """The day its money moves beside each due day its bank is closed (**ruling#7744**)."""

    @pytest.mark.parametrize("before", ["true", "false"])
    def test_the_way_the_form_says_before_it_is_saved(
        self, auth_client, seed_user, kind, before,
    ):
        """Each closed day and no other, those past the saved paychecks too, then the save's."""
        listed = _holds(
            auth_client, monthly_item(seed_user, kind, date(2026, 2, 28)),
            [(day, day) for day in ("Feb 28", "Mar 28", "Apr 28", "May 28", "Jun 28")],
            business_day_before=before,
        )

        assert [one.moves_on for one in listed.dates] == _FROM_FEB_28[before]
        first = _FROM_FEB_28[before][0]
        assert f"Feb 28, 2026 comes out {first:%a, %b %-d} Feb 27 paycheck" in listed.text

    def test_a_form_that_does_not_ask_leaves_the_stored_way(self, auth_client, seed_user, kind):
        """The question turned off posts nothing, and the list reads the stored answer."""
        item = monthly_item(seed_user, kind, date(2026, 2, 28))
        item.business_day_before = True
        db.session.commit()
        asked = asked_of(auth_client, item)
        del asked["business_day_before"]

        page = auth_client.get(f"{edit_door(item)}/coming-dates", query_string=asked)

        assert [
            one.moves_on for one in listing_of(page.data.decode()).dates
        ] == _FROM_FEB_28["true"]

    @pytest.mark.parametrize("before", ["true", "false"])
    def test_a_date_typed(self, auth_client, seed_user, kind, before):
        """Mar 28 typed for the bill of Mar 25, a Wednesday: it and those after move to it."""
        listed = _holds(auth_client, monthly_item(seed_user, kind, _FEB_25), [
            ("Feb 25", "Feb 25"), ("Mar 25", "Mar 28"), ("Apr 25", "Apr 28"),
            ("May 25", "May 28"), ("Jun 25", "Jun 28"),
        ], starts_on="2026-03-28", business_day_before=before)

        assert [one.moves_on for one in listed.dates] == [None, *_FROM_FEB_28[before][1:]]

    def test_income_comes_in(self, auth_client, seed_user):
        """Rent he is paid, due Saturday, Feb 28."""
        income = monthly_item(seed_user, "bill", date(2026, 2, 28))
        income.transaction_type_id = ref_cache.txn_type_id(TxnTypeEnum.INCOME)
        db.session.commit()

        listed = listed_by(auth_client, income)

        assert "Feb 28, 2026 comes in Mon, Mar 2" in listed.text
        assert "comes out" not in listed.text

    def test_nothing_on_a_card_or_into_one(self, auth_client, seed_user):
        """A card counts each from its own date."""
        card = add_card(seed_user)
        db.session.commit()
        for make in (monthly_bill, monthly_transfer):
            listed = listed_by(auth_client, make(seed_user, card, date(2026, 2, 28)))
            assert [one.moves_on for one in listed.dates] == [None] * 5

    def test_nothing_for_an_envelope(self, auth_client, seed_user):
        """Made one on the form, before it is saved."""
        bill = monthly_item(seed_user, "bill", date(2026, 2, 28))

        listed = listed_by(auth_client, bill, leftover_answer_id=str(
            ref_cache.leftover_answer_id(LeftoverAnswerEnum.CARRIES_OVER),
        ))

        assert [one.moves_on for one in listed.dates] == [None] * 5

    def test_nothing_for_one_the_next_paycheck_pays(self, auth_client, seed_user, kind):
        """Funded from the first paycheck on or after its date, it moves with that payday."""
        listed = listed_by(
            auth_client, monthly_item(seed_user, kind, date(2026, 2, 28)),
            recurrence_placement=str(ref_cache.period_placement_id(
                PeriodPlacementEnum.PERIOD_STARTING_ON_OR_AFTER,
            )),
        )

        assert [one.moves_on for one in listed.dates] == [None] * 5

    @pytest.mark.parametrize("before", ["true", "false"])
    def test_one_left_under_an_older_repeat(self, auth_client, seed_user, kind, before):
        """Every paycheck from Mar 27 instead: February's is still due on a day of its own.

        Those of the new repeat are due when their paychecks begin, so no bank moves them.
        """
        listed = _holds(auth_client, monthly_item(seed_user, kind, date(2026, 2, 28)), [
            ("Feb 28", "Feb 28"), ("Mar 28", "Mar 27"), (None, "Apr 10"),
            (None, "Apr 24"), (None, "May 8"),
        ], recurrence_unit=str(ref_cache.recurrence_unit_id(RecurrenceUnitEnum.PERIOD)),
            starts_on="2026-03-27", next_due_taken_by="2", business_day_before=before)

        assert [one.moves_on for one in listed.dates] == [_FROM_FEB_28[before][0], *[None] * 4]

    @pytest.mark.parametrize("before", ["true", "false"])
    def test_one_changed_by_hand_stays_on_its_account(self, auth_client, seed_user, before):
        """The bill moved to a card, and February's, changed by hand, left on checking.

        The save asks about February's, so it is taken from checking on the day the form
        says, and the ones the save moves are the card's.
        """
        bill = monthly_item(seed_user, "bill", date(2026, 2, 28))
        row_answering(bill, date(2026, 2, 28)).is_override = True
        card = add_card(seed_user)
        db.session.commit()

        listed = listed_by(
            auth_client, bill, account_id=str(card.id), business_day_before=before,
        )

        assert [one.moves_on for one in listed.dates] == [_FROM_FEB_28[before][0], *[None] * 4]
