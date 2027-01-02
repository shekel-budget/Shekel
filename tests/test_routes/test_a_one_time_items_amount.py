"""A one-time item states no price: each of its purchases has an amount of its own (step#6532).

So its edit page opens the Amount box on what the newest one was planned to cost, its first
schedule's price is the one typed there, and the Archived list shows the newest purchase's.

Every save posts the edit page's own form.  Today is Feb 14, the owner is paid every 14 days
from 2026-01-02 (Jan 30, Feb 13, Feb 27, Mar 13), and checking holds $1,000.00.
"""

import html
import re
from datetime import date, datetime, timezone
from decimal import Decimal

import pytest

from app import ref_cache
from app.enums import LeftoverAnswerEnum, RecurrenceUnitEnum
from app.extensions import db
from app.models.transaction import Transaction
from app.services.one_off import place_row_of
from app.services.template_amount_service import series_image, states_no_price
from tests._definition_edits import edit_door, post_edit, save_edit
from tests._held_clock import held_at
from tests._recurring_items import price_read_at
from tests._statement_forms import form_fields
from tests._test_helpers import derived_span, row_to_place
from tests.test_routes._row_cards import placed_one_off

_JAN_20 = date(2026, 1, 20)
_FEB_5 = date(2026, 2, 5)
_FEB_14 = date(2026, 2, 14)
_FEB_27 = date(2026, 2, 27)
_MAR_5 = date(2026, 3, 5)
_APR_5 = date(2026, 4, 5)


@pytest.fixture(name="on_feb_14", autouse=True)
def _on_feb_14():
    """Today is Feb 14, inside Feb 13's paycheck."""
    with held_at(_FEB_14):
        yield


def _another(row, period, amount, due_date=None):
    """A later purchase of *row*'s item in *period*, committed."""
    second = place_row_of(
        row.template, derived_span(period), row_to_place(amount, due_date=due_date),
        scenario_id=row.scenario_id,
    )
    db.session.commit()
    return second


def _added_on(row, day):
    """Record *row* as added at noon Eastern on *day*."""
    row.created_at = datetime(day.year, day.month, day.day, 17, tzinfo=timezone.utc)
    db.session.commit()


def _amount_box(client, item):
    """What the Amount box of *item*'s edit page opens on."""
    url = edit_door(item)
    return dict(form_fields(client.get(f"{url}/edit").data.decode(), url))["amount"]


def _every(unit, first, **typed):
    """What the form posts for a repeat each *unit* from *first*."""
    return {
        "recurrence_unit": str(ref_cache.recurrence_unit_id(unit)),
        "interval_n": "1", "starts_on": first.isoformat(), **typed,
    }


def _worth(item):
    """What each live row of *item* is priced at, by the day it is due."""
    return {
        row.due_date: price_read_at(row, _FEB_14)
        for row in db.session.query(Transaction).filter_by(
            template_id=item.id, is_deleted=False,
        )
    }


class TestTheAmountBox:
    """It opens on what the newest purchase was planned to cost."""

    def test_the_newest_planned_to_cost_anything(self, auth_client, seed_user, seed_periods):
        """$16.00, then $6.35, then a second charge the bank listed, planned at $0.00."""
        first = placed_one_off(seed_user, seed_periods[4], name="Amazon", amount="16.00")
        _another(first, seed_periods[5], "6.35")
        _another(first, seed_periods[6], "0.00")

        assert _amount_box(auth_client, first.template) == "6.35"

    def test_empty_where_none_was(self, auth_client, seed_user, seed_periods):
        """A row the bank's line made budgets nothing, so there is no amount to offer."""
        row = placed_one_off(seed_user, seed_periods[4], name="Amazon", amount="0.00")

        assert _amount_box(auth_client, row.template) == ""


class TestMadeToRepeat:
    """The amount typed is the schedule's first price, and the item's first."""

    def test_an_old_one_costs_what_it_did_and_the_next_what_was_typed(
        self, auth_client, seed_user, seed_periods,
    ):
        """$50.00 due Feb 5 and $50.00 due Mar 5, made $60.00 a month from Feb 5.

        Feb 5's was added in January, so it costs what it did; Mar 5's is still to come, so
        it is the schedule's (**ruling#4960**).
        """
        old = placed_one_off(
            seed_user, seed_periods[2], name="Party", amount="50.00", due_date=_FEB_5,
        )
        _added_on(old, _JAN_20)
        _another(old, seed_periods[4], "50.00", due_date=_MAR_5)
        item = old.template

        save_edit(
            auth_client, item, **_every(RecurrenceUnitEnum.MONTH, _FEB_5, amount="60.00"),
        )

        worth = _worth(item)
        assert [worth[day] for day in (_FEB_5, _MAR_5, _APR_5)] == [
            Decimal("50.00"), Decimal("60.00"), Decimal("60.00"),
        ]
        assert series_image(item) == ((None, Decimal("60.00")),)

        # A later edit that reaches back over it leaves the old one what it cost.
        save_edit(auth_client, item, amount="70.00", effective_from="2026-02-01")
        worth = _worth(item)
        assert [worth[day] for day in (_FEB_5, _MAR_5, _APR_5)] == [
            Decimal("50.00"), Decimal("70.00"), Decimal("70.00"),
        ]

    def test_with_another_answer_for_what_is_left_over(
        self, auth_client, seed_user, seed_periods,
    ):
        """One save adds the schedule at $60.00 and makes it spending money that carries over."""
        row = placed_one_off(
            seed_user, seed_periods[4], name="Lunches", amount="50.00", is_envelope=False,
        )
        item = row.template

        save_edit(auth_client, item, **_every(
            RecurrenceUnitEnum.PERIOD, _FEB_27, amount="60.00",
            leftover_answer_id=str(
                ref_cache.leftover_answer_id(LeftoverAnswerEnum.CARRIES_OVER)
            ),
        ))

        db.session.refresh(row)
        assert row.recurs is True
        assert row.tracks_purchases is True
        assert set(_worth(item).values()) == {Decimal("60.00")}

    def test_with_no_amount_it_is_refused_and_nothing_is_saved(
        self, auth_client, seed_user, seed_periods,
    ):
        """Its new bills would be planned at nothing any screen could add up."""
        row = placed_one_off(seed_user, seed_periods[4], name="Party", amount="50.00")
        item = row.template

        answer = post_edit(auth_client, item, **_every(
            RecurrenceUnitEnum.MONTH, _FEB_27, amount="", name="Birthday",
        ))

        assert (
            "Type an amount for 'Birthday'. Once it repeats, each new bill is planned at it."
        ) in html.unescape(answer.data.decode())
        db.session.expire_all()
        assert (item.name, item.recurs) == ("Party", False)
        assert _worth(item) == {_FEB_27: Decimal("50.00")}
        assert states_no_price(item)


class TestTheArchivedList:
    """An archived one-time item's Amount is its newest purchase's."""

    @staticmethod
    def _shown(client, item):
        """The Amount the Archived list shows for *item*, put away by its own button."""
        name = item.name
        assert client.post(f"/templates/{item.id}/archive").status_code == 302
        page = client.get("/templates").data.decode()
        row = next(
            one for one in re.findall(r"<tr class=\"text-muted\">.*?</tr>", page, re.S)
            if f"<td>{name}</td>" in one
        )
        cell = re.search(r'<td class="text-end font-mono">(.*?)</td>', row, re.S).group(1)
        return re.sub(r"<[^>]+>", "", cell).strip()

    def test_its_newest_purchases_though_the_archive_put_it_away(
        self, auth_client, seed_user, seed_periods,
    ):
        """$16.00 and then $6.35, both still to be paid, so both are hidden with the item."""
        first = placed_one_off(seed_user, seed_periods[4], name="Amazon", amount="16.00")
        _another(first, seed_periods[5], "6.35")

        assert self._shown(auth_client, first.template) == "$6.35"

    def test_two_dashes_where_none_has_an_amount(
        self, auth_client, seed_user, seed_periods,
    ):
        """Its one purchase budgeted nothing."""
        row = placed_one_off(seed_user, seed_periods[4], name="Amazon", amount="0.00")

        assert self._shown(auth_client, row.template) == "--"
