"""Refuse a lint fault a change adds to ``tests/``, until the tests hold none (step#2000).

``app/`` and every other Python tree here is held at zero pylint messages.  ``tests/`` was left
out of that in 2026-06 and held 18,508 of them by 2026-12-27, too many to clear in one change
and none of them refused while they are cleared.  So the tests a change brings are linted
beside the tests it lands on, under the same ``.pylintrc``, and a fault the older tests do not
hold is refused (ruling#2003: no new exception, the count only goes down, until it is zero).
**No count is stored**: the older tests are in git, so what they held is worked out each time,
and a rule they hold no fault of is held at zero by the same comparison.  At zero this module
goes, and ``tests/`` takes the command ``app/`` has.

**What it is compared with** is the newest ``dev`` commit the change holds (:func:`_landed`):
``dev``'s tip for a pull request into ``dev``, the cut a release carries, and for an edit the
commit its branch last took from ``dev``.  Both trees are linted with the JUDGED tree's
``.pylintrc`` and checkers, so a rule the change turns on is a fault of neither side.

**When two faults are one** (:class:`Fault`): the same rule, in the same class and test (or on
the same line of code, where it is in none), in the same words.  No path is part of it, so a
file moved or split adds nothing.  Pylint's own figure ("Too many arguments (7/5)") is left out
of the words and compared as a number, which may fall and never rise.

**A disable hides nothing from it.**  Each message a disable comment silences is counted as a
fault of its own (pylint's ``suppressed-message``), so neither a new disable nor a new fault
under an old file-wide one passes; a disable that silences nothing is ``useless-suppression``.
A comment that skips a whole file is a fault too (``file-ignored``), and no setting that would
make pylint skip one is read.

**Two rules take the whole tree** (:data:`_WHOLE_TREE`), and pylint reports what they find on
whichever file it read last, so neither is known by its place.  An import cycle is known by the
modules it runs through.  Copied code is one number, the lines pylint finds copied, since it
words the same pair differently from run to run; splitting a file can bring out copies it cannot
see within one file, and they count too.  A disable of either silences no message to count, so
the comment is the fault.

    python -m tools.ci.tests_lint                  # the whole of tests/: CI
    python -m tools.ci.tests_lint --staged         # the staged test files, against HEAD: a commit
    python -m tools.ci.tests_lint --file tests/x.py    # one file: an edit

The last two read the named files alone, so copied code and import cycles are CI's to find.
Pylint is handed each file by name, never the folder: it passes over a folder that is no
package without a word, as it did ``tests/manual/``, which has a gate of its own.
Exit status 0 is no new fault, 1 at least one, each printed, and 2 that nothing was judged: a
pylint that crashed or read no file is never a pass.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
from collections import defaultdict
from collections.abc import Iterable, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, replace
from pathlib import Path

from tools.ci.arcs import REPO
from tools.ci.gitcmd import DEV, GitError, git, run, tracking

#: What is judged, and the part of it that has a gate of its own.
TESTS, MANUAL = "tests/", "tests/manual/"
#: What the older tree takes from the judged one, so that both answer to the same rules.
_RULES = (".pylintrc", "tools/pylint")
#: The rules pylint can only answer over the whole tree.
_COPIED, _CYCLE = _WHOLE_TREE = ("duplicate-code", "cyclic-import")
#: What the folder an older tree is laid out in is named by.
_SCRATCH = "shekel-tests-lint-"
#: The most pylint processes at once, on a machine others are working on too.
_MOST_JOBS = 8
#: The most files one process reads.  It holds every module it has read, so all the tests in one
#: need more than a CI machine's 2,560 MiB; 383 files peaked at 532 MiB and the two whole-tree
#: rules, which infer nothing, at 1.1 GiB over all 2,299 (2026-12-27).
_BATCH = 400
#: Pylint's exit bits for a crash and for a command it could not read; the rest say which kinds
#: of message it found.
_CRASHED, _MISUSED = 1, 32
#: A figure pylint states against its limit, ``(7/5)``; and a line number in a message's words.
_FIGURE = re.compile(r"\((\d+)/\d+\)")
_LINE = re.compile(r"\bline \d+")
#: One side of a copied block, ``==tests.test_a:[10:16]``: its module, first line and end.
_COPY = re.compile(r"^==([\w.]+):\[(\d+):(\d+)\]$", re.MULTILINE)


class NotJudged(RuntimeError):
    """Nothing was compared: pylint crashed or refused its command, or there are no tests."""


@dataclass(frozen=True)
class Fault:
    """One pylint message, as what makes it the same fault in another tree (``rule``, ``where``,
    ``words``), its figure when pylint states one (``size``, else 0), the file it is in and how
    it is shown."""

    rule: str
    where: str
    words: str
    size: int
    path: str
    shown: str

    @property
    def same(self) -> tuple[str, str, str]:
        """What two trees' faults have in common when they are one fault."""
        return self.rule, self.where, self.words


@dataclass(frozen=True)
class Lint:
    """What pylint says of one tree, or of some of its files: the faults, the lines it finds
    copied, and each group of modules that share some."""

    faults: tuple[Fault, ...] = ()
    copied: int = 0
    sharing: frozenset[tuple[str, ...]] = frozenset()


def _fault(message: dict, lines: Sequence[str]) -> Fault:
    """``message``, of pylint's json2 report, on a file whose text is ``lines``."""
    words, number = message["message"], message["line"]
    figure = _FIGURE.search(words)
    text = lines[number - 1].strip() if 0 < number <= len(lines) else ""
    return Fault(
        rule=message["symbol"],
        where=message["obj"] or text.partition("  # pylint:")[0],
        words=_LINE.sub("line", _FIGURE.sub("", words)),
        size=int(figure.group(1)) if figure else 0,
        path=message["path"],
        shown=f"{message['path']}:{number}: {words} ({message['symbol']})",
    )


def _faults(messages: Iterable[dict], tree: Path) -> tuple[Fault, ...]:
    """``messages``, of pylint's report on ``tree``, each as the :class:`Fault` it is."""
    text: dict[str, list[str]] = {}
    faults = []
    for message in messages:
        path = message["path"]
        if path not in text:
            text[path] = (tree / path).read_text(encoding="utf-8").splitlines()
        faults.append(_fault(message, text[path]))
    return tuple(faults)


def new_faults(before: Lint, after: Lint) -> list[str]:
    """Each fault of ``after`` that ``before`` does not hold, as it is shown, by path and line.

    Faults that are one by :attr:`Fault.same` are paired from the largest figure down, so each
    of ``after``'s must find one of ``before``'s at least its size.  Of those alike, the ones in
    a file that held one already are paired first, so what is left over names the new place.
    """
    held: dict[tuple[str, str, str], list[int]] = defaultdict(list)
    for fault in before.faults:
        held[fault.same].append(fault.size)
    places = {(fault.same, fault.path) for fault in before.faults}
    for sizes in held.values():
        sizes.sort()
    found = []
    for fault in sorted(after.faults,
                        key=lambda one: (-one.size, (one.same, one.path) not in places)):
        sizes = held[fault.same]
        if sizes and sizes[-1] >= fault.size:
            sizes.pop()
        else:
            found.append(fault.shown)
    found.sort()
    if after.copied > before.copied:
        found.append(f"{TESTS} holds {after.copied - before.copied} more copied lines than before "
                     f"({before.copied} to {after.copied}; duplicate-code), and these modules "
                     "share some that did not:")
        found += [f"  {', '.join(names)}" for names in sorted(after.sharing - before.sharing)]
    return found


def _pylint(tree: Path, files: Sequence[str], *options: str) -> list[dict]:
    """Each message of one pylint process on ``files`` of ``tree``, by that tree's
    ``.pylintrc`` and ``options``.

    Raises:
        NotJudged: when pylint crashed, was killed or refused its command.
    """
    # A caller's PYTHONPATH would let one tree's tests import the other's modules.
    env = {name: value for name, value in os.environ.items() if name != "PYTHONPATH"}
    done = subprocess.run(
        [sys.executable, "-m", "pylint", *files, "--output-format=json2", "--score=n", "--jobs=1",
         "--ignore=", "--ignore-patterns=", "--ignore-paths=", *options],
        cwd=tree, env=env, capture_output=True, text=True, check=False)
    if done.returncode < 0 or done.returncode & (_CRASHED | _MISUSED):
        raise NotJudged(f"pylint exited {done.returncode} on {tree}: "
                        f"{(done.stderr or done.stdout).strip()[-2000:]}")
    return json.loads(done.stdout)["messages"]


def _each_file(tree: Path, files: Sequence[str]) -> Lint:
    """Every rule but :data:`_WHOLE_TREE`'s on ``files``, and each fault a disable hides."""
    return Lint(faults=_faults(_pylint(
        tree, files, "--enable=suppressed-message,file-ignored",
        f"--disable={','.join(_WHOLE_TREE)}"), tree))


def _whole_tree(tree: Path, files: Sequence[str]) -> Lint:
    """The rules of :data:`_WHOLE_TREE` on ``files``, all the tests of ``tree``, and each
    comment that disables one."""
    found = _pylint(tree, files, "--disable=all",
                    f"--enable={','.join(_WHOLE_TREE)},locally-disabled")
    copies = [_COPY.findall(one["message"]) for one in found if one["symbol"] == _COPIED]
    return Lint(
        faults=_faults((one for one in found if one["symbol"] == "locally-disabled"
                        and any(rule in one["message"] for rule in _WHOLE_TREE)), tree)
        + tuple(Fault(rule=_CYCLE, where="", words=one["message"], size=0, path="",
                      shown=f"{one['message']} ({_CYCLE})")
                for one in found if one["symbol"] == _CYCLE),
        copied=sum(int(end) - int(first) for copy in copies for _name, first, end in copy),
        sharing=frozenset(tuple(sorted(name for name, _first, _end in copy)) for copy in copies),
    )


def lint(tree: Path, files: Sequence[str], whole: bool) -> Lint:
    """Pylint's word on ``files`` of ``tree``; nothing at all when there are none.  ``whole``
    says they are all its tests, so the rules of :data:`_WHOLE_TREE` are asked too.

    Raises:
        NotJudged: when a pylint process gave no answer.
    """
    batches = -(-len(files) // _BATCH)
    with ThreadPoolExecutor(min(_MOST_JOBS, os.process_cpu_count() or 1)) as at_once:
        # The longest run goes first, so the others fill in beside it.
        overall = at_once.submit(_whole_tree, tree, files) if whole and files else None
        parts = [at_once.submit(_each_file, tree, files[first::batches])
                 for first in range(batches)]
        faults = tuple(fault for part in parts for fault in part.result().faults)
        return Lint(faults) if overall is None else replace(
            overall.result(), faults=faults + overall.result().faults)


def lay(root: Path, commit: str, into: Path) -> None:
    """Lay ``commit``'s files out in ``into``, under the rules ``root``'s working tree holds."""
    archive = into.with_suffix(".tar")
    git(root, "archive", "--format=tar", f"--output={archive}", commit)
    with tarfile.open(archive) as files:
        files.extractall(into, filter="data")
    archive.unlink()
    for name in _RULES:
        ours, theirs = root / name, into / name
        if theirs.is_dir():
            shutil.rmtree(theirs)
        if ours.is_dir():
            shutil.copytree(ours, theirs, ignore=shutil.ignore_patterns("__pycache__"))
        elif ours.exists():
            shutil.copyfile(ours, theirs)


def _landed(root: Path) -> str:
    """The newest ``dev`` commit the checkout at ``root`` holds."""
    return git(root, "merge-base", "HEAD", tracking(DEV)).strip()


def _judged(paths: Iterable[str]) -> list[str]:
    """The test files among ``paths`` this module answers for, in order."""
    return sorted(path for path in paths
                  if path.startswith(TESTS) and path.endswith(".py")
                  and not path.startswith(MANUAL))


def _staged(root: Path) -> tuple[list[str], list[str]]:
    """The test files the staged change takes from ``HEAD``, and those it leaves behind it: a
    file changed is in both, one deleted in the first and one added in the second."""
    names = {kind: _judged(git(root, "diff", "--cached", "--no-renames", "--name-only", "-z",
                               f"--diff-filter={kind}", "HEAD", "--", TESTS).split("\0"))
             for kind in ("MD", "MA")}
    return names["MD"], names["MA"]


def _every(tree: Path) -> list[str]:
    """Every test file ``tree`` holds that this module answers for."""
    return _judged(str(path.relative_to(tree)) for path in (tree / TESTS).rglob("*.py"))


def compare_all(root: Path, base: str) -> list[str]:
    """What all the tests of ``root``'s working tree add to those of the commit ``base``.  The
    two trees are linted in turn, since one takes most of a CI machine's memory.

    Raises:
        NotJudged: when ``root`` holds no test at all.
    """
    ours = _every(root)
    if not ours:
        raise NotJudged(f"{root / TESTS} holds no Python file")
    with tempfile.TemporaryDirectory(prefix=_SCRATCH) as scratch:
        older = Path(scratch) / "older"
        lay(root, base, older)
        return new_faults(lint(older, _every(older), True), lint(root, ours, True))


def compare(root: Path, base: str, before: Sequence[str], after: Sequence[str]) -> list[str]:
    """What the files ``after``, of ``root``'s working tree, add to ``before``, of the commit
    ``base``.  The two are linted side by side, since a commit or an edit waits for them."""
    with tempfile.TemporaryDirectory(prefix=_SCRATCH) as scratch:
        older = Path(scratch) / "older"
        if before:
            lay(root, base, older)
        with ThreadPoolExecutor(2) as at_once:
            return new_faults(*at_once.map(lint, (older, root), (before, after), (False, False)))


def _judge(root: Path, args: argparse.Namespace) -> list[str]:
    """What the change ``args`` names adds to the tests of ``root``."""
    if args.staged:
        # A merge brings what the other branch took in, which was judged as it landed there;
        # CI judges the merge itself.
        if not run(root, "rev-parse", "--quiet", "--verify", "MERGE_HEAD").returncode:
            print("a merge is judged by CI, not at its commit")
            return []
        return compare(root, "HEAD", *_staged(root))
    base = _landed(root)
    if args.file is None:
        return compare_all(root, base)
    files = _judged([args.file])
    held = [path for path in files
            if not run(root, "cat-file", "-e", f"{base}:{path}").returncode]
    return compare(root, base, held, files)


def main(argv: Sequence[str] | None = None, root: Path = REPO) -> int:
    """Judge the tests of ``root`` and print each new fault; the exit status."""
    parser = argparse.ArgumentParser(description="Refuse a lint fault a change adds to tests/.")
    part = parser.add_mutually_exclusive_group()
    part.add_argument("--staged", action="store_true",
                      help="the staged test files alone, against HEAD")
    part.add_argument("--file", help="one test file alone, by its path from the root")
    try:
        found = _judge(root, parser.parse_args(argv))
    except (GitError, NotJudged) as exc:
        print(f"the tests were not judged: {exc}", file=sys.stderr)
        return 2
    if found:
        print("This change adds a lint fault to the tests.  Fix each at its root; a disable "
              "counts as one too:", *found, sep="\n")
        return 1
    print("no new lint fault in the tests")
    return 0


if __name__ == "__main__":
    sys.exit(main())
