"""What step#7066's module says becomes of a day a cell of the grid drew.

Graded as the runner asks it (:mod:`tests.figures.expect`), on a made-up reading.
"""

import json

from tests.test_figures._expecting import MODULES, expect

_MOVES = MODULES / "only_a_bill_he_pays_says_its_day.py"


def test_the_day_leaves_the_cell_for_its_label(tmp_path):
    """Rent's 1/29 goes to the end of its label, after its note; nothing else moves.

    Gas is due on its payday, so its cell drew none, and a page's own figures hold no day.
    """
    rent, gas = "cell/1/2026-01-16/row-7", "cell/1/2026-01-16/row-8"
    figures = {
        f"{rent}/says": "Rent: $900.00 -- Projected -- Due: 3/1 by check",
        f"{rent}/shows": "$900 Due: 1/29",
        f"{rent}/filed": "Home: Rent / Rent",
        f"{gas}/says": "Gas: $40.00 -- Projected",
        f"{gas}/shows": "$40",
        "page/grid": "900.00, 40.00",
    }

    done, written = expect(tmp_path, _MOVES.read_text(encoding="utf-8"), figures)

    assert done.returncode == 0, done.stderr
    assert json.loads(written.read_text(encoding="utf-8")) == figures | {
        f"{rent}/says": "Rent: $900.00 -- Projected -- Due: 3/1 by check -- due 1/29",
        f"{rent}/shows": "$900",
    }
