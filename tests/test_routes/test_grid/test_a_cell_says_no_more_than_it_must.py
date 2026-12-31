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

from tests._events import paid
from tests._test_helpers import current_pay_period, one_off_row_of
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


def _cells(client):
    """Return the Lamp row's cells over three paychecks, the first of them this one."""
    page = parsed(client.get("/grid?periods=3").get_data(as_text=True))
    (row,) = [
        row
        for table in page.inside("grid-table") for section in table.children
        for row in section.children if any(row.inside("cell")) and row.children[0].text() == "Lamp"
    ]
    return list(row.inside("cell"))


@pytest.mark.usefixtures("seed_periods_today")
class TestAnEmptyCell:
    """A paycheck the row has nothing in."""

    def test_it_is_blank_and_adds_there(self, auth_client, seed_user):
        """No words, and one press area, which opens the small box for its own paycheck."""
        _placed(seed_user, "20.00")
        db.session.commit()

        filled, *empty = _cells(auth_client)

        assert not list(filled.inside("txn-empty-cell"))
        assert len(empty) == 2
        opened = []
        for cell in empty:
            (press,) = cell.children
            assert cell.text() == ""
            assert press.classes == {"txn-empty-cell"}
            assert press.attributes["aria-label"] == "Add transaction for Rent"
            opened.append(auth_client.get(press.attributes["hx-get"]))
        assert [box.status_code for box in opened] == [200, 200]
        assert opened[0].text != opened[1].text

    def test_escape_draws_it_blank_again(self, auth_client, seed_user):
        """What the small box is put back to is the cell the page drew."""
        _placed(seed_user, "20.00")
        db.session.commit()
        (press,) = _cells(auth_client)[1].children

        address = press.attributes["hx-get"].replace("/new/quick?", "/empty-cell?")
        (again,) = parsed(auth_client.get(address).get_data(as_text=True)).children

        assert again == press

    def test_a_row_with_no_category_adds_nothing(self, auth_client, seed_user):
        """Its empty cells hold nothing: no words, and nothing that takes a press."""
        _placed(seed_user, "20.00", category=None)
        db.session.commit()

        filled, *empty = _cells(auth_client)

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
