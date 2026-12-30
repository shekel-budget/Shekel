"""``tests/figures/expect.py`` run as the runner runs it: a module, as a child, on a real copy.

It applies one module of :mod:`tests.figures.moves` to a reading, handing it the records the
reading was taken from.
"""

import json
from decimal import Decimal

import pytest
from sqlalchemy import text

from app.extensions import db
from app.services.card_terms import set_terms
from tests._card_terms import card_terms
from tests._cards import add_card
from tests._events import bought, paid
from tests._test_helpers import generate_row_of, make_expense_template
from tests.test_figures._expecting import MODULES, amounts, expect

#: The groceries row ends 5.00 higher, found by the plan's own name in the records.
_MOVES = """
from decimal import Decimal
from tests.figures.names import figure_name, figure_text, plan_name


def expected(figures, records):
    (row,), = records.execute(
        "SELECT id FROM budget.transactions WHERE name = 'Weekly shop'").fetchall()
    name = figure_name("plan", plan_name(row), "spent")
    return {**figures, name: figure_text(Decimal(figures[name]) + 5)}
"""

_WRITES = """
def expected(figures, records):
    records.execute("UPDATE budget.transactions SET name = 'Moved'")
    return figures
"""


def test_the_whole_reading_is_written_as_the_module_says_it_becomes(world, tmp_path):
    """40.00 spent becomes 45.00, by the row the records name; the other figure stays."""
    spent = f"plan/row-{world.groceries}/spent"
    done, written = expect(tmp_path, _MOVES, {spent: "40.00", "balance/1/x": "610.00"})
    assert done.returncode == 0, done.stderr
    assert written.read_text(encoding="utf-8") == (
        '{\n"balance/1/x": "610.00",\n' f'"{spent}": "45.00"\n' "}")


@pytest.mark.usefixtures("world")
@pytest.mark.parametrize("module, why", [
    (_WRITES, "cannot execute UPDATE in a read-only transaction"),
    ("def otherwise():\n    pass\n", "KeyError: 'expected'"),
    ("from decimal import Decimal\n\n\ndef expected(figures, records):\n"
     "    return {'a': Decimal('5.00')}\n", "Decimal is not JSON serializable"),
], ids=["it writes to the records", "it holds no such function", "an amount not written as text"])
def test_a_module_that_cannot_answer_ends_the_run_and_writes_nothing(tmp_path, module, why):
    """Exit 1, the reason on stderr."""
    done, written = expect(tmp_path, module, {"a": "1.00"})
    assert done.returncode == 1, done.stderr
    assert why in done.stderr
    assert not written.exists()


def _offer(name, amount, kind, is_income):
    """The figures of one settle offer that say its amount and which way it goes."""
    return {
        f"{name}/settle/amount": amount, f"{name}/settle/kind": kind,
        f"{name}/settle/is_income": str(is_income),
    }


def test_a_card_names_its_charges(seed_user, world, tmp_path):
    """The same four offers on checking and on a card, by step#4572's module.

    An 800.00 bill and a 60.00 envelope go out, a 250.00 transfer and a 15.00 row come in.
    Checking pays 800 + 60 = 860.00 in 2 payments and takes in 250 + 15 = 265.00 in 2 deposits.
    The card is charged the 860.00, paid the 250.00 and refunded the 15.00.  Savings' empty list
    says no total, and what was bought on the card stays as it is.
    """
    card = add_card(seed_user).id
    db.session.commit()
    offers = {
        name: value for account in (world.checking, card) for name, value in {
            **_offer(f"outstanding/{account}/row-1", "800.00", "BILL", False),
            **_offer(f"outstanding/{account}/row-2", "60.00", "ENVELOPE", False),
            **_offer(f"outstanding/{account}/transfer-3-on-{account}", "250.00", "TRANSFER", True),
            **_offer(f"outstanding/{account}/row-4", "15.00", "DEPOSIT", True),
        }.items()
    }
    kept = {
        **offers, "balance/1/x": "610.00",
        **{f"outstanding/{account}/purchase_count": "1" for account in (card, world.savings)},
        f"outstanding/{card}/row-2/bought/2026-12-01": "60.00",
    }
    by_direction = {
        f"outstanding/{account}/{total}": value
        for account, values in (
            (world.checking, ("2", "860.00", "2", "265.00")),
            (card, ("2", "860.00", "2", "265.00")),
            (world.savings, ("0", "0.00", "0", "0.00")),
        )
        for total, value in zip(
            ("payment_count", "payment_total", "deposit_count", "deposit_total"), values,
        )
    }
    module = MODULES / "a_card_names_its_charges.py"

    done, written = expect(
        tmp_path, module.read_text(encoding="utf-8"), {**kept, **by_direction},
    )

    assert done.returncode == 0, done.stderr
    assert json.loads(written.read_text(encoding="utf-8")) == {
        **kept,
        **{
            f"outstanding/{account}/settles/{noun}/{part}": value
            for account, noun, count, total in (
                (world.checking, "PAYMENT", "2", "860.00"),
                (world.checking, "DEPOSIT", "2", "265.00"),
                (card, "CHARGE", "2", "860.00"),
                (card, "PAYMENT", "1", "250.00"),
                (card, "REFUND", "1", "15.00"),
            )
            for part, value in (("count", count), ("total", total))
        },
    }


def test_a_phone_reads_its_grid_once(tmp_path):
    """The page that is gone goes in every window, by step#4866's module, and nothing else moves.

    The grid's own page stays as it is, and so does one whose name only begins as the other's.
    """
    kept = {
        "balance/1/x": "610.00", "page/grid": "610.00, 40.00",
        "page/grid/balance-row": "610.00", "page/grid/this-period-summary-of": "1.00",
    }
    gone = "page/grid/this-period-summary"
    module = MODULES / "a_phone_reads_its_grid_once.py"

    done, written = expect(tmp_path, module.read_text(encoding="utf-8"), {
        **kept, gone: "no amount", f"{gone}/paycheck-2026-01-02": "40.00, 610.00",
        f"{gone}/paycheck-2026-01-16": "0.00, 610.00",
    })

    assert done.returncode == 0, done.stderr
    assert json.loads(written.read_text(encoding="utf-8")) == kept


def test_the_table_reads_its_figures_once(tmp_path):
    """The two pages that are gone go in every window, by step#7148's module, and nothing else.

    The grid's own page stays as it is, and so does one whose name only begins as theirs.
    """
    kept = {
        "balance/1/x": "610.00", "page/grid": "610.00, 40.00", "page/grid/on-1": "610.00",
        "page/grid/balance-rows": "1.00",
    }
    module = MODULES / "the_table_reads_its_figures_once.py"

    done, written = expect(tmp_path, module.read_text(encoding="utf-8"), {
        **kept, "page/grid/balance-row": "610.00", "page/grid/balance-row/on-1": "610.00, 570.00",
        "page/grid/subtotal-rows": "0.00, 40.00, -40.00",
        "page/grid/subtotal-rows/on-1": "0.00, 40.00, -40.00",
    })

    assert done.returncode == 0, done.stderr
    assert json.loads(written.read_text(encoding="utf-8")) == kept


def test_a_card_says_its_interest(seed_user, world, tmp_path):
    """One page is new for each account, by step#1247's module, and nothing else moves.

    The card with terms was charged nothing, so its page says no amount.  A card with no terms
    and an account that is no card have none.  An account whose card page was not read gains none.
    """
    card, dormant = add_card(seed_user), add_card(seed_user, "No terms yet")
    db.session.flush()
    set_terms(card.id, card.user_id, None, card_terms(due_day=27, days=22))
    db.session.commit()
    kept = {
        "balance/1/x": "610.00",
        f"page/accounts/{card.id}/card": "819.29, 0.00",
        f"page/accounts/{dormant.id}/card": "0.00",
        f"page/accounts/{world.checking}/card": "answered 404",
    }
    module = MODULES / "a_card_says_its_interest.py"

    done, written = expect(tmp_path, module.read_text(encoding="utf-8"), kept)

    assert done.returncode == 0, done.stderr
    assert json.loads(written.read_text(encoding="utf-8")) == {
        **kept,
        f"page/accounts/{card.id}/card/interest": "no amount",
        f"page/accounts/{dormant.id}/card/interest": "answered 404",
        f"page/accounts/{world.checking}/card/interest": "answered 404",
    }


def test_a_card_says_what_its_balances_leave_unexplained(tmp_path):
    """Each card read says nothing is, once, by step#7183's module, and nothing else moves."""
    kept = {
        "balance/12/2026-01-05": "610.00", "page/accounts/14/card": "819.29, 0.00",
        "card/12/owed": "800.00", "card/12/owed_on": "2026-01-15", "card/13/owed": "0.00",
    }
    module = MODULES / "a_card_says_what_its_balances_leave_unexplained.py"

    done, written = expect(tmp_path, module.read_text(encoding="utf-8"), kept)

    assert done.returncode == 0, done.stderr
    assert json.loads(written.read_text(encoding="utf-8")) == {
        **kept, "card/12/unexplained": "None", "card/13/unexplained": "None",
        "card/12/went_down": "None", "card/13/went_down": "None",
    }


def test_the_dashboard_asks_can_i_afford_it(tmp_path):
    """One page is new and an empty box follows five figures, by step#7085's module.

    The row says 610.00 at the paycheck's end, 40.00 and 90.00 still due, 55.00 the lowest and
    900.00 the highest; the chart follows.  The balance drawn alone and the grid stay as they are.
    """
    kept = {
        "balance/1/x": "610.00", "page/dashboard/balance": "610.00", "page/grid": "610.00, 40.00",
    }
    module = MODULES / "the_dashboard_asks_can_i_afford_it.py"

    done, written = expect(tmp_path, module.read_text(encoding="utf-8"), {
        **kept,
        "page/dashboard": "610.00, 40.00, 90.00, 55.00, 900.00, 610.00, 55.00, 500.00, 40.00",
        "page/dashboard/pulse": "610.00, 40.00, 90.00, 55.00, 900.00, 610.00, 55.00",
    })

    assert done.returncode == 0, done.stderr
    assert json.loads(written.read_text(encoding="utf-8")) == {
        **kept, "page/afford": "no amount",
        "page/dashboard": (
            "610.00, 40.00, 90.00, 55.00, 900.00, 0.00, 610.00, 55.00, 500.00, 40.00"
        ),
        "page/dashboard/pulse": "610.00, 40.00, 90.00, 55.00, 900.00, 0.00, 610.00, 55.00",
    }


_GOES_BACK = MODULES / "carry_forward_lets_money_go_back.py"


@pytest.fixture(name="envelopes")
def _envelopes(seed_user, seed_periods_today):
    """Four envelopes in the next paycheck, made in this order, and what this one holds of each.

    Food, 100.00, and Gas, 80.00, have nothing spent and an open envelope in this paycheck too.
    Groceries, 600.00, has 52.10 spent, and this paycheck's is paid.  Clothes, 50.00, is in no
    other paycheck.  The records are the earlier version's, which said on each item whether it
    was an envelope: the yes or no the update deletes, put back here.
    """
    now, later = seed_periods_today[4], seed_periods_today[5]
    items = {
        name: make_expense_template(
            db.session, seed_user, amount=amount, name=name, category_key="Groceries",
            is_envelope=True,
        )
        for name, amount in (
            ("Food", "100.00"), ("Gas", "80.00"), ("Groceries", "600.00"), ("Clothes", "50.00"))
    }
    rows = {name: generate_row_of(item, later) for name, item in items.items()}
    here = {name: generate_row_of(items[name], now) for name in ("Food", "Gas", "Groceries")}
    db.session.flush()
    bought(here["Groceries"], Decimal("600.00"), now.start_date)
    paid(here["Groceries"])
    db.session.execute(text(
        "ALTER TABLE budget.transaction_templates ADD COLUMN is_envelope boolean"))
    db.session.execute(text(
        "UPDATE budget.transaction_templates d SET is_envelope = a.is_pooled "
        "FROM ref.leftover_answers a WHERE a.id = d.leftover_answer_id"))
    db.session.commit()
    return rows, here


def _planned(row, budgeted, **purchases):
    """The figures of one envelope: its plan, and what was spent and is left where any was."""
    return {
        f"plan/row-{row.id}/{figure}": amount
        for figure, amount in {"budgeted": budgeted, **purchases}.items()
    }


def _windows(tmp_path, kept, pages):
    """Ask step#6530's module what the windows *pages* become; the *kept* figures must stay."""
    done, written = expect(
        tmp_path, _GOES_BACK.read_text(encoding="utf-8"), {**kept, **pages},
    )
    assert done.returncode == 0, done.stderr
    said = json.loads(written.read_text(encoding="utf-8"))
    assert {name: said.pop(name) for name in kept} == kept
    return said


def test_an_envelope_that_goes_back_closes_first_and_carries_nothing(
    seed_periods_today, tmp_path, envelopes,
):
    """The next paycheck's window, before and after, with a 250.00 bill below the envelopes.

    Before: Food carries 100.00 onto 100.00, so to 200.00; Gas 80.00 onto 80.00, so to 160.00.
    Groceries, 52.10 of 600.00 spent, has 547.90 and no open envelope to go into; Clothes, 50.00.

    After: Gas closes at 0.00 and 80.00 stays, Groceries at 52.10 and 547.90 stays, both above
    Food and Clothes, which say what they did.  This paycheck's own window has nothing to say.
    """
    rows, here = envelopes
    now, later = (
        f"page/pay-periods/{seed_periods_today[at].start_date}/carry-forward-preview"
        for at in (4, 5)
    )

    said = _windows(tmp_path, {
        **_planned(rows["Food"], "100.00"), **_planned(rows["Gas"], "80.00"),
        **_planned(rows["Groceries"], "600.00", spent="52.10", left="547.90"),
        **_planned(rows["Clothes"], "50.00"),
        **_planned(here["Food"], "100.00"), **_planned(here["Gas"], "80.00"),
        now: "no amount", "balance/1/x": "610.00",
    }, {later: amounts(
        "0.00, 100.00, 200.00, 100.00", "0.00, 80.00, 160.00, 80.00", "52.10, 547.90",
        "0.00, 50.00", "250.00",
    )})

    assert said == {later: amounts(
        "0.00, 80.00", "52.10, 547.90", "0.00, 100.00, 200.00, 100.00", "0.00, 50.00", "250.00",
    )}


@pytest.mark.parametrize("spent, left", [("80.00", "0.00"), ("85.00", "-5.00")])
def test_one_with_nothing_left_says_what_was_spent_alone(
    seed_periods_today, tmp_path, envelopes, spent, left,
):
    """Gas of 80.00, spent to the cent or 5.00 over, said its plan too, and now does not."""
    rows, here = envelopes
    later = f"page/pay-periods/{seed_periods_today[5].start_date}/carry-forward-preview"

    said = _windows(tmp_path, {
        **_planned(rows["Food"], "100.00"),
        **_planned(rows["Gas"], "80.00", spent=spent, left=left),
        **_planned(rows["Groceries"], "600.00"), **_planned(rows["Clothes"], "50.00"),
        **_planned(here["Food"], "100.00"), **_planned(here["Gas"], "80.00"),
    }, {later: amounts(
        "0.00, 100.00, 200.00, 100.00", f"{spent}, 80.00", "0.00, 600.00", "0.00, 50.00",
    )})

    assert said == {later: amounts(
        spent, "0.00, 600.00", "0.00, 100.00, 200.00, 100.00", "0.00, 50.00",
    )}


def test_a_window_that_says_otherwise_is_left_for_the_run_to_name(
    seed_periods_today, tmp_path, envelopes,
):
    """It says 81.00 of Gas where the plan says 80.00, so no new reading of it is made up."""
    rows, here = envelopes
    later = f"page/pay-periods/{seed_periods_today[5].start_date}/carry-forward-preview"

    _windows(tmp_path, {
        **_planned(rows["Food"], "100.00"), **_planned(rows["Gas"], "80.00"),
        **_planned(rows["Groceries"], "600.00"), **_planned(rows["Clothes"], "50.00"),
        **_planned(here["Food"], "100.00"), **_planned(here["Gas"], "80.00"),
        later: amounts(
            "0.00, 100.00, 200.00, 100.00", "0.00, 81.00, 162.00, 81.00", "0.00, 600.00",
            "0.00, 50.00"),
    }, {})


def test_books_vs_bank_names_money_a_balance_already_had(tmp_path):
    """step#6768's module: 0.00 and 0.00 on a day the books hold, blank on one before them.

    Checking's books open Jan 5.  Its bank took 40.00 on Jan 4 and 25.00 on Jan 6, recorded on
    the day; no balance held money the bank posted later.  The account's totals, a balance and
    a day of the card stay as they are.
    """
    module = MODULES / "books_vs_bank_names_money_a_balance_already_had.py"
    kept = {
        "bank/1/2026-01-04/bank_lines": "-40.00", "bank/1/2026-01-04/recorded": "None",
        "bank/1/2026-01-06/bank_lines": "-25.00", "bank/1/2026-01-06/recorded": "-25.00",
        "bank/1/in-all/waiting_total": "0.00", "balance/1/2026-01-06": "975.00",
        "card/2/recorded": "7.00",
    }

    done, written = expect(tmp_path, module.read_text(encoding="utf-8"), kept)

    assert done.returncode == 0, done.stderr
    assert json.loads(written.read_text(encoding="utf-8")) == {
        **kept,
        "bank/1/2026-01-04/early": "None", "bank/1/2026-01-04/caught_up": "None",
        "bank/1/2026-01-06/early": "0.00", "bank/1/2026-01-06/caught_up": "0.00",
    }
