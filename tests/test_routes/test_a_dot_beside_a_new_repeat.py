"""
Shekel Budget App -- a dot on the edit page is on the line of the bill it stands for

Step#5216, its task#6414 and that task's Decision.  A dot posts a place in the schedule there
is now.  Beside a change of how often a bill repeats, the list was numbered by the new
schedule: $100.00 on the 25th made every 2 months from Mar 28 had April's dot on "May 28", and
said nowhere that March 25's bill goes.  Each dot's line is the old bill, with what becomes of
it, and a bill that stays due whichever is picked has none.

Paydays are every other Friday from Nov 28, 2025; the last saved paycheck begins Jul 24, 2026.
Each case reads the list, saves with the dot it marks, and holds the bills left to the list,
over a $100.00 bill and over a transfer to savings.
"""

from datetime import date

import pytest

from app.enums import RecurrenceUnitEnum
from tests._definition_edits import delete_by_its_popover, save_edit
from tests._held_clock import signed_in_on
from tests._recurring_items import recurring_item, row_answering
from tests._test_helpers import rebuild_calendar
from tests.oracles.recurrence_baseline import ANNUAL, EVERY_PERIOD, MONTHLY, QUARTERLY
from tests.test_routes._coming_dates_list import listed_by
from tests.test_routes.test_a_change_of_rhythm import _repeats
from tests.test_routes.test_a_line_re_dated import _paid_from_books_opened_on, _pay
from tests.test_routes.test_an_answer_takes_the_whole_edit import _type_over
from tests.test_routes.test_an_edit_keeps_a_leftover_row import _live_dates
from tests.test_routes.test_the_list_and_its_save_agree import _agree, _noted, _short
from tests.test_routes.test_the_next_due_box import _refused_with

_MONTH = RecurrenceUnitEnum.MONTH
_MAR_15 = date(2026, 3, 15)
_FEB_25 = date(2026, 2, 25)
_MAR_25 = date(2026, 3, 25)
_APR_25 = date(2026, 4, 25)


def _every_2_months():
    """What the "Repeats" controls post for every 2 months."""
    return _repeats(_MONTH, 2)


@pytest.fixture(name="paychecks", autouse=True)
def _paychecks(seed_user):
    """The module docstring's 18 paychecks."""
    rebuild_calendar(seed_user["user"].id, date(2025, 11, 28), 18, 14)


@pytest.fixture(name="kind", params=["bill", "transfer"])
def _kind(request):
    """Whose edit form the case is over."""
    return request.param


@pytest.fixture(name="monthly")
def _monthly(auth_client, seed_user, kind):
    """$100.00 on the 25th from February's, which is paid, on Mar 15."""
    paying = recurring_item(seed_user, kind, MONTHLY, _FEB_25, "100.00")
    with signed_in_on(auth_client, _MAR_15):
        _pay(auth_client, row_answering(paying, _FEB_25))
        yield paying


def _lines(listed, how_many):
    """The first *how_many* lines as ``(its dot, due now, due once saved)``."""
    return [
        (one.dot, _short(one.due_now), _short(one.due_after))
        for one in listed.dates[:how_many]
    ]


class TestEachDotIsItsOwnBill:
    """The table of the Decision, each line and each save."""

    def test_the_bill_the_date_replaces(self, auth_client, monthly):
        """Every 2 months from Mar 28: March's is due Mar 28, and April's goes."""
        typed = {"starts_on": "2026-03-28"} | _every_2_months()
        listed = _agree(auth_client, monthly, **typed)

        assert _lines(listed, 3) == [
            (2, "Mar 25", "Mar 28"), (3, "Apr 25", None), (None, None, "May 28"),
        ]
        assert listed.marked == [2]
        assert "no longer due" in listed.text
        assert _live_dates(monthly) == [
            _FEB_25, date(2026, 3, 28), date(2026, 5, 28), date(2026, 7, 28),
        ]

    def test_the_next_one_picked(self, auth_client, monthly):
        """April's dot: March 25's is still due, and April's is due Mar 28."""
        listed = _agree(
            auth_client, monthly, starts_on="2026-03-28", next_due_taken_by="3",
            **_every_2_months(),
        )

        assert _lines(listed, 3) == [
            (2, "Mar 25", "Mar 25"), (3, "Apr 25", "Mar 28"), (None, None, "May 28"),
        ]
        assert listed.marked == [3]
        assert _live_dates(monthly) == [
            _FEB_25, _MAR_25, date(2026, 3, 28), date(2026, 5, 28), date(2026, 7, 28),
        ]

    @pytest.mark.parametrize("pick, lines, left", [
        (None, [
            (2, "Mar 25", "Mar 25"), (3, "Apr 25", "Apr 28"), (4, "May 25", None),
            (None, None, "Jun 28"),
        ], [_MAR_25, date(2026, 4, 28), date(2026, 6, 28)]),
        ("2", [
            (3, "Apr 25", None), (2, "Mar 25", "Apr 28"), (4, "May 25", None),
            (None, None, "Jun 28"),
        ], [date(2026, 4, 28), date(2026, 6, 28)]),
        ("4", [
            (2, "Mar 25", "Mar 25"), (3, "Apr 25", "Apr 25"), (4, "May 25", "Apr 28"),
            (None, None, "Jun 28"),
        ], [_MAR_25, _APR_25, date(2026, 4, 28), date(2026, 6, 28)]),
    ], ids=["the app's own", "the one before", "the one after"])
    def test_one_on_each_side(self, auth_client, monthly, pick, lines, left):
        """Every 2 months from Apr 28: April's by itself, or March's, or May's."""
        typed = {"starts_on": "2026-04-28"} | _every_2_months()
        if pick is not None:
            typed["next_due_taken_by"] = pick
        listed = _agree(auth_client, monthly, **typed)

        assert _lines(listed, 4) == lines
        assert _live_dates(monthly) == [_FEB_25, *left]

    def test_the_date_box_left_alone(self, auth_client, monthly):
        """March's picked to start it: April's goes, and May 25 and July 25 do not move."""
        listed = _agree(auth_client, monthly, next_due_taken_by="2", **_every_2_months())

        assert _lines(listed, 4) == [
            (2, "Mar 25", "Mar 25"), (3, "Apr 25", None), (None, "May 25", "May 25"),
            (None, "Jul 25", "Jul 25"),
        ]
        assert _live_dates(monthly) == [
            _FEB_25, _MAR_25, date(2026, 5, 25), date(2026, 7, 25),
        ]

    def test_two_bills_and_one_day(self, auth_client, seed_user, kind):
        """Mar 6 and Mar 20 unpaid, monthly from Mar 20: Mar 6's takes it and Mar 20's goes."""
        paying = recurring_item(seed_user, kind, EVERY_PERIOD, date(2026, 2, 20), "100.00")
        with signed_in_on(auth_client, date(2026, 3, 8)):
            _pay(auth_client, row_answering(paying, date(2026, 2, 20)))
            typed = {"starts_on": "2026-03-20"} | _repeats(_MONTH)
            picked = listed_by(auth_client, paying, next_due_taken_by="3", **typed)
            assert _lines(picked, 3) == [
                (2, "Mar 6", "Mar 6"), (3, "Mar 20", "Mar 20"), (None, None, "Apr 20"),
            ]

            listed = _agree(auth_client, paying, **typed)

            assert _lines(listed, 3) == [
                (2, "Mar 6", "Mar 20"), (3, "Mar 20", None), (None, None, "Apr 20"),
            ]
            assert _live_dates(paying)[:3] == [
                date(2026, 2, 20), date(2026, 3, 20), date(2026, 4, 20),
            ]

    def test_a_bill_the_new_schedule_has_too(self, auth_client, seed_user, kind):
        """Due Mar 20, made every paycheck on Jan 19: Mar 6 is new, and Mar 20 does not move.

        February's is paid.  One bill was listed twice, once as going to Mar 6.
        """
        paying = recurring_item(seed_user, kind, MONTHLY, date(2026, 2, 20), "100.00")
        with signed_in_on(auth_client, date(2026, 1, 19)):
            _pay(auth_client, row_answering(paying, date(2026, 2, 20)))

            listed = _agree(auth_client, paying, **_repeats(RecurrenceUnitEnum.PERIOD))

            assert _lines(listed, 3) == [
                (2, None, "Mar 6"), (None, "Mar 20", "Mar 20"), (None, None, "Apr 3"),
            ]

    def test_a_later_new_date_on_a_bills_own_day(self, auth_client, monthly):
        """Every 2 weeks from Apr 11, March's picked: Apr 25's is due that day still, once."""
        listed = _agree(
            auth_client, monthly, starts_on="2026-04-11", next_due_taken_by="2",
            **_repeats(RecurrenceUnitEnum.WEEK, 2),
        )

        assert _lines(listed, 9) == [
            (2, "Mar 25", "Apr 11"), (3, "Apr 25", "Apr 25"), (None, None, "May 9"),
            (None, None, "May 23"), (None, None, "Jun 6"),
        ]


class TestOneThatStaysWhateverIsPicked:
    """It has no dot beside a new repeat, and says "no change"."""

    @pytest.fixture(name="quarterly")
    def _quarterly(self, auth_client, seed_user, kind):
        """$100.00 due Jan 20 and unpaid, every 3 months; Feb 7, its paycheck over."""
        paying = recurring_item(seed_user, kind, QUARTERLY, date(2026, 1, 20), "100.00")
        with signed_in_on(auth_client, date(2026, 2, 7)):
            yield paying

    def test_one_left_from_an_ended_paycheck(self, auth_client, quarterly):
        """Made monthly from Feb 25: January's is still owed, and April's is due Feb 25."""
        listed = _agree(auth_client, quarterly, starts_on="2026-02-25", **_repeats(_MONTH))

        assert _lines(listed, 3) == [
            (None, "Jan 20", "Jan 20"), (2, "Apr 20", "Feb 25"), (None, None, "Mar 25"),
        ]
        assert _live_dates(quarterly)[:3] == [
            date(2026, 1, 20), _FEB_25, _MAR_25,
        ]

    def test_it_cannot_be_posted_either(self, auth_client, quarterly):
        """A page from before it was left over posts its dot: refused, with nothing changed."""
        before = _live_dates(quarterly)
        _refused_with(
            auth_client, quarterly,
            "The one you picked can't be the one due Feb 25, 2026: it has been paid, deleted "
            "or changed since, its paycheck has ended, or an earlier one is due after that day.",
            starts_on="2026-02-25", next_due_taken_by="1", **_repeats(_MONTH),
        )
        assert _live_dates(quarterly) == before

    def test_the_same_repeat_still_moves_it(self, auth_client, quarterly):
        """Every 3 months still, Feb 25 typed: January's has a dot, and picking it moves it."""
        listed = _agree(
            auth_client, quarterly, starts_on="2026-02-25", next_due_taken_by="1",
        )

        assert _lines(listed, 2) == [(1, "Jan 20", "Feb 25"), (2, "Apr 20", "May 25")]
        assert _live_dates(quarterly) == [_FEB_25, date(2026, 5, 25)]

    def test_one_with_a_note(self, auth_client, monthly):
        """April's has a note, so the save keeps it: no dot, where a plain one has one."""
        _noted(auth_client, row_answering(monthly, _APR_25))

        listed = _agree(
            auth_client, monthly, starts_on="2026-03-28", **_every_2_months(),
        )

        assert _lines(listed, 3) == [
            (2, "Mar 25", "Mar 28"), (None, "Apr 25", "Apr 25"), (None, None, "May 28"),
        ]

    def test_the_marked_one_with_a_note(self, auth_client, monthly):
        """March's own has the note: it stays, and Mar 28 is one more, in place of nothing."""
        _noted(auth_client, row_answering(monthly, _MAR_25))

        listed = _agree(
            auth_client, monthly, starts_on="2026-03-28", **_every_2_months(),
        )

        assert _lines(listed, 3) == [
            (None, "Mar 25", "Mar 25"), (2, None, "Mar 28"), (3, "Apr 25", None),
        ]
        assert _live_dates(monthly)[:3] == [_FEB_25, _MAR_25, date(2026, 3, 28)]

    @pytest.mark.parametrize("pick, first_lines", [
        ("2", [(2, "Mar 25", "Mar 28"), (3, "Apr 25", "Apr 25")]),
        ("3", [(2, "Mar 25", "Mar 25"), (3, None, "Mar 28"), (None, "Apr 25", "Apr 25")]),
    ])
    def test_one_the_save_asks_about(self, auth_client, monthly, pick, first_lines):
        """April's at $123.45: the save asks whether to keep it, so it can still be picked."""
        _type_over(auth_client, row_answering(monthly, _APR_25), "123.45")

        listed = listed_by(
            auth_client, monthly, starts_on="2026-03-28", next_due_taken_by=pick,
            **_every_2_months(),
        )

        assert _lines(listed, len(first_lines)) == first_lines
        assert "You changed Apr 25, 2026 by hand" in listed.text


class TestWhereNoneCanBePicked:
    """The new schedule's first line names the bill whose place it takes there too.

    :mod:`tests.test_routes.test_a_loans_change_of_rhythm` holds a loan's own payment to it.
    """

    def test_after_a_date_gone_by(self, auth_client, monthly):
        """Every 2 months from Mar 2: May 2 is the next, and takes May 25's place.

        March's and April's stay due, so each month is paid for once.  The list said nothing
        was due where May 25's was.
        """
        listed = _agree(auth_client, monthly, starts_on="2026-03-02", **_every_2_months())

        assert not listed.dots
        assert _lines(listed, 4) == [
            (None, "Mar 25", "Mar 25"), (None, "Apr 25", "Apr 25"),
            (None, "May 25", "May 2"), (None, None, "Jul 2"),
        ]
        assert _live_dates(monthly) == [
            _FEB_25, _MAR_25, _APR_25, date(2026, 5, 2), date(2026, 7, 2),
        ]


class TestADateNothingIsDueOn:
    """One the old schedule names, and no bill is due that day: it is never called a bill."""

    @pytest.mark.parametrize("typed, lines", [
        ("2026-03-20", [
            (2, "Mar 17", None), (1, None, "Mar 20"), (3, "Apr 17", None),
            (None, None, "May 20"),
        ]),
        ("2026-04-20", [
            (2, "Mar 17", "Mar 17"), (3, "Apr 17", "Apr 20"), (4, "May 17", None),
            (None, None, "Jun 20"),
        ]),
    ])
    def test_the_day_the_books_opened(self, auth_client, seed_user, kind, typed, lines):
        """Due the 17th, on books opened Feb 17: February's place has nothing due.

        It holds nothing back, so Mar 20 goes to it and March's goes; Apr 20 is April's, and
        February's is not one that could be picked.
        """
        opened = date(2026, 2, 17)
        paying = _paid_from_books_opened_on(seed_user, kind, opened, opened)
        with signed_in_on(auth_client, opened):
            listed = _agree(
                auth_client, paying, starts_on=typed, repeats_on="", **_every_2_months(),
            )

            assert _lines(listed, 4) == lines

    def test_past_an_end_the_save_takes_away(self, auth_client, monthly):
        """Ends Jul 31, then "Never" with Aug 20 typed: July's stays, and Aug 25's never was."""
        save_edit(
            auth_client, monthly, recurrence_end_mode="on_date", end_date="2026-07-31",
        )

        listed = listed_by(
            auth_client, monthly, starts_on="2026-08-20", recurrence_end_mode="never",
            **_every_2_months(),
        )

        assert _lines(listed, 7) == [
            (2, "Mar 25", "Mar 25"), (3, "Apr 25", "Apr 25"), (4, "May 25", "May 25"),
            (5, "Jun 25", "Jun 25"), (6, "Jul 25", "Jul 25"), (7, None, "Aug 20"),
            (None, None, "Oct 20"),
        ]


class TestTheWayBack:
    """Every dot is on the list, the app's own choice above all, whichever is marked."""

    @pytest.mark.parametrize("typed", [
        {}, {"recurrence_end_mode": "on_date", "end_date": "2026-04-30"},
    ], ids=["never ends", "ends Apr 30"])
    def test_to_one_that_was_deleted(self, auth_client, seed_user, kind, typed):
        """April 10's deleted, Apr 8 typed: a new one is due, and March's picked can be undone.

        "Nothing" is listed first and says "no change", since nothing is due there either way.
        """
        paying = recurring_item(seed_user, kind, MONTHLY, date(2026, 3, 10), "100.00")
        typed = {"starts_on": "2026-04-08"} | _every_2_months() | typed
        with signed_in_on(auth_client, _MAR_15):
            delete_by_its_popover(auth_client, row_answering(paying, date(2026, 4, 10)))
            by_itself = listed_by(auth_client, paying, **typed)
            assert _lines(by_itself, 3) == [
                (1, "Mar 10", "Mar 10"), (2, None, "Apr 8"), (3, "May 10", None),
            ]

            listed = _agree(auth_client, paying, next_due_taken_by="1", **typed)

            assert _lines(listed, 3) == [
                (2, None, None), (1, "Mar 10", "Apr 8"), (3, "May 10", None),
            ]
            assert listed.dots == [2, 1, 3]
            assert _live_dates(paying)[0] == date(2026, 4, 8)

    def test_past_the_end_of_a_short_list(self, auth_client, seed_user, kind):
        """Yearly, Dec 15, made monthly from this year's: next December's dot is 12 lines on."""
        paying = recurring_item(seed_user, kind, ANNUAL, date(2025, 12, 15), "100.00")
        with signed_in_on(auth_client, date(2025, 12, 10)):
            by_itself = listed_by(auth_client, paying, **_repeats(_MONTH))
            assert by_itself.marked == [2]

            listed = _agree(auth_client, paying, next_due_taken_by="1", **_repeats(_MONTH))

            assert _lines(listed, 2) == [
                (1, "Dec 15, 2025", "Dec 15, 2025"), (None, None, "Jan 15"),
            ]
            assert _lines(listed, 13)[-1] == (2, "Dec 15", "Dec 15")
            assert listed.dots == [1, 2]
            assert listed.fold == "7 more, May 15, 2026 to Nov 15, 2026. Show them"

    def test_with_the_same_repeat(self, auth_client, seed_user, kind):
        """Every paycheck from Jan 9, May 29 typed and January's picked: all 11 keep their dot."""
        paying = recurring_item(seed_user, kind, EVERY_PERIOD, date(2026, 1, 9), "100.00")
        with signed_in_on(auth_client, date(2026, 1, 8)):
            listed = _agree(
                auth_client, paying, starts_on="2026-05-29", next_due_taken_by="1",
            )

            assert listed.dots == list(range(1, 12))
            assert _lines(listed, 11)[::10] == [
                (1, "Jan 9", "May 29"), (11, "May 29", "Oct 16"),
            ]
            assert listed.fold == "5 more, Aug 7, 2026 to Oct 2, 2026. Show them"

    def test_to_one_the_pick_puts_past_the_end(self, auth_client, seed_user, kind):
        """Every paycheck to Mar 18, Feb 22 typed: picked for January 9's, three are gone.

        By itself it is Feb 20's.  Picked for Jan 9's, Jan 23's is due Mar 6, and the end
        leaves no date for Feb 6's and Feb 20's, which can still be picked.
        """
        paying = recurring_item(seed_user, kind, EVERY_PERIOD, date(2025, 12, 26), "100.00")
        typed = {
            "starts_on": "2026-02-22", "recurrence_end_mode": "on_date",
            "end_date": "2026-03-18",
        }
        with signed_in_on(auth_client, date(2025, 12, 21)):
            assert listed_by(auth_client, paying, **typed).marked == [5]

            listed = _agree(auth_client, paying, next_due_taken_by="2", **typed)

            assert _lines(listed, 9) == [
                (1, "Dec 26, 2025", "Dec 26, 2025"), (4, "Feb 6", None), (5, "Feb 20", None),
                (2, "Jan 9", "Feb 22"), (3, "Jan 23", "Mar 6"),
            ]
            assert _live_dates(paying) == [
                date(2025, 12, 26), date(2026, 2, 22), date(2026, 3, 6),
            ]

    def test_only_the_apps_own_can_have_nothing_due(self, auth_client, monthly):
        """Ended Apr 30, then "Never" with Jul 28 typed: it is July's, and May and June have none.

        Nothing is due those two months, so neither is one to pick; March's or April's is.
        """
        save_edit(
            auth_client, monthly, recurrence_end_mode="on_date", end_date="2026-04-30",
        )
        typed = {"starts_on": "2026-07-28", "recurrence_end_mode": "never"}
        by_itself = listed_by(auth_client, monthly, **typed)
        assert _lines(by_itself, 3) == [
            (2, "Mar 25", "Mar 25"), (3, "Apr 25", "Apr 25"), (6, None, "Jul 28"),
        ]
        assert by_itself.dots == [2, 3, 6]

        listed = _agree(auth_client, monthly, next_due_taken_by="3", **typed)

        assert listed.dots == [2, 3, 6]
        assert _lines(listed, 2) == [(2, "Mar 25", "Mar 25"), (3, "Apr 25", "Jul 28")]

    def test_a_fold_that_changes_nothing_says_so(self, auth_client, seed_user, kind):
        """The same with the app's own pick: those before May 29 are "not changed"."""
        paying = recurring_item(seed_user, kind, EVERY_PERIOD, date(2026, 1, 9), "100.00")
        with signed_in_on(auth_client, date(2026, 1, 8)):
            listed = listed_by(auth_client, paying, starts_on="2026-05-29")

            assert listed.marked == [11]
            assert listed.fold == (
                "7 more, Feb 6, 2026 to May 1, 2026, not changed. Show them"
            )


class TestThePageOfAPickThatDidNotLoad:
    """What recurrence_dates.js needs of the page; the script is read in a browser."""

    def test_its_words_and_its_script(self, auth_client, monthly, kind):
        """The edit form has the words, and loads the list's script before the form's."""
        door = "templates" if kind == "bill" else "transfers"
        page = auth_client.get(f"/{door}/{monthly.id}/edit").data.decode()

        assert (
            'data-pick-kept-text="Could not load the dates. The one you picked is kept:"'
        ) in page
        assert 0 < page.index("js/recurrence_dates.js") < page.index("js/recurrence_form.js")
