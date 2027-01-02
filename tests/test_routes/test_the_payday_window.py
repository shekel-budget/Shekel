"""
Shekel Budget App -- the small window that puts one payday on another day (step#7747)

Its three addresses (``pay_periods.payday_form``, ``payday_preview`` and ``put_payday``), what
the list says before Save against what Save then stores, and the two places it opens from
(ruling#7814).  What the act stores and refuses is
``tests/test_services/test_putting_a_payday_on_another_day.py``'s.  Paydays are every second
Friday from Jan 2 to May 8, and today is Feb 2, inside Jan 30's paycheck.
"""

from datetime import date
from decimal import Decimal
from functools import partial
from itertools import pairwise

import pytest

from app.enums import StatusEnum, WithholdingKindEnum
from app.exceptions import ValidationError
from app.extensions import db
from app.models.pay_period import PayPeriod
from app.models.transaction import Transaction
from app.routes import pay_periods
from app.services import pay_list_service
from app.services.balance_at import BalanceContext
from app.utils.log_events import EVT_PAYDAY_MOVED, EVT_RESOURCE_NOT_FOUND
from tests._another_paycheck import recorded_money_counts_by_its_day
from tests._cadences import EVERY_PERIOD
from tests._card_charges import plan_charge
from tests._card_terms import a_visa
from tests._cards import add_card_with_its_payoff
from tests._carried_envelopes import gas_turned_bill
from tests._empty import EMPTY_DICT, EMPTY_LIST
from tests._events import bought, paid
from tests._recurring_items import (
    every_row_of,
    monthly_bill,
    on_another_account,
    recurring_item,
    row_answering,
)
from tests._salary_profiles import job_and_its_paycheck
from tests._test_helpers import (
    LogCapture,
    add_test_pay_stub,
    add_txn,
    freeze_today,
    state_template_price,
)
from tests.figures.page import parsed

#: A day of 2026, by its month.
_jan, _feb = (partial(date, 2026, month) for month in (1, 2))

#: What the window says while no day is picked, and of the day the paycheck has now.
_NO_DAY = "Pick the day the money came."
_SAME_DAY = "That is the day Shekel has now."

pytestmark = pytest.mark.usefixtures("on_feb_2", "seed_periods")


@pytest.fixture(name="on_feb_2")
def _on_feb_2(monkeypatch):
    """Today is Feb 2, inside Jan 30's paycheck."""
    freeze_today(monkeypatch, _feb(2))


def _address(period, door=""):
    """The window of *period*'s paycheck, or one of its two other doors."""
    return f"/pay-periods/{period.id}/day{door}"


@pytest.fixture(name="ask")
def _ask(auth_client):
    """Ask what a day would do, as the window's date box does."""
    def asked(period, day):
        """The answer for *day*, a date or what the box holds."""
        return auth_client.post(_address(period, "/preview"), data={"day": str(day)})
    return asked


@pytest.fixture(name="save")
def _save(auth_client):
    """Press the window's Save."""
    def saved(period, day):
        """The answer to Save with *day* in the box."""
        return auth_client.post(_address(period), data={"day": str(day)})
    return saved


def _elements(element):
    """Every element inside *element*, in page order."""
    for child in element.children:
        yield child
        yield from _elements(child)


def _by_id(html, element_id):
    """The one element of *html* with *element_id*."""
    (found,) = [
        element for element in _elements(parsed(html))
        if element.attributes.get("id") == element_id
    ]
    return found


def _lists(answer):
    """``{heading: [each line under it]}`` of the window's list."""
    lists, heading = {}, None
    for element in _elements(parsed(answer.text)):
        if element.tag == "h3":
            heading = element.text()
        elif element.tag == "li":
            lists.setdefault(heading, []).append(element.text())
    return lists


def _notes(answer):
    """Each sentence the window's list says beside its lines."""
    return [element.text() for element in _elements(parsed(answer.text)) if element.tag == "p"]


def _can_save(answer):
    """Whether the Save *answer* sends in its place can be pressed."""
    button = _by_id(answer.text, "payday-save")
    assert button.attributes["hx-swap-oob"] == "true"
    return "disabled" not in button.attributes


def _refusal(answer):
    """The sentence of a day refused, sent so that the page puts it in the window."""
    assert (answer.status_code, answer.headers["Shekel-Designed-Fragment"]) == (422, "1")
    assert not _can_save(answer)
    assert _lists(answer) == EMPTY_DICT
    (said,) = [
        element.text() for element in _elements(parsed(answer.text))
        if "alert-danger" in element.classes
    ]
    return said


def _paydays(period):
    """``{period id: its payday}`` of every paycheck of *period*'s owner, as stored."""
    db.session.expire_all()
    return dict(
        db.session.query(PayPeriod.id, PayPeriod.start_date)
        .filter(PayPeriod.user_id == period.user_id).all()
    )


def _rows_due(item):
    """``{(paycheck, day due)}`` of *item*'s live rows, as stored."""
    db.session.expire_all()
    return {
        (row.pay_period_id, row.due_date)
        for row in db.session.query(Transaction).filter_by(template_id=item.id)
        if not row.is_deleted
    }


class TestTheWindow:
    """What it opens on."""

    def test_it_opens_on_the_day_the_paycheck_has(self, auth_client, seed_periods):
        """Jan 30, whose neighbours are Jan 16 and Feb 13: Jan 23 to Feb 5 are nearer to it."""
        answer = auth_client.get(_address(seed_periods[2]))

        assert answer.status_code == 200
        page = parsed(answer.text)
        assert [each.text() for each in _elements(page) if each.tag == "h2"] == [
            "Jan 30 paycheck",
        ]
        box = _by_id(answer.text, "payday-day").attributes
        assert (box["value"], box["min"], box["max"]) == (
            "2026-01-30", "2026-01-23", "2026-02-05",
        )
        assert _by_id(answer.text, "payday-usual").text() == "Usually Friday, Jan 30."
        assert _by_id(answer.text, "payday-moves").text() == _NO_DAY
        assert "disabled" in _by_id(answer.text, "payday-save").attributes
        assert "Put back" not in page.text()

    def test_one_already_moved_can_be_put_back(self, auth_client, save, seed_periods):
        """On Jan 29 it is still the Jan 30 paycheck, and Jan 30 is one press away."""
        save(seed_periods[2], _jan(29))

        answer = auth_client.get(_address(seed_periods[2]))

        page = parsed(answer.text)
        assert "Jan 30 paycheck" in page.text()
        assert _by_id(answer.text, "payday-day").attributes["value"] == "2026-01-29"
        assert _by_id(answer.text, "payday-usual").text() == "Usually Friday, Jan 30."
        (back,) = [
            each for each in _elements(page)
            if each.tag == "button" and each.text() == "Put back to Jan 30"
        ]
        assert back.attributes["hx-post"] == _address(seed_periods[2])
        assert back.attributes["hx-vals"] == '{"day": "2026-01-30"}'

    @pytest.mark.parametrize("is_saved", [True, False], ids=["another_owners", "nobodys"])
    def test_a_paycheck_that_is_not_theirs_is_not_found(
        self, auth_client, second_auth_client, seed_periods, is_saved,
    ):
        """At each of the three doors, each of which answers for a paycheck of their own."""
        period = seed_periods[2]
        its_id = period.id if is_saved else 999_999
        was = _paydays(period)

        for client, asked, answers in (
            (second_auth_client, its_id, (404, 404, 404)),
            (auth_client, period.id, (200, 200, 204)),
        ):
            assert _paydays(period) == was
            with LogCapture("app.services.pay_period_gates") as captured:
                assert (
                    client.get(f"/pay-periods/{asked}/day").status_code,
                    client.post(
                        f"/pay-periods/{asked}/day/preview", data={"day": "2026-01-29"},
                    ).status_code,
                    client.post(
                        f"/pay-periods/{asked}/day", data={"day": "2026-01-29"},
                    ).status_code,
                ) == answers
            assert len(captured.records) == answers.count(404)
        assert _paydays(period) == {**was, period.id: _jan(29)}

    def test_a_paycheck_nobody_has_is_logged(self, auth_client):
        """The window asked for by an id no row has."""
        with LogCapture("app.services.pay_period_gates") as captured:
            assert auth_client.get("/pay-periods/999999/day").status_code == 404

        assert captured.find(EVT_RESOURCE_NOT_FOUND).pk == 999_999


class TestWhatItLists:
    """Each day's list is what Save does with it, and asking stores nothing."""

    @pytest.fixture(autouse=True)
    def _by_its_day(self, monkeypatch):
        """What was paid counts by the day it was."""
        recorded_money_counts_by_its_day(monkeypatch)

    def test_a_day_earlier(self, seed_user, seed_periods, ask, save):
        """Jan 30 put on Jan 29, whose bills, one-time rows and purchases are of both days.

        Rent is due each payday, and Haircut has no day of its own.  Streaming is due on the
        29th.  Shoes was put in the Jan 16 paycheck by hand, and stays.  Socks were bought from
        that one's Groceries on the 29th, and the dentist, due on Jan 20, was paid then: both
        count in this paycheck now.  Milk of Jan 30 did already, and bread of Jan 28 does not.
        What was deleted or cancelled is on no page, and in no list.
        """
        rent = recurring_item(seed_user, "bill", EVERY_PERIOD, _jan(2), "100.00")
        streaming = monthly_bill(seed_user, seed_user["account"], _jan(29))
        add_txn(db.session, seed_user, seed_periods[2], "Haircut", "25.00")
        add_txn(db.session, seed_user, seed_periods[2], "Hat", "25.00", is_deleted=True)
        add_txn(
            db.session, seed_user, seed_periods[2], "Hotel", "25.00",
            status_enum=StatusEnum.CANCELLED,
        )
        add_txn(db.session, seed_user, seed_periods[1], "Shoes", "60.00", due_date=_jan(29))
        groceries = add_txn(
            db.session, seed_user, seed_periods[1], "Groceries", "200.00", is_envelope=True,
        )
        bought(groceries, Decimal("12.34"), _jan(29), description="Socks")
        bought(groceries, Decimal("45.00"), _jan(28), description="Bread")
        bought(groceries, Decimal("6.00"), _jan(30), description="Milk")
        paid(add_txn(
            db.session, seed_user, seed_periods[1], "Dentist", "80.00", due_date=_jan(20),
        ), on=_jan(29))
        db.session.commit()
        was = (_paydays(seed_periods[2]), _rows_due(rent), _rows_due(streaming))
        assert (seed_periods[1].id, _jan(29)) in was[2]

        with LogCapture("app.services.pay_period_admin") as captured:
            answer = ask(seed_periods[2], _jan(29))

        assert answer.status_code == 200
        assert _lists(answer) == {
            "Moves to Thu, Jan 29": ["Haircut", "Rent"],
            "Comes into this paycheck": [
                "Streaming due Jan 29", "Dentist paid Jan 29, $80.00",
                "Socks, in Groceries Jan 29, $12.34",
            ],
            "Stays in the Jan 16 paycheck": ["Shoes due Jan 29"],
        }
        assert _notes(answer) == [
            "Put in that paycheck, on a day that is in this one now.",
            "The Jan 16 paycheck will end Jan 28. Every other payday stays where it is.",
        ]
        assert _can_save(answer)
        assert captured.records == EMPTY_LIST
        assert (_paydays(seed_periods[2]), _rows_due(rent), _rows_due(streaming)) == was

        assert save(seed_periods[2], _jan(29)).status_code == 204
        third = seed_periods[2].id
        assert _paydays(seed_periods[2]) == {**was[0], third: _jan(29)}
        assert _rows_due(rent) == was[1] - {(third, _jan(30))} | {(third, _jan(29))}
        assert _rows_due(streaming) == (
            was[2] - {(seed_periods[1].id, _jan(29))} | {(third, _jan(29))}
        )

    def test_a_day_later(self, seed_user, seed_periods, ask, save):
        """Jan 30 put on Feb 2: a bill of Jan 30 is paid from the Jan 16 paycheck."""
        streaming = monthly_bill(seed_user, seed_user["account"], _jan(30))
        add_txn(db.session, seed_user, seed_periods[2], "Shoes", "60.00", due_date=_jan(30))
        groceries = add_txn(
            db.session, seed_user, seed_periods[2], "Groceries", "200.00", is_envelope=True,
        )
        bought(groceries, Decimal("-12.34"), _jan(30), description="Socks")
        bought(groceries, Decimal("6.00"), _feb(2), description="Milk")
        paid(add_txn(
            db.session, seed_user, seed_periods[3], "Refund", "15.00", is_income=True,
        ), on=_jan(30))
        db.session.commit()

        answer = ask(seed_periods[2], _feb(2))

        assert _lists(answer) == {
            "Moves to Mon, Feb 2": ["Groceries"],
            "Goes to the Jan 16 paycheck": [
                "Streaming due Jan 30", "Refund received Jan 30, $15.00",
                "Socks, in Groceries Jan 30, -$12.34",
            ],
            "Stays in this paycheck": ["Shoes due Jan 30"],
        }
        assert _notes(answer) == [
            "Put in this paycheck, on a day before it starts now.",
            "The Jan 16 paycheck will end Feb 1. Every other payday stays where it is.",
        ]
        save(seed_periods[2], _feb(2))
        assert (seed_periods[1].id, _jan(30)) in _rows_due(streaming)

    def test_a_bill_due_on_a_weekend_goes_by_the_day_the_bank_takes_it(
        self, seed_user, seed_periods, ask, save,
    ):
        """Jan 30 put on Feb 2, the Monday that takes what is due on Saturday, Jan 31.

        So Streaming and Shoes are where they belong, and in no list.  Rent leaves the business
        day before, Jan 30, which the Jan 16 paycheck pays now.  Put back on Jan 30, that one
        ends on Jan 29: Hat, due Feb 1 and put in it by hand, looks out of place, and Rent
        comes back.
        """
        account = seed_user["account"]
        streaming = monthly_bill(seed_user, account, _jan(31))
        rent = monthly_bill(seed_user, account, _jan(31), before=True)
        for one in (rent, *every_row_of(rent).values()):
            one.name = "Rent"
        add_txn(db.session, seed_user, seed_periods[2], "Shoes", "60.00", due_date=_jan(31))
        add_txn(db.session, seed_user, seed_periods[1], "Hat", "25.00", due_date=_feb(1))
        db.session.commit()

        assert _lists(ask(seed_periods[2], _feb(2))) == {
            "Goes to the Jan 16 paycheck": ["Rent due Jan 31"],
        }
        save(seed_periods[2], _feb(2))
        assert (seed_periods[2].id, _jan(31)) in _rows_due(streaming)
        assert (seed_periods[1].id, _jan(31)) in _rows_due(rent)

        assert _lists(ask(seed_periods[2], _jan(30))) == {
            "Comes into this paycheck": ["Rent due Jan 31"],
            "Stays in the Jan 16 paycheck": ["Hat due Feb 1"],
        }

    def test_one_already_paid_is_listed_by_its_payment(
        self, seed_user, seed_periods, ask, save,
    ):
        """Rent paid on Jan 29 for Jan 30's paycheck counts in that one once it is Jan 29's.

        It is due the day the money came too, and is said once.
        """
        rent = recurring_item(seed_user, "bill", EVERY_PERIOD, _jan(2), "100.00")
        paid(row_answering(rent, _jan(30)), on=_jan(29))
        db.session.commit()

        assert _lists(ask(seed_periods[2], _jan(29))) == {
            "Comes into this paycheck": ["Rent paid Jan 29, $100.00"],
        }
        save(seed_periods[2], _jan(29))
        assert (seed_periods[2].id, _jan(29)) in _rows_due(rent)

    def test_one_paid_before_both_days_is_in_no_list(
        self, seed_user, seed_periods, ask, save,
    ):
        """Streaming, due Jan 29 and paid Jan 20, shows in the Jan 16 paycheck before and after.

        Planned for Jan 29's now, which no page says of a bill already paid.
        """
        streaming = monthly_bill(seed_user, seed_user["account"], _jan(29))
        paid(row_answering(streaming, _jan(29)), on=_jan(20))
        db.session.commit()

        assert _lists(ask(seed_periods[2], _jan(29))) == EMPTY_DICT
        save(seed_periods[2], _jan(29))
        assert (seed_periods[2].id, _jan(29)) in _rows_due(streaming)

    def test_one_a_card_counts_from_a_later_day_says_so(
        self, seed_user, seed_periods, ask, save,
    ):
        """Shoes went on a card on Jan 31, so they are due that day or their payday, the later.

        On Feb 2 they are due Feb 2.  Put back on Jan 30, their paycheck holds them due Jan 31.
        """
        shoes = add_txn(
            db.session, seed_user, seed_periods[2], "Shoes", "60.00", account=a_visa(seed_user),
        )
        shoes.on_card_from = _jan(31)
        db.session.commit()

        assert _lists(ask(seed_periods[2], _feb(2))) == {"Moves to Mon, Feb 2": ["Shoes"]}
        save(seed_periods[2], _feb(2))
        assert _lists(ask(seed_periods[2], _jan(30))) == {
            "Moves to Fri, Jan 30": ["Shoes due Jan 31"],
        }

    def test_the_first_paycheck_has_none_before_it(self, seed_periods, ask):
        """Jan 2 put on Dec 31 shortens nothing."""
        assert _notes(ask(seed_periods[0], date(2025, 12, 31))) == [
            "Every other payday stays where it is.",
        ]

    def test_a_planned_amount_worked_out_again(self, seed_user, seed_periods, ask):
        """$50.00 goes on a card on Feb 12, and each payday pays what it owes the day before.

        Feb 13 pays $50.00, as of Feb 12, and Feb 27 nothing.  On Feb 11 it pays nothing, as
        of Feb 10, and Feb 27 pays the $50.00.
        """
        card = add_card_with_its_payoff(seed_user, added_on=_feb(2))
        plan_charge(seed_user, card, seed_periods[2], "50.00", _feb(12))

        answer = ask(seed_periods[3], _feb(11))

        assert _lists(answer)["New amounts"] == [
            "Pay off Visa, Feb 11 paycheck $0.00, was $50.00",
            "Pay off Visa, Feb 27 paycheck $50.00, was $0.00",
        ]
        assert "Worked out again for the new day." in _notes(answer)

    def test_two_a_month_after_a_payday_changes_months(
        self, seed_user, seed_periods, ask, save,
    ):
        """The first two paychecks of a month: Jan 2 and 16, Feb 13 and 27, and so on.

        Jan 30 put on Feb 2 is February's first, so Feb 13 is its second and Feb 27 its third.
        The third of the line is Feb 2's now and its fourth Feb 13's, each the same row.
        """
        gym = recurring_item(
            seed_user, "bill", EVERY_PERIOD, _jan(2), "20.00", max_per_month=2,
        )
        was = _rows_due(gym)
        third, fifth = seed_periods[2].id, seed_periods[4].id
        assert {(fifth, _feb(27))} <= was
        assert third not in {period for period, _due in was}

        answer = ask(seed_periods[2], _feb(2))

        assert _lists(answer) == {
            "Comes into this paycheck": ["Rent due Feb 2, was Feb 13"],
            "Goes to the Feb 13 paycheck": ["Rent due Feb 13, was Feb 27"],
        }
        assert _rows_due(gym) == was
        save(seed_periods[2], _feb(2))
        assert _rows_due(gym) == was - {(fifth, _feb(27))} | {(third, _feb(2))}

    def test_two_a_month_with_one_payday_fewer_or_more(
        self, seed_user, seed_periods, ask, save,
    ):
        """Jan 2 put on Dec 31 leaves January two, so Jan 30 is one of them.

        Each later one is then a paycheck earlier, and May 8, the last, has one more.  Put
        back, that one is planned no longer.
        """
        recurring_item(seed_user, "bill", EVERY_PERIOD, _jan(2), "20.00", max_per_month=2)
        every_second_friday = [
            "Jan 30", "Feb 13", "Feb 27", "Mar 13", "Mar 27", "Apr 10", "Apr 24", "May 8",
        ]
        earlier_later = list(pairwise(every_second_friday))

        assert _lists(ask(seed_periods[0], date(2025, 12, 31))) == {
            "Moves to Wed, Dec 31, 2025": ["Rent"],
            **{
                f"Goes to the {now} paycheck": [f"Rent due {now}, was {was}"]
                for now, was in earlier_later
            },
            "Goes to the May 8 paycheck": ["Rent due May 8"],
        }

        save(seed_periods[0], date(2025, 12, 31))
        assert _lists(ask(seed_periods[0], _jan(2))) == {
            "Moves to Fri, Jan 2": ["Rent"],
            **{
                f"Goes to the {now} paycheck": [f"Rent due {now}, was {was}"]
                for was, now in earlier_later
            },
            "No longer planned": ["Rent due May 8"],
        }


@pytest.fixture(name="starts", params=[
    "Rent new amount", "Rent new account", "Gas new choice for money left over",
    "Your pay stub", "Your change of pay",
])
def _starts(request, seed_user, seed_periods):
    """One of them, starting with Jan 30's paycheck, by the line that names it."""
    said, since = request.param, _jan(30)
    if said.startswith("Rent"):
        item = recurring_item(seed_user, "bill", EVERY_PERIOD, _jan(2), "100.00")
        if said.endswith("amount"):
            state_template_price(item, Decimal("120.00"), effective_on=since)
        else:
            on_another_account(seed_user, item, since=since)
    elif said.startswith("Gas"):
        gas_turned_bill(seed_user, seed_periods[1:3], seed_periods[2])
    else:
        profile, _pay = job_and_its_paycheck(seed_user)
        if said.endswith("stub"):
            add_test_pay_stub(profile, since, "4000.00", {
                WithholdingKindEnum.FEDERAL_INCOME: "400.00",
                WithholdingKindEnum.STATE_INCOME: "160.00",
                WithholdingKindEnum.SOCIAL_SECURITY: "248.00",
                WithholdingKindEnum.MEDICARE: "58.00",
            })
        else:
            pay_list_service.record_entry(
                profile, BalanceContext.build(profile.user_id), Decimal("4200.00"),
                since, _feb(2),
            )
    db.session.commit()
    return said


def test_what_starts_with_it_is_named(starts, seed_periods, ask):
    """Under the new day, with whatever else moves: each is no row of the plan."""
    lines = _lists(ask(seed_periods[2], _jan(29)))["Moves to Thu, Jan 29"]

    assert [line for line in lines if line not in ("Gas", "Rent")] == [starts]


class TestADayThatCannotBePicked:
    """The window says why, and nothing is stored."""

    def test_one_that_is_nearer_another_paycheck(self, seed_periods, ask, save):
        """Feb 6 is as near to Feb 13 as to Jan 30: the box offers up to Feb 5."""
        was = _paydays(seed_periods[2])

        for answer in (ask(seed_periods[2], _feb(6)), save(seed_periods[2], _feb(6))):
            said = _refusal(answer)
            assert "Feb 5" in said and "Feb 13" in said
        assert _paydays(seed_periods[2]) == was

    @pytest.mark.parametrize("typed", ["", "soon", "2026-02-30", "3026-01-29"])
    def test_none_picked(self, seed_periods, ask, save, typed):
        """An empty box, and a day no calendar of this app has, wait for one."""
        was = _paydays(seed_periods[2])
        asked, saved = ask(seed_periods[2], typed), save(seed_periods[2], typed)

        assert (asked.status_code, saved.status_code) == (200, 422)
        assert saved.headers["Shekel-Designed-Fragment"] == "1"
        for answer in (asked, saved):
            assert (_notes(answer), _can_save(answer)) == ([_NO_DAY], False)
        assert _paydays(seed_periods[2]) == was

    def test_one_the_schedules_own_pass_refuses(self, monkeypatch, seed_periods, ask, save):
        """Refused once the payday has moved, it is put back before the window is answered."""
        was = _paydays(seed_periods[2])

        def _refused(_user_id):
            """The pass, refusing what it would write."""
            raise ValidationError("Rent cannot be moved.")

        monkeypatch.setattr(pay_periods, "rows_brought_into_line", _refused)
        monkeypatch.setattr(pay_periods, "bring_rows_into_line", _refused)

        for door in (ask, save):
            assert _refusal(door(seed_periods[2], _jan(29))) == "Rent cannot be moved."
            assert _paydays(seed_periods[2]) == was

    def test_the_day_it_has(self, seed_periods, ask):
        """Nothing to save."""
        answer = ask(seed_periods[2], _jan(30))

        assert (answer.status_code, _notes(answer), _can_save(answer)) == (
            200, [_SAME_DAY], False,
        )


def test_saved_there_and_back(auth_client, seed_periods, save):
    """Jan 30's paycheck put on Jan 29 and back: the page is read again and says so."""
    was = _paydays(seed_periods[2])

    for day, said in (
        (_jan(29), "The Jan 30 paycheck is now Thu, Jan 29."),
        (_jan(30), "The paycheck is back on Jan 30."),
    ):
        with LogCapture("app.services.pay_period_admin") as captured:
            answer = save(seed_periods[2], day)
        assert (answer.status_code, answer.text) == (204, "")
        assert answer.headers["HX-Trigger"] == "gridRefresh"
        assert captured.find(EVT_PAYDAY_MOVED).now == day.isoformat()
        assert _paydays(seed_periods[2]) == {**was, seed_periods[2].id: day}
        assert said in auth_client.get("/grid").text


class TestWhereItOpensFrom:
    """A paycheck's date on the Budget page, and "Change day" in Settings (ruling#7814)."""

    @staticmethod
    def _openers(html):
        """``[(what it says, the window it opens)]`` of every button that opens one."""
        return [
            (element.text(), element.attributes["data-payday-window"])
            for element in _elements(parsed(html))
            if "data-payday-window" in element.attributes
        ]

    def test_every_paycheck_on_the_budget_page(self, auth_client, seed_periods):
        """Each column's date, on a computer; a phone's page has no way to it (ruling#7892)."""
        openers = self._openers(auth_client.get("/grid?periods=3").text)

        assert openers == [
            ("1/30", _address(seed_periods[2])),
            ("2/13", _address(seed_periods[3])),
            ("2/27", _address(seed_periods[4])),
        ]

    def test_every_paycheck_in_settings(self, auth_client, seed_periods, save):
        """A line each, and beside the one that was moved its usual day."""
        save(seed_periods[2], _jan(29))

        page = auth_client.get("/settings?section=pay-periods").text

        assert self._openers(page) == [
            ("Change day", _address(period)) for period in seed_periods
        ]
        lines = [
            element.text() for element in _elements(parsed(page))
            if element.tag == "tr" and "Change day" in element.text()
        ]
        assert [line for line in lines if "usually" in line] == [
            line for line in lines if "01/29 - 02/12 usually 01/30" in line
        ]
        assert len([line for line in lines if "usually" in line]) == 1
        # The window is drawn in the page's own container.
        _by_id(page, "txn-popover")
