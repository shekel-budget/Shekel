"""
Shekel Budget App -- an item's page lists the months deleted from it, and brings one back

Step#5217, its task#7229 (**ruling#7230**, finding#1572).  Under "Due next" on a bill's or a
transfer's edit page, "You deleted:" has a line for each deleted month that can come back: the day
it was due, what it comes back at, and "Bring it back".  What a month that is back is, and which
can be, are ``test_a_deleted_month_stays_deleted.py``'s; this file holds what the page says, what
the button does, and whose it is.

Rent is $50.00 on the 10th from Jan 10, January's and February's paid.  Today is Mar 15 and May's
is deleted, unless a case says otherwise.  Paydays are every second Friday from Jan 2, 2026.
"""

import re
from datetime import date
from decimal import Decimal
from typing import NamedTuple

import pytest

from app.extensions import db
from app.models.transfer import Transfer
from app.utils.money import money_text
from tests._definition_edits import delete_by_its_popover, edit_door, save_edit
from tests._events import all_events
from tests._held_clock import signed_in_on
from tests._recurring_items import recurring_item, row_answering
from tests._test_helpers import (
    months_offered, rebuild_calendar, resolved_amount, transfer_amount,
)
from tests.oracles.recurrence_baseline import MONTHLY
from tests.test_routes._coming_dates_list import listed_by
from tests.test_routes.test_a_date_typed_after_a_new_rhythm import _to_pay
from tests.test_routes.test_a_line_re_dated import _pay
from tests.test_routes.test_an_archived_item_brought_back import _press
from tests.test_routes.test_an_orphan_is_judged_by_its_own_day import _open_books_directly

_JAN_10 = date(2026, 1, 10)
_FEB_10 = date(2026, 2, 10)
_MAR_15 = date(2026, 3, 15)
_MAY_10 = date(2026, 5, 10)
_JUL_10 = date(2026, 7, 10)
_FIFTY = Decimal("50.00")

#: What a press on a month that is not deleted any more says.
_NO_LONGER = "That one is no longer deleted, so nothing was changed."


@pytest.fixture(name="kind", params=["bill", "transfer"])
def _kind(request):
    """Whose edit page: a bill's, or a transfer's to savings."""
    return request.param


@pytest.fixture(name="rent")
def _rent(auth_client, seed_user, kind):
    """The rent, January's and February's paid and May's deleted.  Today is Mar 15."""
    rebuild_calendar(seed_user["user"].id, date(2026, 1, 2), 26, 14)
    rent = recurring_item(seed_user, kind, MONTHLY, _JAN_10, "50.00")
    with signed_in_on(auth_client, _MAR_15):
        for paid in (_JAN_10, _FEB_10):
            _pay(auth_client, row_answering(rent, paid))
        delete_by_its_popover(auth_client, row_answering(rent, _MAY_10))
        yield rent


class _Line(NamedTuple):
    """One line of the list: the day, what is beside it, and where its button posts."""

    day: str
    amount: str
    door: str


class _List(NamedTuple):
    """The list as it is drawn: what a press said above it, and its lines."""

    says: str | None
    lines: list[_Line]

    @property
    def shown(self):
        """``[(day, amount)]``."""
        return [(line.day, line.amount) for line in self.lines]


def _list_on(html):
    """Read the list off *html*, a page or a press's answer; ``None`` where there is none."""
    _before, found, after = html.partition('<div id="deleted-months"')
    if not found:
        return None
    drawn = after.partition('<div class="d-flex gap-2 mt-4">')[0]
    says = re.search(r'role="status"[^>]*>([^<]+)</div>', drawn)
    lines = re.findall(
        r'coming-dates__after">([^<]+)</span>\s*<span class="[^"]*">([^<]+)</span>\s*</div>\s*'
        r'<button type="button"[^>]*?hx-post="([^"]+)"[^>]*>Bring it back'
        r'<span class="visually-hidden">, ([^<]+)</span></button>',
        drawn,
    )
    assert drawn.count("Bring it back") == len(lines)
    assert ("You deleted:" in drawn) is bool(lines)
    assert all(day == said for day, _amount, _door, said in lines)
    return _List(
        None if says is None else says.group(1),
        [_Line(day, amount, door) for day, amount, door, _said in lines],
    )


def _page(client, definition):
    """The edit page of *definition*."""
    response = client.get(f"{edit_door(definition)}/edit")
    assert response.status_code == 200
    return response.data.decode()


def _listed(client, definition):
    """The list on *definition*'s edit page."""
    return _list_on(_page(client, definition))


class TestThePage:
    """What the list says."""

    def test_a_deleted_month(self, auth_client, rent):
        """May 10, 2026 and $50.00, after "Due next", which has no May 10."""
        page = _page(auth_client, rent)

        assert _list_on(page).shown == [("May 10, 2026", "$50.00")]
        assert page.index('id="recurrence-preview"') < page.index('id="deleted-months"')
        assert _MAY_10 not in [one.due_after for one in listed_by(auth_client, rent).dates]

    @pytest.mark.usefixtures("rent")
    def test_nothing_deleted(self, auth_client, seed_user, kind):
        """Another item's page has no list, and neither does the page that makes one."""
        other = recurring_item(seed_user, "bill", MONTHLY, _JAN_10, "20.00", name="Water")
        door = "/templates/new" if kind == "bill" else "/transfers/new"

        assert _listed(auth_client, other) is None
        assert _list_on(auth_client.get(door).data.decode()) is None

    def test_each_at_the_price_of_its_day(self, auth_client, rent):
        """$60.00 from Jun 1, July's deleted too: May's is $50.00 and July's $60.00."""
        save_edit(auth_client, rent, amount="60.00", effective_from="2026-06-01")
        delete_by_its_popover(auth_client, row_answering(rent, _JUL_10))

        assert _listed(auth_client, rent).shown == [
            ("May 10, 2026", "$50.00"), ("Jul 10, 2026", "$60.00"),
        ]

    def test_its_day_moved(self, auth_client, rent):
        """Due on the 12th from April's: May's reads May 12, 2026."""
        save_edit(auth_client, rent, starts_on="2026-04-12", next_due_taken_by="4")

        assert _listed(auth_client, rent).shown == [("May 12, 2026", "$50.00")]

    def test_one_that_cannot_come_back(self, auth_client, rent):
        """Ended Apr 30, May 10 is past the end: no list.  Archived, none either."""
        save_edit(auth_client, rent, recurrence_end_mode="on_date", end_date="2026-04-30")
        assert _listed(auth_client, rent) is None

        save_edit(auth_client, rent, recurrence_end_mode="never")
        assert _listed(auth_client, rent).shown == [("May 10, 2026", "$50.00")]

        _press(auth_client, rent, "archive")
        assert _listed(auth_client, rent) is None


class TestThePress:
    """"Bring it back": the month is planned, and the list and "Due next" say so."""

    def test_the_month_is_back(self, auth_client, rent):
        """May's $50.00 is owed again, unpaid, and no other month moves."""
        others = _to_pay(rent, _MAR_15)

        answer = auth_client.post(_listed(auth_client, rent).lines[0].door)

        assert answer.status_code == 200
        assert _list_on(answer.data.decode()) == ("May 10, 2026 is back.", [])
        assert answer.headers["HX-Trigger"] == "deletedMonthBack"
        db.session.expire_all()
        assert _to_pay(rent, _MAR_15) == sorted([*others, (_MAY_10, _FIFTY)])
        assert _listed(auth_client, rent) is None
        assert _MAY_10 in [one.due_after for one in listed_by(auth_client, rent).dates]

    def test_one_of_two(self, auth_client, rent):
        """February's paid one, deleted too, stays in the list as May's comes back."""
        delete_by_its_popover(auth_client, row_answering(rent, _FEB_10))
        february, may = _listed(auth_client, rent).lines

        answer = _list_on(auth_client.post(may.door).data.decode())

        assert answer == ("May 10, 2026 is back.", [february])
        assert (february.day, february.amount) == ("Feb 10, 2026", "$50.00")
        # January's payment alone: February's went with it.
        assert len(all_events()) == 1

    def test_the_page_it_was_pressed_on_still_saves(self, auth_client, rent):
        """The form around it was drawn before the press: its save goes through."""
        page = _page(auth_client, rent)
        version = re.search(r'name="version_id" value="(\d+)"', page).group(1)
        assert auth_client.post(_list_on(page).lines[0].door).status_code == 200

        save_edit(auth_client, rent, version_id=version, amount="55.00")

        assert dict(_to_pay(rent, _MAR_15))[_MAY_10] == Decimal("55.00")


class TestARefusedPress:
    """Nothing is changed, and the list is drawn as it stands under why."""

    def test_one_already_back(self, auth_client, rent):
        """Pressed in a second tab: not found, and the list has nothing left."""
        door = _listed(auth_client, rent).lines[0].door
        assert auth_client.post(door).status_code == 200
        owed = _to_pay(rent, _MAR_15)

        answer = auth_client.post(door)

        assert (answer.status_code, answer.headers["Shekel-Designed-Fragment"]) == (404, "1")
        assert _list_on(answer.data.decode()) == (_NO_LONGER, [])
        assert _to_pay(rent, _MAR_15) == owed

    def test_another_items(self, auth_client, seed_user, rent):
        """A bill's deleted month asked of the rent: the same words, and both stay deleted."""
        other = recurring_item(seed_user, "bill", MONTHLY, _JAN_10, "20.00", name="Water")
        delete_by_its_popover(auth_client, row_answering(other, _MAY_10))
        (theirs,) = months_offered(other).values()
        door = f"{edit_door(rent)}/deleted-months/{theirs}/bring-back"

        answer = auth_client.post(door)

        assert answer.status_code == 404
        assert _list_on(answer.data.decode()) == (_NO_LONGER, _listed(auth_client, rent).lines)
        assert list(months_offered(other)) == list(months_offered(rent)) == [_MAY_10]

    def test_one_an_opening_balance_holds(self, auth_client, seed_user, rent):
        """February's deleted, then checking opened again on Feb 28, on a page left open."""
        delete_by_its_popover(auth_client, row_answering(rent, _FEB_10))
        february, may = _listed(auth_client, rent).lines
        _open_books_directly(seed_user["account"], date(2026, 2, 28))
        db.session.commit()

        answer = auth_client.post(february.door)

        assert (answer.status_code, answer.headers["Shekel-Designed-Fragment"]) == (400, "1")
        assert _list_on(answer.data.decode()) == (
            "An account&#39;s opening balance already includes Rent on Feb 10, 2026, so it "
            "stays deleted.",
            [may],
        )
        assert len(rent.deleted_occurrences) == 2

    def test_another_owners(self, auth_client, rent, second_auth_client):
        """Not found, with nothing of it in the answer, and it stays deleted."""
        door = _listed(auth_client, rent).lines[0].door

        answer = second_auth_client.post(door)

        assert answer.status_code == 404
        assert "deleted-months" not in answer.data.decode()
        assert list(months_offered(rent)) == [_MAY_10]
        assert auth_client.post(door).status_code == 200


def test_the_amount_is_what_it_comes_back_at(auth_client, rent):
    """The figure beside the button and the row the button makes, one after the other."""
    (line,) = _listed(auth_client, rent).lines
    auth_client.post(line.door)
    db.session.expire_all()

    row = row_answering(rent, _MAY_10)
    worth = transfer_amount(row) if isinstance(row, Transfer) else resolved_amount(row)
    assert money_text(worth) == line.amount


class TestTheDeleteQuestion:
    """What a bill's Delete asks before it: a way back is promised where there is one."""

    @pytest.fixture(name="kind", params=["bill"])
    def _bills_alone(self, request):
        """A bill: a transfer has no Delete button."""
        return request.param

    def test_a_month_that_can_come_back(self, auth_client, rent):
        """July's: the question names its date and the page that brings it back, and it does."""
        july = row_answering(rent, _JUL_10)

        assert _asked(auth_client, july).endswith(
            "Only the one due Jul 10, 2026 is deleted. The others stay. To bring it back, open "
            "Rent from the Recurring page."
        )
        delete_by_its_popover(auth_client, july)
        assert [line.day for line in _listed(auth_client, rent).lines] == [
            "May 10, 2026", "Jul 10, 2026",
        ]

    def test_one_its_schedule_left_behind(self, auth_client, rent):
        """July's has a note, so it stayed when Rent ended Apr 30: deleting it is for good."""
        july = row_answering(rent, _JUL_10)
        july.notes = "agreed with the landlord"
        db.session.commit()
        save_edit(auth_client, rent, recurrence_end_mode="on_date", end_date="2026-04-30")
        july = row_answering(rent, _JUL_10)

        assert _asked(auth_client, july).endswith(
            "Only the one due Jul 10, 2026 is deleted. The others stay. This cannot be undone."
        )
        delete_by_its_popover(auth_client, july)
        assert _listed(auth_client, rent) is None


def _asked(client, row):
    """What *row*'s Delete button asks, on one line."""
    card = client.get(f"/transactions/{row.id}/full-edit").data.decode()
    (asked,) = re.findall(
        rf'hx-delete="/transactions/{row.id}"[^>]*?hx-confirm="([^"]*)"', card,
    )
    return " ".join(asked.split())
