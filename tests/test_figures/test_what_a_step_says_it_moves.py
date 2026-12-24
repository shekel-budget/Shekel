"""``tests/figures/expect.py`` run as the runner runs it: by path, as a child, on a real copy.

It applies one module of :mod:`tests.figures.moves` to a reading, handing it the records the
reading was taken from.
"""

import json
import subprocess
import sys

import pytest

from tests._cards import add_card
from tests._production_child import production_env
from tests._repo_root import REPO_ROOT
from tools.ci.exit_status import NOTHING_MEASURED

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


def _expect(db, tmp_path, module, figures):
    """Ask *module* what the reading *figures* becomes; the finished process, and its file."""
    (tmp_path / "moves.py").write_text(module, encoding="utf-8")
    (tmp_path / "reading.json").write_text(json.dumps(figures), encoding="utf-8")
    written = tmp_path / "expected.json"
    done = subprocess.run(
        [
            sys.executable, str(REPO_ROOT / "tests" / "figures" / "expect.py"),
            *(str(tmp_path / name) for name in ("moves.py", "reading.json")), str(written),
        ],
        env=production_env(db.engine.url.render_as_string(hide_password=False)),
        cwd=REPO_ROOT, capture_output=True, text=True, timeout=25, check=False,
    )
    return done, written


def test_the_whole_reading_is_written_as_the_module_says_it_becomes(db, world, tmp_path):
    """40.00 spent becomes 45.00, by the row the records name; the other figure stays."""
    spent = f"plan/row-{world.groceries}/spent"
    done, written = _expect(db, tmp_path, _MOVES, {spent: "40.00", "balance/1/x": "610.00"})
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
def test_a_module_that_cannot_answer_ends_the_run_and_writes_nothing(db, tmp_path, module, why):
    """Exit 2, the reason on stderr."""
    done, written = _expect(db, tmp_path, module, {"a": "1.00"})
    assert done.returncode == NOTHING_MEASURED, done.stderr
    assert why in done.stderr
    assert not written.exists()


def _offer(name, amount, kind, is_income):
    """The figures of one settle offer that say its amount and which way it goes."""
    return {
        f"{name}/settle/amount": amount, f"{name}/settle/kind": kind,
        f"{name}/settle/is_income": str(is_income),
    }


def test_a_card_names_its_charges(db, seed_user, world, tmp_path):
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
    module = REPO_ROOT / "tests" / "figures" / "moves" / "a_card_names_its_charges.py"

    done, written = _expect(
        db, tmp_path, module.read_text(encoding="utf-8"), {**kept, **by_direction},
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
