"""How the plan's records in git, and a claim's branches, are named: each card's ship marker
``plan/ships/N`` (R-BAL359), each task's done file ``plan/tasks/T`` (R-BAL386), the file
naming a card's task in progress ``plan/doing/N`` (ruling plan#2009), a claim's branch
``card/N`` and a released claim's ``released/N/<when>``, and the trailer ``Task: plan#T`` naming
the task a commit builds (ruling plan#1872); with the ONE reading of a card's number in each
(:func:`card_number`, ruling plan#4288).  Each keeps the number as it spells it, whatever the
card's kind (ruling#5036).

And how a person names a card (:class:`Named`, :func:`card_named`): by its id, the card's kind
and its number, ``step#7`` (ruling#5033, ruling#5034).  ``plan#7``, ``#7`` and ``7``
state no kind and are read for good (ruling#5035).  The plan tracker's ``server/names.py`` holds
the same rule for every id it writes.

It reads no git: :mod:`tools.quill._git`, which reads and writes these records, imports each
name from here (split out of it by plan#4279, when it passed 1,000 lines).
"""
from __future__ import annotations

import re
from dataclasses import dataclass

#: The directory holding every card's ship marker, one file per card (R-BAL359).
MARKERS = "plan/ships"
#: The directory holding every task's done file, one file per task (R-BAL386).
TASKS = "plan/tasks"
#: The directory holding the file naming each card's task in progress, one file per card
#: (ruling plan#2009).
DOING = "plan/doing"
#: A claim's branch is this and the card's number (:func:`card_branch`).
CARD_BRANCH = "card/"
#: Where a released claim's work is kept (:func:`tools.quill._git.release`).
RELEASED = "released/"
#: The largest card number: the plan tracker stores one as SQLite's 64-bit integer (its
#: ``server/db.py``, ``LARGEST_INTEGER``), so a larger one names no card (ruling plan#4288).
LARGEST_CARD = 2**63 - 1
#: A card's number, as a marker's file and a claim's branch spell it (:func:`card_number`): no
#: more digits than :data:`LARGEST_CARD` has, so a longer run never reaches ``int()``, which
#: refuses one past 4,300 digits with a ``ValueError``.
_NUMBER = re.compile(rf"[1-9][0-9]{{0,{len(str(LARGEST_CARD)) - 1}}}")
#: The trailer by which a commit names the task it builds, ``Task: plan#T`` (ruling plan#1872).
TASK_TRAILER = "Task"
#: A task as :data:`TASK_TRAILER`'s value names it.
_TASK_NAMED = re.compile(r"plan#([1-9][0-9]*)")
#: The kinds of card, each the word before the ``#`` of a card's id (ruling#5033, ruling#5034).
STEP, FINDING = "step", "finding"
KINDS = (STEP, FINDING, "ruling", "question", "task")
#: The word before the ``#`` of a name stating no kind, as each was written until the kinds were.
_NO_KIND = "plan"
#: A card as a person names it (:func:`card_named`): the word in any case.
_CARD_NAMED = re.compile(rf"(?:(?P<word>{'|'.join((*KINDS, _NO_KIND))})?#)?(?P<number>[0-9]+)",
                         re.IGNORECASE | re.ASCII)


@dataclass(frozen=True)
class Named:
    """A card by its ``number`` and its ``kind`` (one of :data:`KINDS`), None where the name
    states none."""

    number: int
    kind: str | None = None

    def __str__(self) -> str:
        """The card's id, ``step#7``; or the number alone, ``7``, where no kind is stated, which
        ``quill`` reads as it reads an id, and which no shell reads as a comment, as it can
        ``#7``."""
        return str(self.number) if self.kind is None else f"{self.kind}#{self.number}"


def card_branch(number: int) -> str:
    """``card/<number>``: the one branch a claim of card ``number`` is."""
    return f"{CARD_BRANCH}{number}"


def marker(number: int) -> str:
    """``plan/ships/<number>``: the one file recording card ``number`` shipped."""
    return f"{MARKERS}/{number}"


def task_file(number: int) -> str:
    """``plan/tasks/<number>``: the one file recording task ``number`` done."""
    return f"{TASKS}/{number}"


def doing_file(number: int) -> str:
    """``plan/doing/<number>``: the one file naming card ``number``'s task in progress, on its
    branch (ruling plan#2009; :func:`tools.quill._git.in_progress`)."""
    return f"{DOING}/{number}"


def card_number(text: str) -> int | None:
    """The card number ``text`` spells: a whole number with no leading zero, from 1 to
    :data:`LARGEST_CARD`; None for any other text.  The ONE reading of a card's number, by
    which every name of a card's or a task's file, a claim's branch and a task's trailer is
    read, so a number the plan cannot hold names no card anywhere (ruling plan#4288)."""
    return int(text) if _NUMBER.fullmatch(text) and int(text) <= LARGEST_CARD else None


def card_named(text: str) -> Named | None:
    """The card ``text`` names (the module docstring), the space around it aside, by the number
    :func:`card_number` reads; None for text that names none.  Whether the kind it states is the
    card's is the plan's to say, so a reader that asks the plan refuses a wrong one, and one that
    does not hands the name on as it states it."""
    found = _CARD_NAMED.fullmatch(text.strip())
    if found is None or (number := card_number(found["number"])) is None:
        return None
    word = (found["word"] or _NO_KIND).lower()
    return Named(number, None if word == _NO_KIND else word)


def numbered(path: str, directory: str) -> int | None:
    """The number the path ``path`` names as a file directly under ``directory``
    (``<directory>/<number>``, :func:`card_number`); None for any other path, under
    ``directory`` or not: a name that is no card number, a file in a directory below it, or
    ``directory`` itself."""
    name = path.removeprefix(f"{directory}/")
    return card_number(name) if path.startswith(f"{directory}/") else None


def card_of(path: str) -> int | None:
    """The card whose marker the path ``path`` names (``plan/ships/<number>``, :func:`marker`);
    None for any other path (:func:`numbered`)."""
    return numbered(path, MARKERS)


def task_of(path: str) -> int | None:
    """The task whose done file the path ``path`` names (``plan/tasks/<number>``,
    :func:`task_file`); None for any other path (:func:`numbered`)."""
    return numbered(path, TASKS)


def task_named(value: str) -> int | None:
    """The task a :data:`TASK_TRAILER` trailer's value names, ``plan#<number>`` (the space
    around it aside, :func:`card_number`); None for a value naming none.  The ONE reading of
    that value: :func:`tools.quill._git.stamps` reads a claim's commits by it, and the commit
    hook a message (``tools/quill/commit_hook.py``)."""
    found = _TASK_NAMED.fullmatch(value.strip())
    return card_number(found.group(1)) if found else None


def task_trailer(task: int) -> str:
    """The trailer by which a commit names task ``task``, ``Task: plan#<task>`` (ruling
    plan#1872): :func:`tools.quill._git.start`'s commit carries it, and the commit hook stamps
    it on each commit of the piece (``tools/quill/commit_hook.py``)."""
    return f"{TASK_TRAILER}: plan#{task}"


def claimed_card(branch: str) -> int | None:
    """The card whose claim the branch ``branch`` is (``card/<number>``, :func:`card_branch`);
    None for any other branch name (:func:`card_number`)."""
    name = branch.removeprefix(CARD_BRANCH)
    return card_number(name) if branch.startswith(CARD_BRANCH) else None


def released_card(branch: str) -> int | None:
    """The card whose released claim the branch ``branch`` keeps (``released/<number>/<when>``,
    :func:`tools.quill._git.release`); None for any other branch name (:func:`card_number`)."""
    number, slash, when = branch.removeprefix(RELEASED).partition("/")
    return card_number(number) if branch.startswith(RELEASED) and slash and when else None
