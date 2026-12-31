"""What step#7758's module says the one small window moves, on a made-up owner's items.

Each amount a window said before is handed in under what it stood for, and what it says now is
worked by hand.  ``seed_periods_today`` puts today in paycheck 4 of 10.
"""

import json
from decimal import Decimal

import pytest

from app import ref_cache
from app.enums import CardItemKindEnum, StatusEnum, TxnTypeEnum
from app.extensions import db
from app.services import transaction_service
from app.services.status_seam import apply_status_change
from tests._card_items import charged_under
from tests._cards import add_card, add_savings
from tests._carried_envelopes import press_carry_forward, spend_on_payday
from tests._events import bought, event_of, paid, shown
from tests._test_helpers import (
    create_settled_transfer,
    create_transfer,
    generate_row_of,
    make_expense_template,
    one_off_row_of,
)
from tests._unplanned import bought_once, set_aside
from tests.test_figures._expecting import MODULES, amounts, expect

_ONE_WINDOW = MODULES / "a_grid_item_opens_one_window.py"


def _bill(seed_user, period, name, amount):
    """A one-off bill of *amount* on checking in *period*."""
    return one_off_row_of(
        period, name=name, amount=amount, user_id=seed_user["user"].id,
        account_id=seed_user["account"].id, scenario_id=seed_user["scenario"].id,
        transaction_type_id=ref_cache.txn_type_id(TxnTypeEnum.EXPENSE),
    )


def _envelopes(seed_user, name, amount, *periods):
    """A repeating envelope of *amount*, its row in each of *periods*."""
    item = make_expense_template(
        db.session, seed_user, amount=amount, name=name, is_envelope=True,
        category_key="Groceries",
    )
    return [generate_row_of(item, period) for period in periods]


def _row_said(row, plan, listed, *window):
    """What the reading before says of *row*.

    Args:
        row: The row.
        plan: Its plan's figures, by their word.
        listed: What its list of purchases said: each, then what was left.
        window: What its window said, a run of amounts for each thing it said.
    """
    page = f"page/transactions/row-{row.id}"
    return {
        **{f"plan/row-{row.id}/{word}": amount for word, amount in plan.items()},
        f"{page}/entries": listed, f"{page}/full-edit": amounts(*window),
    }


def _transfer_said(transfer, budgeted, counts, *window):
    """The same of a transfer, whose plan is read on both its accounts."""
    name = f"transfer-{transfer.id}"
    return {
        **{
            f"plan/{name}-on-{account}/{word}": amount
            for account in (transfer.from_account_id, transfer.to_account_id)
            for word, amount in (("budgeted", budgeted), ("counts", counts))
        },
        f"page/transfers/{name}/full-edit": amounts(*window),
    }


def _becomes(tmp_path, *said):
    """Ask the module what the figures *said* become.  Every plan's stay as they were."""
    figures = {name: value for each in said for name, value in each.items()}
    done, written = expect(tmp_path, _ONE_WINDOW.read_text(encoding="utf-8"), figures)
    assert done.returncode == 0, done.stderr
    now = json.loads(written.read_text(encoding="utf-8"))
    assert now.keys() == figures.keys()
    assert {name: now[name] for name in now if name.startswith(("plan/", "cell/"))} == {
        name: value for name, value in figures.items() if name.startswith(("plan/", "cell/"))}
    return now


def _window(now, row):
    """What the window of *row* says now."""
    return now[f"page/transactions/row-{row.id}/full-edit"]


def _list(now, row):
    """What the list of purchases of *row* says now."""
    return now[f"page/transactions/row-{row.id}/entries"]


def test_a_paid_bill(seed_user, seed_periods_today, tmp_path):
    """What was paid, the plan where it was another amount, and the Undo's question last.

    Water was planned at 60.00 and 58.25 was paid.  Phone's 45.00 is matched to a bank line, so it
    has no question.  Nothing was paid for Trash, planned at 12.00.  Rent is not paid.
    """
    now = seed_periods_today[4]
    water, phone, trash, rent = (_bill(seed_user, now, name, amount) for name, amount in (
        ("Water", "60.00"), ("Phone", "45.00"), ("Trash", "12.00"), ("Rent", "250.00")))
    paid(water, on=now.start_date, amount=Decimal("58.25"))
    paid(phone, on=now.start_date)
    shown(event_of(phone), Decimal("-45.00"), now.start_date)
    paid(trash, amount=Decimal("0.00"))
    db.session.commit()
    boxes = "250.00, 250.00"

    said = _becomes(
        tmp_path,
        # The question, the box of what was paid, the plan, and what deleting it takes away.
        _row_said(water, {"budgeted": "60.00", "counts": "58.25"}, "1.75",
                  "58.25, 60.00", "58.25", "60.00", "58.25"),
        # The bank's line, the box and the plan: a matched one is not deleted.
        _row_said(phone, {"budgeted": "45.00", "counts": "45.00"}, "0.00",
                  "45.00", "45.00", "45.00"),
        # As Water's, its box empty.
        _row_said(trash, {"budgeted": "12.00", "counts": "0.00"}, "12.00",
                  "0.00, 12.00", "12.00", "0.00"),
        _row_said(rent, {"budgeted": "250.00", "counts": "250.00"}, "250.00", boxes, "250.00"),
    )

    assert _window(said, water) == amounts(
        "58.25", "60.00", "58.25", "60.00", "58.25", "58.25, 60.00")
    assert _window(said, phone) == amounts("45.00", "45.00", "45.00", "45.00")
    # It says it was closed at 0.00, in words of its own.
    assert _window(said, trash) == amounts(
        "0.00", "12.00", "0.00", "12.00", "0.00", "0.00, 12.00")
    assert _window(said, rent) == amounts(boxes, "250.00")
    assert {_list(said, bill) for bill in (water, phone, trash, rent)} == {"no amount"}


def test_a_bill_put_on_a_card_that_was_paid_off_since(seed_user, seed_periods_today, tmp_path):
    """Undone it would leave the card 20.00 in credit: the third amount of the question."""
    now = seed_periods_today[4]
    add_card(seed_user)
    tools = _bill(seed_user, now, "Tools", "30.00")
    transaction_service.mark_as_credit(tools)
    db.session.commit()

    said = _becomes(tmp_path, _row_said(
        tools, {"budgeted": "30.00", "counts": "28.00"}, "2.00",
        "28.00, 30.00, 20.00", "28.00", "20.00", "30.00", "28.00"))

    assert _window(said, tools) == amounts(
        "28.00", "30.00", "28.00", "20.00", "30.00", "28.00", "28.00, 30.00, 20.00")


def test_a_paid_transfer(seed_user, seed_periods_today, tmp_path):
    """75.00 planned and 70.00 moved, all its question names.  One not paid is as it was."""
    now = seed_periods_today[4]
    checking = seed_user["account"]
    savings = add_savings(seed_user, observed_on=seed_periods_today[0].start_date)
    moved = create_settled_transfer(
        seed_user, checking, savings, now, amount=Decimal("75.00"),
        settled_amount=Decimal("70.00"), settled_on=now.start_date,
    )
    planned = create_transfer(seed_user, checking, savings, now, Decimal("15.00"))
    db.session.commit()

    said = _becomes(
        tmp_path,
        _transfer_said(moved, "75.00", "70.00", "70.00", "70.00", "75.00"),
        _transfer_said(planned, "15.00", "15.00", "15.00", "15.00"),
    )

    assert said[f"page/transfers/transfer-{moved.id}/full-edit"] == amounts(
        "70.00", "75.00", "70.00", "75.00", "70.00")
    assert said[f"page/transfers/transfer-{planned.id}/full-edit"] == "15.00, 15.00"


@pytest.fixture(name="food")
def _food(seed_user, seed_periods_today):
    """An envelope of 100.00: 90.00 spent in the first paycheck, and 10.00 carried into this one.

    This one's is worth 110.00, and holds a purchase of 40.00 and a refund of 5.00: 75.00 left.
    """
    first, now = seed_periods_today[0], seed_periods_today[4]
    closed, still_open = _envelopes(seed_user, "Food", "100.00", first, now)
    spend_on_payday(closed, "90.00")
    press_carry_forward(seed_user, first, now)
    for amount in ("40.00", "-5.00"):
        spend_on_payday(still_open, amount)
    return closed, still_open


def _food_said(closed, still_open):
    """What the reading before says of the two."""
    return {
        # 10.00 held back again and 10.00 out of the later paycheck; the plan; and deleting it
        # takes away 90.00 and that 10.00.
        **_row_said(
            closed, {"budgeted": "100.00", "counts": "90.00", "spent": "90.00", "left": "10.00"},
            "90.00, 10.00", "10.00, 10.00", "100.00", "90.00, 10.00"),
        # The amount's box with what was carried in under it, its copy, and deleting it.
        **_row_said(
            still_open, {
                "budgeted": "110.00", "counts": "110.00", "spent": "35.00", "left": "75.00",
                f"carried-from-row-{closed.id}": "10.00",
            }, "40.00, -5.00, 75.00", "100.00", "10.00", "100.00", "110.00"),
    }


def test_an_envelope_with_an_amount_carried_into_it(food, tmp_path):
    """The open one: 75.00 left of 110.00, which closing it gives back; 35 / 110 = 31.82 full.

    The closed one: 90 / 100 = 90.00 full.  The box that adds a purchase shows 0.00.
    """
    closed, still_open = food

    said = _becomes(tmp_path, _food_said(closed, still_open))

    assert _window(said, still_open) == amounts(
        "10.00", "75.00, 110.00", "31.82", "0.00", "35.00", "-5.00, 40.00", "75.00",
        "100.00, 100.00", "10.00", "35.00", "110.00")
    assert _window(said, closed) == amounts(
        "90.00, 10.00", "90.00", "0.00", "90.00", "90.00", "100.00", "90.00, 10.00",
        "10.00, 10.00")
    assert _list(said, still_open) == "35.00, -5.00, 40.00"
    assert _list(said, closed) == "90.00, 90.00"


def test_an_envelope_matched_overspent_paid_whole_or_skipped(
    seed_user, seed_periods_today, tmp_path,
):
    """Gas spent 30.00 of 80.00, matched to one bank line: 37.50 full, and spelled no more.

    Fun is 5.00 over its 20.00, so its bar is full and closing it gives nothing back.  Lunch was
    paid in one amount, 54.00 of its 60.00: 90.00 full, no box, and its Undo asks what a bill's
    does.  Gifts was skipped.
    """
    now = seed_periods_today[4]
    gas, fun, lunch, gifts = (
        _envelopes(seed_user, name, amount, now)[0] for name, amount in (
            ("Gas", "80.00"), ("Fun", "20.00"), ("Lunch", "60.00"), ("Gifts", "15.00")))
    fuel = bought(gas, Decimal("30.00"), now.start_date)
    shown(fuel, Decimal("-30.00"), now.start_date)
    paid(gas)
    spend_on_payday(fun, "25.00")
    paid(lunch, amount=Decimal("54.00"))
    apply_status_change(gifts, ref_cache.status_id(StatusEnum.CANCELLED))
    db.session.commit()

    said = _becomes(
        tmp_path,
        _row_said(gas, {"budgeted": "80.00", "counts": "30.00", "spent": "30.00", "left": "50.00"},
                  "30.00, 50.00", "50.00", "80.00", "-30.00"),
        _row_said(fun, {"budgeted": "20.00", "counts": "20.00", "spent": "25.00", "left": "-5.00"},
                  "25.00, -5.00", "20.00, 20.00", "20.00"),
        _row_said(lunch, {"budgeted": "60.00", "counts": "54.00"}, "6.00",
                  "54.00, 60.00", "54.00", "60.00", "54.00"),
        _row_said(gifts, {"budgeted": "15.00", "counts": "0.00"}, "15.00", "15.00"),
    )

    assert _window(said, gas) == amounts(
        "30.00, 50.00", "37.50", "0.00", "30.00", "30.00", "80.00", "50.00")
    assert _window(said, fun) == amounts(
        "5.00, 20.00", "100.00", "0.00", "25.00", "25.00", "20.00, 20.00", "25.00", "20.00")
    assert _window(said, lunch) == amounts(
        "54.00, 6.00", "90.00", "54.00", "60.00", "54.00", "54.00, 60.00")
    assert _window(said, gifts) == "15.00"
    assert _list(said, gifts) == "no amount"


def test_a_cards_own_lists(seed_user, seed_periods_today, tmp_path):
    """12.00 of interest and 25.00 of cash back, each said above what the window said before.

    A charge is added in the window, whose box shows 0.00.  Cash back is not.
    """
    card, day = add_card(seed_user), seed_periods_today[4].start_date
    interest, cash_back = (
        charged_under(seed_user, seed_periods_today, card, kind, (amount, day, day))
        for kind, amount in (
            (CardItemKindEnum.INTEREST, "12.00"), (CardItemKindEnum.CASH_BACK, "-25.00")))

    said = _becomes(
        tmp_path,
        _row_said(
            interest, {"budgeted": "0.00", "counts": "12.00", "spent": "12.00", "left": "-12.00"},
            "12.00", "0.00", "12.00"),
        _row_said(cash_back, {
            "budgeted": "0.00", "counts": "-25.00", "spent": "-25.00", "left": "25.00",
        }, "-25.00", "0.00", "25.00"),
    )

    assert _window(said, interest) == amounts("0.00", "12.00", "0.00", "12.00")
    assert _window(said, cash_back) == amounts("-25.00", "0.00", "25.00")
    assert (_list(said, interest), _list(said, cash_back)) == ("12.00", "-25.00")


def test_money_set_aside_and_what_comes_out_of_it(seed_user, seed_periods_today, tmp_path):
    """Of 350.00, 290.00 went on Sofa, 50.00 is Desk's and 7.00 was bought straight from it: 3.00.

    Sofa was planned at 300.00 and is paid.  20.00 of Desk is spent, so 30.00 is left of it.
    The paycheck before's was closed with nothing out of it.
    """
    before, now = seed_periods_today[3:5]
    closed, aside = set_aside(seed_user, before, now)[1]
    paid(closed)
    spend_on_payday(aside, "7.00")
    desk = bought_once(seed_user, now, "Desk", "20.00")
    sofa = bought_once(seed_user, now, "Sofa", planned="300.00", is_envelope=False)
    paid(sofa, on=now.start_date, amount=Decimal("290.00"))
    db.session.commit()
    # Each says what coming out of it does, then what being on top of it does; and all again
    # beside the two buttons.
    of_desk, of_sofa = ", ".join(["50.00, 350.00"] * 4), ", ".join(["290.00, 350.00"] * 4)
    went = "3.00, 350.00, 340.00, 7.00, 3.00, 290.00, 50.00"

    said = _becomes(
        tmp_path,
        _row_said(aside, {"budgeted": "350.00", "counts": "350.00", "spent": "7.00",
                          "left": "3.00"}, "7.00, 3.00", went, "350.00, 350.00", "350.00"),
        # All 350.00 is held back again; where it went; and deleting it takes nothing away.
        _row_said(closed, {"budgeted": "350.00", "counts": "0.00", "spent": "0.00",
                           "left": "350.00"}, "350.00",
                  "350.00", "350.00, 0.00, 350.00", "0.00"),
        _row_said(desk, {"budgeted": "50.00", "counts": "50.00", "spent": "20.00",
                         "left": "30.00"}, "20.00, 30.00", "50.00, 50.00", of_desk, "50.00"),
        _row_said(sofa, {"budgeted": "300.00", "counts": "290.00"}, "10.00",
                  "290.00, 300.00", "290.00", of_sofa, "300.00", "290.00"),
    )

    assert _window(said, aside) == amounts(
        went, "0.00", "7.00", "7.00", "350.00, 350.00", "7.00", "350.00")
    assert _window(said, closed) == amounts(
        "350.00, 0.00, 350.00", "0.00", "0.00", "350.00")
    assert _window(said, desk) == amounts(
        "30.00, 50.00", "40.00", "0.00", "20.00", "20.00", of_desk, "30.00", "50.00, 50.00",
        "20.00", "50.00")
    assert _window(said, sofa) == amounts(
        "290.00", "300.00", of_sofa, "290.00", "300.00", "290.00", "290.00, 300.00")


def test_a_phones_rows_no_longer_unfold(seed_user, seed_periods_today, food, tmp_path):
    """The page as it opens is on this paycheck; the whole schedule's phone list is on the first.

    Food's row unfolded to its bar, 31.82 full with 75 left in it, the box that adds a purchase,
    and the list.  The first one's was closed, so it had no bar.  The table above keeps its own.
    """
    closed, still_open = food
    checking = seed_user["account"].id
    seed_user["settings"].default_grid_account_id = checking
    db.session.commit()
    first, now = (seed_periods_today[at].start_date for at in (0, 4))
    table = "35.00, 110.00, 75.00, 35.00, 110.00, 75.00, 35.00, 110.00, 31.82"
    unfolded = "31.82, 75.00, 0.00, 40.00, -5.00, 75.00"

    said = _becomes(tmp_path, _food_said(closed, still_open), {
        f"cell/{checking}/{now}/row-{still_open.id}/shows": "$35 / $110 ✓",
        f"cell/{checking}/{first}/row-{closed.id}/shows": "$100 $90 ✓",
        "page/grid": amounts(
            table, "35.00, 110.00, 75.00, 35.00, 110.00", unfolded, "-110.00, 890.00"),
        f"page/grid/on-{checking}": amounts(
            "90.00, 100.00", table, "90.00, 90.00", "0.00, 90.00, 10.00", "-90.00, 910.00"),
    })

    assert said["page/grid"] == amounts(
        table, "35.00, 110.00, 75.00, 35.00, 110.00", "-110.00, 890.00")
    assert said[f"page/grid/on-{checking}"] == amounts(
        "90.00, 100.00", table, "90.00, 90.00", "-90.00, 910.00")
