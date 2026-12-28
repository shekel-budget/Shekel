"""What step#4602's module says the dashboard's day strip and the Spending report become.

Graded as the runner asks it (:mod:`tests.figures.expect`), on made-up bills of the paycheck today
is in and a made-up reading of the version before.
"""

import json
from datetime import timedelta
from decimal import Decimal

import pytest

from app import ref_cache
from app.enums import StatusEnum
from app.extensions import db
from app.services import transfer_service
from tests._cards import add_card, add_savings
from tests._events import bought
from tests._test_helpers import add_txn, create_transfer
from tests.test_figures._expecting import MODULES, expect
from tools.ci.exit_status import NOTHING_MEASURED

_DRAWS = MODULES / "the_day_strip_draws_every_bill.py"
_JANUARY, _YEAR = "spending/month-2026-01", "spending/year-2026"
_PAGES = ("page/dashboard", "page/dashboard/pulse")


@pytest.fixture(name="figures")
def _figures(seed_user, seed_periods_today):
    """The figures of the plans of a crowded paycheck, as a reading of the version before has them.

    Due on its payday, the day the envelope nobody dated is due: Groceries, 300.00 with 85.00
    spent of it.  Due three days in, by name: Car 50.00, Electric 120.00, Phone 60.00 on the Visa,
    Rent 900.00, 75.00 to Savings and Water 40.00.

    Due that day too and on no strip: an empty envelope, a paid bill, a deposit, a cancelled
    transfer and a bill on a card that was archived.  Nor is what the next paycheck owes.
    """
    now = seed_periods_today[4]
    due = now.start_date + timedelta(days=3)
    visa, store, closed = (add_card(seed_user, name) for name in ("Visa", "Store", "Closed"))
    store.sort_order, visa.sort_order, closed.is_active = 1, 2, False
    savings = add_savings(seed_user, observed_on=seed_periods_today[0].start_date)
    db.session.flush()

    def row(name, amount, *, period=now, due_date=due, **more):
        return add_txn(db.session, seed_user, period, name, amount, due_date=due_date, **more)

    groceries = row("Groceries", "300.00", due_date=None, is_envelope=True)
    bought(groceries, Decimal("85.00"), now.start_date)
    rows = {
        groceries: "300.00", row("Water", "40.00"): "40.00", row("Rent", "900.00"): "900.00",
        row("Phone", "60.00", account=visa): "60.00", row("Electric", "120.00"): "120.00",
        row("Car", "50.00"): "50.00",
        row("Eating out", "0.00", is_envelope=True): "0.00",
        row("Gas", "30.00", status_enum=StatusEnum.DONE): "30.00",
        row("Bonus", "200.00", is_income=True): "200.00",
        row("Dues", "9.00", account=closed): "9.00",
        row("Next", "11.00", period=seed_periods_today[5], due_date=None): "11.00",
    }
    saved, dropped = (
        create_transfer(
            seed_user, seed_user["account"], savings, now, Decimal(amount), due_date=due,
        ) for amount in ("75.00", "33.00")
    )
    transfer_service.update_transfer(
        dropped.id, seed_user["user"].id, status_id=ref_cache.status_id(StatusEnum.CANCELLED),
    )
    db.session.commit()
    checking = seed_user["account"].id
    return {
        **{f"plan/row-{of.id}/budgeted": amount for of, amount in rows.items()},
        f"plan/row-{groceries.id}/spent": "85.00",
        f"plan/transfer-{saved.id}-on-{checking}/budgeted": "75.00",
        f"plan/transfer-{dropped.id}-on-{checking}/budgeted": "33.00",
        f"{_JANUARY}/scope/account_id": str(checking), f"{_JANUARY}/hero/spent_total": "10.00",
        f"{_YEAR}/scope/account_id": str(checking), "balance/1/x": "610.00",
    }


def test_the_bills_after_the_third_are_drawn_and_the_cards_are_named(figures, tmp_path):
    """900.00, 75.00 and 40.00 follow the day's first three; both windows name the two cards.

    The payday's one bill says what was spent and its amount, and is drawn as it was.  What
    stands before and after the strip stays.  Store is first of the cards, as the owner has them.
    """
    before = "752.62, 85.00, 300.00, 50.00, 120.00, 60.00, 402.62"

    done, written = expect(
        tmp_path, _DRAWS.read_text(encoding="utf-8"),
        {**figures, **dict.fromkeys(_PAGES, before)},
    )

    assert done.returncode == 0, done.stderr
    assert json.loads(written.read_text(encoding="utf-8")) == {
        **figures,
        **dict.fromkeys(_PAGES, (
            "752.62, 85.00, 300.00, 50.00, 120.00, 60.00, 900.00, 75.00, 40.00, 402.62"
        )),
        f"{_JANUARY}/scope/beside_names": "none", f"{_JANUARY}/scope/card_names": "Store; Visa",
        f"{_YEAR}/scope/beside_names": "none", f"{_YEAR}/scope/card_names": "Store; Visa",
    }


def test_with_no_card_and_no_crowded_day_the_dashboard_stays(seed_user, tmp_path):
    """Each window says it names no card, and the page is the one it was."""
    figures = {
        f"{_JANUARY}/scope/account_id": str(seed_user["account"].id),
        **dict.fromkeys(_PAGES, "752.62, 402.62"),
    }

    done, written = expect(tmp_path, _DRAWS.read_text(encoding="utf-8"), figures)

    assert done.returncode == 0, done.stderr
    assert json.loads(written.read_text(encoding="utf-8")) == {
        **figures, f"{_JANUARY}/scope/beside_names": "none",
        f"{_JANUARY}/scope/card_names": "none",
    }


@pytest.mark.parametrize("strip, times", [
    ("50.00, 120.00", 0),
    ("85.00, 300.00, 50.00, 120.00, 60.00, 85.00, 300.00, 50.00, 120.00, 60.00", 2),
], ids=["not all of it", "twice"])
def test_a_strip_that_is_not_on_the_page_once_ends_the_run(figures, tmp_path, strip, times):
    """Where it stands is not known, so nothing is written."""
    done, written = expect(
        tmp_path, _DRAWS.read_text(encoding="utf-8"),
        {**figures, **dict.fromkeys(_PAGES, f"752.62, {strip}, 402.62")},
    )

    assert done.returncode == NOTHING_MEASURED, done.stderr
    assert f"the day strip stands on the page {times} times, not once" in done.stderr
    assert not written.exists()
