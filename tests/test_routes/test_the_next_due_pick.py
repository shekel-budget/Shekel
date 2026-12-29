"""
Shekel Budget App -- the owner picks which bill takes a date typed in "Next due"

Step#5216, its task#5690 (**ruling#5860**).  The app chooses the bill a typed date belongs to,
and the owner can pick another: any unpaid one the date does not put out of order.  The date
typed is due whichever bill takes it, so it moves one its owner had moved by hand
(**ruling#5682**), and it never skips a bill that has no row yet, which nothing would plan.

Paydays are Jan 2, Jan 16, Jan 30, Feb 13, Feb 27, Mar 13, Mar 27, Apr 10, Apr 24 and May 8,
whose paycheck ends May 21; today is Feb 16.  Each case is monthly on the 25th from Feb 25, so
its rows are Feb 25 (the 1st place), Mar 25 (2nd) and Apr 25 (3rd), over a $100.00 bill and
over a transfer to savings.  Every save posts what the edit page rendered, the date and the
pick typed over.
"""

from datetime import date

import pytest

from tests._definition_edits import edit_door, save_edit
from tests._held_clock import held_at
from tests._recurring_items import every_row_of, monthly_item, row_answering
from tests.test_routes._coming_dates_list import listed_by
from tests.test_routes.test_a_line_re_dated import _pay
from tests.test_routes.test_an_edit_keeps_a_leftover_row import _live_dates
from tests.test_routes.test_card_repeating_row_moved import _move
from tests.test_routes.test_the_next_due_box import _refused_with, _starts

_FEB_10 = date(2026, 2, 10)
_FEB_25 = date(2026, 2, 25)
_FEB_28 = date(2026, 2, 28)
_MAR_25 = date(2026, 3, 25)
_MAR_28 = date(2026, 3, 28)
_APR_20 = date(2026, 4, 20)
_APR_25 = date(2026, 4, 25)
_APR_28 = date(2026, 4, 28)
_MAY_20 = date(2026, 5, 20)


@pytest.fixture(name="on_feb_16", autouse=True)
def _on_feb_16():
    """Today is Feb 16, inside Feb 13's paycheck."""
    with held_at(date(2026, 2, 16)):
        yield


@pytest.fixture(name="kind", params=["bill", "transfer"])
def _kind(request):
    """Which edit door the case goes through."""
    return request.param


def _press(client, definition, act):
    """Press Archive or Unarchive on *definition*'s row of the Recurring page."""
    response = client.post(f"{edit_door(definition)}/{act}")
    assert response.status_code == 302, response.data[:400]


def _where(definition, row_id):
    """``(date it answers, due date, paycheck)`` of one row, read back."""
    row = every_row_of(definition)[row_id]
    return row.occurs_on, row.due_date, row.pay_period_id


@pytest.mark.usefixtures("seed_periods")
class TestTheOwnersPick:
    """The bill picked takes the date, and the later ones follow from it."""

    def test_the_first_unpaid_one_picked(self, auth_client, seed_user, kind):
        """Apr 20 typed is April's by itself; picked for February's, May 20 is March's.

        April's would be due Jun 20, past the saved paychecks, so its row goes and the next
        extension writes it.
        """
        paying = monthly_item(seed_user, kind, _FEB_25)
        february, march = (row_answering(paying, day).id for day in (_FEB_25, _MAR_25))

        save_edit(auth_client, paying, starts_on="2026-04-20", next_due_taken_by="1")

        assert _live_dates(paying) == [_APR_20, _MAY_20]
        assert (row_answering(paying, _APR_20).id, row_answering(paying, _MAY_20).id) == (
            february, march,
        )
        assert _starts(paying) == (_APR_20, 1)

    def test_the_apps_own_choice_picked(self, auth_client, seed_user, kind):
        """April's picked for Apr 20 is what the save does with no pick."""
        paying = monthly_item(seed_user, kind, _FEB_25)

        save_edit(auth_client, paying, starts_on="2026-04-20", next_due_taken_by="3")

        assert _live_dates(paying) == [_FEB_25, _MAR_25, _APR_20, _MAY_20]
        assert _starts(paying) == (_APR_20, 3)

    def test_the_one_after_picked(self, auth_client, seed_user, kind):
        """Mar 28 typed and April's picked: March keeps Mar 25 and April is due early."""
        paying = monthly_item(seed_user, kind, _FEB_25)
        april = row_answering(paying, _APR_25).id

        save_edit(auth_client, paying, starts_on="2026-03-28", next_due_taken_by="3")

        assert _live_dates(paying) == [_FEB_25, _MAR_25, _MAR_28, _APR_28]
        assert row_answering(paying, _MAR_28).id == april

    def test_the_day_a_later_one_leaves(self, auth_client, seed_user, kind):
        """Mar 25 typed for February's: March's moves on to Apr 25, so the day is free."""
        paying = monthly_item(seed_user, kind, _FEB_25)
        february, march = (row_answering(paying, day).id for day in (_FEB_25, _MAR_25))

        save_edit(auth_client, paying, starts_on="2026-03-25", next_due_taken_by="1")

        assert _live_dates(paying) == [_MAR_25, _APR_25]
        assert (row_answering(paying, _MAR_25).id, row_answering(paying, _APR_25).id) == (
            february, march,
        )

    def test_the_day_of_a_later_one_paid_early(self, auth_client, seed_user, kind):
        """The same with March's paid: it stays on Mar 25, so two would be due that day."""
        paying = monthly_item(seed_user, kind, _FEB_25)
        _pay(auth_client, row_answering(paying, _MAR_25))

        _refused_with(
            auth_client, paying, "There is already one of these on Mar 25, 2026",
            starts_on="2026-03-25", next_due_taken_by="1",
        )

    def test_one_that_would_be_due_before_an_earlier_one(
        self, auth_client, seed_user, kind,
    ):
        """Mar 20 for April's would put it ahead of March's Mar 25."""
        paying = monthly_item(seed_user, kind, _FEB_25)

        _refused_with(
            auth_client, paying, "The one you picked can't be the one due Mar 20, 2026",
            starts_on="2026-03-20", next_due_taken_by="3",
        )

    def test_one_paid_since_the_page_listed_it(self, auth_client, seed_user, kind):
        """February's is paid in another tab: the save says so and picks no other."""
        paying = monthly_item(seed_user, kind, _FEB_25)
        _pay(auth_client, row_answering(paying, _FEB_25))

        _refused_with(
            auth_client, paying, "it has been paid, deleted or changed since",
            starts_on="2026-03-20", next_due_taken_by="1",
        )

    def test_a_past_date_is_no_bills(self, auth_client, seed_user, kind):
        """Feb 10 typed on Feb 16 is "the 10th", so a pick posted with it says nothing."""
        paying = monthly_item(seed_user, kind, _FEB_25)

        save_edit(auth_client, paying, starts_on="2026-02-10", next_due_taken_by="2")

        assert _live_dates(paying)[:2] == [_FEB_25, date(2026, 3, 10)]
        assert _starts(paying) == (date(2026, 3, 10), 2)

    def test_a_date_left_alone_moves_nothing(self, auth_client, seed_user, kind):
        """The box still says Feb 25: a pick posted with it re-dates no bill."""
        paying = monthly_item(seed_user, kind, _FEB_25)

        save_edit(auth_client, paying, name="Renamed", next_due_taken_by="2")

        assert _live_dates(paying) == [_FEB_25, _MAR_25, _APR_25]
        assert _starts(paying) == (_FEB_25, 1)


class TestABillMovedByHand:
    """The date typed is the later word about the one bill it is for, and about no other."""

    def test_the_one_the_date_is_for_moves(
        self, auth_client, seed_user, seed_periods, kind,
    ):
        """February carried to Feb 27's paycheck, then Feb 20 typed: due Feb 20, in Feb 13's."""
        paying = monthly_item(seed_user, kind, _FEB_25)
        carried = _move(auth_client, row_answering(paying, _FEB_25), seed_periods[4]).id

        save_edit(auth_client, paying, starts_on="2026-02-20")

        day = date(2026, 2, 20)
        assert _where(paying, carried) == (day, day, seed_periods[3].id)
        assert _live_dates(paying) == [day, date(2026, 3, 20), _APR_20, _MAY_20]

    def test_a_later_one_stays_where_it_was_put(
        self, auth_client, seed_user, seed_periods, kind,
    ):
        """April put in Apr 10's paycheck, then Feb 28 typed for February: April stays."""
        paying = monthly_item(seed_user, kind, _FEB_25)
        put = _move(auth_client, row_answering(paying, _APR_25), seed_periods[7]).id
        where = _where(paying, put)

        save_edit(auth_client, paying, starts_on="2026-02-28")

        assert _where(paying, put) == where
        assert _live_dates(paying)[:2] == [_FEB_28, _MAR_28]

    def test_moved_by_hand_again_it_stays_through_a_later_save(
        self, auth_client, seed_user, seed_periods, kind,
    ):
        """Feb 20 typed, then February carried on: a rename does not bring it back."""
        paying = monthly_item(seed_user, kind, _FEB_25)
        february = row_answering(paying, _FEB_25)
        save_edit(auth_client, paying, starts_on="2026-02-20")
        _move(auth_client, february, seed_periods[4])
        where = _where(paying, february.id)

        save_edit(auth_client, paying, name="Renamed")

        assert _where(paying, february.id) == where


@pytest.mark.usefixtures("seed_periods")
class TestADatePastTheSavedPaychecks:
    """Each set of dates is kept, so a bill with no row yet stays on the day it had."""

    def test_the_bills_before_it_keep_their_days(self, auth_client, seed_user, kind):
        """Jul 20 typed: May 25 and Jun 25 have no row yet and are due all the same."""
        paying = monthly_item(seed_user, kind, _FEB_25)

        listed = listed_by(auth_client, paying, starts_on="2026-07-20")
        save_edit(auth_client, paying, starts_on="2026-07-20")

        assert [one.due_after for one in listed.dates[:6]] == [
            _FEB_25, _MAR_25, _APR_25, date(2026, 5, 25), date(2026, 6, 25),
            date(2026, 7, 20),
        ]
        # February's is the 1st, so July's is the 6th.
        assert _starts(paying) == (date(2026, 7, 20), 6)

    def test_the_first_bill_with_no_row_yet(self, auth_client, seed_user, kind):
        """Jun 10 typed and May's picked: the three before it have rows, so none is lost."""
        paying = monthly_item(seed_user, kind, _FEB_25)

        save_edit(auth_client, paying, starts_on="2026-06-10", next_due_taken_by="4")

        assert _live_dates(paying) == [_FEB_25, _MAR_25, _APR_25]
        assert _starts(paying) == (date(2026, 6, 10), 4)


@pytest.mark.usefixtures("seed_periods")
class TestAnArchivedDefinition:
    """Its unpaid rows are hidden, not missing, so a date after them loses none."""

    def test_a_date_after_a_hidden_one(self, auth_client, seed_user, kind):
        """Mar 28 typed is March's, and February's hidden row does not refuse it."""
        paying = monthly_item(seed_user, kind, _FEB_25)
        _press(auth_client, paying, "archive")

        save_edit(auth_client, paying, starts_on="2026-03-28")

        assert _starts(paying) == (_MAR_28, 2)

    def test_a_pick_past_two_hidden_ones(self, auth_client, seed_user, kind):
        """Mar 28 typed and April's picked."""
        paying = monthly_item(seed_user, kind, _FEB_25)
        _press(auth_client, paying, "archive")

        save_edit(auth_client, paying, starts_on="2026-03-28", next_due_taken_by="3")

        assert _starts(paying) == (_MAR_28, 3)

    def test_brought_back_it_is_on_its_new_dates(self, auth_client, seed_user, kind):
        """Unarchived: February still due Feb 25, the later ones from Mar 28."""
        paying = monthly_item(seed_user, kind, _FEB_25)
        _press(auth_client, paying, "archive")
        save_edit(auth_client, paying, starts_on="2026-03-28")

        _press(auth_client, paying, "unarchive")

        assert _live_dates(paying) == [_FEB_25, _MAR_28, _APR_28]
