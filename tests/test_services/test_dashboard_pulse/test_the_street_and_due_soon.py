"""The street: one box for each day of the current period, with the bills in it, and the
period's due-soon rows it is drawn from.
"""

from datetime import date, timedelta
from decimal import Decimal

import pytest

from app.extensions import db
from app.services import dashboard_service
from tests._cards import add_card
from tests._carried_envelopes import spend_on_payday
from tests._empty import EMPTY_DICT
from tests._recurring_items import monthly_item
from tests._test_helpers import (
    add_txn,
    dashboard_section,
    generate_row_of,
    last_covered_day,
    make_expense_template,
)
from tests._unplanned import bought_once, set_aside

from ._helpers import _CURRENT_IDX, _undated_transfer_out


# ── Street: a box a day, and which bills are in each ────────────────


def _boxes(seed_user):
    """The street's boxes, as the page is given them."""
    result = dashboard_service.compute_pulse_section(dashboard_section(seed_user["user"].id))
    return result["street"]


def _held(boxes):
    """``{day: [[name, ...] for each due date]}`` of the boxes that hold a bill."""
    return {
        box["day"]: [[bill["name"] for bill in bills] for bills in box["due"]]
        for box in boxes if box["due"]
    }


class TestTheStreet:
    """One box a day, each bill in the box of the day it comes out (ruling#7060, ruling#7744).

    The current period is ``seed_periods[5]``: Mar 13 to Mar 26, 2026, 14 days, and the
    day the tests are held at is Mar 20.
    """

    def test_a_box_for_every_day_and_today_is_one_of_them(self, seed_user, seed_periods):
        """Fourteen days, Mar 13 to Mar 26 in order, with nothing in them; Mar 20 is today."""
        period = seed_periods[_CURRENT_IDX]
        boxes = _boxes(seed_user)

        assert [box["day"] for box in boxes] == [
            date(2026, 3, 13) + timedelta(days=n) for n in range(14)
        ]
        assert boxes[0]["day"] == period.start_date
        assert boxes[-1]["day"] == last_covered_day(period)
        assert [box["day"] for box in boxes if box["is_today"]] == [date(2026, 3, 20)]
        assert _held(boxes) == EMPTY_DICT

    def test_each_bill_is_in_the_box_of_the_day_it_comes_out(self, seed_user, seed_periods):
        """The first day and the last, each in its own box; one due Sunday, Mar 22 in Monday's."""
        for name, day in (
            ("On the last", 26), ("Between", 22), ("On the first", 13),
        ):
            add_txn(
                db.session, seed_user, seed_periods[_CURRENT_IDX], name, "10.00",
                due_date=date(2026, 3, day),
            )
        db.session.commit()

        assert _held(_boxes(seed_user)) == {
            date(2026, 3, 13): [["On the first"]],
            date(2026, 3, 23): [["Between"]],
            date(2026, 3, 26): [["On the last"]],
        }

    @pytest.mark.usefixtures("seed_periods")
    @pytest.mark.parametrize("before, comes_out", [
        (True, date(2026, 3, 20)), (False, date(2026, 3, 23)),
    ])
    @pytest.mark.parametrize("kind, name", [
        ("bill", "Streaming"), ("transfer", "Transfer to Savings"),
    ])
    def test_one_due_on_a_sunday_is_on_the_day_it_comes_out(
        self, seed_user, kind, name, before, comes_out,
    ):
        """Due Sunday, Mar 22: in Friday the 20th's box or Monday the 23rd's, and due the 22nd."""
        monthly_item(seed_user, kind, date(2026, 3, 22)).business_day_before = before
        db.session.commit()

        boxes = _boxes(seed_user)

        assert _held(boxes) == {comes_out: [[name]]}
        assert [
            bill["due_date"] for box in boxes for bills in box["due"] for bill in bills
        ] == [date(2026, 3, 22)]

    def test_every_bill_of_a_day_is_in_its_box(self, seed_user, seed_periods):
        """Seven bills due the payday: all seven, by name, and none folded into a count.

        The most his plan puts on one day.  Three were drawn, and "+4 more".
        """
        names = [f"{letter} bill" for letter in "GFEDCBA"]
        for name in names:
            add_txn(
                db.session, seed_user, seed_periods[_CURRENT_IDX], name, "10.00",
                due_date=date(2026, 3, 13),
            )
        db.session.commit()

        assert _held(_boxes(seed_user)) == {date(2026, 3, 13): [sorted(names)]}

    def test_a_bill_dated_outside_the_period_is_in_its_first_or_last_box(
        self, seed_user, seed_periods,
    ):
        """A late bill due Mar 2 beside one due Mar 13; one due Apr 1 in Mar 26's box.

        Each due date is a group of its own, so the late bill's date is said of it alone.
        """
        for name, due in (
            ("Payday", date(2026, 3, 13)), ("Late", date(2026, 3, 2)),
            ("Early", date(2026, 4, 1)),
        ):
            add_txn(
                db.session, seed_user, seed_periods[_CURRENT_IDX], name, "10.00", due_date=due,
            )
        db.session.commit()

        assert _held(_boxes(seed_user)) == {
            date(2026, 3, 13): [["Late"], ["Payday"]],
            date(2026, 3, 26): [["Early"]],
        }

    def test_the_bills_he_pays_stand_apart_from_the_others_of_their_day(
        self, seed_user, seed_periods,
    ):
        """All seven on the payday, a week ago: his three late, his one with no day, the rest.

        The cleaner repeats every paycheck, so it is due its payday; nobody gave the jar a day,
        so it waits to be paid and is never late (step#7066).  "Aunt", "Lunch" and "Zoo" are
        left alone.
        """
        period = seed_periods[_CURRENT_IDX]
        rows = {
            name: add_txn(
                db.session, seed_user, period, name, "10.00", due_date=date(2026, 3, 13),
            )
            for name in ("Zoo", "Water", "Lunch", "Aunt", "Phone")
        }
        rows["Jar"] = add_txn(db.session, seed_user, period, "Jar", "10.00")
        rows["Cleaner"] = generate_row_of(
            make_expense_template(db.session, seed_user, name="Cleaner"), period,
        )
        for name in ("Water", "Phone", "Jar", "Cleaner"):
            rows[name].template.paid_by_hand = True
        db.session.commit()

        assert _held(_boxes(seed_user)) == {
            date(2026, 3, 13): [
                ["Cleaner", "Phone", "Water"], ["Jar"], ["Aunt", "Lunch", "Zoo"],
            ],
        }

    def test_a_transfer_with_no_due_date_is_in_its_paydays_box(self, seed_user, seed_periods):
        """Nobody gave it a day, so it is drawn on Mar 13, its paycheck's first day.

        It was in no box until step#1188, on a transfer of no item, which shows no day
        (Decision of 2027-01-01 on that card).
        """
        add_txn(
            db.session, seed_user, seed_periods[_CURRENT_IDX], "Dated", "10.00",
            due_date=date(2026, 3, 18),
        )
        _undated_transfer_out(
            db.session, seed_user, seed_periods[_CURRENT_IDX], "Undated jar", "10.00",
        )
        db.session.commit()
        result = dashboard_service.compute_pulse_section(
            dashboard_section(seed_user["user"].id),
        )

        assert _held(result["street"]) == {
            date(2026, 3, 13): [["Transfer to Undated jar"]],
            date(2026, 3, 18): [["Dated"]],
        }


# ── Due soon: current-period rows, dated first ──────────────────────


class TestPulseDueSoon:
    """The current period's due-soon rows, which the street is drawn from."""

    def test_due_soon_only_current_period(self, app, seed_user, seed_periods):
        """Only the current period's unpaid rows appear (next period excluded).

        A bill in period 5 (current) and a bill in period 6 (next): only
        the current-period bill is in due_soon.
        """
        with app.app_context():
            add_txn(
                db.session, seed_user, seed_periods[_CURRENT_IDX], "Current bill", "100.00",
                due_date=date(2026, 3, 22),
            )
            add_txn(
                db.session, seed_user, seed_periods[_CURRENT_IDX + 1], "Next bill", "200.00",
                due_date=date(2026, 3, 30),
            )
            db.session.commit()

            result = dashboard_service.compute_pulse_section(
                dashboard_section(seed_user["user"].id),
            )
            names = [b["name"] for b in result["due_soon"]]
            assert names == ["Current bill"]

    def test_a_transfer_nobody_dated_sorts_by_its_payday(self, app, seed_user, seed_periods):
        """A transfer out nobody gave a day, due Mar 13's payday, then a bill due Mar 22.

        It came last, with no day, until step#1188, on a transfer of no item (Decision of
        2027-01-01 on that card).
        """
        with app.app_context():
            add_txn(
                db.session, seed_user, seed_periods[_CURRENT_IDX], "Dated bill", "100.00",
                due_date=date(2026, 3, 22),
            )
            _undated_transfer_out(
                db.session, seed_user, seed_periods[_CURRENT_IDX],
                "Undated jar", "50.00",
            )
            db.session.commit()

            result = dashboard_service.compute_pulse_section(
                dashboard_section(seed_user["user"].id),
            )
            due_soon = result["due_soon"]
            assert [(b["name"], b["due_date"]) for b in due_soon] == [
                ("Transfer to Undated jar", date(2026, 3, 13)),
                ("Dated bill", date(2026, 3, 22)),
            ]

    def test_due_soon_sorted_by_due_date(self, app, seed_user, seed_periods):
        """Dated due-soon rows sort by due_date ascending."""
        with app.app_context():
            add_txn(
                db.session, seed_user, seed_periods[_CURRENT_IDX], "Late", "100.00",
                due_date=date(2026, 3, 25),
            )
            add_txn(
                db.session, seed_user, seed_periods[_CURRENT_IDX], "Early", "100.00",
                due_date=date(2026, 3, 15),
            )
            db.session.commit()

            result = dashboard_service.compute_pulse_section(
                dashboard_section(seed_user["user"].id),
            )
            assert [b["name"] for b in result["due_soon"]] == ["Early", "Late"]


class TestTheMoneySetAsideForOneTimeExpenses:
    """What is left of it, in payday's box with what is due that day (step#6129)."""

    def test_it_is_listed_at_what_is_left(self, seed_user, seed_periods):
        """350 - 20 bought in it - 80 - 10 - 10 = $230.00, among the payday's bills by name.

        It stood after them until step#7066, when they could say "overdue" and it could not.
        The order is on a card.  Nothing listed is paid, so the four add up to the $330.00
        still held back: 10 + 80 + 230 + 10.
        """
        period = seed_periods[_CURRENT_IDX]
        _item, (row,) = set_aside(seed_user, period)
        spend_on_payday(row, "20.00")
        bought_once(seed_user, period, "Order", planned="80.00", account=add_card(seed_user))
        for name in ("Zoo", "Anniversary"):
            add_txn(db.session, seed_user, period, name, "10.00", due_date=date(2026, 3, 13))
        db.session.commit()

        (box,) = [box for box in _boxes(seed_user) if box["due"]]

        assert _held([box]) == {
            date(2026, 3, 13): [["Anniversary", "Order", "Unplanned", "Zoo"]],
        }
        ((_, _, unplanned, _),) = box["due"]
        assert unplanned["amount"] == Decimal("230.00")
        assert unplanned["entry_total"] is None
        assert not unplanned["entry_over_budget"]

    def test_with_nothing_left_it_is_not_listed(self, seed_user, seed_periods):
        """$350.00 of tires, then $25.00 more than was set aside: neither has any to list."""
        period = seed_periods[_CURRENT_IDX]
        _item, (row,) = set_aside(seed_user, period)
        bought_once(seed_user, period, "Tires", "350.00", planned="350.00")

        def listed():
            """What the list calls each thing due."""
            section = dashboard_section(seed_user["user"].id)
            return [bill["name"] for bill in
                    dashboard_service.compute_pulse_section(section)["due_soon"]]

        assert "Unplanned" not in listed()
        spend_on_payday(row, "25.00")
        assert "Unplanned" not in listed()
