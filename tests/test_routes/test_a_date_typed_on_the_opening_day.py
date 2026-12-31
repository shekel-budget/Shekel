"""
Shekel Budget App -- a "Next due" date typed on the day an account opens

Step#5216, its task#6738.  What an account held at the end of the day it opened has that
day's money in it already, so nothing can be due that day (rulings R-PC85 and R-PC86).  Such
a date is refused where it is typed, whatever else the save changes, and the page's list says
so before the save does.  A date the app works out for itself is never one of these.

**The failing controls**, each measured through the real page before this: that day typed
beside a change of how often the bill repeats was saved, and February's $100.00 was gone with
no word; made yearly, nothing at all was left due in the saved paychecks.

Paydays are every second Friday from Jan 2 to May 8, whose paycheck ends May 21.  Today is
Tuesday, Feb 17, inside Feb 13's paycheck, and is the day the account opens.  Monday the 16th
is Presidents' Day, when the bank is closed (step#1253).  Every save posts what the
edit page rendered with the one box typed over, over a $100.00 bill on that account and over a
transfer into it.
"""

import html
from datetime import date

import pytest

from app.enums import RecurrenceUnitEnum
from app.extensions import db
from tests._definition_edits import edit_door, post_edit
from tests._held_clock import held_at, signed_in_on
from tests._recurring_items import row_answering
from tests._statement_forms import form_fields
from tests.test_routes._coming_dates_list import asked_of, listed_by
from tests.test_routes.test_a_change_of_rhythm import _repeats, _starts, _still_to_pay
from tests.test_routes.test_a_date_typed_between_paydays import _an_envelope
from tests.test_routes.test_a_line_re_dated import (
    _line,
    _paid_from_books_opened_on,
)

_FEB_16 = date(2026, 2, 16)
_FEB_17 = date(2026, 2, 17)
_FEB_18 = date(2026, 2, 18)
_FEB_19 = date(2026, 2, 19)
_FEB_26 = date(2026, 2, 26)
_FEB_27 = date(2026, 2, 27)
_MAR_16 = date(2026, 3, 16)
_MAR_17 = date(2026, 3, 17)
_MAR_18 = date(2026, 3, 18)
_APR_16 = date(2026, 4, 16)
_APR_17 = date(2026, 4, 17)
_APR_18 = date(2026, 4, 18)
_MAY_16 = date(2026, 5, 16)
_MAY_17 = date(2026, 5, 17)
_MAY_18 = date(2026, 5, 18)
_MAY_25 = date(2026, 5, 25)

_COUNTED = (
    "This can't be due Feb 17, 2026. That day is already counted in an opening balance: "
    "Opened later's books open Feb 17, 2026. Choose a later date."
)

_REPEATS = {
    "as it did": lambda: {},
    "every 2 months": lambda: _repeats(RecurrenceUnitEnum.MONTH, 2),
    "every week": lambda: _repeats(RecurrenceUnitEnum.WEEK),
    "every paycheck": lambda: _repeats(RecurrenceUnitEnum.PERIOD),
    "every year": lambda: _repeats(RecurrenceUnitEnum.YEAR),
}


@pytest.fixture(name="on_feb_17", autouse=True)
def _on_feb_17():
    """Today is Feb 17, inside Feb 13's paycheck."""
    with held_at(_FEB_17):
        yield


@pytest.fixture(name="kind", params=["bill", "transfer"])
def _kind(request):
    """The two kinds of definition an edit page dates."""
    return request.param


@pytest.fixture(name="opened_today")
def _opened_today(request, seed_user, kind):
    """Make the $100.00 *kind* every month from a date, on an account opened today."""
    request.getfixturevalue("seed_periods")
    return lambda first: _paid_from_books_opened_on(seed_user, kind, _FEB_17, first)


def _said_and_saved(client, definition, **typed):
    """Save *typed*, check it against the list read before it, and return what is left to pay.

    The list says each date of it, as far as the list goes and as the saved paychecks do.
    """
    listed = listed_by(client, definition, **typed)
    assert listed.refusal is None, listed.refusal
    page = html.unescape(post_edit(client, definition, **typed).data.decode())
    assert "is already counted" not in page
    left = _still_to_pay(definition)
    said = [one.due_after for one in listed.still_due]
    assert said
    assert said[:len(left)] == left[:len(said)]
    return left


@pytest.mark.parametrize("repeats", _REPEATS.values(), ids=_REPEATS)
@pytest.mark.parametrize("first", [_FEB_17, _FEB_18, _MAR_18], ids=str)
def test_today_is_refused_and_says_why(
    auth_client, seed_periods, opened_today, first, repeats,
):
    """ "Feb 17" typed, whatever the repeat: the list and the save refuse it alike.

    Nothing is saved.  Before this the save went ahead beside every change of how often:
    every 2 months left $100.00 on Apr 17 and none in February, every year none at all.
    """
    definition = opened_today(first)
    before = _line(definition, seed_periods)

    typed = {"starts_on": "2026-02-17", **repeats()}
    assert listed_by(auth_client, definition, **typed).refusal == _COUNTED
    assert _COUNTED in html.unescape(post_edit(auth_client, definition, **typed).data.decode())

    assert _line(definition, seed_periods) == before
    assert definition.recurrence_rule.newest.starts_on == first
    assert definition.recurrence_rule.newest.unit_id == int(
        _repeats(RecurrenceUnitEnum.MONTH)["recurrence_unit"],
    )


@pytest.mark.parametrize(("repeats", "due"), [
    ("as it did", [_FEB_18, _MAR_18, _APR_18, _MAY_18]),
    ("every 2 months", [_FEB_18, _APR_18]),
    ("every year", [_FEB_18]),
])
def test_the_day_after_is_taken(auth_client, opened_today, repeats, due):
    """ "Feb 18" typed for Feb 19's: it is due then, and the rest follow it."""
    assert _said_and_saved(
        auth_client, opened_today(_FEB_19), starts_on="2026-02-18", **_REPEATS[repeats](),
    ) == due


@pytest.mark.usefixtures("seed_periods")
def test_today_is_taken_where_the_bank_is_closed(auth_client, seed_user, kind):
    """Opened on Presidents' Day, "Feb 16" typed that day for Feb 18's: it is due then.

    The bank takes it on Tuesday the 17th, after the opening balance (step#1253's Decision).
    """
    with signed_in_on(auth_client, _FEB_16):
        definition = _paid_from_books_opened_on(seed_user, kind, _FEB_16, _FEB_18)

        assert _said_and_saved(auth_client, definition, starts_on="2026-02-16") == [
            _FEB_16, _MAR_16, _APR_16, _MAY_16,
        ]


@pytest.mark.parametrize("today", [_FEB_17, _FEB_18], ids=str)
def test_a_date_gone_by_leaves_the_bill_whose_new_day_is_the_opening_day(
    auth_client, opened_today, today,
):
    """ "Jan 17" says the 17th: Feb 19's stays, and the rest are due the 17th.

    Feb 17 is in the opening balance, so it has passed for February's as it has the next
    day, and the two days read alike.  The save was refused on the first of them.
    """
    february = opened_today(_FEB_19)
    row_id = row_answering(february, _FEB_19).id

    with signed_in_on(auth_client, today):
        assert _said_and_saved(auth_client, february, starts_on="2026-01-17") == [
            _FEB_19, _MAR_17, _APR_17, _MAY_17,
        ]
    assert row_answering(february, _FEB_19).id == row_id


@pytest.mark.usefixtures("seed_periods")
@pytest.mark.parametrize("today", [_MAY_18, date(2026, 5, 19)], ids=str)
def test_a_bill_not_planned_yet_is_not_lost_to_the_opening_day(
    auth_client, seed_user, kind, today,
):
    """Opened May 18, due May 25 and not planned yet: "Apr 18" would make it May 18's.

    The last paycheck ends May 21, so no row holds May 25's.  Nothing is planned on a day
    the opening balance counts, so May's $100.00 keeps May 25, that day and the next, and
    June's is Jun 18.
    """
    with signed_in_on(auth_client, today):
        definition = _paid_from_books_opened_on(seed_user, kind, _MAY_18, _MAY_25)

        listed = listed_by(auth_client, definition, starts_on="2026-04-18")
        post_edit(auth_client, definition, starts_on="2026-04-18")

        assert listed.refusal is None
        assert [one.due_after for one in listed.dates[:2]] == [_MAY_25, date(2026, 6, 18)]
        assert _starts(definition) == (date(2026, 6, 18), 2)


@pytest.mark.parametrize("today", [_FEB_17, _FEB_18], ids=str)
def test_a_date_gone_by_with_nothing_due_after_it_changes_nothing(
    auth_client, seed_periods, opened_today, today,
):
    """Feb 19's is the last, by "ends Feb 28": "Jan 17" leaves it, and says nothing is left.

    On the 17th only February's could move, and Feb 17 is in the opening balance.
    """
    definition = opened_today(_FEB_19)
    post_edit(
        auth_client, definition,
        recurrence_end_mode="on_date", end_date="2026-02-28",
    )
    before = _line(definition, seed_periods)
    assert [due for _place, _answers, due, _payday in before] == [_FEB_19]

    with signed_in_on(auth_client, today):
        page = post_edit(auth_client, definition, starts_on="2026-01-17").data.decode()

    assert (
        "The next due date was not changed: Jan 17, 2026 has already passed, and nothing is "
        "due after it."
    ) in page
    assert _line(definition, seed_periods) == before
    assert _starts(definition) == (_FEB_19, 1)


def test_one_first_due_that_day_is_due_next_a_month_later(auth_client, opened_today):
    """Due the 17th from Feb 17: the box opens on Mar 17, and a new day moves March's.

    February's is in the opening balance.  The box opened on Feb 17, so "Feb 18" added a
    February bill, $100.00 the opening balance had already paid.
    """
    definition = opened_today(_FEB_17)
    march = row_answering(definition, _MAR_17).id
    url = edit_door(definition)
    page = auth_client.get(f"{url}/edit").data.decode()
    assert dict(form_fields(page, url))["starts_on"] == "2026-03-17"

    assert _said_and_saved(auth_client, definition, starts_on="2026-02-18") == [
        _FEB_18, _MAR_18, _APR_18, _MAY_18,
    ]
    assert row_answering(definition, _FEB_18).id == march


@pytest.mark.usefixtures("seed_periods")
def test_a_first_date_the_app_picks_passes_over_the_opening_day(
    auth_client, seed_user, kind,
):
    """Opened Monday May 18, due May 25 and made weekly, the box left alone: May 25 first.

    May 25 is past the last saved paycheck, so nothing is planned before it and the new
    schedule can start at once, on the first Monday there is.  That is May 18, which the
    opening balance counts: picked, the save would be refused over a date nobody typed.
    """
    with signed_in_on(auth_client, _MAY_18):
        definition = _paid_from_books_opened_on(seed_user, kind, _MAY_18, _MAY_25)
        typed = _repeats(RecurrenceUnitEnum.WEEK)

        listed = listed_by(auth_client, definition, **typed)
        assert listed.refusal is None, listed.refusal
        assert [one.due_after for one in listed.dates[:2]] == [_MAY_25, date(2026, 6, 1)]

        assert not _said_and_saved(auth_client, definition, **typed)
        assert _starts(definition) == (_MAY_25, 1)


@pytest.mark.parametrize("opened", [_FEB_16, _FEB_26], ids=str)
@pytest.mark.usefixtures("seed_periods")
def test_an_envelope_is_the_next_paydays(auth_client, seed_user, opened):
    """The opening day typed for an envelope: it starts on Feb 27, the next payday.

    An envelope is due on its payday, and Feb 13's has gone by, whether the account opens in
    the middle of that paycheck or on its last day.  So no day of it is refused.
    """
    with signed_in_on(auth_client, opened):
        bill = _paid_from_books_opened_on(seed_user, "bill", opened, _MAR_18)

        assert _said_and_saved(
            auth_client, bill, starts_on=opened.isoformat(),
            **_an_envelope(), **_repeats(RecurrenceUnitEnum.PERIOD),
        )[:2] == [_FEB_27, date(2026, 3, 13)]


def test_another_owners_account_is_never_named(
    auth_client, seed_periods, seed_second_user, opened_today, kind,
):
    """An account id that is not the owner's is refused before its opening day is read.

    The refusal of a date names the account whose books hold it, so whose account it is
    comes first: the list answers 404, and the save says only that it is not one to pick.
    """
    definition = opened_today(_FEB_18)
    before = _line(definition, seed_periods)
    theirs = seed_second_user["account"]
    theirs.name = "Somebody else's"
    db.session.commit()
    typed = {
        "starts_on": "2026-02-17",
        "account_id" if kind == "bill" else "to_account_id": str(theirs.id),
    }

    listed = auth_client.get(
        f"{edit_door(definition)}/coming-dates",
        query_string=asked_of(auth_client, definition, **typed),
    )
    page = html.unescape(post_edit(auth_client, definition, **typed).data.decode())

    assert listed.status_code == 404
    assert "Invalid account." in page or "Invalid destination account." in page
    assert "Somebody else's" not in page
    assert _line(definition, seed_periods) == before
