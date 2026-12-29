"""
Shekel Budget App -- two rows of one definition on one date, when how often it repeats changes

Step#5216, its task#6406.  A date typed for a later occurrence can put two unpaid rows of one
bill on one day, each a real bill.  When how often it repeats then changes, both leave the old
line, the new line takes in one of them where it names that day, and the rest are off the
schedule for good (:mod:`app.services.line_start`).  Before, one bill's second row kept its old
place in the new line, so a $250.00 bill on May 25 was never planned and Apr 3's $100.00 became
$250.00.

**The pair** (:func:`_pair`): $100.00 every paycheck from Jan 9, four paid, today Feb 21.  Two
unpaid rows end on Apr 3, one of them moved by hand into Apr 17's paycheck.  Its two ways of
arising number them in either order:

* ``untouched first``: the next due date typed as Mar 20, taken by the 5th.  The 6th moves to
  Apr 3 and the 7th, moved by hand, stays there;
* ``moved first``: Mar 6's deleted, then the next due date typed as Mar 6, taken by the 6th.
  The 7th, moved by hand, stays on Apr 3 and the 8th moves there.

Paydays are every second Friday from Nov 28, 2025 (Feb 20, Mar 6, Mar 20, Apr 3, Apr 17, May 1)
to Jul 24, 2026, whose paycheck ends Aug 6.  Every figure is worked by hand from the card's
Decision on this task.  **The list the page shows is read before each save** and graded against
the rows after it (:func:`_answered_and_listed`), and each case ends with a second save.
"""

from datetime import date
from decimal import Decimal

import pytest

from app import ref_cache
from app.enums import RecurrenceUnitEnum, StatusEnum
from app.extensions import db
from app.models.scenario import Scenario
from app.models.transfer_template import TransferTemplate
from app.services import recurrence_engine, transfer_recurrence
from tests._card_terms import named_card
from tests._definition_edits import delete_by_its_popover, edit_door, save_edit
from tests._held_clock import signed_in_on
from tests._recurring_items import (
    every_row_of,
    price_read_at,
    recurring_item,
    row_answering,
    schedule_of,
)
from tests._test_helpers import rebuild_calendar
from tests.oracles.recurrence_baseline import EVERY_PERIOD, MONTHLY
from tests.test_routes._coming_dates_list import listed_by
from tests.test_routes._not_in_the_balance import not_in_it
from tests.test_routes.test_a_change_of_rhythm import _repeats
from tests.test_routes.test_a_line_re_dated import _pay
from tests.test_routes.test_an_answer_takes_the_whole_edit import _answered, _type_over
from tests.test_routes.test_card_repeating_row_moved import _move, _save

_JAN_1 = date(2026, 1, 1)
_JAN_9 = date(2026, 1, 9)
_FEB_1 = date(2026, 2, 1)
_FEB_21 = date(2026, 2, 21)
_MAR_1 = date(2026, 3, 1)
_MAR_6 = date(2026, 3, 6)
_MAR_20 = date(2026, 3, 20)
_MAR_24 = date(2026, 3, 24)
_MAR_25 = date(2026, 3, 25)
_APR_1 = date(2026, 4, 1)
_APR_3 = date(2026, 4, 3)
_APR_17 = date(2026, 4, 17)
_APR_24 = date(2026, 4, 24)
_APR_25 = date(2026, 4, 25)
_MAY_1 = date(2026, 5, 1)
_MAY_3 = date(2026, 5, 3)
_MAY_24 = date(2026, 5, 24)
_MAY_25 = date(2026, 5, 25)
_JUN_1 = date(2026, 6, 1)
_JUN_3 = date(2026, 6, 3)
_JUN_24 = date(2026, 6, 24)
_JUN_25 = date(2026, 6, 25)
_JUL_1 = date(2026, 7, 1)
_JUL_3 = date(2026, 7, 3)
_JUL_10 = date(2026, 7, 10)
_JUL_24 = date(2026, 7, 24)
_JUL_25 = date(2026, 7, 25)
_AUG_1 = date(2026, 8, 1)
_AUG_3 = date(2026, 8, 3)
#: The last day of the last saved paycheck: a date past it has no row yet.
_LAST_DAY = date(2026, 8, 6)

_EVERY_MONTH = RecurrenceUnitEnum.MONTH
_EVERY_PAYCHECK = RecurrenceUnitEnum.PERIOD

_ORDERS = ("untouched first", "moved first")


def _the_25th():
    """$250.00 a month on the 25th: Jan 25 has gone by, so it states the day alone."""
    return {"amount": "250.00", "starts_on": "2026-01-25", **_repeats(_EVERY_MONTH)}


def _the_3rd():
    """$250.00 a month on the 3rd, the first on Apr 3."""
    return {"amount": "250.00", "starts_on": "2026-04-03", **_repeats(_EVERY_MONTH)}


@pytest.fixture(name="paydays", autouse=True)
def _paydays(seed_user):
    """``{payday: its paycheck}``: every second Friday, Nov 28, 2025 to Jul 24, 2026."""
    periods = rebuild_calendar(seed_user["user"].id, date(2025, 11, 28), 18, 14)
    return {period.start_date: period for period in periods}


@pytest.fixture(name="kind", params=["bill", "transfer"])
def _kind(request):
    """Which of the two definitions the case is over."""
    return request.param


@pytest.fixture(name="on_feb_21", autouse=True)
def _on_feb_21(auth_client):
    """Today is Feb 21, inside Feb 20's paycheck."""
    with signed_in_on(auth_client, _FEB_21):
        yield


@pytest.fixture(name="bill")
def _paid_four(auth_client, seed_user, kind):
    """$100.00 every paycheck from Jan 9, its first four paid."""
    bill = recurring_item(seed_user, kind, EVERY_PERIOD, _JAN_9, "100.00")
    for day in (_JAN_9, date(2026, 1, 23), date(2026, 2, 6), date(2026, 2, 20)):
        _pay(auth_client, row_answering(bill, day))
    return bill


def _pair(client, bill, paydays, order):
    """Leave two of *bill*'s rows on Apr 3 as *order* says; return the moved and the other."""
    moved = _move(client, row_answering(bill, _APR_3), paydays[_APR_17])
    if order == "untouched first":
        save_edit(client, bill, starts_on="2026-03-20", next_due_taken_by="5")
    else:
        delete_by_its_popover(client, row_answering(bill, _MAR_6))
        save_edit(client, bill, starts_on="2026-03-06", next_due_taken_by="6")
    (untouched,) = [
        row for row in _live(bill) if row.occurs_on == _APR_3 and row.id != moved.id
    ]
    assert (untouched.id < moved.id) is (order == "untouched first")
    return moved, untouched


def _live(bill):
    """*bill*'s live unpaid rows, by date and then by id."""
    return sorted(
        (
            row for row in every_row_of(bill).values()
            if not row.is_deleted and not row.status.is_settled
        ),
        key=lambda row: (row.occurs_on, row.id),
    )


def _owed(bill):
    """``(day, amount)`` of each live unpaid row, by day and then by amount."""
    return sorted((row.occurs_on, price_read_at(row, _FEB_21)) for row in _live(bill))


def _at(amount, *days):
    """``(day, amount)`` of *days*, each at *amount*."""
    return [(day, Decimal(amount)) for day in days]


def _answered_and_listed(client, bill, answers, *, goes=None, **typed):
    """Save *bill*'s edit answering *answers*, ``{row: answer}``, its list read first.

    *goes* answers which accounts a row goes to, the same way.

    The list says what is left to pay once each row asked about is kept, so it is graded
    where every answer is "keep".
    """
    listed = listed_by(client, bill, **typed)
    assert listed.refusal is None
    if answers or goes:
        _answered(client, bill, {
            **{f"conflict_decision_{row.id}": answer for row, answer in answers.items()},
            **{f"conflict_account_{row.id}": answer for row, answer in (goes or {}).items()},
        }, **typed)
    else:
        save_edit(client, bill, **typed)
    if set(answers.values()) <= {"keep"}:
        shown = [one.due_after for one in listed.still_due if one.due_after <= _LAST_DAY]
        assert shown
        assert shown == [row.occurs_on for row in _live(bill)][:len(shown)]
    return listed


def _renamed_changes_nothing(client, bill):
    """Save a new name alone: every row stays as it was, one off the schedule included."""
    before = [
        (row.id, row.occurs_on, row.place_in_line, row.pay_period_id, price_read_at(row, _FEB_21))
        for row in _live(bill)
    ]
    save_edit(client, bill, name=f"{bill.name} again")
    assert before == [
        (row.id, row.occurs_on, row.place_in_line, row.pay_period_id, price_read_at(row, _FEB_21))
        for row in _live(bill)
    ]


@pytest.mark.parametrize("order", _ORDERS)
class TestThePair:
    """The Decision's worked case, bill and transfer, both orders of the pair."""

    def test_a_day_the_new_schedule_has_nothing_on(
        self, auth_client, bill, paydays, order,
    ):
        """$250.00 on the 25th, "keep": Apr 3's $100.00 once, and no month's $250.00 missing.

        The untouched Apr 3 goes, as every other old one from March on does.
        """
        moved, _ = _pair(auth_client, bill, paydays, order)

        _answered_and_listed(auth_client, bill, {moved: "keep"}, **_the_25th())

        assert _owed(bill) == [
            *_at("250.00", _MAR_25), *_at("100.00", _APR_3),
            *_at("250.00", _APR_25, _MAY_25, _JUN_25, _JUL_25),
        ]
        kept = row_answering(bill, _APR_3)
        assert (kept.id, kept.place_in_line, kept.pay_period_id) == (
            moved.id, None, paydays[_APR_17].id,
        )
        _renamed_changes_nothing(auth_client, bill)

    def test_a_day_the_new_schedule_names(self, auth_client, bill, paydays, order):
        """$250.00 on the 3rd from Apr 3: the moved row is April's, in Apr 17's paycheck.

        The untouched one goes, so April is paid once, and the moved one is not asked about:
        it was given no amount to keep (task#6440).  What was due before Apr 3 stays at
        $100.00: Mar 20's, or Mar 6's in the other order.
        """
        moved, _ = _pair(auth_client, bill, paydays, order)
        before = _MAR_20 if order == "untouched first" else _MAR_6

        _answered_and_listed(auth_client, bill, {}, **_the_3rd())

        assert _owed(bill) == [
            *_at("100.00", before),
            *_at("250.00", _APR_3, _MAY_3, _JUN_3, _JUL_3, _AUG_3),
        ]
        april = row_answering(bill, _APR_3)
        assert (april.id, april.pay_period_id) == (moved.id, paydays[_APR_17].id)
        assert april.place_in_line == bill.recurrence_rule.newest.from_place
        _renamed_changes_nothing(auth_client, bill)

    def test_an_archive_and_an_unarchive(self, auth_client, bill, paydays, order):
        """The untouched one deleted, the 25th, "keep", archived and brought back.

        The deleted one comes back with the rest and goes again: it is off the schedule and
        nobody changed it.  Each side of the round trip owes the same six.
        """
        moved, untouched = _pair(auth_client, bill, paydays, order)
        delete_by_its_popover(auth_client, untouched)
        _answered_and_listed(auth_client, bill, {moved: "keep"}, **_the_25th())
        owed = [
            *_at("250.00", _MAR_25), *_at("100.00", _APR_3),
            *_at("250.00", _APR_25, _MAY_25, _JUN_25, _JUL_25),
        ]
        assert _owed(bill) == owed

        for act in ("archive", "unarchive"):
            response = auth_client.post(f"{edit_door(bill)}/{act}", follow_redirects=True)
            assert response.status_code == 200, response.data[:400]

        assert _owed(bill) == owed
        assert row_answering(bill, _APR_3).id == moved.id

    def test_the_moved_one_deleted(self, auth_client, bill, paydays, order):
        """The moved one deleted, then the 3rd from Apr 3: the live one is April's $250.00.

        The deleted one was changed by hand, which would put it first were it live.
        """
        moved, untouched = _pair(auth_client, bill, paydays, order)
        delete_by_its_popover(auth_client, moved)

        _answered_and_listed(auth_client, bill, {}, **_the_3rd())

        assert _owed(bill)[1:] == _at("250.00", _APR_3, _MAY_3, _JUN_3, _JUL_3, _AUG_3)
        assert row_answering(bill, _APR_3).id == untouched.id
        _renamed_changes_nothing(auth_client, bill)

    @pytest.mark.parametrize("answer", ["keep", "use"])
    def test_both_changed_by_hand(self, auth_client, bill, paydays, order, answer):
        """The other typed as $120.00, then the 3rd: the older is April's and the other is asked.

        Both kept, Apr 3 owes the moved one's figure and $120.00, one of them the
        schedule's: $250.00 and $120.00 where the moved one is the older, else $100.00, its
        old schedule's price, and $120.00.  Asked to go, the one left out goes.  April's is
        asked whether it keeps its $120.00, and not where it is the moved one, given none.
        """
        moved, other = _pair(auth_client, bill, paydays, order)
        _type_over(auth_client, other, "120.00")
        older, newer = sorted((moved, other), key=lambda row: row.id)

        answers = {newer: answer} if older is moved else {older: "keep", newer: answer}

        _answered_and_listed(auth_client, bill, answers, **_the_3rd())

        costs = {
            moved.id: "250.00" if older is moved else "100.00", other.id: "120.00",
        }
        left = [older] if answer == "use" else [older, newer]
        assert [entry for entry in _owed(bill) if entry[0] == _APR_3] == sorted(
            (_APR_3, Decimal(costs[row.id])) for row in left
        )
        first_place = bill.recurrence_rule.newest.from_place
        assert [
            (row.id, row.place_in_line) for row in _live(bill) if row.occurs_on == _APR_3
        ] == [(older.id, first_place), (newer.id, None)][:len(left)]
        _renamed_changes_nothing(auth_client, bill)


class TestARowKeptOffTheSchedule:
    """One the owner chose to keep is taken in by a later change of repeat, never by a date."""

    @staticmethod
    def _kept_on_jul_24(client, bill, paydays):
        """Keep Jul 24's $100.00, moved by hand into Jul 10's paycheck, beside $250.00 a month."""
        kept = _move(client, row_answering(bill, _JUL_24), paydays[_JUL_10])
        _answered_and_listed(client, bill, {kept: "keep"}, **_the_25th())
        return kept.id

    def test_a_date_typed_onto_its_day_leaves_both_due(self, auth_client, bill, paydays):
        """The monthly $250.00 moved from the 25th to the 24th: Jul 24 owes $100.00 and $250.00."""
        kept = self._kept_on_jul_24(auth_client, bill, paydays)

        _answered_and_listed(auth_client, bill, {}, starts_on="2026-03-24")

        assert _owed(bill) == [
            *_at("250.00", _MAR_24, _APR_24, _MAY_24, _JUN_24),
            *_at("100.00", _JUL_24), *_at("250.00", _JUL_24),
        ]
        assert db.session.get(type(_live(bill)[0]), kept).place_in_line is None
        _renamed_changes_nothing(auth_client, bill)

    def test_an_amount_changed_alone_takes_nothing_in(self, auth_client, bill, paydays):
        """Then $275.00 a month: every monthly one follows it, and the kept $100.00 does not."""
        kept = self._kept_on_jul_24(auth_client, bill, paydays)
        save_edit(auth_client, bill, starts_on="2026-03-24")

        _answered_and_listed(auth_client, bill, {}, amount="275.00")

        assert _owed(bill) == [
            *_at("275.00", _MAR_24, _APR_24, _MAY_24, _JUN_24),
            *_at("100.00", _JUL_24), *_at("275.00", _JUL_24),
        ]
        assert db.session.get(type(_live(bill)[0]), kept).place_in_line is None

    def test_a_change_of_repeat_takes_the_schedules_own_first(
        self, auth_client, bill, paydays,
    ):
        """Then $300.00 every two months: Jul 24's $250.00 becomes $300.00, the $100.00 stays."""
        kept = self._kept_on_jul_24(auth_client, bill, paydays)
        save_edit(auth_client, bill, starts_on="2026-03-24")

        _answered_and_listed(
            auth_client, bill, {}, amount="300.00", **_repeats(_EVERY_MONTH, 2),
        )

        assert _owed(bill) == [
            *_at("300.00", _MAR_24, _MAY_24), *_at("100.00", _JUL_24),
            *_at("300.00", _JUL_24),
        ]
        assert db.session.get(type(_live(bill)[0]), kept).place_in_line is None

    def test_a_repeat_put_back_owes_the_month_once(self, auth_client, seed_user, kind):
        """April's rent typed as $1,250.00, made $600.00 a paycheck, then monthly again.

        April is kept through both saves and costs $1,250.00 once.  Every other month is
        $1,200.00, May's among them, though May 1 is a payday the $600.00 fell on.
        """
        rent = recurring_item(seed_user, kind, MONTHLY, _JAN_1, "1200.00")
        for day in (_JAN_1, _FEB_1):
            _pay(auth_client, row_answering(rent, day))
        april = row_answering(rent, _APR_1)
        _type_over(auth_client, april, "1250.00")
        _answered_and_listed(
            auth_client, rent, {april: "keep"}, amount="600.00",
            **_repeats(_EVERY_PAYCHECK),
        )
        assert row_answering(rent, _APR_1).place_in_line is None

        _answered_and_listed(
            auth_client, rent, {april: "keep"}, amount="1200.00",
            starts_on="2026-03-01", **_repeats(_EVERY_MONTH),
        )

        assert _owed(rent) == [
            *_at("1200.00", _MAR_1), *_at("1250.00", _APR_1),
            *_at("1200.00", _MAY_1, _JUN_1, _JUL_1, _AUG_1),
        ]
        assert row_answering(rent, _APR_1).id == april.id
        _renamed_changes_nothing(auth_client, rent)


def test_an_end_taken_away_later_finds_the_row_that_was_there(auth_client, bill):
    """$250.00 on the 24th until Jun 30, Jul 24's typed as $120.00 and kept, then for good.

    July is due once, at $120.00: its row was given July's place though the end came first.
    """
    july = row_answering(bill, _JUL_24)
    _type_over(auth_client, july, "120.00")
    owed = [
        *_at("250.00", _MAR_24, _APR_24, _MAY_24, _JUN_24), *_at("120.00", _JUL_24),
    ]
    _answered_and_listed(
        auth_client, bill, {july: "keep"}, amount="250.00", starts_on="2026-03-24",
        recurrence_end_mode="on_date", end_date="2026-06-30", **_repeats(_EVERY_MONTH),
    )
    assert _owed(bill) == owed

    _answered_and_listed(auth_client, bill, {}, recurrence_end_mode="never")

    assert _owed(bill) == owed
    assert row_answering(bill, _JUL_24).id == july.id


def test_the_one_with_a_note_is_the_months(auth_client, seed_user):
    """Two on Mar 20, one untouched and one with a note, then $250.00 a month from Mar 20.

    Mar 6's was deleted and Mar 20's paid early, so with the next one dated Mar 6 the one after
    it is due Mar 20 too, and has a note.  Stopping keeps both, and the paid one is then set
    back to unpaid.  The noted one is March's, so March is due once: the untouched one is the
    older, and taking it would leave the noted one due as well.
    """
    paying = recurring_item(seed_user, "transfer", EVERY_PERIOD, _JAN_9, "100.00")
    for day in (_JAN_9, date(2026, 1, 23), date(2026, 2, 6), date(2026, 2, 20)):
        _pay(auth_client, row_answering(paying, day))
    delete_by_its_popover(auth_client, row_answering(paying, _MAR_6))
    untouched = row_answering(paying, _MAR_20)
    _pay(auth_client, untouched)
    save_edit(auth_client, paying, starts_on="2026-03-06", next_due_taken_by="7")
    (noted,) = (row for row in every_row_of(paying).values() if row.place_in_line == 8)
    assert noted.occurs_on == _MAR_20
    assert _save(auth_client, noted, notes="Ask Ann").status_code == 200
    db.session.refresh(noted)
    assert (noted.notes, noted.is_override) == ("Ask Ann", False)
    save_edit(auth_client, paying, recurrence_unit="")
    db.session.refresh(untouched)
    assert _save(
        auth_client, untouched, status_id=str(ref_cache.status_id(StatusEnum.PROJECTED)),
    ).status_code == 200
    db.session.expire_all()
    assert [row.id for row in _live(paying)] == [untouched.id, noted.id]

    save_edit(
        auth_client, paying, amount="250.00", starts_on="2026-03-20",
        **_repeats(_EVERY_MONTH),
    )

    assert _owed(paying) == _at("250.00", *(date(2026, month, 20) for month in range(3, 8)))
    assert row_answering(paying, _MAR_20).id == noted.id


@pytest.mark.parametrize("goes", ["use", "keep"])
@pytest.mark.parametrize("paid_into", ["savings", "another card"])
def test_a_transfer_put_on_a_cards_due_dates(auth_client, seed_user, paid_into, goes):
    """$100.00 on the 10th, March's typed as $120.00, made to pay the Visa on its due dates.

    The Visa falls due on the 10th, so each month's transfer is that date's payment and
    March's is due once, at $120.00.  The other account is no card, or one due on the 27th:
    matched on its dates, March's would be a second payment beside a new $100.00.  Typed
    over, March's goes to the Visa only where its owner says so (task#6540), and is
    March's once either way.
    """
    visa = named_card(seed_user, "Visa", due_day=10, days=23)
    discover = named_card(seed_user, "Discover")
    paying = recurring_item(seed_user, "transfer", MONTHLY, date(2026, 3, 10), "100.00")
    if paid_into == "another card":
        save_edit(auth_client, paying, to_account_id=str(discover.id))
    march = row_answering(paying, date(2026, 3, 10))
    said = not_in_it(march) if paid_into == "another card" else {}
    _type_over(auth_client, march, "120.00", **said)
    before = {row.occurs_on: row.id for row in _live(paying)}
    was_paid_into = march.to_account_id

    _answered_and_listed(
        auth_client, paying, {}, goes={march: goes}, to_account_id=str(visa.id),
        starts_on="2026-03-10", **_repeats(RecurrenceUnitEnum.DUE_DATE),
    )

    assert _owed(paying) == [
        *_at("120.00", date(2026, 3, 10)),
        *_at("100.00", *(date(2026, month, 10) for month in (4, 5, 6, 7))),
    ]
    assert {row.occurs_on: row.id for row in _live(paying)} == before
    assert {row.occurs_on.month: row.to_account_id for row in _live(paying)} == {
        3: visa.id if goes == "use" else was_paid_into,
        **dict.fromkeys((4, 5, 6, 7), visa.id),
    }
    _renamed_changes_nothing(auth_client, paying)


def test_each_scenario_settles_its_own(auth_client, seed_user, bill):
    """A what-if's Apr 3 takes April's place there, as the baseline's does here."""
    what_if = Scenario(user_id=seed_user["user"].id, name="What if", is_baseline=False)
    db.session.add(what_if)
    db.session.flush()
    engine = (
        transfer_recurrence if isinstance(bill, TransferTemplate) else recurrence_engine
    )
    engine.generate_for_template(bill, schedule_of(bill.user_id), what_if.id)
    db.session.commit()

    save_edit(auth_client, bill, **_the_3rd())

    place = bill.recurrence_rule.newest.from_place
    assert {
        (row.scenario_id, row.place_in_line) for row in every_row_of(bill).values()
        if row.occurs_on == _APR_3
    } == {(seed_user["scenario"].id, place), (what_if.id, place)}


def test_a_stopped_transfer_given_a_schedule_again(auth_client, seed_user, paydays):
    """Two on Apr 3 changed by hand, stopped, then $250.00 a month from Apr 3: both stay due.

    Stopping keeps each, since its owner changed it.  The older, typed as $120.00, is
    April's; the save asks about the moved one, which nothing on the new schedule is for
    (task#6441).  Kept, it stays beside April's at the $100.00 its schedule cost.
    """
    paying = recurring_item(seed_user, "transfer", EVERY_PERIOD, _JAN_9, "100.00")
    for day in (_JAN_9, date(2026, 1, 23), date(2026, 2, 6), date(2026, 2, 20)):
        _pay(auth_client, row_answering(paying, day))
    moved, other = _pair(auth_client, paying, paydays, "untouched first")
    _type_over(auth_client, other, "120.00")
    save_edit(auth_client, paying, recurrence_unit="")
    assert [(row.id, row.place_in_line) for row in _live(paying)] == [
        (other.id, None), (moved.id, None),
    ]

    _answered(
        auth_client, paying, {f"conflict_decision_{moved.id}": "keep"},
        **_repeats(_EVERY_MONTH), starts_on="2026-04-03",
    )

    assert [
        (row.id, row.place_in_line) for row in _live(paying) if row.occurs_on == _APR_3
    ] == [(other.id, 1), (moved.id, None)]
    assert _owed(paying) == [
        *_at("100.00", _APR_3), *_at("120.00", _APR_3),
        *_at("100.00", _MAY_3, _JUN_3, _JUL_3, _AUG_3),
    ]
    _renamed_changes_nothing(auth_client, paying)
