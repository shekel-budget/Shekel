"""What root acts on: each path root-inputs-check checks, and why root acts on it.

- **systemd's units,** as systemd itself reports them on its bus, drop-ins included:
  - each loaded unit's file, its drop-ins and the file it was made from: systemd reads each as
    root, and one of them names the account the unit runs as;
  - each command that runs as root: its unit runs as root (``User=`` is root or unset, and no
    ``DynamicUser=``), or the command is marked to (``+`` or ``!``).  Its program, and every
    absolute path its command line names;
  - of each unit that runs as root: its ``EnvironmentFile=``, the sources of its
    ``LoadCredential=`` and ``LoadCredentialEncrypted=``, its ``WorkingDirectory=`` and its
    ``ReadWritePaths=``.
- **sudo's path:** each entry of ``/usr/local/bin`` and ``/usr/local/sbin``, which come first on
  it.
- **pacman's hooks:** each hook file, and every absolute path its ``Exec`` names.
- **The login screen:** sddm's settings, each entry of the theme they choose, and the files of the
  fonts fontconfig lists, which it draws with (ruling#5527).
- **Scripts:** every absolute path a script among the programs names, and the same of each
  script among those, in turn.

What Arch installs is trusted (ruling#5526): a file of a package that a key pacman trusts had
signed when pacman installed it, which ``pacman -Qkk`` finds unchanged, is itself listed, but what
it names is not followed.  So a unit whose file and drop-ins are all Arch's, a hook file of Arch's
and a script of Arch's are listed, and their commands, settings and the paths they name are not.
Everything else is followed: a file no package holds, a package nobody signed, as the homelab's
own and one built on this host are, whatever name it has, and an Arch unit the homelab changes
with a drop-in.

A path a command line or a script names that is an executable file or a script is a program:
root runs it.  A socket's, mount's or swap's command is read without its ``+`` or ``!``, which
systemd reports only for a service's, so one in a unit that does not run as root is not listed.
"""

import configparser
import os
import re
import stat
from dataclasses import dataclass

from machine import Machine
from refusal import Refusal
from walk import on, walk

# The folders first on sudo's path (sudoers(5), secure_path), whose every entry root may run.
LOCAL = ("/usr/local/sbin", "/usr/local/bin")

# sddm's settings, in the order it reads them, each overriding those before (sddm.conf(5)), and
# where it keeps its themes when they do not say (measured: ``sddm --example-config``).
_SDDM = ("/usr/lib/sddm/sddm.conf.d", "/etc/sddm.conf.d")
_SDDM_FILE = "/etc/sddm.conf"
_THEMES = "/usr/share/sddm/themes"

# An absolute path in a command line or a script: a ``/`` that does not follow a part of a word,
# a variable, another ``/``, a ``.`` or a ``~``, then the parts of the path.
_PATH = re.compile(r"(?<![\w$}/.~\\])/[\w.@+,%=-]+(?:/[\w.@+,%=-]+)*")

# The D-Bus types of a unit's commands: with their marks (a service's ``ExecStartEx``), and
# without them (any unit's ``ExecStart``).
_MARKED, _UNMARKED = "a(sasasttttuii)", "a(sasbttttuii)"

# The marks that run a command as root, whatever its unit's account: ``+`` and ``!``.
_AS_ROOT = frozenset({"privileged", "no-setuid"})


@dataclass(frozen=True)
class Input:
    """A path root acts on: ``source`` says why, and ``program`` whether root runs it."""

    source: str
    path: str
    program: bool


def inputs(machine: Machine) -> list[Input]:
    """Everything root acts on, on ``machine``.

    Raises Refusal when systemd, pacman or fontconfig cannot say what it is.
    """
    arch = _Arch(machine)
    found = [*_units(machine, arch), *_local(machine), *_hooks(machine, arch),
             *_login_screen(machine)]
    return found + _scripts(machine, arch, found)


class _Arch:
    """Which files on a machine are Arch's: a package installed signed holds each, unchanged."""

    def __init__(self, machine: Machine) -> None:
        """Read which of ``machine``'s packages were signed when they were installed."""
        self.machine = machine
        self.signed = machine.signed()

    def of(self, paths: list[str]) -> set[str]:
        """Those of ``paths`` that name, their links followed, a file that is Arch's.

        Raises Refusal when pacman cannot say.
        """
        ends = {path: walk(self.machine.root, path).end for path in paths}
        files = {path: end.path for path, end in ends.items()
                 if end is not None and stat.S_ISREG(end.found.st_mode)}
        packaged = self.machine.packaged(sorted(set(files.values())))
        return {path for path, file in files.items() if file in packaged
                and packaged[file][0] in self.signed and not packaged[file][1]}


def _units(machine: Machine, arch: _Arch) -> list[Input]:
    """What systemd's units have root act on: what a unit that is all Arch's runs is not
    followed."""
    found = []
    followed: list[tuple[list[str], list[Input]]] = []
    for row in machine.call("/org/freedesktop/systemd1", "org.freedesktop.systemd1.Manager",
                            "ListUnits")[0]:
        defining, files, runs = _unit(machine, row[0], row[6])
        found += files
        if runs:
            followed.append((defining, runs))
    trusted = arch.of(sorted({file for defining, _ in followed for file in defining}))
    for defining, runs in followed:
        # A unit with no file of its own, made at run time, is no package's.
        if not defining or not set(defining) <= trusted:
            found += runs
    return found


def _unit(machine: Machine, name: str, path: str) -> tuple[list[str], list[Input], list[Input]]:
    """The unit ``name``, at ``path`` on systemd's bus: the files that define it (its own file and
    drop-ins), what root reads of its files, and what it has root run, read or write."""
    # Every property of each of the unit's interfaces: its type and its value.
    properties = machine.call(path, "org.freedesktop.DBus.Properties", "GetAll", "s", "")[0]
    values = {key: value["data"] for key, value in properties.items()}
    types = {key: value["type"] for key, value in properties.items()}
    defining = [file for file in [values.get("FragmentPath", ""), *values.get("DropInPaths", [])]
                if file]
    files = [Input(f"{name}'s unit file", file, False)
             for file in [*defining, values.get("SourcePath", "")] if file]
    as_root = values.get("User", "") in ("", "root", "0") and not values.get("DynamicUser")
    runs = []
    for key, kind in types.items():
        if kind == _MARKED or (kind == _UNMARKED and f"{key}Ex" not in types):
            for command in values[key]:
                if as_root or (kind == _MARKED and set(command[2]) & _AS_ROOT):
                    runs += _named(machine, f"{name} {key.removesuffix('Ex')}",
                                   " ".join([command[0], *command[1]]))
    # Only a unit that runs a process has these settings: a service, socket, mount or swap.
    if as_root and "EnvironmentFiles" in values:
        runs += [Input(f"{name} {key}", setting, False) for key, setting in _settings(values)]
    return defining, files, runs


def _settings(values: dict[str, object]) -> list[tuple[str, str]]:
    """Each path a unit that runs as root reads or writes by its settings, by its setting."""
    named = [("EnvironmentFile", path) for path, _ in values["EnvironmentFiles"]]
    named += [(key, source) for key in ("LoadCredential", "LoadCredentialEncrypted")
              for _, source in values[key]]
    named += [("WorkingDirectory", values["WorkingDirectory"])]
    named += [("ReadWritePaths", path) for path in values["ReadWritePaths"]]
    # Each may be marked, in systemd's report, as one it may miss (``-``, ``!``) or as below the
    # unit's own root folder (``+``).  A credential's source that is not a path is in systemd's
    # own store.
    return [(key, path.lstrip("-+!")) for key, path in named if path.lstrip("-+!")[:1] == "/"]


def _local(machine: Machine) -> list[Input]:
    """Each entry of the folders first on sudo's path."""
    found = []
    for folder in LOCAL:
        where = on(machine.root, folder)
        if where.is_dir():
            found += [Input(folder, f"{folder}/{name}", True)
                      for name in sorted(os.listdir(where))]
    return found


def _hooks(machine: Machine, arch: _Arch) -> list[Input]:
    """Each of pacman's hook files, and what the ``Exec`` of each that is not Arch's names."""
    files = []
    for folder in machine.hook_folders():
        where = on(machine.root, folder)
        if where.is_dir():
            files += [f"{folder}/{name}" for name in sorted(os.listdir(where))
                      if name.endswith(".hook")]
    found = [Input("pacman's hooks", path, False) for path in files]
    trusted = arch.of(files)
    for path in files:
        end = walk(machine.root, path).end
        if path not in trusted and end is not None and stat.S_ISREG(end.found.st_mode):
            found += _named(machine, f"pacman hook {path}",
                            _exec(on(machine.root, end.path).read_text("utf-8", "replace")))
    return found


def _exec(hook: str) -> str:
    """What the hook file's text ``hook`` has pacman run: its ``[Action]``'s ``Exec``."""
    section = command = ""
    for line in hook.splitlines():
        line = line.strip()
        if line.startswith("[") and line.endswith("]"):
            section = line[1:-1]
        key, equals, value = line.partition("=")
        if section == "Action" and equals and key.strip() == "Exec":
            command = value.strip()
    return command


def _login_screen(machine: Machine) -> list[Input]:
    """sddm's settings files, the fonts' files, and each entry of the theme the settings choose."""
    files = []
    for folder in _SDDM:
        where = on(machine.root, folder)
        if where.is_dir():
            files += [f"{folder}/{name}" for name in sorted(os.listdir(where))
                      if name.endswith(".conf")]
    files.append(_SDDM_FILE)
    files = [path for path in files if on(machine.root, path).is_file()]
    settings = configparser.ConfigParser(interpolation=None, strict=False)
    # Its names are read as written, not lowered.
    settings.optionxform = str
    for path in files:
        try:
            settings.read_string(on(machine.root, path).read_text("utf-8", "replace"), path)
        except configparser.Error as error:
            raise Refusal(f"sddm's settings {path} cannot be read: {error}") from error
    found = [Input("the login screen's settings", path, False) for path in files]
    found += [Input("the login screen's fonts", path, False) for path in machine.font_files()]
    current = settings.get("Theme", "Current", fallback="")
    if not current:
        return found
    theme = f"{settings.get('Theme', 'ThemeDir', fallback='') or _THEMES}/{current}"
    found.append(Input("the login screen's theme", theme, False))
    end = walk(machine.root, theme).end
    if end is not None and stat.S_ISDIR(end.found.st_mode):
        top = on(machine.root, end.path)
        for folder, folders, names in os.walk(top, onerror=_unreadable):
            below = os.path.normpath(f"{theme}/{os.path.relpath(folder, top)}")
            found += [Input("the login screen's theme", f"{below}/{name}", False)
                      for name in sorted([*folders, *names])]
    return found


def _unreadable(error: OSError) -> None:
    """Raise Refusal for the folder ``error`` says cannot be listed."""
    raise Refusal(f"{error.filename} cannot be listed: {error.strerror}") from error


def _scripts(machine: Machine, arch: _Arch, found: list[Input]) -> list[Input]:
    """What each script among the programs ``found`` that is not Arch's names, and each such
    script among those names, in turn."""
    named: list[Input] = []
    pending = [entry.path for entry in found if entry.program]
    read = set()
    while pending:
        ends = [end.path for end in (walk(machine.root, path).end for path in pending)
                if end is not None and end.path not in read and _is_script(machine, end.path)]
        read.update(ends)
        trusted = arch.of(ends)
        pending = []
        for script in dict.fromkeys(ends):
            if script not in trusted:
                more = _named(machine, f"script {script}",
                              on(machine.root, script).read_text("utf-8", "replace"))
                named += more
                pending += [entry.path for entry in more if entry.program]
    return named


def _named(machine: Machine, source: str, text: str) -> list[Input]:
    """Each absolute path ``text``, from ``source``, names, once each: a program when it is an
    executable file or a script."""
    paths = list(dict.fromkeys(_PATH.findall(text)))
    return [Input(source, path, _runs(machine, path)) for path in paths]


def _runs(machine: Machine, path: str) -> bool:
    """Whether ``path`` names, its links followed, an executable file or a script."""
    end = walk(machine.root, path).end
    return end is not None and stat.S_ISREG(end.found.st_mode) and (
        bool(end.found.st_mode & 0o111) or _is_script(machine, end.path))


def _is_script(machine: Machine, path: str) -> bool:
    """Whether the file at ``path``, which no link leads through, begins ``#!``."""
    where = on(machine.root, path)
    if not where.is_file():
        return False
    try:
        with where.open("rb") as opened:
            return opened.read(2) == b"#!"
    except OSError as error:
        raise Refusal(f"{path} cannot be read: {error.strerror}") from error
