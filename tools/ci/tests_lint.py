"""Refuse a lint fault a change adds to ``tests/``, until the tests hold none (step#2000).

``app/`` and every other Python tree here is held at zero pylint messages.  ``tests/`` was left
out of that in 2026-06 and held 18,508 of them by 2026-12-27, too many to clear in one change
and none of them refused while they are cleared.  So the tests a change brings are linted
beside the tests it lands on, under the same ``.pylintrc``, and a fault the older tests do not
hold is refused (ruling#2003: no new exception, the count only goes down, until it is zero).
**No count is stored**: the older tests are in git, so what they held is worked out each time,
and a rule they hold no fault of is held at zero by the same comparison.  At zero this module
goes, and ``tests/`` takes the command ``app/`` has.

**What it is compared with** is the newest commit on ``dev``'s own line that the change holds
(:func:`_landed`): ``dev``'s tip for a pull request into ``dev``, the cut a release carries, and
for an edit the commit its branch last took from ``dev``.  Both trees are linted with the JUDGED
tree's ``.pylintrc`` and checkers, so a rule the change turns on is a fault of neither side.

**When two faults are one** (:class:`Fault`): the same rule, in the same class and test (or on
the same line of code, where it is in none), in the same words.  No path is part of it, so a
file moved or split adds nothing.  What finds no such fault may still be an old one its author
edited: one of the same rule in the same file, when both are in one test, or when the old test
or line is gone from that file and the new one was not in it.  So a test renamed adds nothing,
and no file gains a fault by it.  An import of private code is known by the private module it
reaches and its file (:data:`_REACH`): pylint places one inside a function by the function and
one at the top by its line, and moving it adds no reach (step#7457).  Pylint's own figure ("Too
many arguments (7/5)") is left out of the words and compared as a number, which may fall and
never rise.

**A disable hides nothing from it.**  Each message a disable comment silences is counted as a
fault of its own (pylint's ``suppressed-message``), so neither a new disable nor a new fault
under an old file-wide one passes; a disable that silences nothing is ``useless-suppression``.
A comment that skips a whole file is a fault too (``file-ignored``), and no setting that would
make pylint skip one is read.  Those accounts are messages a comment could silence in turn, so
one that names any of them is a fault itself (:func:`_blinding`).

**Two rules take the whole tree** (:data:`_WHOLE_TREE`), and pylint reports what they find on
whichever file it read last, so neither is known by its place.  An import cycle is known by the
modules it runs through.  Copied code is one number, the lines pylint finds copied, since it
words the same pair differently from run to run; splitting a file can bring out copies it cannot
see within one file, and they count too.  A disable of either silences no message to count, so
the comment is the fault.

    python -m tools.ci.tests_lint                  # the whole of tests/: CI
    python -m tools.ci.tests_lint --staged         # the staged test files, against HEAD: a commit
    python -m tools.ci.tests_lint --file tests/x.py    # one file: an edit

The last two read the named files alone, so copied code and import cycles are CI's to find, and
in the middle of a merge they leave all to CI, which judges the merge.  Beside an edited file is
read each file that a test in it has left, so a split is no new fault once the old file is cut.
Pylint is handed each file by name, never the folder: it passes over a folder that is no
package without a word, as it did ``tests/manual/``, which has a gate of its own.
Exit status 0 is no new fault, 1 at least one, each printed, and 2 that nothing was judged: a
pylint that crashed or read no file is never a pass.
"""
from __future__ import annotations

import argparse
import ast
import json
import os
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
from collections import defaultdict
from collections.abc import Callable, Hashable, Iterable, Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field, replace
from pathlib import Path

from tools.ci.gitcmd import DEV, GitError, git, run, tracking
from tools.ci.repo_root import REPO

#: What is judged, and the part of it that has a gate of its own.
TESTS, MANUAL = "tests/", "tests/manual/"
#: What the older tree takes from the judged one, so that both answer to the same rules.
_RULES = (".pylintrc", "tools/pylint")
#: The rules pylint can only answer over the whole tree.
_COPIED, _CYCLE = _WHOLE_TREE = ("duplicate-code", "cyclic-import")
#: The rule that a file imports what another package keeps private.  Its words name the module.
_REACH = "shekel-private-module-import"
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
#: The rule a ``suppressed-message`` says a disable silenced.
_SILENCED = re.compile(r"^Suppressed '([\w-]+)'")
#: What pylint's accounts of its disables answer to in a comment: each by name and number, their
#: category, the checker that makes them, and everything at once.
_ACCOUNTS = frozenset(("suppressed-message", "I0020", "useless-suppression", "I0021",
                       "locally-disabled", "I0011", "file-ignored", "I0013", "I", "main", "all"))
#: What a comment tells pylint, which reads on to the next ``;`` or ``#``; and a word of it.
_TOLD, _WORD = re.compile(r"\bpylint:([^;#]+)"), re.compile(r"[\w-]+")
#: What a dotted name is made of; a lambda has none of its own and pylint gives it one.
_NAMED = (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)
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

    @property
    def kind(self) -> tuple[str, str]:
        """Its rule, and the rule it hides when it is a disable's."""
        hidden = _SILENCED.match(self.words)
        return self.rule, hidden.group(1) if hidden else ""


@dataclass(frozen=True)
class Lint:
    """What pylint says of one tree, or of some of its files: the faults, each place in the
    files that hold one (:func:`_places`), and the lines each group of modules shares."""

    faults: tuple[Fault, ...] = ()
    places: Mapping[str, frozenset[str]] = field(default_factory=dict)
    sharing: Mapping[tuple[str, ...], int] = field(default_factory=dict)

    @property
    def copied(self) -> int:
        """The lines pylint finds copied."""
        return sum(self.sharing.values())


def _code(line: str) -> str:
    """``line`` of a file without its margin or a disable at its end."""
    return line.strip().partition("  # pylint:")[0]


def _defined(text: str) -> frozenset[str]:
    """Each class and function of ``text`` by the dotted name pylint gives it; none when it does
    not parse, which is a fault of its own."""
    try:
        inside: list[tuple[str, ast.AST]] = [("", ast.parse(text))]
    except SyntaxError:
        return frozenset()
    names = set()
    while inside:
        outer, node = inside.pop()
        for child in ast.iter_child_nodes(node):
            name = outer
            if isinstance(child, _NAMED):
                name = f"{outer}.{getattr(child, 'name', '<lambda>')}".removeprefix(".")
                names.add(name)
            inside.append((name, child))
    return frozenset(names)


def _places(text: str) -> frozenset[str]:
    """Everywhere in ``text`` a fault can be said to be: its classes, functions and lines."""
    return _defined(text) | {_code(line) for line in text.splitlines()}


def _fault(message: dict, lines: Sequence[str]) -> Fault:
    """``message``, of pylint's json2 report, on a file whose text is ``lines``."""
    words, number = message["message"], message["line"]
    figure = _FIGURE.search(words)
    text = _code(lines[number - 1]) if 0 < number <= len(lines) else ""
    return Fault(
        rule=message["symbol"],
        where=message["obj"] or text,
        words=_LINE.sub("line", _FIGURE.sub("", words)),
        size=int(figure.group(1)) if figure else 0,
        path=message["path"],
        shown=f"{message['path']}:{number}: {words} ({message['symbol']})",
    )


def _lint(messages: Iterable[dict], tree: Path) -> Lint:
    """``messages``, of pylint's report on ``tree``, each as the :class:`Fault` it is, and the
    places of each file they are in."""
    by_path = defaultdict(list)
    for message in messages:
        by_path[message["path"]].append(message)
    faults, places = [], {}
    for path, said in by_path.items():
        text = (tree / path).read_text(encoding="utf-8")
        lines, places[path] = text.splitlines(), _places(text)
        faults += [_fault(message, lines) for message in said]
    return Lint(tuple(faults), places)


def _unpaired(older: Iterable[Fault], newer: Iterable[Fault],
              alike: Callable[[Fault], Hashable]) -> tuple[list[Fault], list[Fault]]:
    """Pair each of ``newer`` with one of ``older`` that ``alike`` says is the same and whose
    figure is no smaller, from the largest down; what is left of each."""
    held = defaultdict(list)
    for fault in sorted(older, key=lambda one: one.size):
        held[alike(fault)].append(fault)
    found = []
    for fault in sorted(newer, key=lambda one: -one.size):
        same = held[alike(fault)]
        if same and same[-1].size >= fault.size:
            same.pop()
        else:
            found.append(fault)
    return [fault for same in held.values() for fault in same], found


def _reach(fault: Fault) -> Hashable:
    """What ``fault`` shares with the same import anywhere in its file, when it is a
    :data:`_REACH`; any other fault shares this with none.  One a disable hides needs no such
    help: pylint places it by its line, wherever that is."""
    return (fault.words, fault.path) if fault.rule == _REACH else fault


def _elsewhere(faults: Iterable[Fault], other: Lint) -> list[Fault]:
    """Those of ``faults`` whose test or line the same file does not hold in ``other``."""
    return [fault for fault in faults
            if fault.path in other.places and fault.where not in other.places[fault.path]]


def new_faults(before: Lint, after: Lint) -> list[str]:
    """Each fault of ``after`` that ``before`` does not hold, as it is shown, by path and line.

    The surest pairs are taken first, so what is left over names the new place: one fault in one
    file, one fault in two files, two of a kind in one test, one import moved within its file,
    and two of a kind in one file whose test or line was renamed.  A fault in none of its file's
    places, as an import cycle is, has no such second chance.
    """
    older, newer = before.faults, after.faults
    for alike in (lambda one: (one.same, one.path), lambda one: one.same,
                  lambda one: (one.kind, one.path, one.where), _reach):
        older, newer = _unpaired(older, newer, alike)
    fresh = _elsewhere(newer, before)
    _gone, added = _unpaired(_elsewhere(older, after), fresh, lambda one: (one.kind, one.path))
    found = sorted(one.shown for one in [*added, *(one for one in newer if one not in fresh)])
    if after.copied > before.copied:
        found.append(f"{TESTS} holds {after.copied - before.copied} more copied lines than before "
                     f"({before.copied} to {after.copied}; duplicate-code), and these modules "
                     "share more than they did:")
        found += [f"  {', '.join(names)} ({before.sharing.get(names, 0)} to {lines})"
                  for names, lines in sorted(after.sharing.items())
                  if lines > before.sharing.get(names, 0)]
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


def _blinding(tree: Path, files: Iterable[str]) -> tuple[Fault, ...]:
    """Each comment in ``files`` that would keep a disable from being counted.  It is read from
    the file, since pylint says nothing of what it silences, and read loosely: every comment
    pylint obeys is seen, and so is a string that spells one."""
    found = []
    for path in files:
        for number, line in enumerate((tree / path).read_text(encoding="utf-8").splitlines(), 1):
            if any("disable" in said and _ACCOUNTS.intersection(_WORD.findall(said))
                   for said in _TOLD.findall(line.partition("#")[2])):
                found.append(Fault(
                    rule="hidden-disable", where=line.strip(), words="", size=0, path=path,
                    shown=f"{path}:{number}: A disable that keeps others from being counted "
                          "(hidden-disable)"))
    return tuple(found)


def _each_file(tree: Path, files: Sequence[str]) -> Lint:
    """Every rule but :data:`_WHOLE_TREE`'s on ``files``, and each fault a disable hides."""
    said = _lint(_pylint(tree, files, "--enable=suppressed-message,file-ignored",
                         f"--disable={','.join(_WHOLE_TREE)}"), tree)
    return replace(said, faults=said.faults + _blinding(tree, files))


def _whole_tree(tree: Path, files: Sequence[str]) -> Lint:
    """The rules of :data:`_WHOLE_TREE` on ``files``, all the tests of ``tree``, and each
    comment that disables one."""
    found = _pylint(tree, files, "--disable=all",
                    f"--enable={','.join(_WHOLE_TREE)},locally-disabled")
    said = _lint((one for one in found if one["symbol"] == "locally-disabled"
                  and any(rule in one["message"] for rule in _WHOLE_TREE)), tree)
    sharing: dict[tuple[str, ...], int] = defaultdict(int)
    for one in found:
        if one["symbol"] == _COPIED:
            copy = _COPY.findall(one["message"])
            sharing[tuple(sorted(name for name, _first, _end in copy))] += sum(
                int(end) - int(first) for _name, first, end in copy)
    cycles = tuple(Fault(rule=_CYCLE, where=one["message"], words="", size=0, path="",
                         shown=f"{one['message']} ({_CYCLE})")
                   for one in found if one["symbol"] == _CYCLE)
    return Lint(said.faults + cycles, said.places, sharing)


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
        said = [part.result() for part in ([overall] if overall else []) + parts]
    return Lint(faults=tuple(fault for one in said for fault in one.faults),
                places={path: places for one in said for path, places in one.places.items()},
                sharing=said[0].sharing if overall else {})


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
    """The newest commit on ``dev``'s own line the checkout at ``root`` holds.  Its merge base
    with ``dev`` may be another: once ``main``'s resync has landed in ``dev`` after a release was
    cut, the last release is as near to both as the cut is, and git names either."""
    since = git(root, "rev-list", "--first-parent", tracking(DEV), "^HEAD").split()
    return git(root, "rev-parse", "--verify",
               f"{since[-1]}^1" if since else tracking(DEV)).strip()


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


def _sources(root: Path, base: str, path: str) -> list[str]:
    """The files of the commit ``base`` that what ``path`` holds in ``root``'s working tree was
    in: ``path`` itself, and each file that a class or function new to ``path`` has left."""
    def then(name: str) -> str:
        held = run(root, "show", f"{base}:{name}")
        return "" if held.returncode else held.stdout

    def now(name: str) -> str:
        return (root / name).read_text(encoding="utf-8") if (root / name).is_file() else ""

    came = _defined(now(path)) - _defined(then(path))
    changed = _judged(git(root, "diff", "--no-renames", "--name-only", "-z", "--diff-filter=MD",
                          base, "--", TESTS).split("\0")) if came else []
    return ([path] if then(path) else []) + [
        name for name in changed
        if name != path and came & (_defined(then(name)) - _defined(now(name)))]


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
    if (args.staged or args.file) and not run(
            root, "rev-parse", "--quiet", "--verify", "MERGE_HEAD").returncode:
        # A merge brings what the other branch took in, which was judged as it landed there.
        print("a merge is judged by CI, not while it is made")
        return []
    if args.staged:
        return compare(root, "HEAD", *_staged(root))
    base = _landed(root)
    if args.file is None:
        return compare_all(root, base)
    path = os.path.relpath((root / args.file).resolve(), root.resolve())
    if not _judged([path]):
        raise NotJudged(f"{args.file} is no test file this gate reads")
    return compare(root, base, _sources(root, base, path), [path])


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
