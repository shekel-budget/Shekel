"""The figures (task#6260): every figure two versions of the app give on one production dump,
compared by name, so a change that moves money's storage can show what it moved.

EACH VERSION READS ITSELF.  Base and head each deploy on a copy of the dump, as production's
deploy does it (:mod:`.sides`), and each then runs the figure reader of its OWN tree,
``tests/figures/read.py``, under its own packages.  What the two readings share is their names,
so a head whose reader drops a day or an account shows it as figures gone.  Every run names the
files of the two readers that differ.  A version whose tree holds no reader measures nothing.

TWO DAYS ARE READ: the pinned one, noon of the dump's day, and :data:`LATER_DAYS` on, since one
day alone never shows a planned item going overdue.  Each reading is shared between two
processes (:data:`DAYS`), each on a clone of its own, all eight at once.  Between them the two
read every family that tree has, whether or not this module knows of it, but that the later day
leaves out ``balance``.

NOTHING MAY MOVE BUT WHAT HEAD SAYS.  A step that means to move figures adds one module to
``tests/figures/moves/``, which says what base's whole reading becomes; the one head has and
base lacks is found and applied, from head's tree (``tests/figures/expect.py``), and head's
reading must equal it.  With none, head's must equal base's.  Two such modules are refused:
each reads the records of the version just before its own step, so two steps are compared in
turn, one merge at a time.  So is one that changes no figure, and one that imported any of
``app``, which would agree with whatever the changed function answers.

AND EVERY FAMILY IS SHOWN ABLE TO MOVE, on every run: base's tree plants its own changes on
copies of its own, and each must read exactly as it says (:mod:`.planted`).  A run where one does
not measured nothing, whatever the comparison printed before it found.  The counts later steps
rest on are asked of base's copy by the same run (:mod:`.counts`).

THE READINGS ARE THE OWNER'S OWN FIGURES, so they are written into ``--out`` alone, which is
refused inside a git tree.  What is printed of them holds counts and paths: what a version that
fails says can quote a figure, so it is in ``--out`` too, and the line printed names the file.
Delete it after.

Usage, which brings a bench up (:mod:`.bench`), deploys, reads, compares and tears it down::

    python -m tools.rehearsal.figures --dump <pg_dump -Fc file> --base <revision> \\
        [--head <revision>] --out <a directory that does not exist yet>

It writes into ``--out``: ``<side>_<day>.json``, each reading; ``expected_<day>.json`` where a
module said what moves; ``differences_<day>.txt``, a line a figure, where any differ;
``counts_<question>.txt``; for each planted change ``planted_<change>.json``, what was read, and
``planted_<change>_must.json``, what it says, with ``planted_<change>.txt``, a line a figure,
where they part; each process's log; and the words of a deploy that refused.

Exit status: 0 every figure as it must be; 1 a figure differs; 2 nothing was measured, whatever
the run failed at.
"""
from __future__ import annotations

import argparse
import json
import secrets
import sys
import time
from collections.abc import Mapping
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import timedelta
from pathlib import Path
from typing import NamedTuple

# Pylint: ``wrong-import-position``, ``wrong-import-order`` -- the exit status is armed before
# every other import, a third party's too, so an import that fails exits 2, never the 1 that
# says figures differ (``exit_status``).
# pylint: disable=wrong-import-position,wrong-import-order
from tools.ci import exit_status

exit_status.arm(__name__)

from tools.rehearsal import bench, counts, differences, planted, readings, sides

import psycopg
# pylint: enable=wrong-import-position,wrong-import-order

_EXPECT = readings.FIGURES / "expect.py"
#: Where a step says what it means to move, one module a step (its own docstring).
_MOVES = readings.FIGURES / "moves"
#: The two versions, as the bench names its states.
_SIDES = ("base", "head")
#: How far on the second day read is: longer than any month, so whatever is planned within the
#: month after the dump is overdue by then.
LATER_DAYS = 45


class Day(NamedTuple):
    """One day the figures are read on: how many days past the pinned one, and the words each
    of its two processes gives the reader (``read.py``), by the process's name."""

    ahead: int
    shares: Mapping[str, tuple[str, ...]]


#: The days read, by name.  ``page`` takes about as long as every other family together.  The
#: later day leaves out ``balance``, every account on every day, which the first has read.
DAYS = {
    "pinned": Day(0, {"pages": ("page",), "rest": ("--but", "page")}),
    "later": Day(LATER_DAYS, {"pages": ("page",), "rest": ("--but", "balance", "page")}),
}
#: Every process of a run at once: each side's, on each day.
_AT_ONCE = len(_SIDES) * sum(len(day.shares) for day in DAYS.values())

NOT_MEASURED = (
    "not measured: anything an owner does after the deploy (every figure is read on a copy "
    "nobody has used since); the family balance on the later day; what a past day said of any "
    "day after it but four (tests/figures/past_days.py); what a purchase the bank has not taken, "
    "or a charge on a card's page, is called; on a page, its words and dates but a grid cell's, "
    "its numbers with neither a point nor a dollar sign, and short forms such as $9.9M; which "
    "window a page opened on, but by its amounts, where tests/figures/addresses.py does not ask "
    "for that one, as of the grid; the pages of a companion with no second factor; a page at any "
    "setting but those that file asks for; and the pages it leaves out, each with its reason")
#: How the reader writes an address that answered something other than a page
#: (``tests/figures/pages.py``).
_NO_PAGE = "answered "
#: How it ends the name of the window a page opened on (there too), a figure no address was
#: asked for.
_OPENS_ON = "/opens-on"


def refuse_in_git(out: Path) -> None:
    """Refuse ``out``, a whole path, inside a git tree: the readings are the owner's own
    figures, and this repository is public.

    Raises:
        bench.BenchError: naming the tree.
    """
    for folder in (out, *out.parents):
        if (folder / ".git").exists():
            raise bench.BenchError(f"{out} is inside the git tree {folder}, and what is written "
                                   "there is production's own figures")


def statement(base: Path, head: Path) -> Path | None:
    """The module saying what head means to move, from its tree's root: the one of
    ``tests/figures/moves/`` the tree at ``head`` has and the one at ``base`` lacks; None when
    there is none, so nothing may move.

    Raises:
        bench.BenchError: when there is more than one, each named.
    """
    held, new = ({path.name for path in (tree / _MOVES).glob("*.py")} for tree in (base, head))
    found = sorted(new - held)
    if len(found) > 1:
        raise bench.BenchError(
            f"head holds {len(found)} new modules saying what moves ({', '.join(found)}), and "
            "each reads the records of the version just before its own step: compare the steps "
            "in turn, one merge at a time")
    return _MOVES / found[0] if found else None


def read_every(made: bench.Bench, copy: sides.Copy, out: Path
               ) -> dict[tuple[str, str], readings.Reading]:
    """Each side's figures on each of :data:`DAYS`, by ``(side, day)``, each process on a clone
    of its side's deployed copy; ``copy`` gives the run's key and pinned moment.  Each reading
    is written to ``out``, and what each took is printed.

    Raises:
        bench.BenchError: when a process failed or read another tree's ``app``, or two of one
            reading gave one name two values.
        psycopg.Error: when a clone cannot be made.
    """
    asked = {}
    for side in _SIDES:
        for word, day in DAYS.items():
            for share, families in day.shares.items():
                state = made.made[side]
                asked[side, word, share] = families, replace(
                    copy, state=state, moment=copy.moment + timedelta(days=day.ahead),
                    url=made.clone(state.database, f"rehearsal_{side}_{word}_{share}"))
    with ThreadPoolExecutor(_AT_ONCE) as pool:
        running = {name: pool.submit(readings.read, on, families, out / "_".join(name))
                   for name, (families, on) in asked.items()}
    parts = {name: future.result() for name, future in running.items()}
    return {(side, word): _joined([parts[side, word, share] for share in day.shares],
                                  out / f"{side}_{word}.json")
            for side in _SIDES for word, day in DAYS.items()}


def _joined(parts: list[readings.Reading], written: Path) -> readings.Reading:
    """The one reading ``parts`` make, each part's file replaced by ``written``.  Its copy is
    the last part's.

    Raises:
        bench.BenchError: when two parts give one name two values, naming their files.
    """
    figures: dict[str, str] = {}
    for part in parts:
        if any(figures[name] != part.figures[name]
               for name in figures.keys() & part.figures.keys()):
            raise bench.BenchError("two processes of one reading give a figure two values: "
                                   + ", ".join(str(each.written) for each in parts))
        figures |= part.figures
    for part in parts:
        part.written.unlink()
    written.write_text(json.dumps(figures, ensure_ascii=False, indent=0, sort_keys=True),
                       encoding="utf-8")
    return readings.Reading(figures, written, parts[-1].copy,
                            frozenset().union(*(part.ran for part in parts)))


def expected(says: Path, head: bench.State, base: dict[str, readings.Reading], out: Path
             ) -> dict[str, dict[str, str]]:
    """What ``says``, a module of ``head``'s tree, makes of each day's reading of ``base``, by
    day: the script :data:`_EXPECT` of head's tree, on the copy that reading was taken from.

    Raises:
        bench.BenchError: when it failed, imported any of ``app``, or changes no figure.
    """
    becomes = {}
    for word, reading in base.items():
        written = out / f"expected_{word}.json"
        ran = sides.script(replace(reading.copy, state=head),
                           [str(_EXPECT), str(says), str(reading.written), str(written)],
                           written.with_suffix(".log"))
        readings.refuse_the_app(says, ran)
        becomes[word] = json.loads(written.read_text(encoding="utf-8"))
    if all(becomes[word] == reading.figures for word, reading in base.items()):
        raise bench.BenchError(f"{says} changes no figure of base's, so it says nothing moves")
    return becomes


def readers_differ(taken: dict[tuple[str, str], readings.Reading]) -> list[str]:
    """Every file outside ``app`` that either side's reading ran and the two trees do not hold
    alike."""
    trees = [taken[side, "pinned"].copy.state.worktree for side in _SIDES]
    ran = {file for reading in taken.values() for file in reading.ran
           if file.parts[0] != "app"}
    held = {file: [(tree / file).read_bytes() if (tree / file).is_file() else None
                   for tree in trees] for file in ran}
    return sorted(str(file) for file, (base, head) in held.items() if base != head)


def unanswered(reading: readings.Reading) -> str:
    """How many of the addresses in ``reading`` answered no page: two versions that both refuse
    one read alike, so the run says how many there are."""
    answers = [value for name, value in reading.figures.items()
               if readings.family_of(name) == "page" and not name.endswith(_OPENS_ON)]
    refused = sum(value.startswith(_NO_PAGE) for value in answers)
    return f"base's addresses that answered no page: {refused} of {len(answers)}"


def compare(must: dict[str, dict[str, str]], taken: dict[tuple[str, str], readings.Reading],
            out: Path) -> int:
    """Compare head's reading of each day with what it ``must`` be; the exit status.  Each
    figure that differs is written to ``out``, and how many of each family is printed."""
    status = 0
    for word, figures in must.items():
        found = differences.parted(figures, taken["head", word].figures)
        print(f"{word} day: {len(found)} of {len(figures)} figures differ")
        if found:
            status = 1
            differences.write(found, out / f"differences_{word}.txt")
    return status


def rehearse(made: bench.Bench, out: Path) -> int:
    """Deploy both versions on the bench, ask base's copy for the counts, read each version,
    compare head's figures with what they must be, and show that base's could have moved; the
    exit status.

    Raises:
        bench.BenchError: when a tree holds no reader, a deploy refused the dump, a count, a
            reading or what moves could not be had (:func:`.counts.count`, :func:`statement`,
            :func:`read_every`, :func:`expected`), or a family was not shown able to move
            (:func:`.planted.prove`).
        psycopg.Error: when a copy cannot be cloned.
    """
    base, head = (made.made[side] for side in _SIDES)
    for state in (base, head):
        if not (state.worktree / readings.READER).is_file():
            raise bench.BenchError(f"{state.name} ({state.commit}) holds no figure reader "
                                   f"({readings.READER}), so nothing of it can be measured")
    says = statement(base.worktree, head.worktree)
    copy = sides.Copy(base, base.url, secrets.token_hex(32), sides.pinned_instant(made))
    print(f"clock pinned at {copy.moment.isoformat()}, and read again {LATER_DAYS} days on")
    for state in (base, head):
        refused = sides.deploy(state, state.url, copy.secret_key, copy.moment)
        if refused is not None:
            log = out / f"deploy_{state.name}.log"
            log.write_text(f"{refused}\n", encoding="utf-8")
            raise bench.BenchError(f"{state.name}'s deploy refused the dump: {log} says why")
        print(f"deploy {state.name} ({state.commit}): exit 0")
    print(f"counts asked of base's copy: {counts.count(made, base, out)}")
    taken = read_every(made, copy, out)
    must = {word: taken["base", word].figures for word in DAYS}
    if says is None:
        print("head says nothing moves: every figure must be base's")
    else:
        must = expected(says, head, {word: taken["base", word] for word in DAYS}, out)
        print(f"head says what moves in {says}")
    print("files of the two readers that differ: " + (", ".join(readers_differ(taken))
                                                      or "none"))
    print(NOT_MEASURED)
    print(unanswered(taken["base", "pinned"]))
    status = compare(must, taken, out)
    planted.prove(made, taken["base", "pinned"], out)
    return status


def main(argv: list[str] | None = None) -> int:
    """Bring a bench up on a dump with states ``base`` and ``head``, compare, tear it down."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--dump", type=Path, required=True, help="a pg_dump -Fc archive")
    parser.add_argument("--base", required=True, help="the version before the change")
    parser.add_argument("--head", default="HEAD", help="the version after it (default HEAD)")
    parser.add_argument("--out", type=Path, required=True,
                        help="a directory to create for the readings (never inside git)")
    args = parser.parse_args(argv)
    # Whole, since each reader runs with its own worktree as its directory.
    out, began = args.out.resolve(), time.monotonic()
    try:
        refuse_in_git(out)
        out.mkdir(parents=True)
        with bench.Bench(args.dump, dict(zip(_SIDES, (args.base, args.head)))) as made:
            status = rehearse(made, out)
    except (bench.BenchError, OSError, psycopg.Error) as exc:
        print(f"[rehearsal] {exc}", file=sys.stderr)
        return exit_status.NOTHING_MEASURED
    print(f"exit {status}: {time.monotonic() - began:.0f} s in all; the readings are in {out}")
    return status


if __name__ == "__main__":
    sys.exit(main())
