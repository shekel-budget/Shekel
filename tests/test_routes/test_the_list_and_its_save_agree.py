"""
Shekel Budget App -- the edit page's list says what the save does, deleted and waiting bills too

Step#5216, its task#6408 and the card's six Decisions on it.  The list promised a date the save
then gave to a bill its owner had deleted, so nothing was due that day; it said a bill with a
price of its own moved past the saved paychecks, where the save left it; and where how often a
bill repeats changed it paired old and new by their place in the line, so a bill that stayed was
listed as moving.

**Every case reads the list first and holds the save to it** (:func:`_agree`): each bill still to
be paid is on the day and in the paycheck the list gave it.

Paydays are every second Friday from Nov 28, 2025 (Jan 9, Jan 23, Feb 6, Feb 20, Mar 6, Mar 20,
Apr 3, Apr 17, May 1, May 15) to May 29, 2026, whose paycheck ends Jun 11.  Four more are Jun 12,
Jun 26, Jul 10 and Jul 24.
"""

from datetime import date
from decimal import Decimal

import pytest

from app import ref_cache
from app.enums import PeriodPlacementEnum, RecurrenceUnitEnum
from tests._definition_edits import delete_by_its_popover, post_edit, save_edit
from tests._held_clock import signed_in_on
from tests._recurring_items import every_row_of, price_read_at, recurring_item, row_answering
from tests._test_helpers import months_deleted, months_offered, rebuild_calendar
from tests.oracles.recurrence_baseline import ANNUAL, MONTHLY
from tests.test_routes._coming_dates_list import listed_by
from tests.test_routes.test_a_change_of_rhythm import _repeats
from tests.test_routes.test_a_line_re_dated import _paid_from_books_opened_on, _pay
from tests.test_routes.test_an_answer_takes_the_whole_edit import _type_over
from tests.test_routes.test_an_edit_keeps_a_leftover_row import _live_dates
from tests.test_routes.test_card_repeating_row_moved import _move, _save
from tests.test_routes.test_the_next_due_pick import _press

_JAN_10 = date(2026, 1, 10)
_FEB_10 = date(2026, 2, 10)
_FEB_15 = date(2026, 2, 15)
_MAR_10 = date(2026, 3, 10)
_APR_10 = date(2026, 4, 10)
_MAY_10 = date(2026, 5, 10)
_JUN_10 = date(2026, 6, 10)
_LAST_SAVED_DAY = date(2026, 6, 11)

_MONTH = RecurrenceUnitEnum.MONTH
_PAYCHECK = RecurrenceUnitEnum.PERIOD
_YEAR = RecurrenceUnitEnum.YEAR


@pytest.fixture(name="paydays", autouse=True)
def _paydays(seed_user):
    """``{payday: its paycheck}``, the module docstring's."""
    periods = rebuild_calendar(seed_user["user"].id, date(2025, 11, 28), 14, 14)
    return {period.start_date: period for period in periods}


@pytest.fixture(name="kind", params=["bill", "transfer"])
def _kind(request):
    """Whose edit form the case is over."""
    return request.param


def _short(day):
    """*day* as a case writes it: ``"Feb 25"``, with its year where that is not 2026."""
    if day is None:
        return None
    return f"{day:%b %-d}" if day.year == 2026 else f"{day:%b %-d, %Y}"


def _pairs(listed, how_many=5):
    """The first *how_many* lines of the list as ``(due now, due once saved)``."""
    return [
        (_short(one.due_now), _short(one.due_after)) for one in listed.dates[:how_many]
    ]


def _where(definition):
    """``[(day, its paycheck's payday)]`` of each unpaid bill, by day."""
    return sorted(
        (row.occurs_on, row.pay_period.start_date) for row in every_row_of(definition).values()
        if not row.is_deleted and not row.status.is_immutable
    )


def _agree(client, definition, **typed):
    """Return the list read with *typed* on the form, once its save has left just what it says.

    The save posts the dot the list marks, as the page does.  The list is as long as its
    first few, so the rows are held to it as far as it goes.
    """
    listed = listed_by(client, definition, **typed)
    assert listed.refusal is None
    assert [one.due_after for one in listed.still_due] == sorted(
        one.due_after for one in listed.still_due
    )
    posted = {name: value for name, value in typed.items() if name != "next_due_taken_by"}
    if listed.marked:
        posted["next_due_taken_by"] = str(listed.marked[0])
    save_edit(client, definition, **posted)
    shown = [
        (one.due_after, one.paycheck) for one in listed.still_due if one.paycheck is not None
    ]
    assert shown
    assert _where(definition)[:len(shown)] == shown
    if len(shown) < len(listed.still_due):
        assert len(_where(definition)) == len(shown)
    return listed


def _extend(client):
    """Add the next four paychecks, Jun 12 to Jul 24."""
    response = client.post("/pay-periods/extend", data={"num_periods": "4"})
    assert response.status_code == 302


def _march_deleted(client, seed_user, kind):
    """$100.00 a month on the 10th, January and February paid and March deleted."""
    paying = recurring_item(seed_user, kind, MONTHLY, _JAN_10, "100.00")
    _pay(client, row_answering(paying, _JAN_10))
    _pay(client, row_answering(paying, _FEB_10))
    delete_by_its_popover(client, row_answering(paying, _MAR_10))
    return paying


@pytest.fixture(name="on_feb_15")
def _on_feb_15(auth_client):
    """Today is Feb 15, inside Feb 6's paycheck."""
    with signed_in_on(auth_client, _FEB_15):
        yield


@pytest.mark.usefixtures("on_feb_15")
class TestADateTypedOnTheDayOfADeletedOne:
    """The date typed is due (**ruling#5860**), and the deleted one stays deleted."""

    def test_beside_a_change_of_how_often(self, auth_client, seed_user, kind):
        """"Every 2 months" with Mar 10 typed: Mar 10 and May 10 are due, and April's goes."""
        paying = _march_deleted(auth_client, seed_user, kind)

        listed = _agree(
            auth_client, paying, starts_on="2026-03-10", repeats_on="",
            **_repeats(_MONTH, 2),
        )

        assert listed.title == f"Which {kind} is due Mar 10, 2026?"
        assert _pairs(listed, 4) == [
            (None, "Mar 10"), ("Apr 10", None), ("May 10", "May 10"), ("Jul 10", "Jul 10"),
        ]
        assert _live_dates(paying) == [_JAN_10, _FEB_10, _MAR_10, _MAY_10]
        assert price_read_at(row_answering(paying, _MAR_10), _FEB_15) == Decimal("100.00")
        assert months_deleted(paying) == [(None, _MAR_10)]

    def test_after_a_repeat_changed_and_changed_back(self, auth_client, seed_user, kind):
        """Every 2 paychecks, then monthly again from Mar 10: due each 10th from March."""
        paying = _march_deleted(auth_client, seed_user, kind)
        _agree(auth_client, paying, **_repeats(_PAYCHECK, 2))

        _agree(
            auth_client, paying, starts_on="2026-03-10", repeats_on="",
            **_repeats(_MONTH),
        )

        assert _live_dates(paying) == [
            _JAN_10, _FEB_10, _MAR_10, _APR_10, _MAY_10, _JUN_10,
        ]

    def test_beside_the_same_repeat(self, auth_client, seed_user, kind):
        """No change of how often: April's bill takes Mar 10, as it did before this task."""
        paying = _march_deleted(auth_client, seed_user, kind)

        _agree(auth_client, paying, starts_on="2026-03-10", repeats_on="")

        assert _live_dates(paying) == [
            _JAN_10, _FEB_10, _MAR_10, _APR_10, _MAY_10, _JUN_10,
        ]

    def test_one_deleted_later_in_the_schedule_stays_deleted(
        self, auth_client, seed_user, kind,
    ):
        """May 10 is deleted too: every 2 months from Mar 10 owes Mar 10 and not May 10."""
        paying = _march_deleted(auth_client, seed_user, kind)
        delete_by_its_popover(auth_client, row_answering(paying, _MAY_10))

        listed = _agree(
            auth_client, paying, starts_on="2026-03-10", repeats_on="",
            **_repeats(_MONTH, 2),
        )

        assert _pairs(listed, 3) == [
            (None, "Mar 10"), ("Apr 10", None), ("Jul 10", "Jul 10"),
        ]
        assert _live_dates(paying) == [_JAN_10, _FEB_10, _MAR_10]

    def test_a_schedule_given_again(self, auth_client, seed_user):
        """A transfer stopped, then monthly with "Starts on" Mar 10: due Mar 10."""
        paying = _march_deleted(auth_client, seed_user, "transfer")
        save_edit(auth_client, paying, recurrence_unit="")
        assert _live_dates(paying) == [_JAN_10, _FEB_10]

        save_edit(
            auth_client, paying, starts_on="2026-03-10", recurrence_end_mode="never",
            recurrence_placement=str(
                ref_cache.period_placement_id(PeriodPlacementEnum.CONTAINING_DATE),
            ),
            **_repeats(_MONTH),
        )

        assert _live_dates(paying) == [
            _JAN_10, _FEB_10, _MAR_10, _APR_10, _MAY_10, _JUN_10,
        ]

    def test_one_paid_on_its_date_since_is_not_offered_back(self, auth_client, seed_user):
        """Mar 10 typed for every 2 months, and paid.  Stopped, then monthly from Jan 10.

        March is the paid one's, so the one deleted before it is not there to bring back.
        """
        paying = _march_deleted(auth_client, seed_user, "transfer")
        _agree(
            auth_client, paying, starts_on="2026-03-10", repeats_on="", **_repeats(_MONTH, 2),
        )
        _pay(auth_client, row_answering(paying, _MAR_10))
        save_edit(auth_client, paying, recurrence_unit="")

        save_edit(
            auth_client, paying, starts_on="2026-01-10", recurrence_end_mode="never",
            recurrence_placement=str(
                ref_cache.period_placement_id(PeriodPlacementEnum.CONTAINING_DATE),
            ),
            **_repeats(_MONTH),
        )

        assert row_answering(paying, _MAR_10).place_in_line == 3
        assert months_deleted(paying) == [(None, _MAR_10)]
        assert not months_offered(paying)

    def test_an_archived_ones_hidden_bill_is_not_deleted(self, auth_client, seed_user, kind):
        """Archived with March unpaid, made every 2 months from Mar 10: March is owed once."""
        paying = recurring_item(seed_user, kind, MONTHLY, _JAN_10, "100.00")
        _pay(auth_client, row_answering(paying, _JAN_10))
        _pay(auth_client, row_answering(paying, _FEB_10))
        march = row_answering(paying, _MAR_10).id
        _press(auth_client, paying, "archive")

        save_edit(
            auth_client, paying, starts_on="2026-03-10", repeats_on="",
            **_repeats(_MONTH, 2),
        )
        _press(auth_client, paying, "unarchive")

        assert _live_dates(paying) == [_JAN_10, _FEB_10, _MAR_10, _MAY_10]
        assert every_row_of(paying)[march].is_deleted is False


@pytest.mark.usefixtures("on_feb_15")
class TestTheDateSuggested:
    """Left alone, the new schedule never starts on the day of one that was deleted."""

    @pytest.mark.parametrize("rhythm, second", [
        ((_MONTH, 2), "Jun 10"), ((_MONTH, 3), "Jul 10"), ((_YEAR,), "Apr 10, 2027"),
    ], ids=["every 2 months", "every 3 months", "yearly"])
    def test_it_starts_with_the_next_one(
        self, auth_client, seed_user, kind, rhythm, second,
    ):
        """Apr 10, the date the box shows: a yearly one was next due Mar 10, 2027."""
        paying = _march_deleted(auth_client, seed_user, kind)

        listed = _agree(auth_client, paying, **_repeats(*rhythm))

        assert listed.title == f"Which {kind} does the new schedule start with?"
        assert (listed.dots, listed.marked) == ([3], [3])
        assert _pairs(listed, 2) == [("Apr 10", "Apr 10"), (second, second)]

    def test_a_payday_in_the_month_it_was_deleted_from(self, auth_client, seed_user, kind):
        """Every paycheck starts Mar 6: a deleted one holds only its own day back."""
        paying = _march_deleted(auth_client, seed_user, kind)

        listed = _agree(auth_client, paying, **_repeats(_PAYCHECK))

        assert _pairs(listed, 2) == [(None, "Mar 6"), (None, "Mar 20")]

    def test_a_new_one_on_that_day_is_what_it_starts_with(
        self, auth_client, seed_user, kind,
    ):
        """Mar 10 typed since: that one is due, so every 3 months starts with it."""
        paying = _march_deleted(auth_client, seed_user, kind)
        _agree(
            auth_client, paying, starts_on="2026-03-10", repeats_on="",
            **_repeats(_MONTH, 2),
        )

        listed = _agree(auth_client, paying, **_repeats(_MONTH, 3))

        assert _pairs(listed, 2) == [("Mar 10", "Mar 10"), (None, "Jun 10")]

    def test_counted_from_a_date_gone_by(self, auth_client, seed_user, kind):
        """"Jan 10" typed beside "every 2 months": Mar 10 is a deleted one's, so May 10.

        Apr 10's is still to be paid before that, so it stays (**ruling#5684**).
        """
        paying = _march_deleted(auth_client, seed_user, kind)

        listed = _agree(
            auth_client, paying, starts_on="2026-01-10", repeats_on="",
            **_repeats(_MONTH, 2),
        )

        assert listed.title == (
            "Counting from Jan 10, 2026, which has already passed, the new schedule "
            "starts May 10, 2026."
        )
        assert _live_dates(paying) == [_JAN_10, _FEB_10, _APR_10, _MAY_10]


def _typed_price(client, row):
    """Make *row* $123.45."""
    _type_over(client, row, "123.45")


def _noted(client, row):
    """Write a note on *row*."""
    assert _save(client, row, notes="Ask them").status_code == 200


class TestABillThatWaitsForItsPaycheck:
    """One no save removes stays put until the paycheck holding its new date is added."""

    @pytest.mark.parametrize("keep", [_typed_price, _noted], ids=["its price", "its note"])
    def test_one_changed_by_its_owner(self, auth_client, seed_user, paydays, kind, keep):
        """The 28th typed with Jun 10's changed: Jun 28 is past Jun 11, so it stays for now."""
        paying = recurring_item(seed_user, kind, MONTHLY, _APR_10, "100.00")
        with signed_in_on(auth_client, date(2026, 4, 1)):
            june = row_answering(paying, _JUN_10)
            keep(auth_client, june)
            costs = price_read_at(june, _APR_10)

            listed = _agree(auth_client, paying, starts_on="2026-04-28", repeats_on="")

            assert _pairs(listed, 3) == [
                ("Apr 10", "Apr 28"), ("May 10", "May 28"), ("Jun 10", "Jun 10"),
            ]
            assert listed.dates[2].paycheck == date(2026, 5, 29)
            assert (
                "Jun 10, 2026 stays as it is until your plan reaches its new date, "
                "Jun 28, 2026."
            ) in listed.text
            assert june.pay_period_id == paydays[date(2026, 5, 29)].id

            _extend(auth_client)

            assert _where(paying)[2:] == [
                (date(2026, 6, 28), date(2026, 6, 26)),
                (date(2026, 7, 28), date(2026, 7, 24)),
            ]
            moved = row_answering(paying, date(2026, 6, 28))
            assert (moved.id, moved.due_date) == (june.id, date(2026, 6, 28))
            assert price_read_at(moved, _APR_10) == costs

            assert "stays as it is until" not in listed_by(auth_client, paying).text
            before = _where(paying)
            save_edit(auth_client, paying, name="Renamed")
            assert _where(paying) == before

    def test_one_left_from_an_ended_paycheck(self, auth_client, seed_user, kind):
        """December to February unpaid, May 28 typed for December's: January's waits.

        **ruling#4960** keeps January's, whose paycheck has ended.  Its new date is Jun 28.
        """
        paying = recurring_item(seed_user, kind, MONTHLY, date(2025, 12, 24), "90.00")
        with signed_in_on(auth_client, date(2026, 3, 1)):
            listed = _agree(
                auth_client, paying, starts_on="2026-05-28", repeats_on="",
                next_due_taken_by="1",
            )

            assert _pairs(listed, 3) == [
                ("Jan 24", "Jan 24"), ("Dec 24, 2025", "May 28"), ("Feb 24", "Jul 28"),
            ]
            assert "Jan 24, 2026 stays as it is until" in listed.text

            _extend(auth_client)

            assert [day for day, _payday in _where(paying)] == [
                date(2026, 5, 28), date(2026, 6, 28), date(2026, 7, 28),
            ]

    def test_the_one_the_date_was_typed_for(self, auth_client, seed_user, kind):
        """May 10's changed, and Jul 28 typed for it: asked about by the date typed."""
        paying = recurring_item(seed_user, kind, MONTHLY, _MAY_10, "100.00")
        with signed_in_on(auth_client, date(2026, 5, 2)):
            _type_over(auth_client, row_answering(paying, _MAY_10), "123.45")

            listed = _agree(
                auth_client, paying, starts_on="2026-07-28", repeats_on="",
                next_due_taken_by="1",
            )

            assert listed.title == f"Which {kind} is due Jul 28, 2026?"
            assert listed.marked == [1]
            assert _pairs(listed, 2) == [("May 10", "May 10"), ("Jun 10", "Aug 28")]

            _extend(auth_client)

            assert _where(paying) == [(date(2026, 7, 28), date(2026, 7, 24))]


    def test_one_whose_day_is_not_changed_waits_for_nothing(
        self, auth_client, seed_user, kind,
    ):
        """"Funded from" alone: June's payday is then Jun 12, not saved; its day is the same."""
        paying = recurring_item(seed_user, kind, MONTHLY, _MAY_10, "100.00")
        with signed_in_on(auth_client, date(2026, 5, 2)):
            _type_over(auth_client, row_answering(paying, _JUN_10), "123.45")

            listed = _agree(auth_client, paying, recurrence_placement=str(
                ref_cache.period_placement_id(
                    PeriodPlacementEnum.PERIOD_STARTING_ON_OR_AFTER,
                ),
            ))

            assert _pairs(listed, 2) == [("May 10", "May 10"), ("Jun 10", "Jun 10")]
            assert "stays as it is until" not in listed.text


class TestOneMovedByHand:
    """It stays where its owner put it, and no date past the saved paychecks is typed for it."""

    @pytest.fixture(name="moved")
    def _moved(self, auth_client, seed_user, paydays, kind):
        """$100.00 on the 10th from May 10, that one moved into May 29's paycheck, on May 2."""
        paying = recurring_item(seed_user, kind, MONTHLY, _MAY_10, "100.00")
        with signed_in_on(auth_client, date(2026, 5, 2)):
            _move(auth_client, row_answering(paying, _MAY_10), paydays[date(2026, 5, 29)])
            yield paying

    def test_a_date_past_the_saved_paychecks_is_refused(self, auth_client, moved):
        """Jun 15 typed is the one moved's by itself where no other is unpaid."""
        _pay(auth_client, row_answering(moved, _JUN_10))
        refusal = (
            "The one due May 10, 2026 was moved by hand, and Jun 15, 2026 isn't in your "
            "plan yet, so it can't move there. Choose an earlier date."
        )
        typed = {"starts_on": "2026-06-15", "repeats_on": "", "next_due_taken_by": "1"}
        before = _where(moved)

        page = post_edit(auth_client, moved, **typed).data.decode()

        assert refusal.replace("'", "&#39;") in page
        assert _where(moved) == before

    def test_it_is_not_offered_for_one(self, auth_client, moved):
        """Jul 28 typed: June's to August's could take it, and May's has no dot.

        Taken for August's, June's and July's stay due on the 10th.
        """
        listed = _agree(auth_client, moved, starts_on="2026-07-28", repeats_on="")

        assert (listed.dots, listed.marked) == ([2, 3, 4], [3])

    def test_it_takes_one_in_a_saved_paycheck(self, auth_client, moved):
        """May 20 typed for it is the later word (**ruling#5860**)."""
        _agree(
            auth_client, moved, starts_on="2026-05-20", repeats_on="",
            next_due_taken_by="1",
        )

        assert _where(moved) == [(date(2026, 5, 20), date(2026, 5, 15))]

    def test_no_added_paycheck_moves_it(self, auth_client, moved):
        """The 28th typed for June's: May's stays on May 10, before and after four more."""
        listed = _agree(
            auth_client, moved, starts_on="2026-05-28", repeats_on="",
            next_due_taken_by="2",
        )
        assert "stays as it is until" not in listed.text

        _extend(auth_client)

        assert _where(moved)[0] == (_MAY_10, date(2026, 5, 29))

    def test_one_after_the_date_typed_waits_for_nothing(
        self, auth_client, seed_user, paydays, kind,
    ):
        """June's put in May 15's paycheck, May 28 typed for May's: June's never goes to Jun 28."""
        paying = recurring_item(seed_user, kind, MONTHLY, _MAY_10, "100.00")
        with signed_in_on(auth_client, date(2026, 5, 2)):
            _move(auth_client, row_answering(paying, _JUN_10), paydays[date(2026, 5, 15)])

            listed = _agree(
                auth_client, paying, starts_on="2026-05-28", repeats_on="",
                next_due_taken_by="1",
            )
            assert _pairs(listed, 3) == [
                ("May 10", "May 28"), ("Jun 10", "Jun 10"), ("Jul 10", "Jul 28"),
            ]
            assert "stays as it is until" not in listed.text

            _extend(auth_client)

            assert _where(paying) == [
                (date(2026, 5, 28), date(2026, 5, 15)),
                (_JUN_10, date(2026, 5, 15)),
                (date(2026, 7, 28), date(2026, 7, 24)),
            ]


class TestFundedFromChangedBesideTheDate:
    """Who put a bill where it is, is asked of the setting that put it there.

    Each on the 10th, in the paycheck it falls in, on Feb 1.  The save changes "Funded from" to
    the payday on or after and types Feb 12, so April's 12th belongs to Apr 17's paycheck.
    """

    @pytest.fixture(name="refunded")
    def _refunded(self):
        """What the save posts beside its name and amount."""
        return {"starts_on": "2026-02-12", "repeats_on": "", "recurrence_placement": str(
            ref_cache.period_placement_id(
                PeriodPlacementEnum.PERIOD_STARTING_ON_OR_AFTER,
            ),
        )}

    def test_one_with_a_price_of_its_own_moves(
        self, auth_client, seed_user, kind, refunded,
    ):
        """April's at $123.45 goes to Apr 12 and Apr 17's paycheck, as the ones beside it do.

        It stayed Apr 10 in Apr 3's, where the new setting does not put an Apr 10 bill.
        """
        paying = recurring_item(seed_user, kind, MONTHLY, _FEB_10, "100.00")
        with signed_in_on(auth_client, date(2026, 2, 1)):
            april = row_answering(paying, _APR_10)
            _type_over(auth_client, april, "123.45")

            _agree(auth_client, paying, **refunded)

            assert (april.occurs_on, april.pay_period.start_date) == (
                date(2026, 4, 12), date(2026, 4, 17),
            )
            assert price_read_at(april, _FEB_10) == Decimal("123.45")

    def test_one_moved_by_hand_stays(
        self, auth_client, seed_user, paydays, kind, refunded,
    ):
        """April's put in Apr 17's stays as its owner left it, though the setting agrees now."""
        paying = recurring_item(seed_user, kind, MONTHLY, _FEB_10, "100.00")
        with signed_in_on(auth_client, date(2026, 2, 1)):
            april = row_answering(paying, _APR_10)
            _move(auth_client, april, paydays[date(2026, 4, 17)])

            _agree(auth_client, paying, **refunded)

            assert (april.occurs_on, april.pay_period.start_date) == (
                _APR_10, date(2026, 4, 17),
            )


class TestDueNow:
    """Where how often it repeats changes, what is due on that very day now, or nothing."""

    def test_a_bill_that_stays_is_no_other_ones_line(self, auth_client, seed_user, kind):
        """January's deleted, then every 2 months from Feb 19: Feb 19's and Apr 19's stay.

        The list said "nothing" was due Feb 19 and that Feb 19's went to Apr 19.
        """
        paying = recurring_item(seed_user, kind, MONTHLY, date(2026, 1, 19), "90.00")
        with signed_in_on(auth_client, date(2026, 1, 12)):
            delete_by_its_popover(auth_client, row_answering(paying, date(2026, 1, 19)))

            listed = _agree(auth_client, paying, **_repeats(_MONTH, 2))

            assert _pairs(listed, 3) == [
                ("Feb 19", "Feb 19"), ("Apr 19", "Apr 19"), ("Jun 19", "Jun 19"),
            ]

    def test_one_changed_by_hand_is_listed_once(self, auth_client, seed_user, kind):
        """March's at $123.45, every 2 months from Feb 10: it stays due beside the new ones."""
        paying = recurring_item(seed_user, kind, MONTHLY, _FEB_10, "100.00")
        with signed_in_on(auth_client, date(2026, 2, 1)):
            _type_over(auth_client, row_answering(paying, _MAR_10), "123.45")

            listed = listed_by(
                auth_client, paying, next_due_taken_by="1", **_repeats(_MONTH, 2),
            )

            assert _pairs(listed, 4) == [
                ("Feb 10", "Feb 10"), ("Mar 10", "Mar 10"), ("Apr 10", "Apr 10"),
                ("Jun 10", "Jun 10"),
            ]

    def test_paydays_are_new_and_the_bill_still_due_is_not(
        self, auth_client, seed_user, kind,
    ):
        """Rent of Jan 25 made every paycheck on Jan 30: Feb 6 is in place of Feb 25's."""
        rent = recurring_item(seed_user, kind, MONTHLY, date(2026, 1, 25), "1200.00")
        with signed_in_on(auth_client, date(2026, 1, 30)):
            listed = _agree(auth_client, rent, **_repeats(_PAYCHECK))

            assert _pairs(listed, 3) == [
                ("Jan 25", "Jan 25"), ("Feb 25", "Feb 6"), (None, "Feb 20"),
            ]

    def test_one_the_paychecks_do_not_reach_is_due_now(self, auth_client, seed_user, kind):
        """Yearly, due Jun 15, made monthly on May 31: Jun 15 is no change and Jul 15 is new."""
        yearly = recurring_item(seed_user, kind, ANNUAL, date(2026, 6, 15), "1200.00")
        with signed_in_on(auth_client, date(2026, 5, 31)):
            listed = listed_by(auth_client, yearly, **_repeats(_MONTH))

            assert _pairs(listed, 2) == [("Jun 15", "Jun 15"), (None, "Jul 15")]

    def test_a_bill_that_stays_names_the_paycheck_it_is_in(
        self, auth_client, seed_user, kind,
    ):
        """"Funded from" changed to the payday on or after: no saved row moves.

        Jun 10's payday is then Jun 12, not saved yet, so that one is planned again with it.
        """
        paying = recurring_item(seed_user, kind, MONTHLY, _FEB_10, "100.00")
        with signed_in_on(auth_client, date(2026, 2, 1)):
            listed = _agree(auth_client, paying, recurrence_placement=str(
                ref_cache.period_placement_id(
                    PeriodPlacementEnum.PERIOD_STARTING_ON_OR_AFTER,
                ),
            ))

            assert [one.paycheck for one in listed.dates] == [
                date(2026, 2, 6), date(2026, 3, 6), date(2026, 4, 3), date(2026, 5, 1),
                None,
            ]


class TestADateNoSaveWritesABillFor:
    """The list leaves it out, or says that nothing is due there now."""

    def test_one_before_the_first_payday(self, auth_client, seed_user, kind):
        """Due Nov 25 with the first payday Nov 28: Dec 25's is the first there will ever be.

        The list said the save would add one for Nov 25, though nothing had been changed.
        """
        paying = recurring_item(seed_user, kind, MONTHLY, date(2025, 11, 25), "100.00")
        with signed_in_on(auth_client, date(2025, 11, 20)):
            listed = _agree(auth_client, paying)

            assert _pairs(listed, 2) == [
                ("Dec 25, 2025", "Dec 25, 2025"), ("Jan 25", "Jan 25"),
            ]

            typed = _agree(auth_client, paying, starts_on="2025-11-26", repeats_on="")

            assert _pairs(typed, 2) == [
                ("Dec 25, 2025", "Dec 26, 2025"), ("Jan 25", "Jan 26"),
            ]

    def test_one_on_the_day_the_books_opened(self, auth_client, seed_user, kind):
        """Due Feb 16, the day the account's books open: "Feb 25" is Mar 16's, a month early.

        What the account held that day has the day's payments in it already, so February's has
        passed as it has the next day (a Decision on step#5216, task#6738).  Feb 25 was listed
        as a new one until then.
        """
        opened = date(2026, 2, 16)
        paying = _paid_from_books_opened_on(seed_user, kind, opened, opened)
        with signed_in_on(auth_client, opened):
            listed = _agree(auth_client, paying, starts_on="2026-02-25", repeats_on="")

            assert _pairs(listed, 2) == [("Mar 16", "Feb 25"), ("Apr 16", "Mar 25")]

    def test_one_typed_for_the_day_the_books_opened(self, auth_client, seed_user, kind):
        """Feb 16 typed on the day the books open, with every 2 months: nothing can be due then.

        The list took Feb 18's away and began on Apr 16, and the save did the same with no
        word.  Both refuse it now (a Decision on step#5216, task#6738).
        """
        opened = date(2026, 2, 16)
        paying = _paid_from_books_opened_on(seed_user, kind, opened, date(2026, 2, 18))
        with signed_in_on(auth_client, opened):
            listed = listed_by(
                auth_client, paying, starts_on="2026-02-16", repeats_on="",
                **_repeats(_MONTH, 2),
            )

            assert listed.refusal == (
                "This can't be due Feb 16, 2026. That day is already counted in an opening "
                "balance: Opened later's books open Feb 16, 2026. Choose a later date."
            )
            assert not listed.dates


class TestAnEndBeforeTheFirst:
    """The refusal says what to do."""

    def test_the_words(self, auth_client, seed_user, kind):
        """Due from Feb 10, ended Jan 15."""
        paying = recurring_item(seed_user, kind, MONTHLY, _FEB_10, "100.00")
        with signed_in_on(auth_client, date(2026, 1, 12)):
            listed = listed_by(
                auth_client, paying, recurrence_end_mode="on_date", end_date="2026-01-15",
            )

            assert listed.refusal == (
                "This stops repeating on Jan 15, 2026, before it first happens on Feb 10, "
                "2026, so it would never happen. Choose a later end date. To stop it now, "
                "archive it."
            )
