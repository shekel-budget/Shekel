"""
Shekel Budget App -- "at most N a month" goes with an item that repeats by paycheck

Step#5216, its task#6623 (**ruling#6631**).  The owner's calendar says which paychecks are a
month's first N.  Nothing says it of weeks but the item's own dates, and each date typed in
the middle of a month began that month's count again: $50.00 a week, at most 2 a month, took
Feb 6, 12 and 19 once Feb 6 was paid and Feb 12 typed.  So the box goes with paychecks alone:
no page shows it beside weeks, and a limit that arrives beside them is refused in words.

Paydays are every second Friday from Jan 2, 2026 to May 8, whose paycheck ends May 21.
"""

import html
from datetime import date

import pytest
from werkzeug.datastructures import MultiDict

from app import ref_cache
from app.enums import RecurrenceUnitEnum
from app.extensions import db
from app.models.transaction_template import TransactionTemplate
from app.models.transfer_template import TransferTemplate
from tests._definition_edits import edit_door
from tests._held_clock import held_at
from tests._recurring_items import empty_savings, recurring_item
from tests._statement_forms import form_fields
from tests._test_helpers import leftover_answer_for
from tests.oracles.recurrence_baseline import EVERY_PERIOD
from tests.test_routes._coming_dates_list import listed_by
from tests.test_routes.test_a_change_of_rhythm import _repeats
from tests.test_routes.test_an_edit_keeps_a_leftover_row import _live_dates

_JAN_16 = date(2026, 1, 16)

#: What a save says of a limit on any repeat but one by paycheck.
_PAYCHECKS_ALONE = (
    "A limit of so many a month goes with an item that repeats by paycheck. "
    "Clear the limit, or repeat it by paycheck."
)

#: The units a limit does not go with that both forms offer.
_OTHERS = [RecurrenceUnitEnum.WEEK, RecurrenceUnitEnum.MONTH, RecurrenceUnitEnum.YEAR]

pytestmark = pytest.mark.usefixtures("seed_periods")


@pytest.fixture(autouse=True)
def _on_jan_10():
    """Today is Jan 10, inside Jan 2's paycheck."""
    with held_at(date(2026, 1, 10)):
        yield


@pytest.fixture(name="kind", params=["bill", "transfer"])
def _kind(request):
    """Which form the case is over."""
    return request.param


@pytest.fixture(name="limited")
def _limited(seed_user, kind):
    """$50.00 every paycheck from Jan 16, at most 1 a month.

    Jan 16 is January's second payday, so its first is Feb 13, then Mar 13, Apr 10, May 8.
    """
    item = recurring_item(seed_user, kind, EVERY_PERIOD, _JAN_16, "50.00", max_per_month=1)
    assert _live_dates(item) == [
        date(2026, 2, 13), date(2026, 3, 13), date(2026, 4, 10), date(2026, 5, 8),
    ]
    return item


def _sent(client, page_url, door, *, without=(), **typed):
    """POST the form of *page_url* to *door*: *typed* over what it renders, less *without*.

    A box the script turned off is posted by no browser, so *without* names it.
    """
    page = client.get(page_url).data.decode()
    payload = [
        pair for pair in form_fields(page, door)
        if pair[0] not in typed and pair[0] not in without
    ]
    payload.extend(typed.items())
    response = client.post(door, data=MultiDict(payload), follow_redirects=True)
    db.session.expire_all()
    return " ".join(html.unescape(response.data.decode()).split())


@pytest.mark.parametrize("unit", _OTHERS)
def test_an_edit_sent_with_one_is_refused(auth_client, limited, unit):
    """As a page opened before the update can send it: said in words, and nothing changed."""
    rule = limited.recurrence_rule
    before = rule.newest.unit_id, rule.newest.max_per_month, _live_dates(limited)

    page = _sent(
        auth_client, f"{edit_door(limited)}/edit", edit_door(limited),
        max_per_month="2", **_repeats(unit),
    )

    assert _PAYCHECKS_ALONE in page
    assert (rule.newest.unit_id, rule.newest.max_per_month, _live_dates(limited)) == before


@pytest.mark.parametrize("unit", _OTHERS)
def test_a_new_item_sent_with_one_is_refused(auth_client, seed_user, kind, unit):
    """The New page's save: said in words and no item made; with the limit cleared, made."""
    checking = str(seed_user["account"].id)
    if kind == "bill":
        model, form = TransactionTemplate, "templates"
        whose = {"account_id": checking, "leftover_answer_id": str(leftover_answer_for())}
    else:
        model, form = TransferTemplate, "transfers"
        whose = {
            "from_account_id": checking, "to_account_id": str(empty_savings(seed_user).id),
        }
        db.session.commit()
    typed = {
        "name": "Weekly", "amount": "50.00", "starts_on": "2026-01-16",
        "category_id": str(seed_user["categories"]["Rent"].id), **whose, **_repeats(unit),
    }

    page = _sent(auth_client, f"/{form}/new", f"/{form}", max_per_month="2", **typed)

    assert _PAYCHECKS_ALONE in page
    assert db.session.query(model).filter_by(name="Weekly").count() == 0

    _sent(auth_client, f"/{form}/new", f"/{form}", without=("max_per_month",), **typed)

    assert db.session.query(model).filter_by(name="Weekly").count() == 1


def test_an_item_made_weekly_loses_its_limit_with_the_box(auth_client, limited):
    """Its box goes when weeks are chosen, so the save has every week from Jan 16.

    Four of them a month but January, which has Jan 16, 23 and 30: the third is due too.
    """
    listed = listed_by(auth_client, limited, starts_on="2026-01-16", max_per_month="",
                       **_repeats(RecurrenceUnitEnum.WEEK))
    _sent(
        auth_client, f"{edit_door(limited)}/edit", edit_door(limited), without=("max_per_month",),
        starts_on="2026-01-16", **_repeats(RecurrenceUnitEnum.WEEK),
    )

    rule = limited.recurrence_rule
    assert rule.newest.unit_id == ref_cache.recurrence_unit_id(RecurrenceUnitEnum.WEEK)
    assert rule.newest.max_per_month is None
    weeks = [_JAN_16, date(2026, 1, 23), date(2026, 1, 30), date(2026, 2, 6)]
    assert _live_dates(limited)[:4] == weeks
    assert [one.due_after for one in listed.dates[:4]] == weeks


def test_a_paycheck_item_keeps_its_limit_on_a_save(auth_client, limited):
    """The box is its own there, and a save that leaves it alone changes nothing."""
    before = _live_dates(limited)

    _sent(auth_client, f"{edit_door(limited)}/edit", edit_door(limited))

    assert limited.recurrence_rule.newest.max_per_month == 1
    assert _live_dates(limited) == before


@pytest.mark.parametrize("unit", _OTHERS)
def test_the_new_pages_preview_lists_nothing_for_one(auth_client, unit):
    """An address kept from before the update: no dates the save would then refuse."""
    asked = {
        "starts_on": "2026-01-16", "max_per_month": "2",
        "recurrence_placement": str(ref_cache.period_placement_id(EVERY_PERIOD.placement)),
        **_repeats(unit),
    }

    page = auth_client.get("/templates/preview-recurrence", query_string=asked)
    unlimited = auth_client.get("/templates/preview-recurrence", query_string={
        **asked, "max_per_month": "",
    })

    assert page.status_code == 200
    assert "No preview for this cadence" in page.data.decode()
    assert "No preview for this cadence" not in unlimited.data.decode()
