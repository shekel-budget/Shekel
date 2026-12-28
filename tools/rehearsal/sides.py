"""How a side runs (step X-cx's K1b): its deploy step, its boot and a script of its own tree,
each a side probe (``side/``) run by path from the side's worktree under its venv.
:mod:`.rows` runs the first two on each copy, and :mod:`.figures` the first and the last.

THE ENVIRONMENT IS BUILT WHOLE (:func:`side_environment`): nothing of the shell that runs the
kit reaches a side, so an operator's ``DATABASE_URL_APP``, ``VALKEY_PASSWORD`` or
``SHEKEL_FAKE_TODAY`` cannot.  What production gives the app beside its secrets and URLs is read
from the side's own tree (:func:`image_environment`), so a cut that changes it is measured with
it: every ``ENV`` of its ``Dockerfile``'s last stage but ``PATH``, the ``TZ`` the image pins among
them (ruling#3807, ruling#3811), which no compose file sets, and the passkey origin its production
compose file names, which a side's app refuses to start without from task#3488 on; a side from
before it names none and reads none.  The rate-limit store is not read: neither the deploy nor the
boot serves a request, and the app names its store in its own code (task#2634), needing only the
store's password to make its app, so every side is given one no store holds
(:data:`_UNHELD_PASSWORD`).  A script that renders pages in this environment turns the limiter off
first (``tests/figures/read.py``).  That the store serves the app is graded elsewhere: on every
pull request against the real store, and at a release by its check after the deploy
(ruling#2473).

THE CLOCK IS PINNED at ONE instant for every side: noon of the dump's civil day in base's zone,
computed once a run (:func:`pinned_instant`), so a run that crosses midnight deploys every side
on one day.
"""
from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from tools.rehearsal import bench

_SIDE = Path(__file__).resolve().parent / "side"
#: The side probe that runs a side's deploy step under the pinned instant, run by path.
_DEPLOY_PROBE = _SIDE / "deploy.py"
#: The side probe that boots a side's app under the pinned instant, run by path.
_BOOT_PROBE = _SIDE / "boot.py"
#: The side probe that runs a script of the side's own tree under the pinned instant.
_SCRIPT_PROBE = _SIDE / "script.py"
#: The packages every version of this repository's tree holds at its root, so that a script of
#: one side could find another's (:func:`script`).
_OF_THE_TREE = frozenset({"app", "tests", "tools"})
#: The store's password every side is given (``VALKEY_PASSWORD``): the app names its store in
#: its own code and refuses to make its app without the password (task#2634).  No store holds
#: it, so a deploy, which serves no request, that reached for the store would fail rather than
#: pass on a live one: where nothing listens at the code's address the connection fails naming
#: it, and where a store does, the store refuses the password.
_UNHELD_PASSWORD = "rehearsal.invalid"
#: The variable naming the process timezone, which the image pins and the app's civil day is
#: read in where it reads the process clock (ruling#3807).
_TZ = "TZ"
#: The production compose file, and its passkey origin (task#3488).
_COMPOSE = Path("deploy") / "docker-compose.prod.yml"
_COMPOSE_ORIGIN = re.compile(r"^\s+PASSKEY_ORIGIN: (\S+)$", re.MULTILINE)
#: ``PYTHONHASHSEED``, fixed on every side (design s.3 item 5).
_HASH_SEED = "0"
#: Switches python-dotenv off, so ``app/config.py``'s ``load_dotenv()`` reads no ``.env``, as
#: in production, whose image holds none (``.dockerignore``).  Without it a ``.env`` in any
#: directory above the side's worktree (the walk ``find_dotenv()`` makes up to ``/``) would
#: set what this environment leaves unset: ``DATABASE_URL_APP`` first, which the app prefers
#: to ``DATABASE_URL`` and only the deploy step blanks, so the boot would connect where it
#: named.  Honoured by every python-dotenv pinned since 2026-03-21 (1.2.2 on).
_NO_DOTENV = ("PYTHON_DOTENV_DISABLED", "1")
#: What an image's ``Dockerfile`` sets to folders of the image: its venv's programs, and the
#: app's folder, where Python looks for ``app`` (from step#7298).  Each probe puts its side's own
#: tree there itself.
_THE_IMAGES_FOLDERS = frozenset({"PATH", "PYTHONPATH"})
#: How much of a refused deploy's stderr the report quotes.
_QUOTED_LINES = 20


def image_environment(worktree: Path) -> dict[str, str]:
    """What production gives the app beside its secrets and URLs, read from the side's own
    tree: every ``ENV`` of its ``Dockerfile``'s last stage (:func:`bench.dockerfile_environment`),
    the app's ``TZ`` among them, but the two that name the image's own folders
    (:data:`_THE_IMAGES_FOLDERS`), which this machine does not hold; and the
    ``PASSKEY_ORIGIN`` its production compose file names, where it names one: a tree from before
    task#3488 names none, and its app reads none.

    Raises:
        bench.BenchError: when the ``Dockerfile`` cannot be read, sets its environment in a
            form the kit does not read, or sets no ``TZ``, so the zone production runs the
            app in is not known; or when the compose file cannot be read or names more than
            one ``PASSKEY_ORIGIN``.
    """
    image = bench.dockerfile_environment(worktree)
    if _TZ not in image:
        raise bench.BenchError(f"{worktree / 'Dockerfile'} sets no {_TZ}, so the zone "
                               "production runs the app in is not known")
    try:
        compose = (worktree / _COMPOSE).read_text(encoding="utf-8")
    except OSError as exc:
        raise bench.BenchError(f"{worktree} cannot give production's environment: {exc}") \
            from exc
    origins = _COMPOSE_ORIGIN.findall(compose)
    if len(origins) > 1:
        raise bench.BenchError(
            f"{worktree / _COMPOSE} names {len(origins)} PASSKEY_ORIGIN lines, not one")
    environment = {name: value for name, value in image.items()
                   if name not in _THE_IMAGES_FOLDERS}
    if origins:
        environment["PASSKEY_ORIGIN"] = origins[0]
    return environment


def side_environment(state: bench.State, url: str, secret_key: str) -> dict[str, str]:
    """The whole environment a side probe runs in, its deploy, its boot or a script of its
    tree, inheriting nothing: production's (:func:`image_environment`, its passkey origin among
    it), its configuration, the copy's URL, a secret key of the run's, a store password no store
    holds (:data:`_UNHELD_PASSWORD`), the fixed hash seed, python-dotenv switched off
    (:data:`_NO_DOTENV`), and the side's venv first on ``PATH``.

    Raises:
        bench.BenchError: when the side's tree cannot give production's environment.
    """
    return {
        **image_environment(state.worktree),
        "FLASK_ENV": "production",
        "SECRET_KEY": secret_key,
        "DATABASE_URL": url,
        "VALKEY_PASSWORD": _UNHELD_PASSWORD,
        "PYTHONHASHSEED": _HASH_SEED,
        _NO_DOTENV[0]: _NO_DOTENV[1],
        "PATH": os.pathsep.join((str(state.python.parent), "/usr/bin", "/bin")),
    }


def pinned_instant(made: bench.Bench) -> datetime:
    """The one instant every side's clock is pinned at in a run: noon of the dump's civil day
    (:meth:`bench.Listing.noon`) in the zone base's image pins (:func:`image_environment`).

    Raises:
        bench.BenchError: when base's tree cannot give production's environment.
    """
    base = made.made["base"]
    return made.listing.noon(image_environment(base.worktree)[_TZ])


def _probe(probe: Path, state: bench.State, url: str, secret_key: str, moment: datetime
           ) -> str | None:
    """Run the side probe ``probe`` for ``state`` on the copy at ``url``, its clock pinned at
    ``moment``, from the side's worktree under its venv in :func:`side_environment`; None when
    it exits 0, else what it said last.

    Raises:
        bench.BenchError: when the side's interpreter cannot be run, or its tree cannot give
            production's environment.
    """
    done = bench.run([str(state.python), str(probe), moment.isoformat()],
                     side_environment(state, url, secret_key), cwd=state.worktree)
    if not done.returncode:
        return None
    said = (done.stderr or done.stdout).strip().splitlines()[-_QUOTED_LINES:]
    return f"exit {done.returncode}:\n" + "\n".join(said)


def deploy(state: bench.State, url: str, secret_key: str, moment: datetime) -> str | None:
    """Run ``state``'s deploy step on the copy at ``url`` with its clock pinned at ``moment``
    (``side/deploy.py``, by :func:`_probe`); None when it exits 0, else what it said last.

    Raises:
        bench.BenchError: as :func:`_probe`.
    """
    return _probe(_DEPLOY_PROBE, state, url, secret_key, moment)


def boot(state: bench.State, url: str, secret_key: str, moment: datetime) -> str | None:
    """Boot ``state``'s app on the copy at ``url`` with its clock pinned at ``moment`` and
    answer one query (``side/boot.py``, by :func:`_probe`); None when it exits 0, else what it
    said last.

    Raises:
        bench.BenchError: as :func:`_probe`.
    """
    return _probe(_BOOT_PROBE, state, url, secret_key, moment)


@dataclass(frozen=True)
class Copy:
    """One side on one copy of the dump at one instant: whose tree and venv run, the copy's
    URL, the run's secret key, and the moment the clock is pinned at."""

    state: bench.State
    url: str
    secret_key: str
    moment: datetime


def script(copy: Copy, argv: list[str], log: Path) -> frozenset[Path]:
    """Run ``argv``, a script of the side's own tree (its path from the worktree) and its
    arguments, on ``copy`` (``side/script.py``); every file of that tree it ran, each from the
    worktree.  All it printed is in ``log``.

    Raises:
        bench.BenchError: when it exits non-zero, naming its log and quoting none of it, since
            what a script of a production copy says can hold production's figures; when it
            imported a module of this repository's from outside the side's worktree, so what it
            read is not known to be this side's; or as :func:`_probe`.
    """
    state, imported = copy.state, log.with_suffix(".modules")
    with log.open("w", encoding="utf-8") as logged:
        done = bench.run([str(state.python), str(_SCRIPT_PROBE), copy.moment.isoformat(),
                          str(imported), *argv],
                         side_environment(state, copy.url, copy.secret_key), stdout=logged,
                         cwd=state.worktree)
        logged.write(done.stderr)
    if done.returncode:
        raise bench.BenchError(f"{state.name}'s {argv[0]} exited {done.returncode}: {log} says "
                               "why")
    modules = json.loads(imported.read_text(encoding="utf-8"))
    imported.unlink()
    ran = {Path(file) for name, file in modules.items()
           if name.partition(".")[0] in _OF_THE_TREE}
    outside = sorted(str(file) for file in ran if not file.is_relative_to(state.worktree))
    if outside:
        raise bench.BenchError(f"{state.name}'s {argv[0]} ran {', '.join(outside)}, outside its "
                               f"own tree {state.worktree}")
    return frozenset({Path(argv[0]), *(file.relative_to(state.worktree) for file in ran)})
