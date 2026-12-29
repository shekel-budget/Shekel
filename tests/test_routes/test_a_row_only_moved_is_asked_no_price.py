"""
Shekel Budget App -- a bill or transfer moved by hand is never offered an amount it did not have

Plan step **step#5216**, its task#6440.  Typing an amount over a row and putting it in another
paycheck set the same mark on it (``is_override``), and a save of its definition read that mark
as an amount typed.  So a $100.00 row only moved was called "edited to a different amount" and
offered "Keep $250.00", the price the save was just setting.

**The rule graded here.**  A row with no amount of its own is asked nothing about a price: it
stays in the paycheck its owner put it in (**ruling#5682**) and costs what its schedule does on
its due date.  Off the schedule it is asked keep or remove (**ruling#5684**), and the button
names no figure.  A card's switch of payment follows the same rule, in
``test_the_card_payment_door``.

**The failing control.**  Before the task each case of :class:`TestItsPriceIsNoQuestion`
stopped on the page, and each of :class:`TestOffTheSchedule` said "Keep $250.00" or
"Keep $100.00".

**The money.**  Today is Feb 21, 2026.  Paydays are every second Friday, Apr 3, Apr 17, May 1
and May 15 among them, and the last saved paycheck ends Aug 6.  One item costs $100.00 on the
3rd of each month from Mar 3, and the save makes it $250.00.  Every save posts what its page
renders, and most cases end with a rename, which must change nothing.
"""

import html
import re
from datetime import date
from decimal import Decimal

import pytest
from werkzeug.datastructures import MultiDict

from app.enums import RecurrenceUnitEnum
from app.extensions import db
from tests._definition_edits import delete_by_its_popover, post_edit, save_edit
from tests._held_clock import signed_in_on
from tests._recurring_items import empty_savings, recurring_item, row_answering
from tests._statement_forms import form_fields
from tests._test_helpers import month_brought_back, rebuild_calendar
from tests.oracles.recurrence_baseline import EVERY_PERIOD, MONTHLY
from tests.test_routes.test_a_change_of_rhythm import _repeats
from tests.test_routes.test_an_answer_takes_the_whole_edit import (
    _answered,
    _follow,
    _type_over,
    _url,
)
from tests.test_routes.test_card_repeating_row_moved import _move
from tests.test_routes.test_two_rows_on_one_date import (
    _at,
    _live,
    _owed,
    _renamed_changes_nothing,
)

_FEB_21 = date(2026, 2, 21)
_MAR_3 = date(2026, 3, 3)
_MAR_10 = date(2026, 3, 10)
_APR_3 = date(2026, 4, 3)
_APR_17 = date(2026, 4, 17)
_MAY_3 = date(2026, 5, 3)
_MAY_10 = date(2026, 5, 10)
_MAY_15 = date(2026, 5, 15)
_JUN_3 = date(2026, 6, 3)
_JUN_10 = date(2026, 6, 10)
_JUL_3 = date(2026, 7, 3)
_JUL_10 = date(2026, 7, 10)
_AUG_3 = date(2026, 8, 3)

#: The definition ends Apr 10, so nothing is due May 3 any more.
_ENDS_APR_10 = {"recurrence_end_mode": "on_date", "end_date": "2026-04-10"}
#: What a row of no amount of its own says it comes to.
_ONCE_SAVED = '<span class="font-mono">{}</span> once saved'


@pytest.fixture(name="paydays", autouse=True)
def _paydays(seed_user):
    """``{payday: its paycheck}``: every second Friday, Nov 28, 2025 to Jul 24, 2026."""
    periods = rebuild_calendar(seed_user["user"].id, date(2025, 11, 28), 18, 14)
    return {period.start_date: period for period in periods}


@pytest.fixture(name="kind", params=["bill", "transfer"])
def _kind(request):
    """Which of the two definitions the case is over, so which edit form is posted."""
    return request.param


@pytest.fixture(name="on_feb_21", autouse=True)
def _on_feb_21(auth_client):
    """Today is Feb 21, inside Feb 20's paycheck."""
    with signed_in_on(auth_client, _FEB_21):
        yield


@pytest.fixture(name="item")
def _monthly_item(seed_user, kind):
    """$100.00 on the 3rd of each month from Mar 3."""
    return recurring_item(seed_user, kind, MONTHLY, _MAR_3, "100.00")


def _page(client, item, **typed):
    """The page a save of *item*'s edit stops on, its whitespace run together."""
    page = " ".join(html.unescape(post_edit(client, item, **typed).data.decode()).split())
    db.session.expire_all()
    assert "data-conflict-chooser" in page, "the save did not stop to ask"
    return page


def _buttons(page):
    """What each choice on *page* says, in order."""
    return [
        " ".join(re.sub(r"<[^>]+>", " ", label).split())
        for label in re.findall(r'<label class="btn[^>]*>(.*?)</label>', page)
    ]


class TestItsPriceIsNoQuestion:
    """The save goes through without a page, and the row stays where its owner put it."""

    def test_a_new_amount(self, auth_client, item, paydays):
        """$250.00 from today: April's is $250.00 in Apr 17's paycheck, as the others are."""
        moved = _move(auth_client, row_answering(item, _APR_3), paydays[_APR_17])

        save_edit(auth_client, item, amount="250.00")

        assert _owed(item) == _at("250.00", _MAR_3, _APR_3, _MAY_3, _JUN_3, _JUL_3, _AUG_3)
        april = row_answering(item, _APR_3)
        assert (april.id, april.pay_period_id) == (moved.id, paydays[_APR_17].id)
        _renamed_changes_nothing(auth_client, item)

    def test_an_amount_that_starts_after_it(self, auth_client, item, paydays):
        """$250.00 from Apr 10: April's was due before that, so it is still $100.00."""
        _move(auth_client, row_answering(item, _APR_3), paydays[_APR_17])

        save_edit(auth_client, item, amount="250.00", effective_from="2026-04-10")

        assert _owed(item) == [
            *_at("100.00", _MAR_3, _APR_3), *_at("250.00", _MAY_3, _JUN_3, _JUL_3, _AUG_3),
        ]
        _renamed_changes_nothing(auth_client, item)

    def test_a_new_day_as_well(self, auth_client, item, paydays):
        """The 10th at $250.00: every month moves but April's, which its owner put elsewhere.

        April is owed once, on Apr 3 in Apr 17's paycheck.  Aug 10 is past the last paycheck.
        """
        moved = _move(auth_client, row_answering(item, _APR_3), paydays[_APR_17])

        save_edit(auth_client, item, amount="250.00", starts_on="2026-03-10")

        assert _owed(item) == _at("250.00", _MAR_10, _APR_3, _MAY_10, _JUN_10, _JUL_10)
        april = row_answering(item, _APR_3)
        assert (april.id, april.pay_period_id) == (moved.id, paydays[_APR_17].id)
        _renamed_changes_nothing(auth_client, item)

    def test_a_new_repeat_that_names_its_day(self, auth_client, seed_user, kind, paydays):
        """$100.00 every paycheck made $250.00 on the 3rd from Apr 3: the moved one is April's."""
        item = recurring_item(seed_user, kind, EVERY_PERIOD, date(2026, 2, 20), "100.00")
        moved = _move(auth_client, row_answering(item, _APR_3), paydays[_APR_17])

        save_edit(
            auth_client, item, amount="250.00", starts_on="2026-04-03",
            **_repeats(RecurrenceUnitEnum.MONTH),
        )

        assert [entry for entry in _owed(item) if entry[0] >= _APR_3] == _at(
            "250.00", _APR_3, _MAY_3, _JUN_3, _JUL_3, _AUG_3,
        )
        april = row_answering(item, _APR_3)
        assert (april.id, april.pay_period_id) == (moved.id, paydays[_APR_17].id)
        _renamed_changes_nothing(auth_client, item)


class TestOffTheSchedule:
    """The schedule ends before May 3's, moved to May 15's paycheck: kept, or removed."""

    @pytest.mark.parametrize("amount", [None, "250.00"])
    @pytest.mark.parametrize("answer", ["keep", "use"])
    def test_it_is_kept_or_removed_with_no_amount_offered(
        self, auth_client, item, paydays, amount, answer,
    ):
        """"Keep it", with what it comes to beside it: $250.00 where the save says so.

        The end alone leaves it $100.00.  Mar 3 and Apr 3 are the two the schedule still has.
        """
        moved = _move(auth_client, row_answering(item, _MAY_3), paydays[_MAY_15])
        typed = {**_ENDS_APR_10, **({} if amount is None else {"amount": amount})}
        comes_to = "100.00" if amount is None else "250.00"

        page = _page(auth_client, item, **typed)
        _answered(auth_client, item, {f"conflict_decision_{moved.id}": answer}, **typed)

        assert _buttons(page) == ["Keep it", "Remove it"]
        assert _ONCE_SAVED.format(f"${comes_to}") in page
        assert "you typed no amount for it" in page
        assert "edited to a different amount" not in page
        kept = _at(comes_to, _MAY_3) if answer == "keep" else []
        assert _owed(item) == [*_at(comes_to, _MAR_3, _APR_3), *kept]
        if kept:
            assert row_answering(item, _MAY_3).pay_period_id == paydays[_MAY_15].id
        _renamed_changes_nothing(auth_client, item)

    @pytest.mark.parametrize("answer", ["keep", "use"])
    def test_one_typed_over_as_well_keeps_its_figure(
        self, auth_client, item, paydays, answer,
    ):
        """Moved and typed as $80.00: "Keep $80.00", the amount its owner knows."""
        moved = _move(auth_client, row_answering(item, _MAY_3), paydays[_MAY_15])
        _type_over(auth_client, moved, "80.00")
        typed = {**_ENDS_APR_10, "amount": "250.00"}

        page = _page(auth_client, item, **typed)
        _answered(auth_client, item, {f"conflict_decision_{moved.id}": answer}, **typed)

        assert _buttons(page) == ["Keep $80.00", "Remove it"]
        assert "once saved" not in page
        kept = _at("80.00", _MAY_3) if answer == "keep" else []
        assert _owed(item) == [*_at("250.00", _MAR_3, _APR_3), *kept]
        _renamed_changes_nothing(auth_client, item)


class TestWhatIsStillAsked:
    """A row of an amount of its own, and a deleted one, are asked as they were."""

    @pytest.mark.parametrize("typed_first", [True, False])
    @pytest.mark.parametrize("answer", ["keep", "use"])
    def test_one_moved_and_typed_over(
        self, auth_client, item, paydays, typed_first, answer,
    ):
        """$80.00 on April's, before or after it is moved: "Keep $80.00", or $250.00."""
        april = row_answering(item, _APR_3)
        if typed_first:
            _type_over(auth_client, april, "80.00")
        _move(auth_client, april, paydays[_APR_17])
        if not typed_first:
            _type_over(auth_client, april, "80.00")

        page = _page(auth_client, item, amount="250.00")
        _answered(
            auth_client, item, {f"conflict_decision_{april.id}": answer}, amount="250.00",
        )

        assert _buttons(page) == ["Keep $80.00", "Follow the template"]
        assert "edited to a different amount" in page
        costs = "80.00" if answer == "keep" else "250.00"
        assert _owed(item) == sorted([
            *_at("250.00", _MAR_3, _MAY_3, _JUN_3, _JUL_3, _AUG_3), *_at(costs, _APR_3),
        ])
        assert row_answering(item, _APR_3).pay_period_id == paydays[_APR_17].id
        _renamed_changes_nothing(auth_client, item)

    def test_one_moved_then_deleted(self, auth_client, item, paydays):
        """Nothing is asked of a month its owner deleted (step#5217): it stays deleted.

        Brought back, it is $250.00 in its own paycheck, Apr 3's.
        """
        april = _move(auth_client, row_answering(item, _APR_3), paydays[_APR_17])
        delete_by_its_popover(auth_client, april)

        save_edit(auth_client, item, amount="250.00")

        assert _owed(item) == _at("250.00", _MAR_3, _MAY_3, _JUN_3, _JUL_3, _AUG_3)
        _renamed_changes_nothing(auth_client, item)

        month_brought_back(item, _APR_3)

        assert _owed(item) == _at("250.00", _MAR_3, _APR_3, _MAY_3, _JUN_3, _JUL_3, _AUG_3)
        assert row_answering(item, _APR_3).pay_period_id == paydays[_APR_3].id

    def test_a_deleted_one_past_the_end_is_not_asked_about(self, auth_client, item):
        """May's deleted, then $250.00 and an end on Apr 10: the save goes through.

        Nothing is due May 3 any more, so brought back it would go again: either answer
        leaves it gone.
        """
        delete_by_its_popover(auth_client, row_answering(item, _MAY_3))

        save_edit(auth_client, item, amount="250.00", **_ENDS_APR_10)

        assert _owed(item) == _at("250.00", _MAR_3, _APR_3)
        _renamed_changes_nothing(auth_client, item)

    def test_a_page_lists_only_what_it_asks_about(self, auth_client, item, paydays):
        """April's moved and May's typed as $80.00: May's alone is on the page."""
        _move(auth_client, row_answering(item, _APR_3), paydays[_APR_17])
        may = row_answering(item, _MAY_3)
        _type_over(auth_client, may, "80.00")

        page = _page(auth_client, item, amount="250.00")
        _answered(auth_client, item, _follow(may), amount="250.00")

        assert _buttons(page) == ["Keep $80.00", "Follow the template"]
        assert "Apr 03, 2026" not in page
        assert _owed(item) == _at("250.00", _MAR_3, _APR_3, _MAY_3, _JUN_3, _JUL_3, _AUG_3)
        _renamed_changes_nothing(auth_client, item)

    def test_an_answer_for_a_row_not_asked_about_does_nothing(
        self, auth_client, item, paydays,
    ):
        """A page's Apply naming April's too, on the 10th: April's stays where it was put.

        Handed back, it would leave the paycheck its owner chose and go to Apr 10.
        """
        april = _move(auth_client, row_answering(item, _APR_3), paydays[_APR_17])
        may = row_answering(item, _MAY_3)
        _type_over(auth_client, may, "80.00")
        typed = {"amount": "250.00", "starts_on": "2026-03-10"}
        asked = form_fields(post_edit(auth_client, item, **typed).data.decode(), _url(item))
        assert f"conflict_decision_{april.id}" not in dict(asked)

        response = auth_client.post(_url(item), data=MultiDict([
            *(pair for pair in asked if not pair[0].startswith("conflict_decision_")),
            (f"conflict_decision_{april.id}", "use"), (f"conflict_decision_{may.id}", "use"),
        ]))

        assert response.status_code == 302
        db.session.expire_all()
        assert _owed(item) == _at("250.00", _MAR_10, _APR_3, _MAY_10, _JUN_10, _JUL_10)
        kept = row_answering(item, _APR_3)
        assert (kept.id, kept.pay_period_id, kept.is_override) == (
            april.id, paydays[_APR_17].id, True,
        )


class TestABillsAccount:
    """A bill moved to another account asks that alone of a row only moved (ruling#3230)."""

    @pytest.fixture(name="kind", params=["bill"])
    def _bills_alone(self, request):
        """A transfer's accounts are asked nothing about."""
        return request.param

    @pytest.fixture(name="holiday")
    def _holiday_savings(self, seed_user):
        """The account the bill moves to."""
        return empty_savings(seed_user, "Holiday")

    @pytest.mark.parametrize("answer", ["keep", "use"])
    def test_the_account_is_the_one_question(
        self, auth_client, item, paydays, holiday, answer,
    ):
        """$250.00 out of Holiday: April's is asked where it is paid from, and no amount."""
        checking = item.newest_account_id
        april = _move(auth_client, row_answering(item, _APR_3), paydays[_APR_17])
        typed = {"amount": "250.00", "account_id": str(holiday.id)}

        page = _page(auth_client, item, **typed)
        _answered(auth_client, item, {f"conflict_account_{april.id}": answer}, **typed)

        assert _buttons(page) == ["Keep on Checking", "Move to Holiday"]
        assert "keep its amount" not in page
        assert "Move each one to Holiday or keep it where it is" in page
        assert _owed(item) == _at("250.00", _MAR_3, _APR_3, _MAY_3, _JUN_3, _JUL_3, _AUG_3)
        paid_from = holiday.id if answer == "use" else checking
        assert [
            (row.pay_period_id, row.account_id) for row in _live(item) if row.id == april.id
        ] == [(paydays[_APR_17].id, paid_from)]
        _renamed_changes_nothing(auth_client, item)

    def test_beside_one_typed_over(self, auth_client, item, paydays, holiday):
        """May's $80.00 is asked both, and the page says the amount is asked where offered."""
        _move(auth_client, row_answering(item, _APR_3), paydays[_APR_17])
        _type_over(auth_client, row_answering(item, _MAY_3), "80.00")

        page = _page(auth_client, item, amount="250.00", account_id=str(holiday.id))

        assert _buttons(page) == [
            "Keep on Checking", "Move to Holiday",
            "Keep $80.00", "Follow the template", "Keep on Checking", "Move to Holiday",
        ]
        assert "Where the page offers it, keep its amount or hand it back" in page
        assert Decimal("100.00") in {amount for _, amount in _owed(item)}, "asking saved it"
