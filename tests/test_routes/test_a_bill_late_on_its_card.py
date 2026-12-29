"""
Shekel Budget App -- the edit page of a bill put on a card after its day

Step#5216, its task#6758 and the two Decisions of 2026-12-25 for it.  A card counts a bill
from its date, so one that came onto it later is due the day it came (**ruling#4836**).  The
date its schedule gave it still says which month it is for.  So:

* the list names it on the day it is due, and says so before the save that puts it there;
* the "Next due" box keeps the schedule's day, and the page says why the two differ;
* that day typed is the late one's own, and is refused for any other.

**The case unless it says otherwise.**  $100.00 on the 10th from checking, March's not paid.
Today is Mar 15 and the card is picked for it.  Paydays are every two weeks: Mar 6, Mar 20,
Apr 3, Apr 17, May 1, May 15 and May 29, the last one saved.
"""

from datetime import date
from functools import partial

import pytest

from app import ref_cache
from app.enums import PeriodPlacementEnum, RecurrenceUnitEnum
from app.extensions import db
from app.services.definition_accounts import accounts_of
from tests._card_terms import a_visa
from tests._definition_edits import post_edit, save_edit
from tests._empty import EMPTY_LIST
from tests._held_clock import signed_in_on
from tests._recurring_items import recurring_item, row_answering
from tests._test_helpers import leftover_answer_for, rebuild_calendar
from tests.oracles.recurrence_baseline import EVERY_PERIOD, MONTHLY, MONTHLY_FIRST, WEEKLY
from tests.test_routes._coming_dates_list import listed_by
from tests.test_routes.test_a_card_bill_dated_by_hand import _help_text, _pairs, _to_pay
from tests.test_routes.test_a_change_of_rhythm import _repeats
from tests.test_routes.test_a_line_re_dated import _pay
from tests.test_routes.test_card_repeating_row_moved import _save
from tests.test_routes.test_the_next_due_box import _box, _refused_with

_JAN_31 = date(2026, 1, 31)
_FEB_6 = date(2026, 2, 6)
_FEB_10 = date(2026, 2, 10)
_FEB_20 = date(2026, 2, 20)
_FEB_25 = date(2026, 2, 25)
_MAR_1 = date(2026, 3, 1)
_MAR_5 = date(2026, 3, 5)
_MAR_6 = date(2026, 3, 6)
_MAR_8 = date(2026, 3, 8)
_MAR_10 = date(2026, 3, 10)
_MAR_15 = date(2026, 3, 15)
_MAR_20 = date(2026, 3, 20)
_MAR_25 = date(2026, 3, 25)
_MAR_28 = date(2026, 3, 28)
_MAR_29 = date(2026, 3, 29)
_APR_3 = date(2026, 4, 3)
_APR_10 = date(2026, 4, 10)
_APR_15 = date(2026, 4, 15)
_APR_17 = date(2026, 4, 17)
_APR_20 = date(2026, 4, 20)
_APR_25 = date(2026, 4, 25)
_MAY_1 = date(2026, 5, 1)
_MAY_10 = date(2026, 5, 10)
_MAY_15 = date(2026, 5, 15)
_MAY_25 = date(2026, 5, 25)
_MAY_28 = date(2026, 5, 28)

_EVERY_2_MONTHS = (RecurrenceUnitEnum.MONTH, 2)
_ALREADY_ONE = "There is already one of these on Mar 15, 2026"
_WHY_THEY_DIFFER = "This one went on the card after its day, so it's due Mar 15, 2026."


@pytest.fixture(name="paychecks", autouse=True)
def _paychecks(seed_user):
    """``{payday: its paycheck}``, the module docstring's."""
    periods = rebuild_calendar(seed_user["user"].id, date(2025, 11, 28), 14, 14)
    return {period.start_date: period for period in periods}


@pytest.fixture(name="kind", params=["bill", "transfer"])
def _kind(request):
    """Whose edit form the case is over."""
    return request.param


@pytest.fixture(name="on_the_card")
def _on_the_card(seed_user, kind):
    """What the form posts once the card is picked: a bill's account, a transfer's "To"."""
    card = a_visa(seed_user)
    db.session.commit()
    return {"account_id" if kind == "bill" else "to_account_id": str(card.id)}


@pytest.fixture(name="off_the_card")
def _off_the_card(paying, on_the_card):
    """What it posts once the account it was on before is picked again."""
    before = accounts_of(paying).newest
    return {name: str(getattr(before, name)) for name in on_the_card}


@pytest.fixture(name="today", autouse=True)
def _today(auth_client):
    """Today is Mar 15."""
    with signed_in_on(auth_client, _MAR_15):
        yield


@pytest.fixture(name="made")
def _made_as(seed_user, kind):
    """Makes the bill or the transfer: ``made(cadence, starts_on, price)``."""
    return partial(recurring_item, seed_user, kind)


@pytest.fixture(name="paying")
def _paying(made):
    """The bill or the transfer, off the card."""
    return made(MONTHLY, _MAR_10, "100.00")


@pytest.fixture(name="late")
def _late(auth_client, paying, off_the_card, on_the_card):
    """The same, put on the card today."""
    assert off_the_card != on_the_card
    save_edit(auth_client, paying, **on_the_card)
    return paying


def _funded(placement):
    """What the form posts for "Funded from"."""
    return {"recurrence_placement": str(ref_cache.period_placement_id(placement))}


def _agrees(client, definition, expected, **typed):
    """Read the list for *typed*, save it, and find the days it named due.

    Args:
        client: The signed-in client.
        definition: What is edited.
        expected: ``[(due now, due once saved)]``, the first lines of the list.
        **typed: What the form states.
    """
    listed = listed_by(client, definition, **typed)
    assert listed.refusal is None
    assert _pairs(listed, len(expected)) == expected

    save_edit(client, definition, **typed)

    left = [day for _now, day in expected if day is not None]
    assert [day for day, _payday in _to_pay(definition)][:len(left)] == sorted(left)


class TestTheSaveThatPutsItThere:
    """The list says the day it is given before the save, and the save gives it."""

    def test_the_card_picked(self, auth_client, paying, on_the_card):
        """Mar 10 becomes Mar 15; April's and May's days are ahead and stay."""
        _agrees(auth_client, paying, [
            (_MAR_10, _MAR_15), (_APR_10, _APR_10), (_MAY_10, _MAY_10),
        ], **on_the_card)

        assert _to_pay(paying)[:3] == [
            (_MAR_15, _MAR_6), (_APR_10, _APR_3), (_MAY_10, _MAY_1),
        ]

    def test_taken_off_it_again(self, auth_client, late, off_the_card):
        """No card counts it then, so Mar 15 goes back to Mar 10."""
        _agrees(auth_client, late, [
            (_MAR_15, _MAR_10), (_APR_10, _APR_10), (_MAY_10, _MAY_10),
        ], **off_the_card)

    @pytest.mark.parametrize("reach", [
        ("", _MAR_15, _MAR_15), ("2026-02-01", _MAR_15, _MAR_15), ("2026-04-03", _FEB_10, _MAR_10),
    ], ids=["no day typed", "from Feb 1", "from Apr 3"])
    def test_only_those_it_moves(
        self, auth_client, made, on_the_card, reach,
    ):
        """February's, its paycheck over, and March's are both owed.

        The save moves those due from "Amount effective from" on, every one if blank
        (ruling#5375).
        """
        from_day, february, march = reach
        paying = made(MONTHLY, _FEB_10, "100.00")

        _agrees(auth_client, paying, [
            (_FEB_10, february), (_MAR_10, march), (_APR_10, _APR_10),
        ], effective_from=from_day, **on_the_card)

    @pytest.mark.parametrize("reach", [
        ("", _MAR_15), ("2026-02-01", _MAR_15), ("2026-02-11", _FEB_10),
    ], ids=["no day typed", "from Feb 1", "from Feb 11"])
    def test_one_from_before_the_dates_there_are_now(
        self, auth_client, made, on_the_card, reach,
    ):
        """February's was left when March's was typed as Mar 20."""
        from_day, february = reach
        paying = made(MONTHLY, _FEB_10, "100.00")
        with signed_in_on(auth_client, _MAR_5):
            save_edit(auth_client, paying, starts_on="2026-03-20", next_due_taken_by="2")
        with signed_in_on(auth_client, _MAR_15):
            _agrees(auth_client, paying, [
                (_FEB_10, february), (_MAR_20, _MAR_20), (_APR_20, _APR_20),
            ], effective_from=from_day, **on_the_card)

    @pytest.mark.parametrize("reach", [
        ("", _MAR_15), ("2026-02-01", _MAR_15), ("2026-02-11", _FEB_10),
    ], ids=["no day typed", "from Feb 1", "from Feb 11"])
    def test_one_an_end_takes_off_the_schedule(
        self, auth_client, made, on_the_card, reach,
    ):
        """February's paycheck is over, so an end before it leaves it due."""
        from_day, february = reach
        paying = made(MONTHLY, date(2026, 1, 10), "100.00")
        _pay(auth_client, row_answering(paying, date(2026, 1, 10)))

        _agrees(
            auth_client, paying, [(_FEB_10, february)], effective_from=from_day,
            recurrence_end_mode="on_date", end_date="2026-01-31", **on_the_card,
        )

    def test_a_transfer_with_a_note_stays_where_it_is(
        self, auth_client, paying, kind, on_the_card,
    ):
        """The save leaves it between its two accounts; a bill's goes to the card."""
        assert _save(
            auth_client, row_answering(paying, _MAR_10), notes="Call them first",
        ).status_code == 200
        march = _MAR_15 if kind == "bill" else _MAR_10
        listed = listed_by(auth_client, paying, **on_the_card)
        assert _pairs(listed, 2) == [(_MAR_10, march), (_APR_10, _APR_10)]

        assert post_edit(auth_client, paying, **on_the_card).status_code == 200

        assert _to_pay(paying)[:2] == [(march, _MAR_6), (_APR_10, _APR_3)]

    def test_one_kept_for_its_note(self, auth_client, made, on_the_card):
        """Ended Mar 5, March's is off the schedule: kept for its note, where it was."""
        paying = made(MONTHLY, _FEB_10, "100.00")
        _pay(auth_client, row_answering(paying, _FEB_10))
        assert _save(
            auth_client, row_answering(paying, _MAR_10), notes="Call them first",
        ).status_code == 200

        _agrees(
            auth_client, paying, [(_MAR_10, _MAR_10)],
            recurrence_end_mode="on_date", end_date="2026-03-05", **on_the_card,
        )

    def test_one_that_comes_back(self, auth_client, made, on_the_card):
        """On the card and ended Feb 28; with no end, March's is planned again, from today."""
        paying = made(MONTHLY, _FEB_10, "100.00")
        with signed_in_on(auth_client, _FEB_20):
            _pay(auth_client, row_answering(paying, _FEB_10))
            save_edit(
                auth_client, paying,
                recurrence_end_mode="on_date", end_date="2026-02-28", **on_the_card,
            )
            assert not _to_pay(paying)
        with signed_in_on(auth_client, _MAR_15):
            _agrees(auth_client, paying, [
                (None, _MAR_15), (None, _APR_10), (None, _MAY_10),
            ], recurrence_end_mode="never")

    def test_one_changed_by_hand_reads_as_it_stands(
        self, auth_client, paying, on_the_card,
    ):
        """The save asks whether it goes to the card too, so the list does not say it does."""
        assert _save(
            auth_client, row_answering(paying, _MAR_10), **_priced(paying, "123.45"),
        ).status_code == 200

        listed = listed_by(auth_client, paying, **on_the_card)

        assert _pairs(listed, 2) == [(_MAR_10, _MAR_10), (_APR_10, _APR_10)]


    def test_which_paycheck_pays_for_it_changed_too(self, auth_client, paying, on_the_card):
        """Paid by the first payday on or after it, Mar 10's is due Mar 20, so it is not late.

        It is named by its date, as every one paid on a later payday is.  Which paycheck it
        sits in is step#6417's.
        """
        typed = _funded(PeriodPlacementEnum.PERIOD_STARTING_ON_OR_AFTER)
        listed = listed_by(auth_client, paying, **typed, **on_the_card)
        assert _pairs(listed, 2) == [(_MAR_10, _MAR_10), (_APR_10, _APR_10)]

        save_edit(auth_client, paying, **typed, **on_the_card)

        assert [day for day, _payday in _to_pay(paying)][:2] == [_MAR_20, _APR_17]
        assert _pairs(listed_by(auth_client, paying), 1) == [(_MAR_10, _MAR_10)]

    @pytest.mark.parametrize("kind", ["bill"])
    def test_made_an_envelope_and_a_bill_again(self, auth_client, late):
        """A card counts an envelope by what is bought from it, so it has no late day."""
        _agrees(auth_client, late, [
            (_MAR_15, _MAR_10), (_APR_10, _APR_10),
        ], leftover_answer_id=str(leftover_answer_for(is_envelope=True)))

        _agrees(auth_client, late, [
            (_MAR_10, _MAR_15), (_APR_10, _APR_10),
        ], leftover_answer_id=str(leftover_answer_for()))


class TestWhatThePageSaysAfter:
    """The list, the box and the line under it, once it is on the card."""

    def test_the_box_is_the_schedules(self, auth_client, paying, on_the_card):
        """Mar 10 still, and only then is there anything to explain."""
        assert _WHY_THEY_DIFFER not in _help_text(auth_client, paying)

        save_edit(auth_client, paying, **on_the_card)

        assert _box(auth_client, paying) == ("2026-03-10", "1")
        assert _help_text(auth_client, paying).endswith(_WHY_THEY_DIFFER)

    def test_another_name(self, auth_client, late):
        """Nothing of it changes."""
        _agrees(auth_client, late, [
            (_MAR_15, _MAR_15), (_APR_10, _APR_10), (_MAY_10, _MAY_10),
        ], name="Another name")

    def test_one_paid_on_the_payday_after_its_date(
        self, auth_client, made, on_the_card,
    ):
        """Mar 25's is due on Apr 3's payday, the day its repeat gives it: its date, as ever."""
        paying = made(MONTHLY_FIRST, _MAR_25, "100.00")
        save_edit(auth_client, paying, **on_the_card)
        assert _to_pay(paying)[0] == (_APR_3, _APR_3)

        listed = listed_by(auth_client, paying)

        assert _pairs(listed, 2) == [(_MAR_25, _MAR_25), (_APR_25, _APR_25)]
        assert listed.dates[0].paycheck == _APR_3
        assert _WHY_THEY_DIFFER[:20] not in _help_text(auth_client, paying)

    def test_which_paycheck_pays_for_it_says_nothing_of_its_day(
        self, auth_client, made, on_the_card,
    ):
        """Jan 31's, due on Feb 6's payday and its price typed over, reads Jan 31 throughout.

        Paid for by the paycheck each date falls in from then on, it is a bill from before the
        dates there are, and nothing of it is written.
        """
        paying = made(MONTHLY_FIRST, _JAN_31, "100.00")
        with signed_in_on(auth_client, date(2026, 1, 19)):
            save_edit(auth_client, paying, **on_the_card)
            january = row_answering(paying, _JAN_31)
            assert _save(auth_client, january, **_priced(paying, "123.45")).status_code == 200
            assert january.due_date == _FEB_6
            changed = _funded(PeriodPlacementEnum.CONTAINING_DATE) | {
                "starts_on": "2026-02-28", "next_due_taken_by": "2",
            }
            before = listed_by(auth_client, paying, **changed)
            assert _pairs(before, 1) == [(_JAN_31, _JAN_31)]

            save_edit(auth_client, paying, **changed)

            db.session.refresh(january)
            assert january.due_date == _FEB_6
            assert _pairs(listed_by(auth_client, paying), 1) == [(_JAN_31, _JAN_31)]


    def test_one_an_end_stops_comes_back_on_its_day(self, auth_client, made, on_the_card):
        """March's, left when Mar 28 was typed for April's: "ends Mar 5", then "Never".

        It is due Mar 15 again, the day it came onto the card, and not Mar 10.
        """
        paying = made(MONTHLY, _FEB_10, "100.00")
        _pay(auth_client, row_answering(paying, _FEB_10))
        save_edit(
            auth_client, paying, starts_on="2026-03-28", next_due_taken_by="3", **on_the_card,
        )
        before = _to_pay(paying)
        assert [day for day, _payday in before][:2] == [_MAR_15, _MAR_28]

        save_edit(auth_client, paying, recurrence_end_mode="on_date", end_date="2026-03-05")
        assert _to_pay(paying) == EMPTY_LIST
        save_edit(auth_client, paying, recurrence_end_mode="never")

        assert _to_pay(paying) == before

    def test_one_whose_paycheck_ended_keeps_its_day(
        self, auth_client, made, on_the_card,
    ):
        """Feb 25's came onto the card Mar 1 and is still owed on Mar 28.

        Paid for by the first payday on or after each date from then on, a change dated back
        to Feb 1, the later ones move and February's stays due Mar 1.
        """
        paying = made(MONTHLY, _FEB_25, "100.00")
        with signed_in_on(auth_client, _MAR_1):
            save_edit(auth_client, paying, **on_the_card)
            assert _to_pay(paying)[0] == (_MAR_1, _FEB_20)
        with signed_in_on(auth_client, _MAR_28):
            _agrees(
                auth_client, paying, [(_MAR_1, _MAR_1)], effective_from="2026-02-01",
                **_funded(PeriodPlacementEnum.PERIOD_STARTING_ON_OR_AFTER),
            )


class TestTheDayTyped:
    """It is the late one's own, and no other's."""

    def test_the_day_it_is_due(self, auth_client, late):
        """"Mar 15" is March's: it stays there, and the later ones go to the 15th."""
        typed = {"starts_on": "2026-03-15"}
        assert listed_by(auth_client, late, **typed).marked == [1]

        _agrees(auth_client, late, [
            (_MAR_15, _MAR_15), (_APR_10, _APR_15), (_MAY_10, _MAY_15),
        ], **typed)

        assert _box(auth_client, late) == ("2026-03-15", "1")
        assert "went on the card" not in _help_text(auth_client, late)

    def test_a_later_day(self, auth_client, late):
        """It is still the schedule's, so Mar 20 is March's too."""
        _agrees(auth_client, late, [
            (_MAR_15, _MAR_20), (_APR_10, _APR_20),
        ], starts_on="2026-03-20")

    def test_picked_for_the_one_after(self, auth_client, late):
        """March's keeps Mar 15, so April's cannot be due that day: it has no dot."""
        assert listed_by(auth_client, late, starts_on="2026-03-15").dots == [1]
        _refused_with(
            auth_client, late, _ALREADY_ONE,
            starts_on="2026-03-15", next_due_taken_by="2",
        )

    def test_once_it_is_paid(self, auth_client, late):
        """March's was the one due Mar 15, so April's is not due that day too."""
        _pay(auth_client, row_answering(late, _MAR_10))

        assert _ALREADY_ONE in listed_by(auth_client, late, starts_on="2026-03-15").refusal
        _refused_with(auth_client, late, _ALREADY_ONE, starts_on="2026-03-15")

    def test_once_it_is_paid_on_paydays(self, auth_client, made, on_the_card):
        """Every paycheck, Mar 6's put on the card and paid today: Mar 15 is taken too."""
        paying = made(EVERY_PERIOD, _MAR_6, "100.00")
        save_edit(auth_client, paying, **on_the_card)
        _pay(auth_client, row_answering(paying, _MAR_6))

        _refused_with(auth_client, paying, _ALREADY_ONE, starts_on="2026-03-15")


class TestAChangeOfHowOften:
    """The new schedule takes its place, or starts beside it."""

    def test_a_new_first_date_takes_its_place(self, auth_client, late):
        """Every 2 months from Mar 28: March's goes from Mar 15 to Mar 28, April's is gone."""
        typed = _repeats(*_EVERY_2_MONTHS) | {"starts_on": "2026-03-28"}
        listed = listed_by(auth_client, late, **typed)
        assert _pairs(listed) == [(_MAR_15, _MAR_28), (_APR_10, None), (None, _MAY_28)]
        assert listed.marked == [1]

        save_edit(auth_client, late, **typed)

        assert _to_pay(late) == [(_MAR_28, _MAR_20), (_MAY_28, _MAY_15)]

    def test_the_apps_own_first_date_can_be_its_day(
        self, auth_client, made, on_the_card,
    ):
        """Every week, Mar 8's late and Mar 15's due that day: every 2 weeks starts with it.

        Both are owed today, and nobody typed a date.
        """
        paying = made(WEEKLY, _MAR_8, "100.00")
        save_edit(auth_client, paying, **on_the_card)
        typed = _repeats(RecurrenceUnitEnum.WEEK, 2) | {"next_due_taken_by": "2"}

        listed = listed_by(auth_client, paying, **typed)
        assert listed.refusal is None
        assert listed.marked == [2]
        save_edit(auth_client, paying, **typed)

        assert [day for day, _payday in _to_pay(paying)][:3] == [_MAR_15, _MAR_15, _MAR_29]


def _priced(definition, amount):
    """What a row's popover posts for *amount* typed over its price."""
    return {
        "amount" if definition.__tablename__ == "transfer_templates"
        else "estimated_amount": amount,
    }
