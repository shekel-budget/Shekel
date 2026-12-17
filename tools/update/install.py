"""Whether uv installs a lock, and which of the packages it moved uv refuses (plan#4406): asked
by the Monday refresh (:mod:`tools.update.refresh`) of the week's lock before it is written.

**The lock does not say.**  What a package needs to be built is in its own source, which uv
reads when it builds it, and ``uv lock`` builds no package whose source states its metadata.
psycopg-c is one, held only as source, and each of its 3.3 releases names one exact setuptools
(3.3.8: 83.0.0; 3.3.9 and 3.3.10: 84.1.0).  ``pyproject.toml`` trusts the build tools it
names alone, by hash (ruling plan#2494), so a release naming another is refused, by the
install and by nothing before it: ``uv lock`` wrote psycopg-c 3.3.9 with exit 0, and every CI
job that installed the driver from that lock failed (2026-12-14).  So uv is asked to install
it, and nothing here reads a source or uv's wording.

**What is installed is every group** (``--all-groups``), so no install set is named here to
keep in step with CI's and the image's, **from nothing**: a directory of its own, deleted
after, holds the project, its venv and uv's cache.  The checkout's ``.venv`` runs the refresh,
and a cache that already holds a package built installs it though its build tool is trusted no
longer (measured 2026-12-16, uv 0.13.8).

**uv names the first package it refuses, in words**, so which were refused is asked rather
than read: each moved package is installed alone, every other left out
(``--no-install-package``).  A package that did not move was installed by ``dev``'s own CI, so
a refusal that none of the moved explains is none of theirs, and fails the refresh
(:class:`InstallError`).

uv's exit status tells a refusal (:data:`REFUSED`) from a question it could not answer (2: the
index out of reach).  A refusal is not always the release's fault: a machine with no
``pg_config`` refuses psycopg-c too (measured 2026-12-16).  The refresh asks again once it has
held a refused package at its old version, which such a machine refuses as well.
"""
from __future__ import annotations

import os
import subprocess
import sys
import tempfile
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path

from tools.quill.door import LOCK, lock_pins
from tools.update.pyproject import PYPROJECT

#: Which of the packages named uv refuses to install from a lock: given the text of
#: ``pyproject.toml``, the lock's and each package it moved, each refused one by name with
#: uv's words.
Refusals = Callable[[str, str, Sequence[str]], Mapping[str, str]]
#: uv's exit status when it refuses what it is asked: ``uv lock`` finding no solution
#: (measured 2026-10-31: pyee required past every playwright's cap), ``uv sync`` failing to
#: build a package, its build tools refused or its build failed, or given a lock out of date
#: with its ``pyproject.toml``, which no lock uv just wrote is (measured 2026-12-16).  It
#: exits 2 when it cannot ask, the index out of reach or an option it does not know (measured
#: 2026-12-16), which is no answer.
REFUSED = 1
#: The file naming the Python a checkout runs, which uv makes a venv from.
_PYTHON = ".python-version"
#: How much of uv's words a pull request's text holds: a failed compile prints its whole log,
#: and GitHub takes no text over 65,536 characters.
_WORDS = 4000


class InstallError(RuntimeError):
    """uv refuses to install a lock and refuses none of the packages it moved; its message is
    uv's words."""


def run_uv(cwd: Path, arguments: Sequence[str],
           environment: Mapping[str, str] | None = None) -> subprocess.CompletedProcess[str]:
    """uv run in ``cwd`` with ``arguments``, and ``environment`` over this process's own: its
    exit status and what it said, copied whole to standard error, the run's log, once it ends
    (a run cut off first logs none of it)."""
    done = subprocess.run(["uv", *arguments], cwd=cwd, env={**os.environ, **(environment or {})},
                          check=False, stderr=subprocess.PIPE, text=True)
    sys.stderr.write(done.stderr)
    return done


def words(stderr: str) -> str:
    """What uv said of a refusal, from its first ``error:`` line on, without the progress
    before it: whole up to :data:`_WORDS` characters, else its start, which names the package,
    and its end, where a failed compile says why."""
    start = next((at for at, line in enumerate(stderr.splitlines())
                  if line.startswith("error:")), 0)
    said = "\n".join(stderr.splitlines()[start:]).strip()
    if len(said) <= _WORDS:
        return said
    half = _WORDS // 2
    return f"{said[:half]}\n[cut here: the refresh's log holds it whole]\n{said[-half:]}"


def installing(root: Path) -> Refusals:
    """A :data:`Refusals` running uv on the Python the checkout at ``root`` names, in a
    directory of its own, which it deletes; the checkout is read and never written.

    It raises :class:`InstallError` when uv refuses the lock and none of the packages named,
    and ``subprocess.CalledProcessError`` when uv fails any other way, uv's words in its
    ``stderr``.
    """
    def refusals(project: str, lock: str, moved: Sequence[str]) -> Mapping[str, str]:
        """Each package of ``moved`` uv refuses to install from ``lock`` and ``project``."""
        with tempfile.TemporaryDirectory() as scratch:
            checkout = Path(scratch, "checkout")
            checkout.mkdir()
            for name, text in ((PYPROJECT, project), (LOCK, lock),
                               (_PYTHON, (root / _PYTHON).read_text(encoding="utf-8"))):
                (checkout / name).write_text(text, encoding="utf-8")

            def refusal(left_out: Sequence[str] = ()) -> str | None:
                """uv's words refusing the lock with each of ``left_out`` not installed, None
                where it installs it."""
                done = run_uv(
                    checkout,
                    ["sync", "--locked", "--all-groups",
                     *(argument for name in left_out
                       for argument in ("--no-install-package", name))],
                    {"UV_CACHE_DIR": str(Path(scratch, "cache")),
                     "UV_PROJECT_ENVIRONMENT": str(Path(scratch, "venv"))})
                if done.returncode == REFUSED:
                    return words(done.stderr)
                done.check_returncode()
                return None

            if (whole := refusal()) is None:
                return {}
            held = sorted({pin.what for pin in lock_pins(lock)})
            found = {name: said for name in moved
                     if (said := refusal([other for other in held if other != name])) is not None}
            if not found:
                raise InstallError(whole)
            return found
    return refusals
