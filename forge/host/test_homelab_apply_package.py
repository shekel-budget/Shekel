"""homelab-apply's own package, ``packages/homelab-apply``: built from this tree as an apply builds
it, its commands run from the links it installs, every module they import and no other, the
sources file the program reads, and the check's nightly timer.

The package is built once, from a throwaway commit of this tree's ``forge/host`` files and its
``PKGBUILD``, chosen by this tree's own sources file and built by makepkg as the test's account
(``throwaway.directly``).  Its entries are then written into a throwaway root folder, since pacman
under a throwaway database would refuse its dependencies.
"""

import dataclasses
import json
import os
import subprocess
from pathlib import Path

import pytest

from build import FILE, FOLDER, LINK, Built, build
from convention import select
from fetch import fetch
from homelab_apply import SOURCES
from sources import DESCENDS, REACHABLE, Branch, Source, read_sources
from throwaway import Repository, directly

_TREE = Path(__file__).resolve().parents[2]
_NAME = "homelab-apply"
_LIB = "usr/lib/homelab-apply"
_UNITS = "usr/lib/systemd/system"

# Run in the installed tree: the file of each module the commands import from it, and the
# sources file homelab-apply reads.
_IMPORTED = """import json, sys
sys.path.insert(0, sys.argv[1])
import alone, homelab_apply, root_inputs_check
print(json.dumps({"imported": sorted(module.__file__ for module in list(sys.modules.values())
                                     if getattr(module, "__file__", None)
                                     and module.__file__.startswith(sys.argv[1] + "/")),
                  "sources": str(homelab_apply.SOURCES)}))
"""


@dataclasses.dataclass(frozen=True)
class _Installed:
    """The package as built, and the root folder its entries were written into."""

    package: Built
    root: Path


@pytest.fixture(name="installed", scope="module")
def _installed(tmp_path_factory: pytest.TempPathFactory) -> _Installed:
    """The package, built from a commit of this tree on a throwaway Shekel's ``dev``, its entries
    written into a root folder."""
    folder = tmp_path_factory.mktemp("package")
    shekel = Repository(folder / "remote" / "shekel", "dev")
    # main, which the sources file names too, before the commit: dev alone takes it.
    shekel.git("branch", "main")
    files = {f"packages/{_NAME}/PKGBUILD": (_TREE / "packages" / _NAME / "PKGBUILD").read_text(
        encoding="utf-8")}
    files |= {f"forge/host/{path.name}": path.read_text(encoding="utf-8")
              for path in (_TREE / "forge" / "host").iterdir() if path.is_file()}
    commit = shekel.commit("homelab-apply", files)
    # This tree's sources file, but fetching from a throwaway repository for each source.
    remotes = {"shekel": shekel, "homelab": Repository(folder / "remote" / "homelab", "main")}
    sources = [dataclasses.replace(source, url=str(remotes[source.name].path))
               for source in read_sources(SOURCES)]
    fetched = fetch(sources, commit, folder / "mirrors")
    chosen = select(fetched).chosen
    assert chosen == [_NAME]
    built_into = folder / "built"
    built_into.mkdir()
    package = build(fetched, chosen, built_into, directly)[0]
    root = folder / "root"
    for path, entry in sorted(package.entries.items()):
        where = root / path
        where.parent.mkdir(parents=True, exist_ok=True)
        if entry.kind == FOLDER:
            where.mkdir(exist_ok=True)
        elif entry.kind == LINK:
            where.symlink_to(entry.content.decode())
        else:
            where.write_bytes(entry.content)
        if entry.kind != LINK:
            where.chmod(entry.mode)
    return _Installed(package, root)


def test_this_trees_sources_file_says_what_each_branch_installs() -> None:
    """The sources file the package installs names it and the forge's package (step#5338) under
    Shekel's ``dev``, and production's package under its ``main``, each taking commits reachable
    from it: only what landed in ``dev``, past CI, installs the door and the forge, and only what
    was released to ``main`` installs production's files (ruling#5413).  The homelab's ``main``
    installs its alert and its backups (ruling#5885), and an apply never undoes the one before
    it."""
    assert read_sources(SOURCES) == [
        Source("shekel", "https://github.com/shekel-budget/Shekel.git",
               (Branch("dev", REACHABLE, (_NAME, "homelab-forge")),
                Branch("main", REACHABLE, ("homelab-shekel",)))),
        Source("homelab", "ssh://git@github.com/SaltyReformed/homelab.git",
               (Branch("main", DESCENDS, ("homelab-notify", "homelab-backup")),))]


@pytest.mark.parametrize("command", ["homelab-apply", "shekel-install", "root-inputs-check"])
def test_each_command_runs_from_the_link_the_package_installs(
        installed: _Installed, command: str) -> None:
    """Each command, run by its link on the path as sudo runs it, reads its modules from the
    folder the link leads to: it prints its usage, under its own name."""
    ran = subprocess.run([str(installed.root / "usr/bin" / command), "--help"], check=False,
                         capture_output=True, text=True, env={"PATH": "/usr/bin"})
    assert (ran.returncode, ran.stderr) == (0, "")
    assert ran.stdout.startswith(f"usage: {command} ")


def test_the_deploys_launcher_starts_it_by_a_command_the_package_installs(
        installed: _Installed) -> None:
    """What production's launcher hands ``systemd-run`` to start is this package's link to
    ``alone.py``, a program: a launcher naming one no package installs would start no deploy."""
    launcher = (_TREE / "deploy" / "shekel-deploy-launcher.sh").read_text(encoding="utf-8")
    started = launcher.rpartition("\n    -- ")[2].split()[0]
    assert started == "/usr/bin/homelab-apply-hold"
    program = (installed.root / started.lstrip("/")).resolve()
    assert program == (installed.root / _LIB / "alone.py").resolve()
    assert os.access(program, os.X_OK)


def test_the_package_holds_every_module_the_commands_import_and_no_other(
        installed: _Installed) -> None:
    """Every Python file the package installs is one the commands import, and each they
    import from it is there: no test's file, and no module left out.  The sources file
    homelab-apply reads is the one installed beside it."""
    lib = installed.root / _LIB
    ran = subprocess.run(["/usr/bin/python3", "-EsB", "-c", _IMPORTED, str(lib)], check=True,
                         capture_output=True, text=True, env={"PATH": "/usr/bin"})
    found = json.loads(ran.stdout)
    assert found["imported"] == sorted(str(lib / Path(path).name)
                                       for path in installed.package.entries
                                       if path.startswith(f"{_LIB}/") and path.endswith(".py"))
    assert found["sources"] == str((lib / "sources.toml").resolve())
    assert installed.package.entries[f"{_LIB}/sources.toml"].kind == FILE


def test_the_timer_is_enabled_by_the_package_and_runs_the_installed_check(
        installed: _Installed) -> None:
    """The package's link in ``timers.target.wants`` leads to its timer, and the timer's
    service runs the check the package installs, by the path sudo and systemd find it at."""
    entries = installed.package.entries
    assert entries[f"{_UNITS}/timers.target.wants/root-inputs-check.timer"].content == (
        b"../root-inputs-check.timer")
    assert entries[f"{_UNITS}/root-inputs-check.timer"].kind == FILE
    service = entries[f"{_UNITS}/root-inputs-check.service"].content.decode().splitlines()
    assert [line for line in service if line.startswith("ExecStart=")] == [
        "ExecStart=/usr/bin/root-inputs-check"]
    assert (installed.root / "usr/bin/root-inputs-check").resolve() == (
        installed.root / _LIB / "root_inputs_check.py").resolve()
