"""The repositories homelab-apply installs from, as root's sources file names them.

The file is ``sources.toml``, in TOML, beside the program: the package homelab-apply installs it,
root's, from ``forge/host/sources.toml`` (``homelab_apply.SOURCES``).  Each table is one source, a
repository, and each table under its ``branches`` one branch it installs from (ruling#5478):

    [shekel]
    url = "https://github.com/shekel-budget/Shekel.git"

    [shekel.branches.dev]
    rule = "reachable from branch"
    packages = ["homelab-apply", "homelab-forge"]

    [shekel.branches.main]
    rule = "reachable from branch"
    packages = ["homelab-shekel"]

    [homelab]
    url = "ssh://git@github.com/OWNER/homelab.git"

    [homelab.branches.main]
    rule = "descends from installed"
    packages = ["homelab-notify", "homelab-backup"]

- ``url`` is where root fetches the source from.
- ``account``, which a source need not have, says ``url`` is a folder on this host and whose it
  is, by number: that account's git reads the folder, and root's never does (``mirror.py``).
  Gitea's folder is read so, never by the port Gitea answers on, which any account here may take
  while Gitea is down (step#4380).  No branch of such a source has the rule ``descends from
  installed``, since root would write into that account's folder to move it.
- Each branch is fetched with every apply.  A fetch that would move it backwards, or onto another
  line of history, is refused.
- A branch's ``rule`` says which of the source's commits it takes:
  - ``reachable from branch``: a commit the branch holds, as fetched now.  Shekel's, so only what
    landed in ``dev``, past CI, is installed.
  - ``descends from installed``: a commit whose history holds the one last installed from the
    branch, so an approved change is never undone silently (ruling#5335), and the branch's
    newest commit.  Once the commit is installed, root moves the branch to it at the source, with
    root's key, so the repository holds what the machine runs (ruling#5336); the move is never
    forced, so it would drop no commit.  The homelab's.  Before anything is installed from the
    branch, any commit that descends from it.
- A branch's ``packages`` are the names of the packages it may install.  An apply installs, of
  the packages the commit holds, those named by a branch that takes the commit, and leaves out the
  rest (``convention.select``).  So the installed file, never the commit being applied, says what
  each branch installs: a ``dev`` commit never installs what only ``main`` may.  Each package is
  named once in the file, so no two branches install the same package.
- A package's name begins ``homelab-`` (``PREFIX``), as no name in this host's repositories does
  (measured 2026-12-22).  pacman knows a package by its name alone, and ranks a homelab version,
  ``rCOUNT.ID``, below every numeric one.  So the next ``pacman -Syu`` would replace a homelab
  package named ``restic`` with Arch's, with no apply, as it would one that a repository's package
  ``replaces``, or needs a newer version of.

A source's name also names its mirror and its key (``mirror.py``), so it is a word of lower-case
letters, digits and hyphens.
"""

import re
import tomllib
from dataclasses import dataclass
from pathlib import Path

from refusal import Refusal

REACHABLE = "reachable from branch"
DESCENDS = "descends from installed"

_NAME = re.compile(r"[a-z][a-z0-9-]*")
# A branch's name as a fetch's refspec takes it: no ``:``, ``+``, ``*`` or ``..`` to change what
# the fetch means.
_BRANCH = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*(?:/[A-Za-z0-9][A-Za-z0-9._-]*)*")
# How the name of each package homelab-apply installs begins, and no repository's package's does.
PREFIX = "homelab-"
# Such a package's name, as makepkg takes it.
_PACKAGE = re.compile(rf"{PREFIX}[a-z0-9][a-z0-9@._+-]*")
_SOURCE_KEYS = frozenset({"url", "branches"})
_ACCOUNT = "account"
_BRANCH_KEYS = frozenset({"rule", "packages"})


@dataclass(frozen=True)
class Branch:
    """A branch of a source that homelab-apply installs from: the ``rule`` a commit keeps for it
    to take the commit, and the ``packages`` it may install."""

    name: str
    rule: str
    packages: tuple[str, ...]


@dataclass(frozen=True)
class Source:
    """One repository homelab-apply installs from, and the branches it installs from.

    ``account`` is the number of the account, and of its group, whose folder ``url`` is: None when
    ``url`` is no such folder.
    """

    name: str
    url: str
    branches: tuple[Branch, ...]
    account: int | None = None


def read_sources(path: Path) -> list[Source]:
    """The sources the file at ``path`` names, in the order it names them.

    Raises Refusal when the file is missing, is not TOML, names no source, holds a source or a
    branch that is malformed, or names a package twice.
    """
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as error:
        raise Refusal(f"the sources file {path} cannot be read: {error}") from error
    try:
        tables = tomllib.loads(text)
    except tomllib.TOMLDecodeError as error:
        raise Refusal(f"the sources file {path} is not TOML: {error}") from error
    if not tables:
        raise Refusal(f"the sources file {path} names no source")
    sources = [_source(path, name, table) for name, table in tables.items()]
    naming: dict[str, str] = {}
    for source in sources:
        for branch in source.branches:
            for package in branch.packages:
                here = f"{source.name}'s {branch.name}"
                if package in naming:
                    raise Refusal(f"the sources file {path} names the package {package} twice, "
                                  f"under {naming[package]} and {here}: a package installs from "
                                  f"one branch")
                naming[package] = here
    return sources


def _source(path: Path, name: str, table: object) -> Source:
    """The source ``name``, from its ``table`` in the file at ``path``.

    Raises Refusal when it is malformed.
    """
    where = f"the sources file {path}, source {name!r}"
    if not _NAME.fullmatch(name):
        raise Refusal(f"{where}: a name is lower-case letters, digits and hyphens")
    if not isinstance(table, dict):
        raise Refusal(f"{where}: is not a table")
    if set(table) - {_ACCOUNT} != _SOURCE_KEYS:
        raise Refusal(f"{where}: holds {sorted(table)}, not exactly {sorted(_SOURCE_KEYS)}, with "
                      f"or without {_ACCOUNT!r}")
    if not isinstance(table["url"], str) or not table["url"]:
        raise Refusal(f"{where}: its url is a string that is not empty")
    if not isinstance(table["branches"], dict) or not table["branches"]:
        raise Refusal(f"{where}: its branches are a table holding at least one branch")
    source = Source(name, table["url"], tuple(
        _branch(where, branch, branch_table)
        for branch, branch_table in table["branches"].items()), table.get(_ACCOUNT))
    if _ACCOUNT in table:
        _check_account(where, source)
    return source


def _check_account(where: str, source: Source) -> None:
    """Raise Refusal unless ``source``, which ``where`` says and which gives an account, is a
    folder an account other than root's owns, and root moves none of its branches."""
    # A bool is an int to Python, and TOML's true is no account's number.
    number = isinstance(source.account, int) and not isinstance(source.account, bool)
    if not number or source.account <= 0:
        raise Refusal(f"{where}: its account is the number of one other than root, "
                      f"not {source.account!r}")
    if not source.url.startswith("/"):
        raise Refusal(f"{where}: gives an account, so its url is that account's folder, "
                      f"an absolute path, not {source.url!r}")
    if moved := [branch.name for branch in source.branches if branch.rule == DESCENDS]:
        raise Refusal(f"{where}: gives an account, so none of its branches has the rule "
                      f"{DESCENDS!r}, by which root would write into its folder: "
                      f"{', '.join(moved)}")


def _branch(where: str, name: str, table: object) -> Branch:
    """The branch ``name``, from its ``table`` in the source ``where`` says.

    Raises Refusal when it is malformed.
    """
    where = f"{where}, branch {name!r}"
    if not _BRANCH.fullmatch(name) or ".." in name:
        raise Refusal(f"{where}: is not a branch's name")
    if not isinstance(table, dict):
        raise Refusal(f"{where}: is not a table")
    if set(table) != _BRANCH_KEYS:
        raise Refusal(f"{where}: holds {sorted(table)}, not exactly {sorted(_BRANCH_KEYS)}")
    if table["rule"] not in (REACHABLE, DESCENDS):
        raise Refusal(f"{where}: its rule is {REACHABLE!r} or {DESCENDS!r}, "
                      f"not {table['rule']!r}")
    packages = table["packages"]
    if not isinstance(packages, list) or not all(
            isinstance(package, str) and _PACKAGE.fullmatch(package) for package in packages):
        raise Refusal(f"{where}: its packages are a list of names, each {PREFIX}NAME, which "
                      f"no repository's package has, so that pacman never takes one for another: "
                      f"not {packages!r}")
    return Branch(name, table["rule"], tuple(packages))
