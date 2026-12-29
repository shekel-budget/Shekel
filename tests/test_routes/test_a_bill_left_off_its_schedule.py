"""
Shekel Budget App -- a bill changed by hand that the saved schedule has nothing for is asked about

Step#5216, its task#6204 (**ruling#5684**).  A save that makes a bill repeat at another
rhythm, or end sooner, takes some of its unpaid ones off the schedule.  One nobody touched
goes.  One changed by hand stayed, and the save said nothing: February's rent typed as
$1,250.00 was due beside $1,200.00 every paycheck, and the list shown before the save left
it out.  Now the list shows it due, and the save asks whether to keep it.

The paydays are :mod:`tests.test_routes.test_a_change_of_rhythm`'s: every second Friday from
Nov 28, 2025, the last paycheck ending Jun 11, 2026.  Rent is $1,200.00 on the 1st from
Dec 1, today is Dec 10, and December's is paid.
"""

import html
from datetime import date
from decimal import Decimal

import pytest

from app.enums import RecurrenceUnitEnum
from app.extensions import db
from app.services.recurrence import recurrence_spec
from tests._definition_edits import delete_by_its_popover, edit_door, post_edit, save_edit
from tests._held_clock import signed_in_on
from tests._recurring_items import empty_savings, price_read_at, recurring_item, row_answering
from tests._statement_forms import form_fields
from tests._test_helpers import months_deleted, rebuild_calendar
from tests.oracles.recurrence_baseline import MONTHLY
from tests.test_routes._coming_dates_list import listed_by
from tests.test_routes._notices import LEFT_IN_PLACE
from tests.test_routes.test_a_change_of_rhythm import _repeats
from tests.test_routes.test_a_line_re_dated import _pay
from tests.test_routes.test_an_answer_takes_the_whole_edit import _answered, _follow, _type_over
from tests.test_routes.test_an_edit_keeps_a_leftover_row import _live_dates
from tests.test_routes.test_card_repeating_row_moved import _move

_DEC_1 = date(2025, 12, 1)
_DEC_10 = date(2025, 12, 10)
_JAN_1 = date(2026, 1, 1)
_JAN_9 = date(2026, 1, 9)
_JAN_23 = date(2026, 1, 23)
_FEB_1 = date(2026, 2, 1)
_FEB_6 = date(2026, 2, 6)
_FEB_20 = date(2026, 2, 20)
_MAR_1 = date(2026, 3, 1)
_JUN_1 = date(2026, 6, 1)

_ENDS_JAN_31 = {"recurrence_end_mode": "on_date", "end_date": "2026-01-31"}

_NEVER_ASKED = "Saving asks"


def _every_paycheck():
    """What the form posts for a repeat every paycheck."""
    return _repeats(RecurrenceUnitEnum.PERIOD)


@pytest.fixture(name="paydays", autouse=True)
def _paydays(seed_user):
    """Every second Friday, Nov 28, 2025 to May 29, 2026."""
    return rebuild_calendar(seed_user["user"].id, date(2025, 11, 28), 14, 14)


@pytest.fixture(name="kind", params=["bill", "transfer"])
def _kind(request):
    """Whose edit form the case is over."""
    return request.param


@pytest.fixture(name="savings")
def _savings_account(seed_user):
    """A savings account, made before a case holds the clock at Dec 10."""
    return empty_savings(seed_user)


@pytest.fixture(name="rent")
def _rent(auth_client, seed_user, kind, paydays):
    """Rent of $1,200.00 on the 1st, December paid, February's typed as $1,250.00."""
    assert paydays
    rent = recurring_item(seed_user, kind, MONTHLY, _DEC_1, "1200.00")
    with signed_in_on(auth_client, _DEC_10):
        _pay(auth_client, row_answering(rent, _DEC_1))
        _type_over(auth_client, row_answering(rent, _FEB_1), "1250.00")
        yield rent


def _note(row, text):
    """Write *text* as *row*'s note."""
    row.notes = text
    db.session.commit()


def _page(response):
    """*response*'s words, on one line."""
    return " ".join(html.unescape(response.data.decode()).split())


def _questions(response, rent):
    """The names of the choices the chooser page offers, each once."""
    return {
        name for name, _ in form_fields(response.data.decode(), edit_door(rent))
        if name.startswith(("conflict_decision_", "conflict_account_"))
    }


def _due(listed):
    """The day each line of *listed* is due once saved."""
    return [one.due_after for one in listed.dates]


class TestAChangeOfRhythm:
    """Rent made every paycheck: Jan 9 first, and February's $1,250.00 is on no payday."""

    def test_the_list_shows_it_due_and_says_it_is_asked_about(self, auth_client, rent):
        """In date order, unchanged and with no dot, between Jan 23 and Feb 6."""
        listed = listed_by(auth_client, rent, **_every_paycheck())

        assert _due(listed) == [_JAN_9, _JAN_23, _FEB_1, _FEB_6, _FEB_20]
        february = listed.dates[2]
        assert (february.due_now, february.paycheck) == (_FEB_1, _JAN_23)
        assert (
            "You changed Feb 1, 2026 by hand, and the new schedule has nothing due that "
            "day. Saving asks whether to keep it."
        ) in listed.text

    def test_the_save_asks_and_changes_nothing(self, auth_client, rent):
        """The page says what each answer does, and rent is as it was."""
        february = row_answering(rent, _FEB_1)

        response = post_edit(auth_client, rent, **_every_paycheck())

        page = _page(response)
        assert 'nothing due on the day marked "not on the schedule" below' in page
        assert "Keep <span class=\"font-mono\">$1,250.00</span>" in page
        assert "Remove it </label>" in page
        assert "Remove all </button>" in page
        assert "Follow the template" not in page
        assert "$1,200.00" not in page
        assert _questions(response, rent) == {f"conflict_decision_{february.id}"}
        db.session.expire_all()
        assert recurrence_spec(rent.recurrence_rule).unit is RecurrenceUnitEnum.MONTH
        assert _live_dates(rent)[:4] == [_DEC_1, _JAN_1, _FEB_1, _MAR_1]

    def test_kept_it_stays_at_its_amount_and_is_not_asked_again(self, auth_client, rent):
        """February is 1,250 + 1,200 + 1,200 = $3,650.00, and a rename asks nothing.

        The list goes on showing it: it is still to be paid.
        """
        february = row_answering(rent, _FEB_1)

        _answered(
            auth_client, rent, {f"conflict_decision_{february.id}": "keep"},
            **_every_paycheck(),
        )

        assert _live_dates(rent)[:6] == [_DEC_1, _JAN_9, _JAN_23, _FEB_1, _FEB_6, _FEB_20]
        assert sum(
            price_read_at(row_answering(rent, day), _DEC_10) for day in (_FEB_1, _FEB_6, _FEB_20)
        ) == Decimal("3650.00")
        listed = listed_by(auth_client, rent)
        assert _due(listed) == [_JAN_9, _JAN_23, _FEB_1, _FEB_6, _FEB_20]
        assert _NEVER_ASKED not in listed.text
        save_edit(auth_client, rent, name="Rent, by the paycheck")

    def test_removed_it_goes(self, auth_client, rent):
        """February is 1,200 + 1,200 = $2,400.00."""
        _answered(auth_client, rent, _follow(row_answering(rent, _FEB_1)), **_every_paycheck())

        assert _live_dates(rent)[:5] == [_DEC_1, _JAN_9, _JAN_23, _FEB_6, _FEB_20]
        assert sum(
            price_read_at(row_answering(rent, day), _DEC_10) for day in (_FEB_6, _FEB_20)
        ) == Decimal("2400.00")

    def test_two_are_both_named(self, auth_client, rent):
        """June's is far past the five lines and is named all the same."""
        _type_over(auth_client, row_answering(rent, _JUN_1), "1300.00")

        listed = listed_by(auth_client, rent, **_every_paycheck())

        assert _JUN_1 not in _due(listed)
        assert (
            "You changed Feb 1, 2026 and Jun 1, 2026 by hand, and the new schedule has "
            "nothing due on those days. Saving asks which to keep."
        ) in listed.text


class TestAnEarlierEnd:
    """Rent ended on Jan 31: February's $1,250.00 is past the end."""

    def test_the_list_shows_it_and_the_save_asks(self, auth_client, rent):
        """January's is the last on the schedule, and February's is still due after it."""
        listed = listed_by(auth_client, rent, **_ENDS_JAN_31)

        assert _due(listed) == [_JAN_1, _FEB_1]
        assert "You changed Feb 1, 2026 by hand" in listed.text
        assert _questions(post_edit(auth_client, rent, **_ENDS_JAN_31), rent) == {
            f"conflict_decision_{row_answering(rent, _FEB_1).id}",
        }

    @pytest.mark.parametrize("answer, left", [
        ("keep", [_DEC_1, _JAN_1, _FEB_1]), ("use", [_DEC_1, _JAN_1]),
    ])
    def test_the_answer_is_what_is_left(self, auth_client, rent, answer, left):
        """Kept or removed, and the next save asks nothing."""
        february = row_answering(rent, _FEB_1)

        _answered(
            auth_client, rent, {f"conflict_decision_{february.id}": answer},
            **_ENDS_JAN_31,
        )

        assert _live_dates(rent) == left
        save_edit(auth_client, rent, name="Old rent")
        assert _live_dates(rent) == left


class TestOneThatHoldsRecords:
    """A note keeps a row whatever is answered, so it is reported and not asked about."""

    def test_one_typed_over_is_named_after_the_save(self, auth_client, rent):
        """February's $1,250.00 with a note, and March's with a note alone: two are named."""
        _note(row_answering(rent, _FEB_1), "ask about the new lease")
        _note(row_answering(rent, _MAR_1), "check the meter")
        listed = listed_by(auth_client, rent, **_every_paycheck())

        page = " ".join(save_edit(auth_client, rent, **_every_paycheck()).split())

        assert _due(listed) == [_JAN_9, _JAN_23, _FEB_1, _FEB_6, _FEB_20]
        assert _NEVER_ASKED not in listed.text
        assert "2 upcoming instances were left in place" in page
        assert (
            "applies, unless you typed one or they keep the price they had before this "
            "schedule began."
        ) in page
        assert {_FEB_1, _MAR_1} < set(_live_dates(rent))
        assert price_read_at(row_answering(rent, _FEB_1), _DEC_10) == Decimal("1250.00")

    def test_a_new_price_asks_nothing_of_it(self, auth_client, rent):
        """At $600.00 a paycheck: February's rent stays at $1,250.00 and the page says it did.

        It is the monthly schedule's bill, and the amount changed is the new schedule's
        (task#6205), so following the template could not make it $600.00.
        """
        _note(row_answering(rent, _FEB_1), "ask about the new lease")

        landed = save_edit(auth_client, rent, amount="600.00", **_every_paycheck())

        assert LEFT_IN_PLACE in landed
        assert "or it keeps the price it had before this schedule began." in landed
        assert price_read_at(row_answering(rent, _FEB_1), _DEC_10) == Decimal("1250.00")


class TestWhatIsNotAsked:
    """Nothing to ask: the row stays on the schedule, or is gone whatever is answered."""

    def test_one_a_new_date_moves(self, auth_client, rent):
        """Rent moved to the 20th: February's is due Feb 20 at $1,250.00, and June's past Jun 11.

        June's typed $1,300.00 has no saved paycheck to move to yet.  It is still the
        schedule's, so it waits for one.
        """
        _type_over(auth_client, row_answering(rent, _JUN_1), "1300.00")

        listed = listed_by(auth_client, rent, starts_on="2026-01-20")
        save_edit(auth_client, rent, starts_on="2026-01-20")

        assert _NEVER_ASKED not in listed.text
        assert price_read_at(row_answering(rent, _FEB_20), _DEC_10) == Decimal("1250.00")
        assert price_read_at(row_answering(rent, _JUN_1), _DEC_10) == Decimal("1300.00")

    def test_a_deleted_one_off_the_schedule(self, auth_client, rent):
        """February's deleted: at $600.00 every paycheck the save goes ahead with no page."""
        delete_by_its_popover(auth_client, row_answering(rent, _FEB_1))

        listed = listed_by(auth_client, rent, **_every_paycheck())
        save_edit(auth_client, rent, amount="600.00", **_every_paycheck())

        assert _due(listed)[:3] == [_JAN_9, _JAN_23, _FEB_6]
        assert _NEVER_ASKED not in listed.text
        assert _live_dates(rent)[:4] == [_DEC_1, _JAN_9, _JAN_23, _FEB_6]


class TestWithAnotherChange:
    """One page asks each row what the save changed for it."""

    def test_a_new_price_asks_the_ones_still_on_the_schedule_too(self, auth_client, rent):
        """Every 2 months at $2,400.00, January's typed as $1,210.00: Jan 1, then Mar 1.

        January's answers the new schedule's first date, so its amount is asked about, and
        followed it is $2,400.00; nothing is due Feb 1, so February's is asked whether it
        stays.
        """
        january = row_answering(rent, _JAN_1)
        _type_over(auth_client, january, "1210.00")
        february = row_answering(rent, _FEB_1)
        typed = {"amount": "2400.00", **_repeats(RecurrenceUnitEnum.MONTH, 2)}

        page = _page(post_edit(auth_client, rent, **typed))
        _answered(auth_client, rent, _follow(january) | _follow(february), **typed)

        assert page.count("Follow the template </label>") == 1
        assert page.count("Remove it </label>") == 1
        assert "Follow the template for all" in page
        assert "Still on the schedule: keep what you changed" in page
        assert _live_dates(rent)[:3] == [_DEC_1, _JAN_1, _MAR_1]
        assert price_read_at(row_answering(rent, _JAN_1), _DEC_10) == Decimal("2400.00")

    def test_a_new_price_asks_nothing_of_an_old_bill_still_due(self, auth_client, rent):
        """Every paycheck from Feb 6 at $600.00, January's typed as $1,210.00.

        January's is due before Feb 6 and is the monthly schedule's, so $600.00 a paycheck
        says nothing of it (task#6205): February's alone is asked about.
        """
        _type_over(auth_client, row_answering(rent, _JAN_1), "1210.00")
        february = row_answering(rent, _FEB_1)
        typed = {"amount": "600.00", "starts_on": _FEB_6.isoformat(), **_every_paycheck()}

        response = post_edit(auth_client, rent, **typed)
        _answered(auth_client, rent, _follow(february), **typed)

        assert _questions(response, rent) == {f"conflict_decision_{february.id}"}
        assert "Follow the template" not in _page(response)
        assert _live_dates(rent)[:4] == [_DEC_1, _JAN_1, _FEB_6, _FEB_20]
        assert price_read_at(row_answering(rent, _JAN_1), _DEC_10) == Decimal("1210.00")

    def test_one_only_moved_is_kept_at_its_own_schedules_price(
        self, auth_client, rent, paydays,
    ):
        """March's rent moved to Feb 20's paycheck, then $600.00 a paycheck: "Keep it".

        Its amount was never typed, so the button names none (task#6440): it comes to what
        a month of the old schedule costs, $1,200.00, said beside it.
        """
        march = _move(auth_client, row_answering(rent, _MAR_1), paydays[5])
        typed = {"amount": "600.00", **_every_paycheck()}

        page = _page(post_edit(auth_client, rent, **typed))
        _answered(
            auth_client, rent, {
                f"conflict_decision_{march.id}": "keep",
            }, **typed,
        )

        # February's, typed over, still says "Keep $1,250.00".
        assert "Keep it" in page
        assert 'Keep <span class="font-mono">$1,200.00</span>' not in page
        assert '<span class="font-mono">$1,200.00</span> once saved' in page
        assert price_read_at(row_answering(rent, _MAR_1), _DEC_10) == Decimal("1200.00")

    def test_one_typed_over_then_deleted_is_asked_nothing(self, auth_client, rent):
        """A new price on the same schedule saves at once, where it asked "Keep $1,250.00"."""
        delete_by_its_popover(auth_client, row_answering(rent, _FEB_1))

        assert "$1,250.00" not in save_edit(auth_client, rent, amount="1300.00")

        assert months_deleted(rent) == [(3, None)]

    @pytest.mark.parametrize("kind", ["bill"], indirect=True)
    @pytest.mark.parametrize("answer, left", [("keep", True), ("use", False)])
    def test_a_moved_bill_asks_about_the_account_as_well(
        self, auth_client, savings, rent, answer, left,
    ):
        """Moved to Savings and every paycheck: February's is kept there, or removed."""
        february = row_answering(rent, _FEB_1)
        typed = {"account_id": str(savings.id), **_every_paycheck()}

        page = _page(post_edit(auth_client, rent, **typed))
        _answered(auth_client, rent, {
            f"conflict_decision_{february.id}": answer,
            f"conflict_account_{february.id}": "use",
        }, **typed)

        assert "You moved <strong>Rent</strong> to <strong>Savings</strong>" in page
        assert (_FEB_1 in _live_dates(rent)) is left
        if left:
            assert row_answering(rent, _FEB_1).account_id == savings.id
            assert price_read_at(row_answering(rent, _FEB_1), _DEC_10) == Decimal("1250.00")
