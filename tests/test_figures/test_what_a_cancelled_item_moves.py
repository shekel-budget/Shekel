"""What step#6583's module says a cancelled item moves, on a grid of two paychecks.

Apart from ``test_what_a_step_says_it_moves.py``, whose steps' modules it is one of, for that
file's length.
"""

import json
from decimal import Decimal

import pytest

from app import ref_cache
from app.enums import StatusEnum
from app.services import transfer_service
from tests._cards import add_savings
from tests._test_helpers import (
    add_txn,
    create_transfer,
    generate_row_of,
    make_expense_template,
)
from tests.test_figures._expecting import MODULES, amounts, expect
from tools.ci.exit_status import NOTHING_MEASURED

_DRAWN = MODULES / "a_cancelled_item_is_drawn.py"


def _cancelled(db, seed_user, period, name, amount, **more):
    """Add a one-off called *name*, planned at *amount* in *period* and cancelled."""
    return add_txn(
        db.session, seed_user, period, name, Decimal(amount),
        status_enum=StatusEnum.CANCELLED, **more,
    )


@pytest.fixture(name="grid")
def _grid(db, seed_user, seed_periods_today):
    """A grid of two paychecks, this one and the next, by the name of each item on it.

    Every item but Food, a repeating Rent and one Gas is cancelled.  Another Rent, no part of the
    repeating one, is a row of its own; the two Gases share a cell; Dues is in the first paycheck
    of the ten, which only the whole schedule draws.
    """
    first, now, later = (seed_periods_today[at] for at in (0, 4, 5))
    settings = seed_user["settings"]
    settings.default_grid_account_id = seed_user["account"].id
    settings.grid_default_periods = 2
    savings = add_savings(seed_user, observed_on=first.start_date)
    items = {
        "bonus": _cancelled(
            db, seed_user, now, "Bonus", "200.00", is_income=True, category_key="Salary"),
        "one rent": _cancelled(db, seed_user, now, "Rent", "90.00", category_key="Rent"),
        "no gas": _cancelled(db, seed_user, later, "Gas", "25.00", category_key="Car Payment"),
        "dues": _cancelled(db, seed_user, first, "Dues ", "12.50"),
        "gas": add_txn(
            db.session, seed_user, later, "Gas", Decimal("30.00"), category_key="Car Payment"),
        "food": add_txn(
            db.session, seed_user, now, "Food", Decimal("100.00"), category_key="Groceries"),
        "rent": generate_row_of(
            make_expense_template(db.session, seed_user, amount="250.00", name="Rent"), now),
        "transfer": create_transfer(
            seed_user, seed_user["account"], savings, later, Decimal("75.00"),
            due_date=later.start_date),
    }
    items["one rent"].notes = "Paid $5.00 late"
    transfer_service.update_transfer(
        items["transfer"].id, seed_user["user"].id,
        status_id=ref_cache.status_id(StatusEnum.CANCELLED),
    )
    db.session.commit()
    return items


def _on_the_grid(account, period, plan, says, shows, filed):  # pylint: disable=too-many-arguments,too-many-positional-arguments
    """The three figures of one cell.

    Pylint: ``too-many-arguments`` (6/5), ``too-many-positional-arguments`` (6/5) -- where the
    cell is and what it says.
    """
    cell = f"cell/{account}/{period.start_date}/{plan}"
    return {f"{cell}/says": says, f"{cell}/shows": shows, f"{cell}/filed": filed}


def _that_stay(seed_user, periods, grid):
    """What the reading of *grid* says that no cancelled item moves: the cells drawn before, the
    plans, the totals, and what a step that touches none of it must leave alone."""
    checking, savings = seed_user["account"].id, grid["transfer"].to_account_id
    now, later = periods[4], periods[5]
    plan = {name: f"row-{item.id}" for name, item in grid.items()}
    transfer = f"plan/transfer-{grid['transfer'].id}"
    return {
        **_on_the_grid(checking, later, plan["gas"], "Gas: $30.00 -- Projected", "$30",
                       "Auto: Car Payment / Gas"),
        **_on_the_grid(checking, now, plan["food"],
                       "Food: $40.00 / $100.00 -- $60.00 remaining -- 1 entry", "$40 / $100",
                       "Family: Groceries / Food"),
        **_on_the_grid(checking, now, plan["rent"], "Rent: $250.00 -- Projected", "$250",
                       "Home: Rent / Rent"),
        **{f"plan/{plan[name]}/budgeted": amount for name, amount in (
            ("bonus", "200.00"), ("one rent", "90.00"), ("no gas", "35.00"), ("dues", "12.50"))},
        f"plan/{plan['no gas']}/carried-from-row-1": "10.00",
        f"{transfer}-on-{checking}/budgeted": "75.00",
        f"{transfer}-on-{savings}/budgeted": "75.00",
        # Asked for alone it draws six paychecks, however many the owner has chosen for the grid.
        "page/grid/subtotal-rows": amounts(
            *["0.00"] * 6, "350.00", "30.00", *["0.00"] * 4, "-350.00", "-30.00", *["0.00"] * 4),
        f"page/grid/subtotal-rows/on-{checking}": amounts(
            *["0.00"] * 10, *["0.00"] * 4, "350.00", "30.00", *["0.00"] * 4,
            *["0.00"] * 4, "-350.00", "-30.00", *["0.00"] * 4),
        f"page/grid/subtotal-rows/on-{savings}": amounts(*["0.00"] * 30),
        f"page/transactions/{plan['one rent']}/quick-edit": "90.00, 90.00",
        "balance/1/x": "610.00",
    }


#: What the table says of Gas, Food and the repeating Rent, each label's amounts, its hover's and
#: those drawn; Food's bar is 40.00 full.
_GAS, _RENT = "30.00, 30.00, 30.00", "250.00, 250.00, 250.00"
_FOOD = "40.00, 100.00, 60.00, 40.00, 100.00, 60.00, 40.00, 100.00, 40.00"
#: What the phone's list says of Food, a purchase of 40.00 and the 60.00 left after its own.
_FOOD_LISTED = "40.00, 100.00, 60.00, 40.00, 100.00, 40.00, 60.00"
#: What the table of the whole schedule on Checking ends with: ten totals of the expenses, ten of
#: the net, and the ten balances.
_WHOLE_TOTALS = ", ".join([
    *["0.00"] * 4, "350.00", "30.00", *["0.00"] * 4,
    *["0.00"] * 4, "-350.00", "-30.00", *["0.00"] * 4,
    *["1000.00"] * 4, "650.00", *["620.00"] * 5,
])
_TEN_ZEROS = ", ".join(["0.00"] * 10)
#: The page of the whole schedule on Checking before: the first paycheck, the phone's, is empty.
_WHOLE_BEFORE = ", ".join([
    "1000.00", _TEN_ZEROS, _GAS, _FOOD, _RENT, _WHOLE_TOTALS, "0.00", "0.00", "0.00", "1000.00"])
#: The page as it opens before, on this paycheck and the next.
_OPENS_BEFORE = ", ".join([
    "1000.00, 0.00, 0.00", _GAS, _FOOD, _RENT, "350.00, 30.00, -350.00, -30.00, 650.00, 620.00",
    "0.00, 350.00", _FOOD_LISTED, "250.00, 250.00, -350.00, 650.00, 30.00, 30.00"])


def _becomes(db, tmp_path, kept, pages):
    """Ask step#6583's module what the *kept* figures and *pages* become."""
    done, written = expect(db, tmp_path, _DRAWN.read_text(encoding="utf-8"), {**kept, **pages})
    assert done.returncode == 0, done.stderr
    said = json.loads(written.read_text(encoding="utf-8"))
    assert {name: said.pop(name) for name in kept} == kept
    return said


def test_a_cancelled_item_gets_a_cell_and_its_place_on_the_page(
    db, seed_user, seed_periods_today, tmp_path, grid,
):
    """The page as it opens, on this paycheck and the next, and the cells of the whole schedule.

    **The table**, by category, then name.  Bonus is the one row of the income, before its
    totals.  In Auto the 30.00 Gas that counts comes before the cancelled one, planned at 25.00
    with 10.00 carried in, so 35.00.  The cancelled Rent, whose note says 5.00, was made before
    the repeating one, so its row is above.  The transfer, in no category, is last.

    **The phone** lists this paycheck: Bonus after the income's total, then Food with its
    purchase, and the 90.00 Rent, whose label leaves out the note, before the 250.00.

    Dues is in the first paycheck, so it has a cell and is not on this page.  Its name was typed
    with a space after it, which its row's label does not show.
    """
    checking = seed_user["account"].id
    first, now, later = (seed_periods_today[at] for at in (0, 4, 5))

    said = _becomes(db, tmp_path, _that_stay(seed_user, seed_periods_today, grid), {
        "page/grid": _OPENS_BEFORE, f"page/grid/on-{checking}": _WHOLE_BEFORE,
    })

    assert said["page/grid"] == amounts(
        "1000.00", "200.00, 200.00", "0.00, 0.00", _GAS, "35.00, 35.00", _FOOD,
        "90.00, 5.00, 90.00, 5.00", _RENT, "75.00, 75.00",
        "350.00, 30.00, -350.00, -30.00, 650.00, 620.00", "0.00", "200.00",
        "350.00", _FOOD_LISTED, "90.00", "250.00, 250.00", "-350.00, 650.00", "30.00, 30.00")
    assert {name: words for name, words in said.items() if name.startswith("cell/")} == {
        **_on_the_grid(checking, now, f"row-{grid['bonus'].id}", "Bonus: $200.00 -- Cancelled",
                       "Cancelled", "Income: Salary / Bonus"),
        **_on_the_grid(checking, now, f"row-{grid['one rent'].id}",
                       "Rent: $90.00 -- Cancelled -- Paid $5.00 late", "Cancelled",
                       "Home: Rent / Rent"),
        **_on_the_grid(checking, later, f"row-{grid['no gas'].id}", "Gas: $35.00 -- Cancelled",
                       "Cancelled", "Auto: Car Payment / Gas"),
        **_on_the_grid(checking, first, f"row-{grid['dues'].id}", "Dues : $12.50 -- Cancelled",
                       "Cancelled", "Uncategorized:  / Dues"),
        **_on_the_grid(checking, later, f"transfer-{grid['transfer'].id}-on-{checking}",
                       "Transfer to Savings: $75.00 -- Cancelled", "Cancelled",
                       "Uncategorized:  / Savings"),
    }


def test_a_cancelled_item_is_on_the_whole_schedule_of_each_account(
    db, seed_user, seed_periods_today, tmp_path, grid,
):
    """Checking draws Dues too, above the transfer in the table and alone in the phone's list.

    Savings draws the transfer as income, "from" Checking, in the table alone: the phone lists the
    first paycheck.
    """
    checking, savings = seed_user["account"].id, grid["transfer"].to_account_id
    zeros = amounts(_TEN_ZEROS, _TEN_ZEROS, _TEN_ZEROS, *["500.00"] * 10)
    ends = "0.00, 0.00, 0.00, 500.00"

    said = _becomes(db, tmp_path, _that_stay(seed_user, seed_periods_today, grid), {
        "page/grid": _OPENS_BEFORE, f"page/grid/on-{checking}": _WHOLE_BEFORE,
        f"page/grid/on-{savings}": amounts("500.00", zeros, ends),
    })

    assert said[f"page/grid/on-{checking}"] == amounts(
        "1000.00", "200.00, 200.00", _TEN_ZEROS, _GAS, "35.00, 35.00", _FOOD,
        "90.00, 5.00, 90.00, 5.00", _RENT, "12.50, 12.50", "75.00, 75.00", _WHOLE_TOTALS,
        "0.00", "0.00", "12.50", "0.00", "1000.00")
    assert said[f"page/grid/on-{savings}"] == amounts("500.00", "75.00, 75.00", zeros, ends)
    cell = f"cell/{savings}/{seed_periods_today[5].start_date}/transfer-{grid['transfer'].id}"
    assert {name: words for name, words in said.items() if name.startswith(cell)} == {
        f"{cell}-on-{savings}/says": "Transfer from Checking: $75.00 -- Cancelled",
        f"{cell}-on-{savings}/shows": "Cancelled",
        f"{cell}-on-{savings}/filed": "Uncategorized:  / Checking",
    }


def test_a_cancelled_items_own_pages_say_its_plan_once(
    db, seed_user, seed_periods_today, tmp_path, grid,
):
    """Its cell asked for alone draws no amount; its card has no box and no amount in a question.

    The Rent's note says 5.00.  The Gas was 25.00, with 10.00 carried in and 35.00 in the
    question.
    """
    own = {name: f"page/transactions/row-{item.id}" for name, item in grid.items()}
    card = f"page/transfers/transfer-{grid['transfer'].id}/full-edit"

    said = _becomes(db, tmp_path, _that_stay(seed_user, seed_periods_today, grid), {
        "page/grid": _OPENS_BEFORE,
        f"page/grid/on-{seed_user['account'].id}": _WHOLE_BEFORE,
        f"{own['bonus']}/cell": "200.00, 200.00, 200.00",
        f"{own['no gas']}/cell": "35.00, 35.00, 35.00",
        f"{own['dues']}/cell": "12.50, 12.50, 12.50",
        f"{own['one rent']}/cell": "90.00, 5.00, 90.00, 5.00, 90.00",
        f"{own['one rent']}/full-edit": "90.00, 90.00, 5.00, 90.00",
        f"{own['no gas']}/full-edit": "25.00, 10.00, 25.00, 35.00",
        f"{own['bonus']}/full-edit": "200.00, 200.00, 200.00",
        f"{own['dues']}/full-edit": "12.50, 12.50, 12.50",
        card: "75.00, 75.00",
    })

    assert {name: words for name, words in said.items() if name.startswith("page/trans")} == {
        f"{own['bonus']}/cell": "200.00, 200.00", f"{own['bonus']}/full-edit": "200.00",
        f"{own['one rent']}/cell": "90.00, 5.00, 90.00, 5.00",
        f"{own['one rent']}/full-edit": "90.00, 5.00",
        f"{own['no gas']}/cell": "35.00, 35.00", f"{own['no gas']}/full-edit": "25.00, 10.00",
        f"{own['dues']}/cell": "12.50, 12.50", f"{own['dues']}/full-edit": "12.50",
        card: "75.00",
    }


def test_a_grid_that_does_not_say_what_its_cells_do_ends_the_run(
    db, seed_user, seed_periods_today, tmp_path, grid,
):
    """The page says 31.00 where the cell of Gas says 30.00: it says so, and writes nothing."""
    done, written = expect(db, tmp_path, _DRAWN.read_text(encoding="utf-8"), {
        **_that_stay(seed_user, seed_periods_today, grid),
        f"page/grid/on-{seed_user['account'].id}": amounts(
            "1000.00", *["0.00"] * 10, "31.00, 31.00, 31.00"),
    })
    assert done.returncode == NOTHING_MEASURED, done.stderr
    assert "the page does not say [Decimal('30.00'), Decimal('30.00'), Decimal('30')]" in (
        done.stderr)
    assert not written.exists()
