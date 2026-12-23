"""The forge's package, ``packages/homelab-forge`` (step#5338): built by homelab-apply's own build,
what it installs and as what, and what pacman and root-inputs-check find of it once installed.

It is built from this checkout's tree as a commit of a throwaway Shekel's ``dev``
(``forge/host/checkout.py``), as an apply builds it, but for one thing: the release it downloads
is the test's own, whose sha256 stands in the commit's ``tools.txt`` for gitleaks's.  Then it is
installed by the real pacman on a throwaway machine (``forge/host/throwaway.py``), beside a
stand-in for each package it depends on.  How the programs behave is ``tests/test_forge``'s, which
run the layout this test holds the package to.  It needs Arch's ``makepkg`` and ``pacman``, which
CI's tools job installs.
"""

import dataclasses
import hashlib
import io
import os
import re
import shlex
import shutil
import stat
import subprocess
import tarfile
from collections.abc import Callable
from pathlib import Path

import pytest
import yaml

from build import FOLDER, Built, build
from checkout import ROOT, as_held, committed, fields, folders, link, seen
from convention import UNITS, select
from inputs import inputs
from machine import Machine
from root_inputs_check import check
from throwaway import directly, install, new_machine, service, stranger, units

from tests.test_forge.installed_tree import GITEA, PINNED_BUILD, STATE, held, lay_out

HERE = Path(__file__).resolve().parent

#: The package's name, its folder's by homelab-apply's convention.
NAME = HERE.name

#: Where the package puts its programs, and the approved set beside them.
LIB = f"usr/lib/{NAME}"
SET = f"{LIB}/set"

#: The tmpfiles entries that make the state folder.
TMPFILES = f"usr/lib/tmpfiles.d/{NAME}.conf"

#: The list of pinned downloads, the one home of gitleaks's pin.
TOOLS = "forge/ci-inputs/tools.txt"

#: The commands, each a link to a program.
COMMANDS = {f"usr/bin/{NAME}-{name}": f"../lib/{NAME}/{name}.sh"
            for name in ("put-back", "upgrade")}

#: The units the package enables, each by its own link in a target's folder, as homelab-apply's
#: convention says, by what the link points to.
ENABLED = {f"{UNITS}/{target}.target.wants/{unit}": f"../{unit}" for target, unit in (
    ("multi-user", "homelab-forge.service"),
    ("timers", "gitea-backup.timer"),
    ("timers", "gitea-restore-check.timer"))}


@dataclasses.dataclass(frozen=True)
class Packaged:
    """The package, built, and each address its build asked for."""

    built: Built
    asked: list[str]


def _pin() -> tuple[str, str]:
    """gitleaks's sha256 and address, as the tree's list of downloads gives them."""
    [pin] = [line.split() for line in (ROOT / TOOLS).read_text(encoding="utf-8").splitlines()
             if line.startswith("gitleaks ")]
    return pin[1], pin[2]


def _release(path: Path) -> None:
    """Make a release like gitleaks's at ``path``: the program, and a file no one installs."""
    with tarfile.open(path, "w:gz") as archive:
        for name, mode, text in (("README.md", 0o644, "a readme\n"),
                                 ("gitleaks", 0o755, PINNED_BUILD)):
            info = tarfile.TarInfo(name)
            info.mode, info.size = mode, len(text)
            archive.addfile(info, io.BytesIO(text.encode()))


def _packaged(folder: Path, altered: dict[str, str]) -> Packaged:
    """The package, built in ``folder`` from this checkout's tree with the text of each file
    ``altered`` names replaced, its download a release of the test's own."""
    release = folder / "release"
    _release(release)
    pinned, _ = _pin()
    tools = (ROOT / TOOLS).read_text(encoding="utf-8").replace(
        pinned, hashlib.sha256(release.read_bytes()).hexdigest())
    asked = []

    def sandbox(command: list[str], environment: dict[str, str], network: bool) -> list[str]:
        """The command line that runs ``command``: as the test, or, where it is given the
        network, one that notes the address it asks for and prints the release."""
        if not network:
            return directly(command, environment, network)
        asked.append(command[-1])
        return ["/usr/bin/cat", str(release)]

    fetched = committed(folder, "dev", {TOOLS: tools} | altered).fetched
    assert select(fetched).chosen == ["homelab-apply", NAME]
    made = folder / "built"
    made.mkdir()
    return Packaged(build(fetched, [NAME], made, sandbox)[0], asked)


@pytest.fixture(name="packaged", scope="module")
def _as_the_tree_holds_it(tmp_path_factory: pytest.TempPathFactory) -> Packaged:
    """The package, built from the tree."""
    return _packaged(tmp_path_factory.mktemp("packaged"), {})


@pytest.fixture(name="run_here", scope="module")
def _run_here(tmp_path_factory: pytest.TempPathFactory) -> tuple[Built, Path]:
    """The package, built with its state folder one of the test's own, and that folder, so its
    programs can be run as pacman installs them."""
    folder = tmp_path_factory.mktemp("run-here")
    common = (GITEA / "programs/common.sh").read_text(encoding="utf-8")
    assert STATE in common
    state = folder / "state"
    altered = {"forge/gitea/programs/common.sh": common.replace(STATE, str(state))}
    return _packaged(folder, altered).built, state


@pytest.fixture(name="installed")
def _installed(tmp_path: Path) -> Callable[[Built], Machine]:
    """Installs a package on a throwaway machine by pacman, with what it depends on."""
    def installed(built: Built) -> Machine:
        """The machine, with ``built`` and a stand-in for each package it depends on."""
        machine = new_machine(tmp_path / "machine")
        depends = [stranger(tmp_path, name, "1-1") for name in fields(built)["depend"]]
        install(machine, [*depends, built])
        return machine
    return installed


@dataclasses.dataclass(frozen=True)
class Here:
    """The package installed on a throwaway machine, to run its programs on: its ``root``, its
    ``state`` folder, empty, and the programs' environment, in which ``pacman`` is that
    machine's and ``homelab-apply-hold`` is refused its lock."""

    root: Path
    state: Path
    environment: dict[str, str]

    def run(self, path: str, *arguments: str) -> subprocess.CompletedProcess[str]:
        """Run the installed program at ``path``, its exit status unchecked."""
        return subprocess.run([str(self.root / path), *arguments], check=False, text=True,
                              capture_output=True, env=self.environment)

    def frozen(self) -> list[Path]:
        """Each frozen set in the state folder."""
        return list((self.state / "sets").glob("*"))


@pytest.fixture(name="here")
def _here(run_here: tuple[Built, Path], installed: Callable[[Built], Machine],
          tmp_path: Path) -> Here:
    """The package installed, with an empty state folder."""
    built, state = run_here
    shutil.rmtree(state, ignore_errors=True)
    state.mkdir()
    machine = installed(built)
    programs = tmp_path / "bin"
    programs.mkdir()
    for name, text in (("pacman", f'exec {shlex.join(machine.commands.pacman)} "$@"'),
                       ("homelab-apply-hold", "exit 1")):
        (programs / name).write_text(f"#!/bin/sh\n{text}\n", encoding="utf-8")
        (programs / name).chmod(0o755)
    return Here(machine.root, state, {"PATH": f"{programs}:/usr/bin", "LC_ALL": "C"})


def _text(packaged: Packaged, path: str) -> str:
    """The text of the file the package installs at ``path``."""
    return packaged.built.entries[path].content.decode("utf-8")


def _settings(packaged: Packaged, unit: str) -> dict[str, str]:
    """The settings of the installed ``unit``, each named once in it, but ``Documentation``."""
    lines = [line.partition("=") for line in _text(packaged, unit).splitlines()
             if line and line[0] not in "#["]
    assert len({key for key, _, _ in lines}) == len(lines), unit
    return {key: value for key, _, value in lines}


def _unit_files(packaged: Packaged) -> list[str]:
    """Each unit file the package installs."""
    return [path for path in packaged.built.entries
            if path.startswith(f"{UNITS}/") and path.endswith((".service", ".timer"))
            and path not in ENABLED]


def test_it_installs_the_forge_as_the_behaviour_tests_run_it_and_nothing_else(
        packaged: Packaged, tmp_path: Path) -> None:
    """Its programs and approved set are the ones ``tests/test_forge`` runs, each file the tree's
    with the mode git records for it, and gitleaks the release's, which any account may run;
    beside them are the forge's units, a link that enables each it should, the two commands and
    the state folder's entries; and each folder is 0755."""
    lay_out(tmp_path / "laid-out")
    expected = {f"{LIB}/{path.relative_to(tmp_path / 'laid-out')}": as_held(path)
                for path in (tmp_path / "laid-out").rglob("*") if path.is_file()}
    expected |= {f"{UNITS}/{path.name}": as_held(path) for path in (GITEA / "programs").iterdir()
                 if path.suffix in (".service", ".timer")}
    expected |= {path: link(target) for path, target in (COMMANDS | ENABLED).items()}
    expected[TMPFILES] = as_held(HERE / f"{NAME}.tmpfiles")
    expected |= folders(expected)
    assert {path: seen(entry) for path, entry in packaged.built.entries.items()} == expected


def test_it_downloads_gitleaks_alone_by_the_one_pin(packaged: Packaged) -> None:
    """Its build asks for the address the tree's list gives gitleaks, and nothing else."""
    _, address = _pin()
    assert packaged.asked == [address]


def test_it_installs_beside_the_alert_and_the_lock_it_uses(packaged: Packaged) -> None:
    """pacman refuses it on a machine without the alert its units name or the lock an install
    holds: it depends on the package of each."""
    assert {"homelab-apply", "homelab-notify"} <= set(fields(packaged.built)["depend"])


def test_the_state_folder_is_roots_and_gitea_s_two_are_its_uids(packaged: Packaged) -> None:
    """The folder the programs keep their state in is root's, a subvolume, which only the group of
    the uid Gitea's container runs as may pass through, and not list; the copies in it are root's
    alone; and Gitea's data and secrets are that uid's, which is the one the programs read them
    as."""
    entries = [line.split() for line in _text(packaged, TMPFILES).splitlines()
               if line and not line.startswith("#")]
    services = yaml.safe_load(_text(packaged, f"{SET}/docker-compose.yml"))["services"]
    runs_as = services["gitea"]["user"]
    uid, gid = runs_as.split(":")
    common = _text(packaged, f"{LIB}/common.sh")
    assert re.findall(r"^state=(.*)$", common, re.MULTILINE) == [STATE]
    assert re.findall(r"--user (\d\S*)", common) == [runs_as]
    assert entries == [["v", STATE, "0710", "root", gid, "-"],
                       ["d", f"{STATE}/data", "0700", uid, gid, "-"],
                       ["d", f"{STATE}/secrets", "0700", uid, gid, "-"],
                       ["d", f"{STATE}/copies", "0700", "root", "root", "-"]]


def test_each_unit_runs_a_program_of_the_package_and_alerts(packaged: Packaged) -> None:
    """Each service runs a program the package installs, by its path, and names the alert; each
    timer starts a service of the package's; and none has an ``[Install]``, by which ``systemctl
    enable`` could add a second link."""
    programs = {f"/{path}" for path, entry in packaged.built.entries.items()
                if path.startswith(f"{LIB}/") and entry.kind != FOLDER and entry.mode & 0o111}
    files = _unit_files(packaged)
    assert len(files) == 5
    for unit in files:
        assert "[Install]" not in _text(packaged, unit).splitlines(), unit
        settings = _settings(packaged, unit)
        if unit.endswith(".timer"):
            assert f"{UNITS}/{settings['Unit']}" in files, unit
        else:
            assert settings["ExecStart"] in programs, unit
            assert settings["OnFailure"] == "notify-failure@%n.service", unit


def test_root_acts_on_nothing_another_account_writes_by_it(
        packaged: Packaged, installed: Callable[[Built], Machine]) -> None:
    """root-inputs-check finds nothing on a machine that runs its units and each of its programs,
    whatever each names: every program is the package's, unchanged, and no path any of them names
    is in a folder of an account's (``/home``) or of the old stack's (``/opt``)."""
    machine = installed(packaged.built)
    given = {}
    for unit in _unit_files(packaged):
        settings = _settings(packaged, unit)
        read = [[settings["EnvironmentFile"], False]] if "EnvironmentFile" in settings else []
        given[Path(unit).name] = service(
            command=shlex.split(settings.get("ExecStart", "")),
            FragmentPath=("s", f"/{unit}"), EnvironmentFiles=("a(sb)", read))
    # The check follows only the paths a unit's command or a script it runs names in full, and
    # these programs name each other through a variable: so each one's text is a command here.
    programs = [path for path in packaged.built.entries if path.endswith(".sh")]
    for path in programs:
        given[f"{Path(path).stem}-text.service"] = service(
            command=["/usr/bin/bash", "-c", _text(packaged, path)])
    units(machine, given)
    named = {entry.path for entry in inputs(machine)}
    assert {STATE, "/etc/restic/offsite.env", f"/{LIB}/backup.sh"} <= named
    assert not [path for path in named if path.startswith(("/home", "/opt", "/mnt", "/tmp"))]
    assert not check(machine)


def test_the_set_is_frozen_as_pacman_installed_it(here: Here) -> None:
    """With each file as pacman installed it, the set is frozen whole: the same files, with the
    same modes, in a folder whose path it prints."""
    done = here.run(f"{LIB}/freeze-set.sh")
    assert (done.returncode, done.stderr) == (0, "")
    [frozen] = here.frozen()
    assert done.stdout == f"{frozen}\n"
    assert held(frozen) == held(here.root / SET)


def _cut(path: Path) -> None:
    """Cut the file at ``path`` in half, as an install stopped part-way leaves one."""
    os.truncate(path, path.stat().st_size // 2)


def _not_executable(path: Path) -> None:
    """Take the right to run the file at ``path`` from every account."""
    path.chmod(stat.S_IMODE(path.stat().st_mode) & ~0o111)


@pytest.mark.parametrize(("harm", "path", "said"), [
    (_cut, f"{SET}/secret-check/pre-receive.sh", "Size mismatch"),
    (Path.unlink, f"{SET}/secret-check/known-findings", "No such file or directory"),
    (_not_executable, f"{SET}/secret-check/gitleaks", "Permissions mismatch"),
    (_cut, f"{LIB}/repositories.sh", "Size mismatch"),
])
def test_no_set_is_frozen_from_a_package_pacman_does_not_find_whole(
        here: Here, harm: Callable[[Path], None], path: str, said: str) -> None:
    """pacman's own check finds a file cut short, one gone and one of another mode, in the set or
    beside it, and then nothing is frozen, so nothing runs by it."""
    harm(here.root / path)
    done = here.run(f"{LIB}/freeze-set.sh")
    assert (done.returncode, done.stdout) == (1, "")
    assert "freeze-set: pacman does not find the package homelab-forge whole" in done.stderr
    assert f"{here.root / path} ({said}" in done.stderr
    assert not here.frozen()


@pytest.mark.parametrize(("command", "arguments", "said"), [
    ("put-back", ["/no/copy"], "/no/copy holds no gitea.dump, so it is not a whole copy."),
    ("upgrade", [], "nothing was changed, and Gitea is as it was."),
])
def test_each_command_finds_its_programs_and_speaks_by_its_own_name(
        here: Here, command: str, arguments: list[str], said: str) -> None:
    """Each command, run by its link on the path, runs with the programs the link leads to: here
    to its first refusal, which begins with the command's own name."""
    done = here.run(f"usr/bin/{NAME}-{command}", *arguments)
    assert (done.returncode, done.stdout) == (1, "")
    assert done.stderr == f"{NAME}-{command}: {said}\n"
