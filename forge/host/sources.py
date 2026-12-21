"""The repositories homelab-apply installs from, as root's sources file names them.

The file is ``/etc/homelab-apply/sources``, root's, in TOML.  Each table is one source:

    [shekel]
    url = "https://github.com/shekel-budget/Shekel.git"
    branch = "dev"
    rule = "reachable from branch"

    [homelab]
    url = "ssh://git@github.com/OWNER/homelab.git"
    branch = "main"
    rule = "descends from installed"

- ``url`` is where root fetches the source from.
- ``branch`` is fetched with every apply.  A fetch that would move it backwards, or onto another
  line of history, is refused.
- ``rule`` says which of the source's commits may be installed:
  - ``reachable from branch``: a commit the branch holds, as fetched now.  Shekel's, so only what
    landed in ``dev``, past CI, is installed.
  - ``descends from installed``: a commit whose history holds the one last installed from this
    source, so an approved change is never undone silently (ruling#5335).  The homelab's.  Before
    anything is installed from the source, any of its commits.

A source's name also names its mirror and its key (``fetch.py``), so it is a word of lower-case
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
_KEYS = frozenset({"url", "branch", "rule"})


@dataclass(frozen=True)
class Source:
    """One repository homelab-apply installs from."""

    name: str
    url: str
    branch: str
    rule: str


def read_sources(path: Path) -> list[Source]:
    """The sources the file at ``path`` names, in the order it names them.

    Raises Refusal when the file is missing, is not TOML, names no source, or holds a source
    that is not exactly a url, a branch and a known rule.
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
    return [_source(path, name, table) for name, table in tables.items()]


def _source(path: Path, name: str, table: object) -> Source:
    """The source ``name``, from its ``table`` in the file at ``path``.

    Raises Refusal when it is malformed.
    """
    where = f"the sources file {path}, source {name!r}"
    if not _NAME.fullmatch(name):
        raise Refusal(f"{where}: a name is lower-case letters, digits and hyphens")
    if not isinstance(table, dict):
        raise Refusal(f"{where}: is not a table")
    if set(table) != _KEYS:
        raise Refusal(f"{where}: holds {sorted(table)}, not exactly {sorted(_KEYS)}")
    if not all(isinstance(value, str) and value for value in table.values()):
        raise Refusal(f"{where}: each of {sorted(_KEYS)} is a string that is not empty")
    if not _BRANCH.fullmatch(table["branch"]) or ".." in table["branch"]:
        raise Refusal(f"{where}: {table['branch']!r} is not a branch's name")
    if table["rule"] not in (REACHABLE, DESCENDS):
        raise Refusal(f"{where}: its rule is {REACHABLE!r} or {DESCENDS!r}, "
                      f"not {table['rule']!r}")
    return Source(name, table["url"], table["branch"], table["rule"])
