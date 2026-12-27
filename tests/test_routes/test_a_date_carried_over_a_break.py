"""
Shekel Budget App -- a bill from before a break takes a new date, and the break stays

Step#5217, its task#7219 and the Decision it rests on.  A schedule can have given up some of its
bills: an item that ended and started again owes nothing for the time between.  The edit page
lets its owner pick a bill from before that break for the date typed (**ruling#5860**), and no
bill is added or dropped by it (**ruling#5682**).

**The failing control**, measured on the code before this: $100.00 on the 10th, March's unpaid
and April's given up, ending after 6.  "May 20" picked for March's planned May 20, Jun 20,
Jul 20 and Aug 20, four bills where three were left.

Paydays are Jan 2, Jan 16, Jan 30, Feb 13, Feb 27, Mar 13, Mar 27, Apr 10, Apr 24 and May 8,
whose paycheck ends May 21.  Every save posts what the edit page rendered, and every figure is
worked by hand.
"""

from dataclasses import replace
from datetime import date

import pytest

from app.enums import RecurrenceUnitEnum
from app.extensions import db
from app.services.pay_calendar import calendar_for
from app.services.recurrence import (
    EndsAfterOccurrences,
    authored_line,
    reauthor_rule,
    recurrence_spec,
)
from tests.test_routes._coming_dates_list import listed_by
from tests.test_routes.test_a_line_re_dated import _monthly, _pay, _rows
# Pylint: ``unused-import`` -- three of these are fixtures, asked for by their own names.
from tests.test_routes.test_a_payment_moved_to_another_card import (  # pylint: disable=unused-import
    _amex,
    _moved,
    _the_payment,
    _visa,
)
from tests.test_routes.test_an_end_before_the_current_dates import _NEVER, _ends
from tests.test_routes.test_an_edit_keeps_a_leftover_row import _live_dates, _saved
from tests.test_routes.test_card_repeating_row_dated_when_it_came_on import _later
from tests.test_routes.test_card_repeating_row_moved import _row_of
from tests.test_routes.test_card_row_with_no_date import _held_at
from tests.test_routes.test_what_a_loans_start_leaves_alone import (
    _loan,
    _own_payment,
    _set_payment_day,
)

_AFTER_SIX = {"recurrence_end_mode": "after_occurrences", "max_occurrences": "6"}


def _gives_up(definition, after_place, goes_on_at, day):
    """Give up the bills between two places of *definition*'s line, as bringing it back does.

    Its older terms stop at *after_place*, the same terms go on from *day* at *goes_on_at*,
    and the bills between have no rows.
    """
    rule = definition.recurrence_rule
    reauthor_rule(rule, replace(
        recurrence_spec(rule), starts_on=day, starts_at_place=goes_on_at,
        kept_through=after_place,
    ), calendar_for(definition.user_id))
    db.session.commit()
    for row in _rows(definition).values():
        if after_place < row.place_in_line < goes_on_at:
            db.session.delete(row)
    db.session.commit()


def _sets(definition):
    """``[(first place, last place, first date)]`` of each set of terms, read back."""
    db.session.expire_all()
    line = authored_line(definition.recurrence_rule)
    return [
        *(
            (terms.spec.starts_at_place, terms.through_place, terms.spec.stated_day)
            for terms in line.earlier
        ),
        (line.newest.starts_at_place, None, line.newest.stated_day),
    ]


def _by_place(definition):
    """``{place: the date it answers}`` of *definition*'s live rows."""
    return {
        row.place_in_line: row.occurs_on for row in _rows(definition).values()
        if not row.is_deleted
    }


def _due_after(client, definition, **typed):
    """The dates the page says are due once *typed* is saved, in order."""
    listing = listed_by(client, definition, **typed)
    assert listing.refusal is None
    return [one.due_after for one in listing.still_due]


@pytest.fixture(name="kind", params=["bill", "transfer"])
def _kind(request):
    """Which edit door the case goes through."""
    return request.param


@pytest.mark.usefixtures("seed_periods")
class TestABillFromBeforeTheBreak:
    """$100.00 on the 10th: January's and February's paid, March's not, April's given up."""

    @pytest.fixture(autouse=True)
    def _on_apr_20(self):
        """Today is Apr 20, inside Apr 10's paycheck."""
        with _held_at(date(2026, 4, 20)):
            yield

    @pytest.fixture(name="gym")
    def _gym(self, auth_client, seed_user, kind):
        """The gym, goes on from May 10 at the 5th place."""
        gym = _monthly(seed_user, kind, date(2026, 1, 10))
        for month in (1, 2):
            _pay(auth_client, _row_of(gym, date(2026, month, 10)))
        _gives_up(gym, 3, 5, date(2026, 5, 10))
        assert _by_place(gym) == {
            1: date(2026, 1, 10), 2: date(2026, 2, 10), 3: date(2026, 3, 10),
            5: date(2026, 5, 10),
        }
        return gym

    def test_the_later_bills_follow_and_the_break_stays(self, auth_client, gym):
        """May 20 for March's: May's bill is Jun 20, past the saved paychecks, and no April."""
        march = _row_of(gym, date(2026, 3, 10)).id
        typed = {"starts_on": "2026-05-20", "next_due_taken_by": "3"}

        assert _due_after(auth_client, gym, **typed)[:3] == [
            date(2026, month, 20) for month in (5, 6, 7)
        ]
        _saved(auth_client, gym, **typed)

        assert _by_place(gym) == {
            1: date(2026, 1, 10), 2: date(2026, 2, 10), 3: date(2026, 5, 20),
        }
        assert _row_of(gym, date(2026, 5, 20)).id == march
        assert _sets(gym) == [
            (1, 2, date(2026, 1, 10)), (3, 3, date(2026, 5, 20)),
            (5, None, date(2026, 6, 20)),
        ]

    def test_an_end_after_a_count_adds_no_bill(self, auth_client, gym):
        """Ending after 6, March's, May's and June's are left, and three stay left."""
        _saved(auth_client, gym, **_AFTER_SIX)
        assert recurrence_spec(gym.recurrence_rule).end_bound == EndsAfterOccurrences(6)
        assert _due_after(auth_client, gym) == [
            date(2026, 3, 10), date(2026, 5, 10), date(2026, 6, 10),
        ]

        assert _due_after(
            auth_client, gym, starts_on="2026-05-20", next_due_taken_by="3",
        ) == [date(2026, 5, 20), date(2026, 6, 20), date(2026, 7, 20)]

    def test_a_day_gone_by_moves_both_sides_of_the_break(self, auth_client, gym):
        """March's put off to May 20, then "Apr 5" typed: every bill left is on the 5th."""
        _saved(auth_client, gym, starts_on="2026-05-20", next_due_taken_by="3")
        typed = {"starts_on": "2026-04-05"}

        assert _due_after(auth_client, gym, **typed)[:3] == [
            date(2026, month, 5) for month in (5, 6, 7)
        ]
        _saved(auth_client, gym, **typed)

        assert _sets(gym) == [
            (1, 2, date(2026, 1, 10)), (3, 3, date(2026, 5, 5)),
            (5, None, date(2026, 6, 5)),
        ]

    def test_a_bill_after_the_break_moves_alone(self, auth_client, gym):
        """May 20 with no pick is May's: March's stays overdue on Mar 10, and no April."""
        _saved(auth_client, gym, starts_on="2026-05-20")

        assert _live_dates(gym) == [
            date(2026, 1, 10), date(2026, 2, 10), date(2026, 3, 10), date(2026, 5, 20),
        ]
        assert _sets(gym) == [
            (1, 3, date(2026, 1, 10)), (5, None, date(2026, 5, 20)),
        ]


@pytest.mark.usefixtures("seed_periods")
def test_a_bill_ended_and_started_again(auth_client, seed_user, kind):
    """The same break made through the pages: ended Feb 28 with April's paid ahead.

    $100.00 on the 25th from Feb 25, next due May 25 once it starts again: March's is given up.
    Mar 20 for February's then leaves April's paid on Apr 25, which stands for Apr 20, and May's
    is May 20.  Before, March's was planned again on Apr 20.
    """
    with _later(auth_client, date(2026, 2, 16)):
        rent = _monthly(seed_user, kind, date(2026, 2, 25))
        _pay(auth_client, _row_of(rent, date(2026, 4, 25)))
        _saved(auth_client, rent, **_ends(date(2026, 2, 28)))
        _saved(auth_client, rent, starts_on="2026-05-25", **_NEVER)
        assert _by_place(rent) == {1: date(2026, 2, 25), 3: date(2026, 4, 25)}
        typed = {"starts_on": "2026-03-20", "next_due_taken_by": "1"}

        assert _due_after(auth_client, rent, **typed)[:2] == [
            date(2026, 3, 20), date(2026, 5, 20),
        ]
        _saved(auth_client, rent, **typed)

    assert _by_place(rent) == {
        1: date(2026, 3, 20), 3: date(2026, 4, 25), 4: date(2026, 5, 20),
    }


def test_a_card_payment_sent_to_another_card(auth_client, payment, amex):
    """$200.00 on the Visa's 27th, March's given up, sent to an Amex due the 10th on Feb 1.

    February's, the 2nd, is Feb 10 and April's, the 4th, is the Amex's next, Mar 10.  Each set
    still follows the card's due dates: read as one from before the move, the 2nd's was written
    down as the Visa's 27th.
    """
    _gives_up(payment, 2, 4, date(2026, 4, 27))
    with _later(auth_client, date(2026, 2, 1)):
        _moved(auth_client, payment, amex)

    assert _by_place(payment) == {
        1: date(2026, 1, 27), 2: date(2026, 2, 10), 4: date(2026, 3, 10),
        5: date(2026, 4, 10), 6: date(2026, 5, 10),
    }
    assert _sets(payment)[-2:] == [
        (2, 2, date(2026, 2, 10)), (4, None, date(2026, 3, 10)),
    ]
    assert {spec.unit for spec in authored_line(payment.recurrence_rule).specs[-2:]} == {
        RecurrenceUnitEnum.DUE_DATE,
    }


@pytest.mark.usefixtures("seed_periods")
def test_a_loans_payment_from_before_the_break_stays(auth_client, seed_user):
    """A loan due the 18th since 2023, April's payment given up, its day moved to the 20th.

    On Mar 10 March's is the 37th.  It stays on Mar 18 and May's, the 39th, is May 20: a start
    at March's owed April's again.
    """
    with _later(auth_client, date(2026, 3, 10)):
        loan = _loan(seed_user, date(2023, 2, 14), 18)
        own = _own_payment(seed_user, loan)
        _gives_up(own, 37, 39, date(2026, 5, 18))

        _set_payment_day(auth_client, loan, 20)

    assert {
        place: day for place, day in _by_place(own).items() if place >= 37
    } == {37: date(2026, 3, 18), 39: date(2026, 5, 20)}
