"""What an apply's install changes on the machine, shown to Josh before he approves it.

The diff is written from what each re-packed package installs (``build.py``), root's reading of the
archive pacman installs, against the machine as it is now.  So it says what the install changes,
never what the commit changed in a repository.  It shows:

- each file and link a package installs that is new, or that changes on the machine in content,
  mode, owner or kind: a text file line by line, any other file by its size and sha256;
- each folder a package makes.  pacman leaves a folder that is there already as it is, and takes a
  link to a folder for the folder, so neither is a change;
- each file and link the installed version of a package holds that no package of the apply does,
  as removed;
- a package that changes nothing, as one line.  The install restarts and starts none of its
  units;
- the units of each package that changes something, which the install restarts if they are
  running, each with its state now.  A template (``NAME@.service``) is no unit, but its instances
  are: it is shown as systemctl's pattern for them, ``NAME@*.service``, with each one running now;
- the units each package that changes something enables (``convention.py``), which the install
  starts if they are not running, each with its state now.  systemd starts what a unit wants only
  when that unit starts, at boot for a target, so a unit a package newly enables would not run
  until then;
- each package pacman's transaction adds from its repositories: a dependency.

Each character of it that a terminal would act on is shown as its escape (``terminal.py``), so no
file's text can hide or rewrite a line Josh approves.
"""

import difflib
import hashlib
import os
import re
import stat
from dataclasses import dataclass
from pathlib import Path

from build import FILE, FOLDER, LINK, Built, Entry
from convention import UNITS
from machine import Machine, named
from refusal import Refusal
from terminal import visible

# The name of a unit a package's file in ``UNITS`` may be, by systemd's rule for one
# (systemd.unit(5)).  Any other file there is not a unit, and systemctl would read its name as
# other units': ``README`` as ``README.service``, and ``*.service`` as every service.
_UNIT = re.compile(r"[\w:.\\-][\w:.\\@-]*"
                   r"\.(?:service|socket|timer|path|mount|automount|swap|target|slice)", re.ASCII)

# The name of a unit that is a template: nothing stands between its first ``@`` and its type.
_TEMPLATE = re.compile(r"([^@]+@)(\.[a-z]+)")

# The folders in ``UNITS`` whose links enable a unit: a link ``UNIT.wants/NAME`` makes UNIT want
# the unit NAME, as ``WantedBy=``, ``RequiredBy=`` and ``UpheldBy=`` make them (systemd.unit(5)).
_ENABLING = (".wants", ".requires", ".upholds")

# The lines of a text file's diff around each change, as git shows them.
_CONTEXT = 3


@dataclass(frozen=True)
class Change:
    """What installing the package ``name`` changes on the machine.

    ``shown`` is the diff's lines for it, unescaped: none when it changes nothing.  ``units`` maps
    each of its units, and each pattern for a template's instances, to its state now: the install
    restarts each that is running.  ``enabled`` maps each unit it enables to its state now: the
    install starts each that is not running.  Both are empty when the package changes nothing.
    """

    name: str
    shown: list[str]
    units: dict[str, str]
    enabled: dict[str, str]


@dataclass(frozen=True)
class Diff:
    """What installing an apply's packages changes on the machine.

    ``changes`` holds each package's, and ``added`` each package pacman's transaction adds from
    its repositories: its name, version and repository.
    """

    changes: list[Change]
    added: list[tuple[str, str, str]]

    def shown(self) -> str:
        """The diff as Josh is shown it, each character a terminal would act on escaped."""
        lines = [] if self.changes else ["the apply installs no package"]
        for change in self.changes:
            if not change.shown:
                lines.append(f"{change.name}: unchanged")
                continue
            lines.append(f"{change.name}:")
            lines += [f"  {line}" for line in change.shown]
            if change.units:
                lines.append("  its units, restarted if running: " + _states(change.units))
            if change.enabled:
                lines.append("  the units it enables, started if not running: "
                             + _states(change.enabled))
        if self.added:
            lines.append("pacman adds, from its repositories:")
            lines += [f"  {name} {version}, from {repository}"
                      for name, version, repository in self.added]
        else:
            lines.append("pacman adds no other package")
        return "\n".join(visible(line) for line in lines)

    def restarted(self) -> list[str]:
        """The units, and the patterns for templates' instances, the install restarts if they are
        running, as Josh is shown them: those of each package it changes."""
        return [unit for change in self.changes for unit in change.units]

    def started(self) -> list[str]:
        """The units the install starts if they are not running, as Josh is shown them: those
        each package it changes enables, each once."""
        return list(dict.fromkeys(unit for change in self.changes for unit in change.enabled))


def diff(built: list[Built], machine: Machine) -> Diff:
    """What installing ``built`` changes on ``machine``.

    Raises Refusal when the machine cannot be read, or pacman cannot plan the install.
    """
    installed = machine.installed()
    installing = {path for package in built for path in package.entries}
    changes = []
    for package in built:
        shown = [line for path, entry in sorted(package.entries.items())
                 for line in _path(machine, path, entry)]
        if package.name in installed:
            shown += [f"/{path}: removed"
                      for path in sorted(machine.files(package.name) - installing)]
        units, enabled = (_units(package), _enabled(package)) if shown else ([], [])
        states = _now(machine, [*units, *enabled])
        changes.append(Change(package.name, shown, {unit: states[unit] for unit in units},
                              {unit: states[unit] for unit in enabled}))
    added = machine.added([package.path for package in built],
                          {package.name for package in built}) if built else []
    return Diff(changes, added)


def _units(package: Built) -> list[str]:
    """The units ``package`` installs: its files and links in ``UNITS`` named as a unit, each
    template as the pattern for its instances, ``NAME@*.service``.

    systemctl reads the pattern when the install restarts it, so an instance that starts after
    Josh is shown the diff is restarted too, as a plain unit that does is.
    """
    folder = f"{UNITS}/"
    units = []
    for path, entry in sorted(package.entries.items()):
        # A name with a ``/``, in a folder below ``UNITS``, is no unit's.
        name = path.removeprefix(folder)
        if entry.kind != FOLDER and path.startswith(folder) and _UNIT.fullmatch(name):
            template = _TEMPLATE.fullmatch(name)
            units.append(f"{template[1]}*{template[2]}" if template else name)
    return units


def _enabled(package: Built) -> list[str]:
    """The units ``package`` enables, each once: the name of each of its links in a folder of
    ``UNITS`` named ``UNIT.wants``, ``UNIT.requires`` or ``UNIT.upholds``.

    systemd takes the unit a link there names by the link's own name, as a template's instance
    ``getty@tty1.service`` links to ``getty@.service``, and ignores an entry there that is not a
    link.
    """
    folder = f"{UNITS}/"
    enabled = set()
    for path, entry in package.entries.items():
        # A path with no folder below ``UNITS`` has no name, which is no unit's.
        wanting, _, name = path.removeprefix(folder).partition("/")
        if (entry.kind == LINK and path.startswith(folder) and wanting.endswith(_ENABLING)
                and _UNIT.fullmatch(name)):
            enabled.add(name)
    return sorted(enabled)


def _now(machine: Machine, units: list[str]) -> dict[str, str]:
    """Each of ``units`` to its state now, as Josh is shown it: a pattern's, which no unit's name
    can be, is each instance running with its own, or that none is.

    Raises Refusal when systemd cannot say.
    """
    patterns = [unit for unit in units if "*" in unit]
    plain = list(dict.fromkeys(unit for unit in units if "*" not in unit))
    return (machine.states(plain) if plain else {}) | {
        pattern: ", ".join(f"{unit} {state}" for unit, state in machine.running(pattern).items())
        or "none running" for pattern in patterns}


def _states(states: dict[str, str]) -> str:
    """Each unit of ``states`` with its state now: ``alpha.service (now inactive)``."""
    return ", ".join(f"{unit} (now {state})" for unit, state in states.items())


def _path(machine: Machine, path: str, entry: Entry) -> list[str]:
    """The diff's lines for the ``entry`` a package installs at ``path``: none when the machine
    holds it already.

    Raises Refusal when the machine's path cannot be read.
    """
    where = machine.root / path
    found = _found(where, path)
    if found is None:
        return [f"/{path}: a new {_described(entry)}", *_indented(_new_content(entry))]
    if entry.kind == FOLDER and (stat.S_ISDIR(found.st_mode) or (
            stat.S_ISLNK(found.st_mode) and os.path.isdir(where))):
        return []
    if entry.kind == FILE and stat.S_ISREG(found.st_mode):
        changed = [*_mode(found, entry), *_owner(machine, found)]
        now = _read(where, found, path)
        if now != entry.content:
            changed += _content(now, entry.content)
    elif entry.kind == LINK and stat.S_ISLNK(found.st_mode):
        now = _readlink(where, path)
        changed = [] if now == entry.content else [
            f"its target {_target(now)} becomes {_target(entry.content)}"]
        changed += _owner(machine, found)
    else:
        return [f"/{path}: {_kind(where, found, path)} on the machine, becomes a "
                f"{_described(entry)}", *_indented(_new_content(entry))]
    return [f"/{path}: changed", *_indented(changed)] if changed else []


def _described(entry: Entry) -> str:
    """What ``entry`` is, after its article: ``file, mode 0644``, ``link to TARGET``."""
    if entry.kind == LINK:
        return f"link to {_target(entry.content)}"
    return f"{entry.kind}, mode {entry.mode:04o}"


def _kind(where: Path, found: os.stat_result, path: str) -> str:
    """What the machine holds at ``where``, as ``found`` is: ``a file``, ``a link to TARGET``."""
    if stat.S_ISREG(found.st_mode):
        return "a file"
    if stat.S_ISDIR(found.st_mode):
        return "a folder"
    if stat.S_ISLNK(found.st_mode):
        return f"a link to {_target(_readlink(where, path))}"
    return f"neither a file, a folder nor a link ({stat.filemode(found.st_mode)})"


def _mode(found: os.stat_result, entry: Entry) -> list[str]:
    """A line saying the file ``found`` takes ``entry``'s mode, when that is another."""
    now = stat.S_IMODE(found.st_mode)
    return [] if now == entry.mode else [f"mode {now:04o} becomes {entry.mode:04o}"]


def _owner(machine: Machine, found: os.stat_result) -> list[str]:
    """A line saying ``found`` becomes the owner pacman gives a file, when it has another."""
    if (found.st_uid, found.st_gid) == machine.owner:
        return []
    return [f"owner {named(found.st_uid, found.st_gid)} becomes {named(*machine.owner)}"]


def _new_content(entry: Entry) -> list[str]:
    """What a new ``entry`` holds, when it is a file: its lines, or its size and sha256."""
    return _content(None, entry.content) if entry.kind == FILE else []


def _content(now: bytes | None, new: bytes) -> list[str]:
    """How a file's content ``now`` (None for a new file) becomes ``new``.

    Text, on both sides, is shown line by line as git shows it; anything else by its size and
    sha256.
    """
    now_text = "" if now is None else _text(now)
    new_text = _text(new)
    if now_text is None or new_text is None:
        return [_summary(new) if now is None else f"{_summary(now)}, becomes {_summary(new)}"]
    return _text_diff(now_text, new_text) or ["empty"]


def _text(content: bytes) -> str | None:
    """``content`` as text, or None when it is not: it is not UTF-8, or it holds a NUL."""
    if b"\0" in content:
        return None
    try:
        return content.decode("utf-8")
    except UnicodeDecodeError:
        return None


def _summary(content: bytes) -> str:
    """A file's size and sha256, which stand for content that is not text."""
    return f"{len(content)} bytes, sha256 {hashlib.sha256(content).hexdigest()}"


def _text_diff(now: str, new: str) -> list[str]:
    """The lines of a unified diff of the text ``now`` against ``new``, without its file names.

    A last line with no newline is marked, as git marks it, so a newline added or taken away at
    the end shows.
    """
    shown = []
    # unified_diff's first two lines name the files, which the diff names already.
    for line in list(difflib.unified_diff(_lines(now), _lines(new), n=_CONTEXT, lineterm=""))[2:]:
        if line.startswith("@@") or line.endswith("\n"):
            shown.append(line.removesuffix("\n"))
        else:
            shown += [line, "\\ No newline at end of file"]
    return shown


def _lines(text: str) -> list[str]:
    """``text``'s lines, each with its newline but a last line that has none.

    Only a newline ends a line, so a carriage return stays in its line, where it is shown.
    """
    parts = text.split("\n")
    return [f"{part}\n" for part in parts[:-1]] + ([parts[-1]] if parts[-1] else [])


def _indented(lines: list[str]) -> list[str]:
    """``lines``, each set under the line before them."""
    return [f"  {line}" for line in lines]


def _target(content: bytes) -> str:
    """A link's target, as text."""
    return content.decode("utf-8", "surrogateescape")


def _found(where: Path, path: str) -> os.stat_result | None:
    """What the machine holds at ``where``, which a package installs as ``path``, not followed if
    it is a link: None when it holds nothing.

    Raises Refusal when it cannot be read.
    """
    try:
        return os.lstat(where)
    except (FileNotFoundError, NotADirectoryError):
        return None
    except OSError as error:
        raise Refusal(f"/{path} cannot be read on the machine: {error}") from error


def _read(where: Path, found: os.stat_result, path: str) -> bytes:
    """The content of the file at ``where``, which ``found`` is.

    It is opened without following a link or waiting on a pipe, and read only if it is still the
    file ``found`` is, so no path another account swaps in while it is read is read in its place.
    Raises Refusal when it cannot be read, or is no longer that file.
    """
    try:
        descriptor = os.open(where, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC)
        with open(descriptor, "rb") as opened:
            now = os.fstat(opened.fileno())
            if (now.st_dev, now.st_ino) != (found.st_dev, found.st_ino):
                raise Refusal(f"/{path} changed on the machine while homelab-apply read it")
            return opened.read()
    except OSError as error:
        raise Refusal(f"/{path} cannot be read on the machine: {error}") from error


def _readlink(where: Path, path: str) -> bytes:
    """The target of the link at ``where``, which a package installs as ``path``.

    Raises Refusal when it cannot be read.
    """
    try:
        return os.readlink(os.fsencode(where))
    except OSError as error:
        raise Refusal(f"/{path} cannot be read on the machine: {error}") from error
