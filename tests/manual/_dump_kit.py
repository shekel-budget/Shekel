"""What the before/after dump scripts share: how a figure is written, and what a refusal is.

``verify_anchor_surfaces.py``, ``verify_dashboard_cutover.py``, ``verify_investment_cutover.py``,
``verify_projection_axis.py`` and ``verify_retirement_render.py`` each write what the app's
producers answer to a file, to be compared with the same script's file from another version.
Each held its own copy of the first three functions here.

A script imports this by its bare name, since Python puts a script's own folder first on its
search path: the script and this module always come from one tree, whichever version of ``app``
they are pointed at.
"""

import pathlib
from datetime import date
from decimal import Decimal
from enum import Enum

#: How deep :func:`plain` follows a value into what it holds.
_DEEPEST = 8


def money(value):
    """Return *value* as text that is the same for equal amounts and for no others.

    ``Decimal("1.10")`` and ``Decimal("1.1")`` are one amount and must not be reported as a
    move, while ``1.10`` to ``1.11`` must be.  ``None`` stays ``None``, so an absent figure
    is never taken for a zero one.
    """
    if value is None:
        return None
    if isinstance(value, Decimal):
        return f"{value:.6f}"
    return str(value)


#: How each value that holds no other is written, by the first line it is one of.
#: An enum is written by its member: its own attributes are all private, so walked as an
#: object it was its type alone, and a kind or a status that changed compared equal.
_WRITTEN = (
    ((bool, int, str, type(None)), lambda value: value),
    (Enum, lambda value: f"{type(value).__name__}.{value.name}"),
    (Decimal, money),
    (float, lambda value: f"FLOAT:{value!r}"),
    (date, lambda value: value.isoformat()),
)


def plain(value, depth=0):
    """Return whatever a producer answered as plain data that two runs can be compared by.

    The value is walked, never read field by field: a first draft of one of these scripts
    named the fields it expected with ``getattr(obj, "...", None)``, and read ``None`` on both
    sides over three surfaces it had never captured.

    A row of the database is written as ``ClassName#id``: its id is the same in both runs,
    and what it links to has no end.

    Args:
        value: Anything a producer returned.
        depth: How many values this one is inside.

    Returns:
        The same content as text, numbers, lists and dicts, an amount as :func:`money`.
    """
    for kinds, written in _WRITTEN:
        if isinstance(value, kinds):
            return written(value)
    if depth > _DEEPEST:
        return "DEPTH"
    if isinstance(value, (list, tuple, set)):
        return [plain(one, depth + 1) for one in value]
    if hasattr(value, "_sa_instance_state"):
        return f"{type(value).__name__}#{getattr(value, 'id', None)}"
    if not isinstance(value, dict):
        if not hasattr(value, "__dict__"):
            return str(value)
        value = {"__type__": type(value).__name__} | {
            name: held for name, held in vars(value).items() if not name.startswith("_")
        }
    return {
        str(name): plain(held, depth + 1)
        for name, held in sorted(value.items(), key=lambda item: str(item[0]))
    }


def guard(label, thunk):
    """Return what *thunk* answers, or its refusal as data, so the dump goes on.

    A producer that raises for one owner or account must not hide the figures of the rest,
    and the raise is itself worth comparing: "raised here, answered there" has to show as a
    move, not as a run that stopped.  **Read how many were recorded, never an empty
    comparison alone**: two equal refusals compare clean over a figure neither run read.

    No traceback is kept: it quotes line numbers, which move with any edit above them.

    Args:
        label: What was being read, for the record.
        thunk: A callable of no arguments.

    Returns:
        The answer, or ``{"RAISED": type, "message": words, "where": label}``.
    """
    try:
        return thunk()
    # Pylint: ``broad-exception-caught`` -- nothing is swallowed, since the raise is written
    # into the dump, and which exception a producer can raise is part of what is measured.
    except Exception as exc:  # pylint: disable=broad-exception-caught
        return {
            "RAISED": type(exc).__name__,
            "message": str(exc)[:400],
            "where": label,
        }


def write_lines(out_path, lines):
    """Write *lines* to the file at *out_path* and say how many there were."""
    pathlib.Path(out_path).write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"{len(lines)} lines -> {out_path}")
