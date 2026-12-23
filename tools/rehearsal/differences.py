"""Where two readings of the figures part, by name (task#6260): the comparison
:mod:`.figures` makes, and how it is said.

A reading is what ``tests/figures/read.py`` writes: each figure's name and its value, a text.
Two values are one figure exactly where the texts are one, since the reader writes an amount
with every digit it has and in one way.  A name in one reading only is a difference, so a
version that stops reading a day or an account shows it.
"""
from __future__ import annotations

import difflib
from collections import Counter
from collections.abc import Iterator
from pathlib import Path
from typing import NamedTuple

from tools.rehearsal.readings import family_of

#: What separates the amounts of a figure made of several (``tests/figures/names.py``).
_BETWEEN = ", "


class Parted(NamedTuple):
    """One figure two readings do not agree on: its name, and its value in each, None where
    that reading holds no such name."""

    name: str
    before: str | None
    after: str | None


def parted(before: dict[str, str], after: dict[str, str]) -> list[Parted]:
    """Every figure ``before`` and ``after`` do not agree on, in the order of their names."""
    return [Parted(name, before.get(name), after.get(name))
            for name in sorted(before.keys() | after.keys())
            if before.get(name) != after.get(name)]


def by_family(found: list[Parted]) -> dict[str, int]:
    """How many of ``found`` each family holds."""
    return dict(Counter(family_of(figure.name) for figure in found))


def summary(found: list[Parted]) -> list[str]:
    """How many of ``found`` each family holds, a line a family: how many changed, how many
    are gone and how many are new.  It holds no figure and no name."""
    counts: dict[str, Counter[str]] = {}
    for figure in found:
        kind = ("new" if figure.before is None else "gone" if figure.after is None
                else "changed")
        counts.setdefault(family_of(figure.name), Counter())[kind] += 1
    return [f"  {family}: " + ", ".join(f"{of[kind]} {kind}" for kind in
                                        ("changed", "gone", "new") if of[kind])
            for family, of in counts.items()]


def write(found: list[Parted], lines: Path) -> None:
    """Write each of ``found`` to the file ``lines``, as :func:`said` has it, and print how
    many each family holds and where they are."""
    lines.write_text("".join(f"{line}\n" for line in said(found)), encoding="utf-8")
    print("\n".join(summary(found)))
    print(f"  each is a line of {lines}")


def said(found: list[Parted]) -> Iterator[str]:
    """Each of ``found`` as one line: its name, then its value before and after."""
    for name, before, after in found:
        if before is None or after is None:
            yield f"{name}: {_or_none(before)} -> {_or_none(after)}"
        else:
            yield f"{name}: " + "; ".join(_changes(before, after))


def _or_none(value: str | None) -> str:
    """``value``, or words saying the reading holds no figure of the name."""
    return "(no such figure)" if value is None else value


def _changes(before: str, after: str) -> Iterator[str]:
    """What parts ``before`` from ``after``, two values of one figure: the two, or, where
    either lists several amounts, each run of them that differs and where in the list it is.
    A page can hold thousands of amounts, one of them moved."""
    olds, news = before.split(_BETWEEN), after.split(_BETWEEN)
    if len(olds) == len(news) == 1:
        yield f"{before} -> {after}"
        return
    matcher = difflib.SequenceMatcher(None, olds, news)
    for kind, old, old_end, new, new_end in matcher.get_opcodes():
        if kind != "equal":
            yield (f"[from {old + 1} of {len(olds)}] "
                   f"{_BETWEEN.join(olds[old:old_end]) or 'nothing'} -> "
                   f"{_BETWEEN.join(news[new:new_end]) or 'nothing'}")
