"""``tests/figures/expect.py`` run as the runner runs it: by path, as a child, on a real copy.

It applies one module of :mod:`tests.figures.moves` to a reading, handing it the records the
reading was taken from.
"""

import json
import subprocess
import sys

import pytest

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
