"""Architecture test: pointing at a cell of the grid never changes what a press does.

Step#4993, ruling#7121.

Pointing at an unpaid amount shows the one-click "Mark paid" check. Until this
step the check took a place in the row beside the amount, so showing it pushed
the amount aside and left the check under the pointer: a click meant to open the
bill marked it Paid, on most of the grid's unpaid amounts. Drawn beside the
amount but shown from anywhere in the cell, it did the same to a click that
missed the amount by a few pixels.

No route test can see either, since the markup is the same. What keeps them from
coming back is in ``grid.css``, and is graded here as text: where the check is
placed, what shows it, and that nothing else that answers the pointer or the
cursor changes more than paint. What a browser makes of it is not graded, nor is
``grid_keyboard.js``, which says whether a key or a press moved the cursor.
"""

import pathlib
import re

_CSS = pathlib.Path("app/static/css")
_COMMENT = re.compile(r"/\*.*?\*/", re.S)
#: One innermost rule: its selector list, then its declarations.
_RULE = re.compile(r"([^{};]+)\{([^{}]*)\}")
#: A selector that matches only while a cell is pointed at, pressed or focused.
_ANSWERS = re.compile(r":hover|:active|:focus|\.cell-focused")
#: What such a rule may set: none of these moves anything (a chip has its border's
#: width at rest). A property that only paints is added here when a rule needs it.
_PAINT_ONLY = {
    "background", "background-color", "border-color", "border-style", "color",
    "opacity", "outline", "outline-offset",
}


def _rules(path: pathlib.Path) -> list[tuple[str, dict[str, str]]]:
    """Return a stylesheet's rules, one entry for each selector of each list.

    Args:
        path: The stylesheet.

    Returns:
        Each selector, its white space collapsed, with what it declares.
    """
    found = []
    for selectors, body in _RULE.findall(_COMMENT.sub("", path.read_text())):
        declared = {
            name.strip(): value.strip()
            for name, _, value in (
                line.partition(":") for line in body.split(";") if line.strip()
            )
        }
        found += [
            (" ".join(selector.split()), declared)
            for selector in selectors.split(",")
        ]
    return found


def _positions(control: str) -> set[str]:
    """Return every ``position`` any stylesheet gives a control.

    Args:
        control: The control's class, with its dot.

    Returns:
        The values declared for selectors that end at the control.
    """
    ends_at_it = re.compile(rf"{re.escape(control)}(?![\w-])[^\s>+~]*$")
    return {
        declared["position"]
        for path in sorted(_CSS.glob("*.css"))
        for selector, declared in _rules(path)
        if "position" in declared and ends_at_it.search(selector)
    }


def test_the_check_takes_no_place_in_the_row() -> None:
    """The check is placed against its chip, its right edge short of the amount."""
    assert _positions(".paybtn") == {"absolute"}
    assert _positions(".txn-chip") == {"relative"}
    assert [
        declared["right"] for selector, declared in _rules(_CSS / "grid.css")
        if selector == ".paybtn"
    ] == ["calc(100% - var(--chip-pad) + var(--check-gap))"]


def _answering() -> list[tuple[str, set[str]]]:
    """Return each selector that answers the pointer or focus, with what it sets."""
    return [
        (selector, set(declared))
        for selector, declared in _rules(_CSS / "grid.css")
        if _ANSWERS.search(selector)
    ]


def test_the_check_is_shown_by_the_amount_and_never_by_the_cell() -> None:
    """Pointing at a cell, or clicking its blank part, does not show the check.

    It would appear under a pointer that had been over nothing, and that
    pointer's next press would pay the bill.
    """
    showing = {selector for selector, names in _answering() if "display" in names}

    assert showing == {
        ".grid-table .txn-chip.st-projected .txn-open:hover ~ .paybtn",
        ".grid-table .txn-chip.st-projected .paybtn:hover",
        ".grid-table td:focus-within .txn-chip.st-projected .paybtn",
        ".grid-table td.cell-focused.by-key .txn-chip.st-projected .paybtn",
    }


def test_nothing_else_that_answers_the_pointer_moves_anything() -> None:
    """Showing the check is the one change made to more than paint."""
    moving = {
        selector: sorted(names - _PAINT_ONLY - {"display"})
        for selector, names in _answering()
        if names - _PAINT_ONLY - {"display"}
    }
    assert not moving, f"these change more than paint under the pointer: {moving}"
