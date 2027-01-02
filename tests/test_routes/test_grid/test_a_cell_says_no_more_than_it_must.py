"""Grid route tests: an empty cell is blank, and a plan is struck out where it reads differently.

step#7761, ruling#7757.  The grid drew a dash in each empty cell, hundreds of them, and struck a
plan out beside what was paid wherever the two parted by a cent: "$5 $5" for $5.20 paid on a plan
of $5.00, and "$0 $45" where nothing had been planned.
"""

from decimal import Decimal

import pytest

from app import ref_cache
from app.enums import TxnTypeEnum
from app.extensions import db

from tests._cards import add_savings
from tests._events import paid
from tests._salary_profiles import job_and_its_paycheck
from tests._test_helpers import (
    create_transfer,
    current_pay_period,
    generate_row_of,
    one_off_row_of,
)
from tests._unplanned import set_aside
from tests.figures.page import parsed


def _placed(seed_user, amount, category="Rent"):
    """Place and return an expense of *amount*, named "Lamp", in this paycheck."""
    current = current_pay_period(seed_user["user"].id)
    return one_off_row_of(
        current,
        name="Lamp",
        amount=Decimal(amount),
        user_id=current.user_id,
        account_id=seed_user["account"].id,
        scenario_id=seed_user["scenario"].id,
        transaction_type_id=ref_cache.txn_type_id(TxnTypeEnum.EXPENSE),
        category_id=seed_user["categories"][category].id if category else None,
    )


def _a_transfer(seed_user, now):
    """Plan $25.00 to savings in *now* alone; what the grid calls its row."""
    create_transfer(
        seed_user, seed_user["account"], add_savings(seed_user), now, Decimal("25.00"),
    )
    db.session.commit()
    return "Savings"


def _a_paycheck(seed_user, now):
    """Pay the owner's job in *now* alone; what the grid calls its row."""
    _job, paycheck = job_and_its_paycheck(seed_user)
    generate_row_of(paycheck, now)
    db.session.commit()
    return paycheck.name


def _unplanned(seed_user, now):
    """Set money aside for one-time expenses in *now* alone; what the grid calls its row."""
    item, _rows = set_aside(seed_user, now)
    return item.name


def _cells(client, called="Lamp"):
    """Return the cells of the row *called* that over three paychecks, this one's first."""
    page = parsed(client.get("/grid?periods=3").get_data(as_text=True))
    (row,) = [
        row
        for table in page.inside("grid-table") for section in table.children
        for row in section.children if any(row.inside("cell")) and row.children[0].text() == called
    ]
    return list(row.inside("cell"))


@pytest.mark.usefixtures("seed_periods_today")
class TestAnEmptyCell:
    """A paycheck the row has nothing in."""

    @pytest.mark.parametrize("category", ["Rent", None])
    def test_it_is_blank_and_adds_there(self, auth_client, seed_user, category):
        """No words, and one press area, which opens the small box for its own paycheck.

        A row with no category takes one as any other does: what is added is in the row
        (step#6532).
        """
        _placed(seed_user, "20.00", category=category)
        db.session.commit()

        filled, *empty = _cells(auth_client)

        assert not list(filled.inside("txn-empty-cell"))
        assert len(empty) == 2
        opened = []
        for cell in empty:
            (press,) = cell.children
            assert cell.text() == ""
            assert press.classes == {"txn-empty-cell"}
            assert press.attributes["aria-label"] == "Add to Lamp"
            opened.append(auth_client.get(press.attributes["hx-get"]))
        assert [box.status_code for box in opened] == [200, 200]
        assert 'aria-label="Amount to add to Lamp"' in opened[0].text
        assert opened[0].text != opened[1].text

    def test_escape_draws_it_blank_again(self, auth_client, seed_user):
        """What the small box is put back to is the cell the page drew."""
        _placed(seed_user, "20.00")
        db.session.commit()
        (press,) = _cells(auth_client)[1].children

        address = press.attributes["hx-get"].replace("/new/quick?", "/empty-cell?")
        (again,) = parsed(auth_client.get(address).get_data(as_text=True)).children

        assert again == press

    @pytest.mark.parametrize("row", ["a transfer's", "a paycheck's", "Unplanned's"])
    def test_one_of_a_row_shekel_runs_does_nothing(self, auth_client, seed_user, row):
        """No words, and nothing that takes a press: nothing can be added there by hand."""
        now = current_pay_period(seed_user["user"].id)
        called = {
            "a transfer's": _a_transfer, "a paycheck's": _a_paycheck, "Unplanned's": _unplanned,
        }[row](seed_user, now)

        filled, *empty = _cells(auth_client, called)

        assert filled.children
        assert [(cell.text(), cell.children) for cell in empty] == [("", []), ("", [])]


@pytest.mark.usefixtures("seed_periods_today")
class TestAPlanStruckOut:
    """What was paid, and the plan beside it where a reader sees another figure."""

    @pytest.mark.parametrize("figures, struck, words", [
        (("5.00", "5.20"), [], ("$5 ✓", "$5.20 (est: $5.00) -- Paid")),
        (("5.00", "5.60"), ["$5"], ("$5 $6 ✓", "$5.60 (est: $5.00) -- Paid")),
        (("0.00", "45.00"), [], ("$45 ✓", "$45.00 (est: $0.00) -- Paid")),
        (("0.30", "45.00"), [], ("$45 ✓", "$45.00 (est: $0.30) -- Paid")),
        (("45.00", "0.30"), ["$45"], ("$45 $0 ✓", "$0.30 (est: $45.00) -- Paid")),
        (("45.00", "45.00"), [], ("$45 ✓", "$45.00 -- Paid")),
    ])
    def test_paid(self, auth_client, seed_user, figures, struck, words):
        """The cell in whole dollars, and its title to the cent."""
        plan, moved = figures
        bill = _placed(seed_user, plan)
        paid(bill, on=current_pay_period(seed_user["user"].id).start_date, amount=Decimal(moved))
        db.session.commit()

        cell = _cells(auth_client)[0]

        (opener,) = cell.inside("txn-open")
        assert (cell.text(), opener.attributes["title"]) == words
        assert [each.text() for each in cell.inside("text-decoration-line-through")] == struck

    def test_not_paid_yet_it_is_the_plan_alone(self, auth_client, seed_user):
        """$5.20 planned: "$5", with the tick that pays it."""
        _placed(seed_user, "5.20")
        db.session.commit()

        assert _cells(auth_client)[0].text() == "$5 ✓"
