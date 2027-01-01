"""Use and Leave, pressed on Analytics' Budgets, and the line on Recurring that opens it
(step#7650).

Each press posts what the tab drew (:func:`~tests._form_controls.rendered_form_controls`).  What
is suggested is ``test_budget_offer.py``'s; here a bill of $80.00 every paycheck was charged
$90.00 twice running, so $90.00 is.  The current paycheck is ``seed_periods_today``'s fifth, and
the bill is next due on the sixth's payday.
"""

from decimal import Decimal

import pytest

from app.enums import LeftoverAnswerEnum
from app.extensions import db
from app.models.transaction import Transaction
from app.models.transaction_template import TransactionTemplate
from app.services.template_amount_service import series_image, set_amount
from tests._act_said import message_in
from tests._budgets import a_budget, cancelled, charged
from tests._form_controls import rendered_form_controls
from tests._test_helpers import generate_row_of, repriced_by_the_owner, resolved_amount
from tests._unplanned import checking_after
from tests.figures.page import parsed

_TAB = "/analytics/budgets"
_HX = {"HX-Request": "true"}


@pytest.fixture(name="phone")
def _phone(seed_user, seed_periods_today):
    """The bill of the module's docstring, with a row in the current paycheck and each after it."""
    item = a_budget(
        seed_user, "Phone", "80.00", left_over=LeftoverAnswerEnum.UNPAID_UNTIL_PAID,
    )
    for period in seed_periods_today[:2]:
        charged(item, period, "90.00")
    for period in seed_periods_today[4:]:
        generate_row_of(item, period)
    db.session.commit()
    return item


def _tab(client):
    """The tab as htmx asks for it."""
    answer = client.get(_TAB, headers=_HX)
    assert answer.status_code == 200
    return answer.get_data(as_text=True)


def _use(item):
    """Where Use on *item* posts."""
    return f"/templates/{item.id}/use-suggested"


def _leave(item):
    """Where Leave on *item* posts."""
    return f"/templates/{item.id}/leave-as-it-is"


def _press(client, door, posted):
    """Post *posted* to *door* and go where it sends; the page it ends on."""
    answer = client.post(door, data=posted, follow_redirects=True)
    assert answer.status_code == 200
    return answer


def _flashed(answer):
    """What a page says in its own messages."""
    return [one.text() for one in parsed(answer.get_data(as_text=True)).inside("toast-body")]


def _amounts(item):
    """Each amount *item* has had, by the day it starts."""
    db.session.expire_all()
    return series_image(db.session.get(TransactionTemplate, item.id))


def _planned(item):
    """What each open row of *item* is planned at, by its due day."""
    db.session.expire_all()
    return {
        row.due_date: resolved_amount(row)
        for row in db.session.query(Transaction).filter_by(
            template_id=item.id, is_deleted=False,
        ) if not row.status.is_settled
    }


class TestUse:
    """The amount is the item's from the next day it is due, and nothing before it moves."""

    def test_the_rows_to_come_and_the_balances_after_them(
        self, auth_client, seed_user, seed_periods_today, phone,
    ):
        """$80.00 stays in this paycheck; each after it is $10.00 dearer.

        Three are due by the eighth's payday, the day after the seventh ends: $30.00 less.
        """
        drawn = _tab(auth_client)
        before = checking_after(seed_user, seed_periods_today[6])

        page = _press(auth_client, _use(phone), rendered_form_controls(drawn, _use(phone)))

        due = seed_periods_today[5].start_date
        assert page.request.path == _TAB
        said = message_in(page.get_data(as_text=True))
        assert said == (f"Phone is $90.00 from {due:%b} {due.day}.", None)
        assert _amounts(phone) == ((None, Decimal("80.00")), (due, Decimal("90.00")))
        planned = _planned(phone)
        assert planned[seed_periods_today[4].start_date] == Decimal("80.00")
        assert [planned[period.start_date] for period in seed_periods_today[5:7]] == [
            Decimal("90.00"), Decimal("90.00"),
        ]
        assert checking_after(seed_user, seed_periods_today[6]) == before - Decimal("30.00")
        assert "Phone" not in [
            one.text() for one in parsed(_tab(auth_client)).inside("bc-name")
        ]

    def test_a_row_he_changed_is_asked_about_first(
        self, auth_client, seed_periods_today, phone,
    ):
        """Nothing is saved until he answers, and then his own row keeps its $75.00."""
        [row] = db.session.query(Transaction).filter_by(
            template_id=phone.id, pay_period_id=seed_periods_today[6].id,
        )
        repriced_by_the_owner(row, "75.00")
        db.session.commit()
        drawn = _tab(auth_client)

        asked = _press(auth_client, _use(phone), rendered_form_controls(drawn, _use(phone)))

        assert "Some upcoming instances were hand-edited" in asked.get_data(as_text=True)
        assert _amounts(phone) == ((None, Decimal("80.00")),)
        door = f"/templates/{phone.id}"
        _press(auth_client, door, {
            **rendered_form_controls(asked.get_data(as_text=True), door),
            f"conflict_decision_{row.id}": "keep",
        })
        due = seed_periods_today[5].start_date
        assert _amounts(phone) == ((None, Decimal("80.00")), (due, Decimal("90.00")))
        assert [_planned(phone)[period.start_date] for period in seed_periods_today[4:7]] == [
            Decimal("80.00"), Decimal("90.00"), Decimal("75.00"),
        ]

    def test_a_later_amount_he_typed_that_goes_is_named(
        self, auth_client, seed_periods_today, phone,
    ):
        """$90.00 was his from the seventh payday: said from the sixth, it states no change."""
        later = seed_periods_today[6].start_date
        set_amount(phone, Decimal("90.00"), effective_on=later)
        db.session.commit()

        page = _press(
            auth_client, _use(phone),
            rendered_form_controls(_tab(auth_client), _use(phone)),
        )

        assert any(f"{later:%b} {later.day}, {later.year}" in said for said in _flashed(page))


def test_what_a_press_sends(auth_client, phone):
    """What the line said, and the token without which the live site refuses the press."""
    assert rendered_form_controls(_tab(auth_client), _use(phone)).keys() == {
        "csrf_token", "version_id", "amount", "effective_from",
    }


def test_leave_keeps_the_amount_and_says_so(auth_client, phone):
    """The line stays on top, its two buttons gone and Change in their place."""
    drawn = _tab(auth_client)
    assert f'formaction="{_leave(phone)}"' in drawn

    page = _press(auth_client, _leave(phone), rendered_form_controls(drawn, _use(phone)))

    assert page.request.path == _TAB
    assert message_in(page.get_data(as_text=True)) == ("Phone stays at $80.00.", None)
    assert _amounts(phone) == ((None, Decimal("80.00")),)
    kept = db.session.get(TransactionTemplate, phone.id)
    assert (kept.amount_turned_down, kept.amount_kept) == (Decimal("90.00"), Decimal("80.00"))
    [acts] = [one.text() for one in parsed(_tab(auth_client)).inside("bc-acts")]
    assert acts == "Left at $80.00 Change"


class TestALineThatNoLongerStands:
    """What the page showed has changed: nothing is saved, and the page says to look again."""

    @pytest.mark.parametrize("door", [_use, _leave])
    @pytest.mark.parametrize("changed", [
        {"amount": "95.00"}, {"effective_from": "2031-01-01"}, {"version_id": "999"},
    ])
    def test_another_amount_day_or_version(self, auth_client, phone, door, changed):
        """Each is what an older page would post."""
        posted = rendered_form_controls(_tab(auth_client), _use(phone))

        page = _press(auth_client, door(phone), {**posted, **changed})

        assert page.request.path == _TAB
        assert _flashed(page) == [
            "What Shekel suggests for Phone has changed since this page was drawn. "
            "Look at it again.",
        ]
        kept = db.session.get(TransactionTemplate, phone.id)
        assert (_amounts(phone), kept.amount_kept) == (((None, Decimal("80.00")),), None)

    def test_pressed_twice(self, auth_client, phone):
        """The second press of a page already answered finds nothing suggested."""
        posted = rendered_form_controls(_tab(auth_client), _use(phone))
        _press(auth_client, _use(phone), posted)
        once = _amounts(phone)

        page = _press(auth_client, _use(phone), posted)

        assert "has changed since this page was drawn" in _flashed(page)[0]
        assert _amounts(phone) == once

    @pytest.mark.parametrize("door", [_use, _leave])
    @pytest.mark.parametrize("missing", ["amount", "effective_from", "version_id"])
    def test_a_post_that_leaves_one_out(self, auth_client, phone, door, missing):
        """Without each of the three there is nothing to hold the press to."""
        posted = rendered_form_controls(_tab(auth_client), _use(phone))
        posted.pop(missing)

        page = _press(auth_client, door(phone), posted)

        assert page.request.path == _TAB
        assert len(_flashed(page)) == 1
        assert _amounts(phone) == ((None, Decimal("80.00")),)


class TestWhose:
    """The owner's alone."""

    @pytest.mark.parametrize("door", [_use, _leave])
    def test_another_owners_is_not_found(
        self, auth_client, second_auth_client, phone, door,
    ):
        """The same post is the owner's to make, and a 404 to anyone else."""
        posted = rendered_form_controls(_tab(auth_client), _use(phone))

        assert second_auth_client.post(door(phone), data=posted).status_code == 404
        assert _amounts(phone) == ((None, Decimal("80.00")),)
        assert auth_client.post(door(phone), data=posted).status_code == 302

    @pytest.mark.parametrize("door", [_use, _leave])
    def test_not_a_companions(self, companion_client, phone, door):
        """She has no Recurring page either."""
        assert companion_client.post(door(phone), data={}).status_code == 404
        assert companion_client.get(_TAB).status_code == 404
        assert companion_client.get("/templates/budgets-line").status_code == 404


class TestTheLineOnRecurring:
    """The page draws without it, then asks for it."""

    @pytest.mark.usefixtures("phone")
    def test_the_page_asks_for_it(self, auth_client):
        """It takes the place that was kept for it, and opens the tab."""
        page = parsed(auth_client.get("/templates").get_data(as_text=True))
        [place] = list(page.inside("bc-line-in"))
        assert (place.text(), place.attributes["hx-trigger"], place.attributes["hx-swap"]) == (
            "Checking your budgets", "load", "outerHTML",
        )

        answer = auth_client.get(place.attributes["hx-get"], headers=_HX)

        [line] = parsed(answer.get_data(as_text=True)).children
        assert (line.tag, line.attributes["href"], line.text()) == (
            "a", _TAB, "1 new amount to use",
        )

    @pytest.mark.usefixtures("seed_periods_today")
    def test_nothing_where_there_is_nothing_to_look_at(self, auth_client):
        """An empty answer, which takes the place away."""
        answer = auth_client.get("/templates/budgets-line", headers=_HX)

        assert (answer.status_code, answer.get_data(as_text=True).strip()) == (200, "")


def test_an_item_cancelled_again_and_again_is_archived_from_here(
    auth_client, seed_user, seed_periods_today,
):
    """Its Archive is the Recurring page's own, asked about first, and Change its form."""
    filters = a_budget(seed_user, "Filters", "40.00")
    for period in seed_periods_today[:2]:
        cancelled(generate_row_of(filters, period))
    drawn = _tab(auth_client)
    door = f"/templates/{filters.id}/archive"
    [acts] = list(parsed(drawn).inside("bc-acts"))
    assert acts.text() == "Change Archive"
    assert [one.attributes["href"] for one in acts.inside("btn-outline-secondary")] == [
        f"/templates/{filters.id}/edit",
    ]

    [form] = [one for one in acts.children if one.tag == "form"]
    assert form.attributes["data-confirm"] == (
        "Archive this recurring transaction? All projected transactions will be removed."
    )
    posted = rendered_form_controls(drawn, door)
    assert posted.keys() == {"csrf_token"}

    _press(auth_client, door, posted)

    db.session.expire_all()
    assert db.session.get(TransactionTemplate, filters.id).is_active is False
