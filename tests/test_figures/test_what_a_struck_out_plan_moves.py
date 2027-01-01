"""What step#7761's module says becomes of a plan the grid struck out beside what was paid.

Graded as the runner asks it (:mod:`tests.figures.expect`), on a made-up reading.
"""

import json

import pytest

from tests.test_figures._expecting import MODULES, amounts, expect

_MOVES = MODULES / "a_plan_is_struck_out_where_it_reads_differently.py"

#: Each item: what its label says, what its cell drew, and what a page that draws it said and says
#: now.  A page says the label's amounts, says them again on a hover, then says those drawn.
_ITEMS = {
    # Both $5: the plan goes.
    1: ("Bread: $5.20 (est: $5.00) -- Paid", ("$5 $5 ✓", "$5 ✓"),
        ("5.20, 5.00, 5.20, 5.00, 5.00, 5.00", "5.20, 5.00, 5.20, 5.00, 5.00")),
    # Not paid yet, and its first amount is the one Bread's cell ends with.
    2: ("Milk: $5.00 -- Projected", ("$5 ✓", "$5 ✓"), ("5.00, 5.00, 5.00", "5.00, 5.00, 5.00")),
    # Nothing was planned: the $0 goes.
    3: ("Lamp: $1,045.00 (est: $0.00) -- Paid", ("$0 $1,045 ✓", "$1,045 ✓"),
        ("1045.00, 0.00, 1045.00, 0.00, 0.00, 1045.00", "1045.00, 0.00, 1045.00, 0.00, 1045.00")),
    # Both $8, and its note's amount is said with the label's.
    4: ("Tea: $8.40 (est: $8.10) -- Paid -- tip $1.00", ("$8 $8 ✓", "$8 ✓"),
        ("8.40, 8.10, 1.00, 8.40, 8.10, 1.00, 8.00, 8.00",
         "8.40, 8.10, 1.00, 8.40, 8.10, 1.00, 8.00")),
    # $100 and $90 are two figures: it stays.
    5: ("Power: $90.25 (est: $100.00) -- Paid", ("$100 $90 ✓", "$100 $90 ✓"),
        ("90.25, 100.00, 90.25, 100.00, 100.00, 90.00",
         "90.25, 100.00, 90.25, 100.00, 100.00, 90.00")),
    # Paid nothing of a plan of $45: what was paid is drawn, at $0 too.
    6: ("Gas: $0.00 (est: $45.00) -- Paid", ("$45 $0 ✓", "$45 $0 ✓"),
        ("0.00, 45.00, 0.00, 45.00, 45.00, 0.00", "0.00, 45.00, 0.00, 45.00, 45.00, 0.00")),
}


@pytest.mark.usefixtures("app")
def test_a_plan_that_reads_alike_or_was_nothing_leaves_its_cell_and_its_pages(tmp_path):
    """Three of the six items' plans go, on the grid's own page, its account's, and alone.

    A page beside the grid that says the same amounts keeps them.
    """
    figures, now = {"balance/1/2026-01-16": "610.00"}, {}
    for row, (says, (drew, draws), (said, still)) in _ITEMS.items():
        cell = f"cell/1/2026-01-16/row-{row}"
        figures |= {
            f"{cell}/says": says, f"{cell}/shows": drew, f"{cell}/filed": "Home: Food / Food",
            f"page/transactions/row-{row}/cell": said,
        }
        now |= {f"{cell}/shows": draws, f"page/transactions/row-{row}/cell": still}
    said, still = (
        amounts("610.00, 610.00", *(item[2][at] for item in _ITEMS.values()), "500.00")
        for at in (0, 1)
    )
    figures |= {
        "page/grid": said, "page/grid/on-1": amounts(said, said), "page/dashboard": said,
        "page/grid/opens-on": "none of its windows",
    }
    now |= {"page/grid": still, "page/grid/on-1": amounts(still, still)}

    done, written = expect(tmp_path, _MOVES.read_text(encoding="utf-8"), figures)

    assert done.returncode == 0, done.stderr
    assert json.loads(written.read_text(encoding="utf-8")) == figures | now
