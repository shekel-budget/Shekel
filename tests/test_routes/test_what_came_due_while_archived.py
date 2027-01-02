"""
Shekel Budget App -- what came due while an item was archived is not owed

Step#5217, its task#7221.  **ruling#5206**, Josh's words: "Months that came due while it was
archived are not owed.  The gym starts again Aug 10 ... A month already unpaid before you archived
it is owed again.  Archiving and un-archiving on the same day changes nothing."  The card's
Decisions say the rest: both edge days are owed, an envelope comes due when its paycheck ends,
and an old row holding no place in the schedule is judged by its own due date.

**The failing control**, measured on the code before this: the gym below came back Jul 20 owing
March to July and then August on, $500.00 through December where $300.00 is owed.

The gym is $50.00 on the 10th from Jan 10, January's and February's paid, March's not; it is
archived Mar 15 and brought back Jul 20 unless a case says otherwise.  Paydays are every second
Friday from Jan 2, 2026, the last paycheck ending Dec 31.  Every press and save goes through the
page's own form, and every figure is worked by hand.
"""

from datetime import date, datetime, timezone
from decimal import Decimal

import pytest
import time_machine

from app import ref_cache
from app.enums import RecurrenceUnitEnum, TxnTypeEnum
from app.extensions import db
from app.models.pay_period import PayPeriod
from app.models.transaction_template import TransactionTemplate
from app.services import recurrence_engine
from app.services.pay_calendar import calendar_for
from app.services.planned_rows_books import first_row_an_opening_strands
from app.services.recurrence import authored_line
from tests._definition_edits import delete_by_its_popover, save_edit
from tests._held_clock import signed_in_on
from tests._recurring_items import (
    dates_by_place,
    empty_savings,
    every_row_of,
    price_read_at,
    recurring_item,
    row_answering,
    schedule_of,
    terms_by_place,
)
from tests._salary_profiles import archive_profile as _deactivate, job_and_its_paycheck
from tests._seed_owner_fixtures import log_in_seed_user
from tests._test_helpers import (
    clear_the_schedule,
    leftover_answer_for,
    make_cadence_rule,
    months_deleted,
    rebuild_calendar,
    state_template_price,
)
from tests.oracles.recurrence_baseline import EVERY_PERIOD, MONTHLY
from tests.test_routes._add_window import AddWindow
from tests.test_routes._coming_dates_list import listed_by
from tests.test_routes._row_cards import one_time_transfer, placed_one_off
from tests.test_routes.test_a_change_of_rhythm import _repeats
from tests.test_routes.test_a_date_typed_after_a_new_rhythm import _each, _on, _to_pay
from tests.test_routes.test_a_line_re_dated import _pay
from tests.test_routes.test_an_archived_item_brought_back import _press
from tests.test_routes.test_an_orphan_is_judged_by_its_own_day import _open_books_directly
from tests.test_routes.test_what_a_loans_start_leaves_alone import (
    _loan,
    _own_payment,
    _set_payment_day,
)

_JAN_10 = date(2026, 1, 10)
_MAR_10 = date(2026, 3, 10)
_MAR_15 = date(2026, 3, 15)
_JUL_20 = date(2026, 7, 20)
_FIFTY = Decimal("50.00")
_AFTER_12 = {"recurrence_end_mode": "after_occurrences", "max_occurrences": "12"}
_NOT_OWED = "What came due while it was archived, from {} to {}, is not owed."

#: What is owed once the gym is back on Jul 20: March's, and August's to December's.
_THREE_HUNDRED = _each([_MAR_10, *_on(10, 8, 9, 10, 11, 12)], _FIFTY)


@pytest.fixture(name="kind", params=["bill", "transfer"])
def _kind(request):
    """Whose Archive and Unarchive the case presses."""
    return request.param


@pytest.fixture(name="gym")
def _gym(auth_client, seed_user, kind):
    """The gym, January's and February's paid.  Today is Mar 15 until a case moves on."""
    rebuild_calendar(seed_user["user"].id, date(2026, 1, 2), 26, 14)
    gym = recurring_item(seed_user, kind, MONTHLY, _JAN_10, "50.00")
    with signed_in_on(auth_client, _MAR_15):
        for month in (1, 2):
            _pay(auth_client, row_answering(gym, date(2026, month, 10)))
        yield gym


def _away(client, gym, archived=_MAR_15, back=_JUL_20):
    """Archive *gym* on one day and bring it back on another; the page it lands on."""
    with signed_in_on(client, archived):
        _press(client, gym, "archive")
    with signed_in_on(client, back):
        return _press(client, gym, "unarchive")


class TestTheGym:
    """The worked table of the card's root-cause check, a row of it a case."""

    def test_back_on_jul_20(self, auth_client, gym):
        """March's $50.00 is owed and Aug 10's is next: $300.00 by December, and it says so."""
        page = _away(auth_client, gym)

        assert _to_pay(gym, _JUL_20) == _THREE_HUNDRED
        assert _NOT_OWED.format("2026-03-16", "2026-07-19") in page
        assert "6 projected" in page
        assert terms_by_place(gym) == [(1, 3, _JAN_10), (8, None, date(2026, 8, 10))]
        assert not [row for row in every_row_of(gym).values() if row.is_deleted]

    def test_the_next_passes_bring_none_back(self, auth_client, gym):
        """A price change on Jul 25 and a new day of the month on Aug 1 add none of them."""
        _away(auth_client, gym)

        with signed_in_on(auth_client, date(2026, 7, 25)):
            save_edit(auth_client, gym, amount="60.00")
        assert [day for day, _amount in _to_pay(gym, date(2026, 7, 25))] == [
            day for day, _amount in _THREE_HUNDRED
        ]
        with signed_in_on(auth_client, date(2026, 8, 1)):
            save_edit(auth_client, gym, starts_on="2026-08-12", next_due_taken_by="8")

        assert [day for day, _amount in _to_pay(gym, date(2026, 8, 1))] == [
            _MAR_10, *_on(12, 8, 9, 10, 11, 12),
        ]

    def test_june_paid_ahead(self, auth_client, gym):
        """June's was paid before it was archived: its payment stands, and $300.00 is owed."""
        june = row_answering(gym, date(2026, 6, 10))
        _pay(auth_client, june)

        _away(auth_client, gym)

        assert _to_pay(gym, _JUL_20) == _THREE_HUNDRED
        assert dates_by_place(gym) == {
            1: _JAN_10, 2: date(2026, 2, 10), 3: _MAR_10, 6: date(2026, 6, 10),
            8: date(2026, 8, 10), 9: date(2026, 9, 10), 10: date(2026, 10, 10),
            11: date(2026, 11, 10), 12: date(2026, 12, 10),
        }
        assert terms_by_place(gym) == [
            (1, 3, _JAN_10), (6, 6, date(2026, 6, 10)), (8, None, date(2026, 8, 10)),
        ]

    def test_june_paid_ahead_and_deleted(self, auth_client, gym):
        """Paid, then deleted by hand: it came due while the gym was archived, as April did.

        No payment stands for it, so its place goes with the others, and it stays deleted.
        """
        june = row_answering(gym, date(2026, 6, 10))
        _pay(auth_client, june)
        delete_by_its_popover(auth_client, june)

        _away(auth_client, gym)

        assert _to_pay(gym, _JUL_20) == _THREE_HUNDRED
        assert terms_by_place(gym) == [(1, 3, _JAN_10), (8, None, date(2026, 8, 10))]
        assert months_deleted(gym) == [(6, None)]

    def test_one_that_ends_after_12_times(self, auth_client, seed_user, kind):
        """The four not owed are four of the 12: the last is still Dec 10's, not next April's.

        Its paychecks run to Jun 17, 2027, so a bill after December would be planned in one.
        """
        rebuild_calendar(seed_user["user"].id, date(2026, 1, 2), 38, 14)
        gym = recurring_item(seed_user, kind, MONTHLY, _JAN_10, "50.00")
        with signed_in_on(auth_client, _MAR_15):
            for month in (1, 2):
                _pay(auth_client, row_answering(gym, date(2026, month, 10)))
            save_edit(auth_client, gym, **_AFTER_12)

        _away(auth_client, gym)

        assert _to_pay(gym, _JUL_20) == _THREE_HUNDRED

    def test_aug_25_picked_for_marchs(self, auth_client, gym):
        """March's put off to Aug 25: August's is Sep 25, and $250.00 is owed through December."""
        _away(auth_client, gym)

        with signed_in_on(auth_client, _JUL_20):
            save_edit(auth_client, gym, starts_on="2026-08-25", next_due_taken_by="3")

        assert _to_pay(gym, _JUL_20) == _each(_on(25, 8, 9, 10, 11, 12), _FIFTY)
        assert terms_by_place(gym) == [
            (1, 2, _JAN_10), (3, 3, date(2026, 8, 25)), (8, None, date(2026, 9, 25)),
        ]

    def test_archived_a_second_time(self, auth_client, gym):
        """Away again Sep 1 to Nov 5: March's, August's, November's and December's, $200.00."""
        _away(auth_client, gym)

        _away(auth_client, gym, archived=date(2026, 9, 1), back=date(2026, 11, 5))

        assert _to_pay(gym, date(2026, 11, 5)) == _each(
            [_MAR_10, *_on(10, 8, 11, 12)], _FIFTY,
        )
        assert terms_by_place(gym) == [
            (1, 3, _JAN_10), (8, 8, date(2026, 8, 10)), (11, None, date(2026, 11, 10)),
        ]

    def test_put_off_while_it_was_archived(self, auth_client, gym):
        """Aug 5 typed on Jun 1 for June's: June's and July's are still to come, so both are owed.

        April's and May's are not.  June's is Aug 5, July's Sep 5 and on to November's, which
        no paycheck holds yet: March's and five more, $300.00.
        """
        june = row_answering(gym, date(2026, 6, 10)).id
        _press(auth_client, gym, "archive")
        with signed_in_on(auth_client, date(2026, 6, 1)):
            save_edit(auth_client, gym, starts_on="2026-08-05", next_due_taken_by="6")

        with signed_in_on(auth_client, _JUL_20):
            _press(auth_client, gym, "unarchive")

        assert _to_pay(gym, _JUL_20) == _each(
            [_MAR_10, *_on(5, 8, 9, 10, 11, 12)], _FIFTY,
        )
        assert every_row_of(gym)[june].occurs_on == date(2026, 8, 5)
        assert terms_by_place(gym) == [(1, 3, _JAN_10), (6, None, date(2026, 8, 5))]

    def test_changed_while_it_was_archived(self, auth_client, gym):
        """Made $150.00 every 3 months on May 1, next due Jun 10: Jun 10's is not owed.

        March's $50.00, then $150.00 on Sep 10 and on Dec 10: $350.00.
        """
        _press(auth_client, gym, "archive")
        with signed_in_on(auth_client, date(2026, 5, 1)):
            save_edit(
                auth_client, gym, amount="150.00", starts_on="2026-06-10",
                **_repeats(RecurrenceUnitEnum.MONTH, 3),
            )

        with signed_in_on(auth_client, _JUL_20):
            _press(auth_client, gym, "unarchive")

        assert _to_pay(gym, _JUL_20) == [
            (_MAR_10, _FIFTY), *_each(_on(10, 9, 12), Decimal("150.00")),
        ]


class TestTheEdgeDays:
    """The days strictly between are given up, and no others."""

    def test_the_same_day_changes_nothing(self, auth_client, gym):
        """Archived and back on Mar 15: every row it had, on the terms it had, and nothing said."""
        before = dates_by_place(gym)
        line = authored_line(gym.recurrence_rule)

        page = _away(auth_client, gym, back=_MAR_15)

        assert dates_by_place(gym) == before
        assert authored_line(gym.recurrence_rule) == line
        assert "not owed" not in page

    def test_the_next_day_changes_nothing(self, auth_client, gym):
        """Back on Mar 16: no day lies between, so none is spoken of."""
        assert "not owed" not in _away(auth_client, gym, back=date(2026, 3, 16))
        assert terms_by_place(gym) == [(1, None, _JAN_10)]

    def test_one_due_the_day_it_was_archived_is_owed(self, auth_client, gym):
        """Archived Mar 10 and back Jul 20: March's had come due, so it is owed."""
        _away(auth_client, gym, archived=_MAR_10)

        assert _to_pay(gym, _JUL_20) == _THREE_HUNDRED

    def test_one_due_the_day_it_is_back_is_owed(self, auth_client, gym):
        """Back on Jul 10: July's is due today, so March's and July's to December's, $350.00."""
        page = _away(auth_client, gym, back=date(2026, 7, 10))

        assert _to_pay(gym, date(2026, 7, 10)) == _each(
            [_MAR_10, *_on(10, 7, 8, 9, 10, 11, 12)], _FIFTY,
        )
        assert _NOT_OWED.format("2026-03-16", "2026-07-09") in page

    def test_the_day_is_the_owners_and_not_the_servers(self, auth_client, gym):
        """10 PM on Jul 10 in New York is Jul 11 in UTC: July's is due today, so it is owed."""
        _press(auth_client, gym, "archive")
        with time_machine.travel(datetime(2026, 7, 11, 2, tzinfo=timezone.utc), tick=False):
            log_in_seed_user(auth_client)
            _press(auth_client, gym, "unarchive")

        assert row_answering(gym, date(2026, 7, 10)).is_deleted is False


class TestAnEnd:
    """An end is the line's own, and says nothing of what was given up."""

    def test_one_inside_the_time_away(self, auth_client, gym):
        """Ended May 31: back Jul 20, March's is owed and nothing follows it."""
        save_edit(auth_client, gym, recurrence_end_mode="on_date", end_date="2026-05-31")

        _away(auth_client, gym)

        assert _to_pay(gym, _JUL_20) == [(_MAR_10, _FIFTY)]

    def test_taken_off_later_it_brings_none_back(self, auth_client, gym):
        """That end set to "Never" on Jul 25: August's is next, and April's is not owed."""
        save_edit(auth_client, gym, recurrence_end_mode="on_date", end_date="2026-05-31")
        _away(auth_client, gym)

        with signed_in_on(auth_client, date(2026, 7, 25)):
            save_edit(auth_client, gym, recurrence_end_mode="never")

        assert _to_pay(gym, date(2026, 7, 25)) == _THREE_HUNDRED
        # June's and July's were given up too, though the end had stopped them then.
        assert terms_by_place(gym) == [(1, 3, _JAN_10), (8, None, date(2026, 8, 10))]


class TestOneNeverPaid:
    """A gym from Apr 10 archived Mar 15: its line starts at its first month still owed."""

    def test_the_line_starts_at_a_later_place(self, auth_client, seed_user, kind):
        """April's to July's go, so August's, the 5th, is the first its schedule has."""
        rebuild_calendar(seed_user["user"].id, date(2026, 1, 2), 26, 14)
        gym = recurring_item(seed_user, kind, MONTHLY, date(2026, 4, 10), "50.00")

        _away(auth_client, gym)

        assert _to_pay(gym, _JUL_20) == _each(_on(10, 8, 9, 10, 11, 12), _FIFTY)
        assert terms_by_place(gym) == [(5, None, date(2026, 8, 10))]
        with signed_in_on(auth_client, _JUL_20):
            assert listed_by(auth_client, gym).still_due[0].due_after == date(2026, 8, 10)


class TestTheEditPageWhileItIsArchived:
    """It reads as the item would if it were brought back today."""

    def test_what_is_due_next(self, auth_client, gym):
        """On Jul 20 the list says Mar 10, Aug 10 and on, and bringing it back plans those."""
        _press(auth_client, gym, "archive")

        with signed_in_on(auth_client, _JUL_20):
            listed = [one.due_after for one in listed_by(auth_client, gym).still_due]
            _press(auth_client, gym, "unarchive")

        assert listed == [day for day, _amount in _to_pay(gym, _JUL_20)][:len(listed)]
        assert listed[:3] == [_MAR_10, *_on(10, 8, 9)]

    def test_aug_25_picked_for_marchs(self, auth_client, gym):
        """Typed while it is archived, it plans what it does typed once it is back: $250.00."""
        _press(auth_client, gym, "archive")

        with signed_in_on(auth_client, _JUL_20):
            save_edit(auth_client, gym, starts_on="2026-08-25", next_due_taken_by="3")
            _press(auth_client, gym, "unarchive")

        assert _to_pay(gym, _JUL_20) == _each(_on(25, 8, 9, 10, 11, 12), _FIFTY)

    def test_picked_so_with_an_end_after_12_times(self, auth_client, seed_user, kind):
        """The four not owed still count: Aug 25 to Jan 25 are the six left, and not ten."""
        rebuild_calendar(seed_user["user"].id, date(2026, 1, 2), 38, 14)
        gym = recurring_item(seed_user, kind, MONTHLY, _JAN_10, "50.00")
        with signed_in_on(auth_client, _MAR_15):
            for month in (1, 2):
                _pay(auth_client, row_answering(gym, date(2026, month, 10)))
            save_edit(auth_client, gym, **_AFTER_12)
            _press(auth_client, gym, "archive")

        with signed_in_on(auth_client, _JUL_20):
            save_edit(auth_client, gym, starts_on="2026-08-25", next_due_taken_by="3")
            _press(auth_client, gym, "unarchive")

        assert _to_pay(gym, _JUL_20) == _each(
            [*_on(25, 8, 9, 10, 11, 12), date(2027, 1, 25)], _FIFTY,
        )

    def test_a_new_day_for_the_ones_to_come(self, auth_client, gym):
        """Aug 12 typed for August's on Jul 20: March's stays on Mar 10, and no April to July."""
        _press(auth_client, gym, "archive")

        with signed_in_on(auth_client, _JUL_20):
            save_edit(auth_client, gym, starts_on="2026-08-12", next_due_taken_by="8")
            _press(auth_client, gym, "unarchive")

        assert _to_pay(gym, _JUL_20) == _each(
            [_MAR_10, *_on(12, 8, 9, 10, 11, 12)], _FIFTY,
        )


class TestItsAccountsOpeningBalance:
    """A door that moves an opening balance counts no month that is not owed."""

    def test_it_can_open_past_the_ones_not_owed(self, auth_client, seed_user, kind):
        """A gym from Apr 10, archived: on Jul 20 checking can open Aug 9 and not Aug 10."""
        rebuild_calendar(seed_user["user"].id, date(2026, 1, 2), 26, 14)
        gym = recurring_item(seed_user, kind, MONTHLY, date(2026, 4, 10), "50.00")
        checking, calendar = seed_user["account"].id, calendar_for(seed_user["user"].id)
        with signed_in_on(auth_client, _MAR_15):
            _press(auth_client, gym, "archive")

        assert first_row_an_opening_strands(
            checking, date(2026, 8, 9), calendar, _JUL_20,
        ) is None
        stranded = first_row_an_opening_strands(
            checking, date(2026, 8, 10), calendar, _JUL_20,
        )
        assert stranded.compared.day == date(2026, 8, 10)
        assert stranded.is_hidden is True

    def test_one_still_owed_holds_it(self, auth_client, seed_user, gym):
        """March's comes back, so checking cannot open on Mar 10."""
        _press(auth_client, gym, "archive")

        stranded = first_row_an_opening_strands(
            seed_user["account"].id, _MAR_10, calendar_for(seed_user["user"].id), _JUL_20,
        )
        assert (stranded.compared.day, stranded.is_hidden) == (_MAR_10, True)


class TestOldRowsWithNoPlace:
    """Rows from before the app numbered them, as production's one archived item holds."""

    def test_each_is_judged_by_its_own_day(self, auth_client, gym):
        """March's comes back, April's to July's are not owed, and August on is planned once."""
        with signed_in_on(auth_client, _MAR_15):
            _press(auth_client, gym, "archive")
            for row in every_row_of(gym).values():
                if row.is_deleted:
                    row.place_in_line = row.occurs_on = None
            db.session.commit()

        with signed_in_on(auth_client, _JUL_20):
            _press(auth_client, gym, "unarchive")

        owed = sorted(
            row.due_date for row in every_row_of(gym).values()
            if not row.is_deleted and not row.status.is_settled
        )
        assert owed == [day for day, _amount in _THREE_HUNDRED]

    def test_one_due_the_day_it_is_back_is_owed(self, auth_client, gym):
        """Back on Jul 10: July's holds no place either, and it is due today."""
        with signed_in_on(auth_client, _MAR_15):
            _press(auth_client, gym, "archive")
            july = next(
                row for row in every_row_of(gym).values() if row.occurs_on == date(2026, 7, 10)
            )
            july.place_in_line = july.occurs_on = None
            july_id = july.id
            db.session.commit()

        with signed_in_on(auth_client, date(2026, 7, 10)):
            _press(auth_client, gym, "unarchive")

        assert every_row_of(gym)[july_id].is_deleted is False


class TestOtherRepeats:
    """What the break does to a line that is not monthly on one day."""

    def test_the_31st_is_still_the_31st(self, auth_client, seed_user, kind):
        """Back Jun 15 on Jun 30's: July's is Jul 31, not the 30th June has."""
        rebuild_calendar(seed_user["user"].id, date(2026, 1, 2), 26, 14)
        rent = recurring_item(seed_user, kind, MONTHLY, date(2026, 1, 31), "50.00")

        _away(auth_client, rent, back=date(2026, 6, 15))

        assert [day for day, _amount in _to_pay(rent, date(2026, 6, 15))] == [
            date(2026, 1, 31), date(2026, 2, 28), date(2026, 6, 30), date(2026, 7, 31),
            date(2026, 8, 31), date(2026, 9, 30), date(2026, 10, 31), date(2026, 11, 30),
            date(2026, 12, 31),
        ]

    def test_a_line_that_starts_again_on_a_short_month(self, auth_client, seed_user, kind):
        """From Mar 31, archived before it: Jun 30 is the first it has, and July's is Jul 31."""
        rebuild_calendar(seed_user["user"].id, date(2026, 1, 2), 26, 14)
        rent = recurring_item(seed_user, kind, MONTHLY, date(2026, 3, 31), "50.00")

        _away(auth_client, rent, back=date(2026, 6, 15))

        assert [day for day, _amount in _to_pay(rent, date(2026, 6, 15))][:3] == [
            date(2026, 6, 30), date(2026, 7, 31), date(2026, 8, 31),
        ]

    def test_every_paycheck(self, auth_client, seed_user, kind):
        """Archived Mar 15 and back Jul 20: Mar 13's is the last owed, and Jul 31's is next."""
        rebuild_calendar(seed_user["user"].id, date(2026, 1, 2), 26, 14)
        save = recurring_item(seed_user, kind, EVERY_PERIOD, date(2026, 2, 27), "50.00")

        _away(auth_client, save)

        assert [day for day, _amount in _to_pay(save, _JUL_20)][:4] == [
            date(2026, 2, 27), date(2026, 3, 13), date(2026, 7, 31), date(2026, 8, 14),
        ]
        assert terms_by_place(save) == [(1, 2, date(2026, 2, 27)), (12, None, date(2026, 7, 31))]

    def test_groceries_come_due_when_their_paycheck_ends(self, auth_client, seed_user):
        """$500.00 a paycheck, archived Jun 10 and back Jul 20.

        June 5's ran out Jun 18, so it is not owed; July 17's runs to Jul 30, so it is planned.
        May 22's ended Jun 4, before the archive, so it is still there to deal with.
        """
        rebuild_calendar(seed_user["user"].id, date(2026, 1, 2), 26, 14)
        groceries = _groceries(seed_user, date(2026, 5, 22))

        page = _away(auth_client, groceries, archived=date(2026, 6, 10))

        assert [day for day, _amount in _to_pay(groceries, _JUL_20)][:3] == [
            date(2026, 5, 22), date(2026, 7, 17), date(2026, 7, 31),
        ]
        assert _NOT_OWED.format("2026-06-11", "2026-07-19") in page

    def test_groceries_brought_back_on_their_paychecks_last_day(self, auth_client, seed_user):
        """Back on Jul 2: Jun 19's paycheck ends today, so its groceries are still planned."""
        rebuild_calendar(seed_user["user"].id, date(2026, 1, 2), 26, 14)
        groceries = _groceries(seed_user, date(2026, 6, 5))

        _away(auth_client, groceries, archived=date(2026, 6, 10), back=date(2026, 7, 2))

        assert [day for day, _amount in _to_pay(groceries, date(2026, 7, 2))][:2] == [
            date(2026, 6, 19), date(2026, 7, 3),
        ]


class TestOneThatDoesNotRepeat:
    """It has one date alone, so it is owed whenever that was."""

    def test_it_is_owed_though_it_came_due_meanwhile(self, auth_client, seed_user, kind):
        """$300.00 due Apr 10, archived Mar 15, back Jul 20: owed."""
        once = _one_time(seed_user, kind)

        page = _away(auth_client, once)

        assert once.is_active is True
        assert [
            (row.due_date, row.is_deleted) for row in every_row_of(once).values()
        ] == [(date(2026, 4, 10), False)]
        assert "not owed" not in page

    def test_one_inside_an_opening_balance_stays_archived(self, auth_client, seed_user, kind):
        """Checking opened again Jun 30 holds it: nothing would come back, and it says so."""
        once = _one_time(seed_user, kind)
        with signed_in_on(auth_client, _MAR_15):
            _press(auth_client, once, "archive")
        _open_books_directly(seed_user["account"], date(2026, 6, 30))
        db.session.commit()

        with signed_in_on(auth_client, _JUL_20):
            page = _press(auth_client, once, "unarchive")

        assert once.archived_on == _MAR_15
        assert "stays archived, since nothing on it would come back." in page
        assert "unarchived" not in page
        assert all(row.is_deleted for row in every_row_of(once).values())

    def test_one_with_a_row_still_showing_comes_back(self, auth_client, seed_user):
        """It once repeated: April's is inside the balance, and August's never was put away."""
        rebuild_calendar(seed_user["user"].id, date(2026, 1, 2), 26, 14)
        bill = recurring_item(seed_user, "bill", MONTHLY, date(2026, 4, 10), "300.00")
        clear_the_schedule(bill)
        for row in every_row_of(bill).values():
            row.is_deleted = row.due_date != date(2026, 8, 10)
        bill.archive(_MAR_15)
        _open_books_directly(seed_user["account"], date(2026, 12, 31))
        db.session.commit()

        with signed_in_on(auth_client, _JUL_20):
            _press(auth_client, bill, "unarchive")

        assert bill.is_active is True

    def test_one_added_to_a_repeating_row(self, auth_client, seed_user):
        """A $15.00 class in Mar 27's paycheck is owed, and no bill of the gym's (step#6532).

        March's $50.00 and August's to December's are, as they are with nothing added, and
        April's to July's are not.
        """
        rebuild_calendar(seed_user["user"].id, date(2026, 1, 2), 26, 14)
        gym = recurring_item(seed_user, "bill", MONTHLY, _JAN_10, "50.00")
        with signed_in_on(auth_client, _MAR_15):
            for month in (1, 2):
                _pay(auth_client, row_answering(gym, date(2026, month, 10)))
            mar_27 = calendar_for(seed_user["user"].id).period_containing(date(2026, 3, 27))
            assert AddWindow(
                auth_client, item_id=gym.id, pay_period_id=mar_27.period_id,
            ).add(estimated_amount="15.00").status_code == 201

        page = _away(auth_client, gym)

        assert sorted(
            (row.due_date, price_read_at(row, _JUL_20)) for row in every_row_of(gym).values()
            if not row.is_deleted and not row.status.is_settled
        ) == sorted([*_THREE_HUNDRED, (date(2026, 3, 27), Decimal("15.00"))])
        assert _NOT_OWED.format("2026-03-16", "2026-07-19") in page

    def test_a_repeat_given_to_it_meanwhile(self, auth_client, seed_user, kind):
        """Made monthly from Jun 10 on May 1: the $300.00 typed for Apr 10 is owed still.

        It is no day of the schedule's, whose June and July came due while it was archived, so
        Aug 10's is the next of those (a Decision on step#6532).
        """
        once = _typed_once(auth_client, seed_user, kind)

        _given_a_repeat_while_archived(auth_client, once)

        assert _live_days(once) == _on(10, 4, 8, 9, 10, 11, 12)

    def test_one_a_stopped_repeat_wrote_is_that_repeats(self, auth_client, seed_user):
        """A transfer a schedule wrote for Apr 10 is a schedule's still: not owed either."""
        once = _one_time(seed_user, "transfer")

        _given_a_repeat_while_archived(auth_client, once)

        assert _live_days(once) == _on(10, 8, 9, 10, 11, 12)


class TestALoansPayment:
    """Its start is its loan's, worked out again before the months are judged."""

    def test_back_on_jul_20(self, auth_client, seed_user):
        """Due the 18th: March's came due after Mar 15, so none is owed and August's is next."""
        rebuild_calendar(seed_user["user"].id, date(2026, 1, 2), 26, 14)
        payment = _own_payment(seed_user, _loan(seed_user, date(2025, 12, 10), 18))
        with signed_in_on(auth_client, _MAR_15):
            for month in (1, 2):
                _pay(auth_client, row_answering(payment, date(2026, month, 18)))

        _away(auth_client, payment)

        assert [day for day, _amount in _to_pay(payment, _JUL_20)] == _on(18, 8, 9, 10, 11, 12)

    def test_the_loans_day_changed_meanwhile(self, auth_client, seed_user):
        """Due the 25th since May 1: July's is still to come on Jul 20, so it is planned."""
        rebuild_calendar(seed_user["user"].id, date(2026, 1, 2), 26, 14)
        loan = _loan(seed_user, date(2025, 12, 10), 18)
        payment = _own_payment(seed_user, loan)
        with signed_in_on(auth_client, _MAR_15):
            for month in (1, 2):
                _pay(auth_client, row_answering(payment, date(2026, month, 18)))
            _press(auth_client, payment, "archive")
        with signed_in_on(auth_client, date(2026, 5, 1)):
            _set_payment_day(auth_client, loan, 25)

        with signed_in_on(auth_client, _JUL_20):
            _press(auth_client, payment, "unarchive")

        assert [day for day, _amount in _to_pay(payment, _JUL_20)] == _on(
            25, 7, 8, 9, 10, 11, 12,
        )


class TestASalary:
    """Deactivating hides no paycheck, so only a payday holding none is given up."""

    def test_paydays_that_came_while_it_was_away(self, auth_client, seed_user):
        """Paychecks added on May 1 hold no pay: back Jul 20, Jul 31's is the next one planned."""
        rebuild_calendar(seed_user["user"].id, date(2026, 1, 2), 8, 14)
        profile, pay = job_and_its_paycheck(seed_user)
        db.session.commit()
        recurrence_engine.generate_for_template(
            pay, schedule_of(seed_user["user"].id), seed_user["scenario"].id,
        )
        db.session.commit()
        with signed_in_on(auth_client, _MAR_15):
            _deactivate(auth_client, profile)
        with signed_in_on(auth_client, date(2026, 4, 1)):
            assert auth_client.post("/pay-periods/generate", data={
                "start_date": "2026-04-24", "num_periods": "18", "cadence_days": "14",
            }).status_code == 302

        with signed_in_on(auth_client, _JUL_20):
            assert auth_client.post(f"/salary/{profile.id}/reactivate").status_code == 302
        db.session.expire_all()

        paydays = sorted(row.occurs_on for row in every_row_of(pay).values())
        assert paydays[7:9] == [date(2026, 4, 10), date(2026, 7, 31)]


# -- helpers ----------------------------------------------------------------------------------


def _groceries(seed_user, starts_on):
    """$500.00 of groceries every paycheck from *starts_on*, a budget spent from."""
    groceries = TransactionTemplate(
        user_id=seed_user["user"].id, name="Groceries",
        newest_account_id=seed_user["account"].id,
        category_id=seed_user["categories"]["Groceries"].id,
        transaction_type_id=ref_cache.txn_type_id(TxnTypeEnum.EXPENSE),
        leftover_answer_id=leftover_answer_for(is_envelope=True),
    )
    db.session.add(groceries)
    db.session.flush()
    state_template_price(groceries, Decimal("500.00"), effective_on=starts_on)
    make_cadence_rule(groceries, EVERY_PERIOD, starts_on=starts_on)
    db.session.flush()
    recurrence_engine.generate_for_template(
        groceries, schedule_of(groceries.user_id), seed_user["scenario"].id,
    )
    db.session.commit()
    return groceries


def _typed_once(client, seed_user, kind):
    """$300.00 typed for Apr 10's paycheck, which starts that day, and never again."""
    rebuild_calendar(seed_user["user"].id, date(2026, 1, 2), 26, 14)
    apr_10 = db.session.query(PayPeriod).filter_by(
        user_id=seed_user["user"].id, start_date=date(2026, 4, 10),
    ).one()
    if kind == "bill":
        return placed_one_off(seed_user, apr_10, amount="300.00").template
    return one_time_transfer(
        client, seed_user, empty_savings(seed_user), apr_10, amount="300.00",
    ).template


def _given_a_repeat_while_archived(client, once):
    """Archive *once* Mar 15, make it monthly from Jun 10 on May 1, and bring it back Jul 20."""
    with signed_in_on(client, _MAR_15):
        _press(client, once, "archive")
    with signed_in_on(client, date(2026, 5, 1)):
        save_edit(
            client, once, starts_on="2026-06-10",
            **_repeats(RecurrenceUnitEnum.MONTH), recurrence_end_mode="never",
        )
    with signed_in_on(client, _JUL_20):
        _press(client, once, "unarchive")


def _live_days(definition):
    """The day each live row of *definition* is due, in order."""
    return sorted(
        row.due_date for row in every_row_of(definition).values() if not row.is_deleted
    )


def _one_time(seed_user, kind):
    """$300.00 due Apr 10 and never again."""
    rebuild_calendar(seed_user["user"].id, date(2026, 1, 2), 26, 14)
    once = recurring_item(seed_user, kind, MONTHLY, date(2026, 4, 10), "300.00")
    for row in every_row_of(once).values():
        if row.occurs_on != date(2026, 4, 10):
            db.session.delete(row)
    clear_the_schedule(once)
    db.session.commit()
    return once
