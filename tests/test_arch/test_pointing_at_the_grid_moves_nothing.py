"""Architecture test: pointing at a cell of the grid moves nothing in it.

Step#4993, ruling#7121.

Pointing at an unpaid amount shows the one-click "Mark paid" check. Until this
step the check took a place in the row beside the amount, so showing it pushed
the amount aside and left the check under the pointer: a click meant to open the
bill marked it Paid, on most of the grid's unpaid amounts.

No route test can see that, since the markup is the same either way. What keeps
it from coming back is in the stylesheet, and is graded here: the check is drawn
out of the row, against its own chip, and nothing else that answers the pointer
or the keyboard cursor in ``grid.css`` changes more than paint. Where the check
is drawn, and whether it covers the amount, takes a browser and is not graded.
"""

import pathlib
import re

_CSS = pathlib.Path("app/static/css")
_COMMENT = re.compile(r"/\*.*?\*/", re.S)
#: One innermost rule: its selector list, then its declarations.
_RULE = re.compile(r"([^{};]+)\{([^{}]*)\}")
#: A selector that matches only while a cell is pointed at, pressed or focused.
_ANSWERS = re.compile(r":hover|:active|:focus|\.cell-focused")
#: What such a rule may set: none of these changes the size or place of anything.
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
    """The check is placed against its chip, so showing it makes room for nothing."""
    assert _positions(".paybtn") == {"absolute"}
    assert _positions(".txn-chip") == {"relative"}


def test_pointing_at_a_cell_changes_only_paint() -> None:
    """The check's own showing is the one change to what is drawn."""
    answering = [
        (selector, set(declared))
        for selector, declared in _rules(_CSS / "grid.css")
        if _ANSWERS.search(selector)
    ]
    showing = {
        selector for selector, names in answering
        if selector.endswith(".paybtn") and names == {"display"}
    }
    assert showing, "no rule shows the check, so this file reads the wrong rules"

    moving = {
        selector: sorted(names - _PAINT_ONLY)
        for selector, names in answering
        if selector not in showing and names - _PAINT_ONLY
    }
    assert not moving, f"these change more than paint under the pointer: {moving}"
