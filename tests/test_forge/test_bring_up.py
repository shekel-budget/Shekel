"""The forge is brought up from a frozen copy of its installed set, whole or not at all
(``forge/gitea/programs/``, step#5338).

Each test lays the programs and the approved set out as the package does and runs ``bring-up.sh``
on them, with the state folder a throwaway one: that path, in ``common.sh`` and the compose file,
is the one thing replaced. ``homelab-apply-hold`` is ``forge/host/alone.py`` itself with a
throwaway lock. ``docker`` and ``pacman`` are stand-ins, first on ``PATH``: this docker keeps its
containers in a file and answers what the programs ask of it, and refuses any other command; this
pacman compares each installed file with what was installed. What Docker itself does with a set
(makes Gitea's container again and not the database's, sees one that will not start, leaves one
behind when it is killed) was measured on a throwaway forge, 2026-12-23. pacman's own answer is the
package's test.
"""
from __future__ import annotations

import fcntl
import json
import os
import pathlib
import shutil
import stat
import subprocess
import sys

import pytest
import yaml

ROOT = pathlib.Path(__file__).resolve().parents[2]
GITEA = ROOT / "forge/gitea"
#: The state folder, as ``common.sh`` and the compose file each name it.
_STATE = "/var/lib/homelab-forge"
#: A line in Gitea's settings by which the stand-in's Gitea does not come up.
_BROKEN = "; this Gitea will not start\n"

#: The stand-in for docker. A container is made again when the set it was made from is another and
#: its service mounts a part of the set, as compose makes Gitea's and not the database's.
_DOCKER = '''
import json, pathlib, sys, yaml
STATE, CALLS, BROKEN = pathlib.Path({state!r}), pathlib.Path({calls!r}), {broken!r}
asked = sys.argv[1:]
with CALLS.open("a") as calls:
    calls.write(" ".join(asked) + "\\n")
made = json.loads(STATE.read_text())
UP = ["up", "--detach", "--wait", "--wait-timeout", "180", "--pull", "never"]

def compose(file, does):
    folder = pathlib.Path(file).parent
    services = yaml.safe_load(pathlib.Path(file).read_text())["services"]
    if does == ["config", "--services"]:
        print("\\n".join(services))
    elif does == ["config", "--images"]:
        print("\\n".join(service["image"] for service in services.values()))
    elif does == ["ps", "--all", "--services"]:
        print("\\n".join({{one["service"] for one in made.values()}}))
    elif does == ["ps", "--all", "--quiet"]:
        print("\\n".join(made))
    elif does == UP:
        up(folder, services)
    else:
        sys.exit(f"docker compose {{does}}: not expected")

def up(folder, services):
    if any(one["state"] == "created" for one in made.values()):
        sys.exit("container has no healthcheck configured")
    for name, service in services.items():
        [now] = [key for key, one in made.items() if one["service"] == name]
        mounts = any(volume.startswith("./") for volume in service["volumes"])
        if mounts and made[now]["set"] != str(folder):
            del made[now]
            now = f"{{name}}-{{len(CALLS.read_text().splitlines())}}"
            made[now] = {{"service": name, "image": service["image"], "set": str(folder)}}
        broken = mounts and BROKEN in (folder / "config/app.ini").read_text()
        made[now]["state"] = "restarting" if broken else "healthy"
    STATE.write_text(json.dumps(made))
    if any(one["state"] != "healthy" for one in made.values()):
        sys.exit("container gitea is unhealthy")

if asked[:2] == ["compose", "--file"]:
    compose(asked[2], asked[3:])
elif asked[:3] == ["inspect", "--format", "{{{{.Config.Image}}}}"]:
    print("\\n".join(made[key]["image"] for key in asked[3:]))
elif asked == ["ps", "--all", "--quiet", "--filter", "label=com.docker.compose.project=gitea",
               "--filter", "status=created"]:
    print("\\n".join(key for key, one in made.items() if one["state"] == "created"))
elif asked[0] == "rm":
    STATE.write_text(json.dumps({{key: one for key, one in made.items() if key not in asked[1:]}}))
else:
    sys.exit(f"docker {{asked}}: not expected")
'''

#: The stand-in for pacman: exit 1, naming each file that is not as it was installed.
_PACMAN = '''
import json, pathlib, sys
if sys.argv[1:] != ["-Qkk", "homelab-forge"]:
    sys.exit(f"pacman {{sys.argv[1:]}}: not expected")
altered = [path for path, held in json.loads(pathlib.Path({record!r}).read_text()).items()
           if pathlib.Path(path).read_bytes() != held.encode("latin-1")]
if altered:
    sys.exit("\\n".join(f"warning: homelab-forge: {{path}} (SHA256 checksum mismatch)"
                        for path in altered))
'''

#: homelab-apply-hold: the program itself, with its lock in the test's folder.
_HOLD = '''
import pathlib, sys
sys.path.insert(0, {host!r})
import alone
alone.LOCK = pathlib.Path({lock!r})
alone.main(sys.argv[1:])
'''


class Forge:
    """The installed package, its state folder and the containers standing, all in one folder."""

    def __init__(self, root: pathlib.Path):
        """Install the package, with Gitea's data in place and its two containers made from
        another folder, as they are before the forge first runs from a set."""
        self.installed = root / "usr/lib/homelab-forge"
        self.set = self.installed / "set"
        self.state = root / "state"
        self.sets = self.state / "sets"
        self.door = root / "door/lock"
        self.calls = root / "docker-calls"
        self.record = root / "installed.json"
        self.containers_file = root / "containers.json"
        (self.state / "data").mkdir(parents=True)
        (self.state / "data/gitea.txt").touch()
        self.door.parent.mkdir()
        self.calls.touch()
        self._lay_out()
        bin_dir = root / "bin"
        bin_dir.mkdir()
        for name, text in {
                "docker": _DOCKER.format(state=str(self.containers_file), calls=str(self.calls),
                                         broken=_BROKEN),
                "pacman": _PACMAN.format(record=str(self.record)),
                "homelab-apply-hold": _HOLD.format(host=str(ROOT / "forge/host"),
                                                   lock=str(self.door))}.items():
            (bin_dir / name).write_text(f"#!{sys.executable} -B\n{text}", encoding="utf-8")
            (bin_dir / name).chmod(0o755)
        self.environment = {**os.environ, "PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}"}
        services = yaml.safe_load((self.set / "docker-compose.yml").read_text())["services"]
        self.stand({name: {"service": name, "image": service["image"], "set": "/a/clone",
                           "state": "healthy"} for name, service in services.items()})

    def _lay_out(self) -> None:
        """The programs, and the set beside them, as the package installs them."""
        self.set.mkdir(parents=True)
        for program in (GITEA / "programs").glob("*.sh"):
            shutil.copy2(program, self.installed)
        shutil.copy2(GITEA / "docker-compose.yml", self.set)
        for folder in ("config", "secret-check"):
            shutil.copytree(GITEA / folder, self.set / folder)
        (self.set / "secret-check/gitleaks").write_text("the pinned build\n", encoding="utf-8")
        for path in (self.installed / "common.sh", self.set / "docker-compose.yml"):
            text = path.read_text(encoding="utf-8")
            assert _STATE in text, path
            path.write_text(text.replace(_STATE, str(self.state)), encoding="utf-8")
        self.install()

    def install(self, path: str | None = None, text: str = "") -> None:
        """Have pacman hold the package as it now is, with ``text`` first added to the set's file
        ``path`` when one is named."""
        if path is not None:
            with (self.set / path).open("a", encoding="utf-8") as file:
                file.write(text)
        self.record.write_text(json.dumps({
            str(file): file.read_bytes().decode("latin-1")
            for file in self.installed.rglob("*") if file.is_file()}), encoding="utf-8")

    def stand(self, containers: dict[str, dict[str, str]]) -> None:
        """Have ``containers`` be the ones Docker holds."""
        self.containers_file.write_text(json.dumps(containers), encoding="utf-8")

    def containers(self) -> dict[str, dict[str, str]]:
        """The containers Docker holds, by id."""
        return json.loads(self.containers_file.read_text(encoding="utf-8"))

    def gitea(self) -> dict[str, str]:
        """Gitea's one container."""
        [one] = [one for one in self.containers().values() if one["service"] == "gitea"]
        return one

    def bring_up(self, *arguments: str, **how: float) -> subprocess.CompletedProcess[str]:
        """Run ``bring-up.sh``, its exit status unchecked."""
        return subprocess.run((str(self.installed / "bring-up.sh"), *arguments), check=False,
                              capture_output=True, text=True, env=self.environment, **how)

    def comes_up(self) -> pathlib.Path:
        """Bring it up, which must succeed; the set Gitea then runs from."""
        done = self.bring_up()
        assert done.returncode == 0, done.stderr
        assert self.gitea()["state"] == "healthy"
        return pathlib.Path(self.gitea()["set"])

    def current(self) -> pathlib.Path:
        """The set the state folder names as the one Gitea last came up whole from."""
        return (self.sets / "current").resolve(strict=True)


@pytest.fixture(name="forge")
def _forge(tmp_path):
    """A ``Forge`` with the package installed, not yet brought up from a set."""
    return Forge(tmp_path)


def _held(folder: pathlib.Path) -> dict[str, tuple[int, bytes | None]]:
    """Each path in ``folder``, and ``folder`` itself, to its mode and, for a file, its content."""
    return {str(path.relative_to(folder)): (stat.S_IMODE(path.stat().st_mode),
                                            path.read_bytes() if path.is_file() else None)
            for path in (folder, *folder.rglob("*"))}


def _refused(forge: Forge, *said: str) -> None:
    """Bringing it up exits 1, says each of ``said``, and leaves the containers and the current
    set as they were, having asked Docker to change nothing."""
    before = forge.containers()
    current = os.path.lexists(forge.sets / "current") and forge.current()
    forge.calls.write_text("", encoding="utf-8")
    done = forge.bring_up()
    assert done.returncode == 1, done.stdout
    for line in said:
        assert line in done.stderr, done.stderr
    assert forge.containers() == before
    assert (os.path.lexists(forge.sets / "current") and forge.current()) == current
    changing = [call for call in forge.calls.read_text(encoding="utf-8").splitlines()
                if " up " in call or call.startswith("rm ")]
    assert not changing


def test_gitea_comes_up_from_a_frozen_copy_of_the_installed_set(forge):
    """Gitea's container is made from a folder of ``sets/`` holding every file of the installed
    set, byte for byte and mode for mode, never from the folder pacman writes; that set is the
    current one and the only one. A file the package then changes is not changed in it."""
    installed = _held(forge.set)

    frozen = forge.comes_up()

    assert frozen.parent == forge.sets
    assert _held(frozen) == installed
    assert forge.current() == frozen
    assert sorted(path.name for path in forge.sets.iterdir()) == sorted([frozen.name, "current"])
    assert str(forge.set) not in forge.calls.read_text(encoding="utf-8")
    forge.install("secret-check/known-findings", "# another\n")
    assert _held(frozen) == installed


def test_a_set_already_up_is_left_as_it_is(forge):
    """Run again on the same set, as at each boot, it makes no container again and no other set."""
    frozen = forge.comes_up()
    before = forge.containers()

    assert forge.comes_up() == frozen
    assert forge.containers() == before
    assert forge.current() == frozen


@pytest.mark.parametrize("change", ["content", "mode", "name"])
def test_a_changed_set_is_another_and_the_old_one_goes(forge, change):
    """A file whose content, mode or name alone changed makes a set of another name, which Gitea is
    made again from; the database's container stays, and the set before is removed."""
    before = forge.comes_up()
    database = [key for key, one in forge.containers().items() if one["service"] == "db"]
    known = forge.set / "secret-check/known-findings"
    if change == "content":
        forge.install("secret-check/known-findings", "# another\n")
    elif change == "mode":
        known.chmod(0o600)
    else:
        known.rename(known.with_name("known"))
        forge.install()

    after = forge.comes_up()

    assert after != before
    assert not before.exists()
    assert [key for key, one in forge.containers().items() if one["service"] == "db"] == database


def test_a_file_cut_short_is_never_run(forge):
    """While pacman finds a file of the package changed, as an install cut short leaves one, the
    set is not frozen: the secret check cut after 144 lines, which passes a push holding a key
    (measured 2026-12-22), never reaches Gitea."""
    forge.comes_up()
    check = forge.set / "secret-check/pre-receive.sh"
    lines = check.read_text(encoding="utf-8").splitlines(keepends=True)
    check.write_text("".join(lines[:144]), encoding="utf-8")
    sets = sorted(forge.sets.iterdir())

    _refused(forge, "pacman does not find the package homelab-forge whole",
             f"{check} (SHA256 checksum mismatch)")

    assert sorted(forge.sets.iterdir()) == sets


def test_no_set_is_frozen_during_an_install(forge):
    """While another holds the lock every install holds, it refuses: an install may be writing the
    set's files. Once the lock is let go, it comes up."""
    with forge.door.open("w", encoding="utf-8") as door:
        fcntl.flock(door, fcntl.LOCK_EX)
        _refused(forge, "homelab-apply-hold: refused:")
    assert forge.comes_up() == forge.current()


def test_what_a_dead_run_left_of_a_set_is_never_used(forge):
    """A copy cut short by a run that died has no set's name, and the next run removes it."""
    partial = forge.sets / ".partial"
    partial.mkdir(parents=True)
    (partial / "docker-compose.yml").write_text("cut short", encoding="utf-8")

    frozen = forge.comes_up()

    assert _held(frozen) == _held(forge.set)
    assert not partial.exists()


def test_an_empty_data_folder_is_refused(forge):
    """With nothing in Gitea's data folder it refuses, naming it: Gitea would start on no
    repositories beside a full database."""
    (forge.state / "data/gitea.txt").unlink()
    _refused(forge, f"{forge.state}/data is empty", "put a copy back first")


@pytest.mark.parametrize("gone", [("gitea",), ("db",), ("db", "gitea")])
def test_a_missing_container_is_refused(forge, gone):
    """With no container of a service, it refuses, naming each: a copy is part-way back, or none
    ever was, and PostgreSQL would start on an empty volume."""
    forge.stand({key: one for key, one in forge.containers().items()
                 if one["service"] not in gone})
    _refused(forge, f"no container is made for {', '.join(gone)}, ", "put a copy back first")


@pytest.mark.parametrize("service", ["gitea", "db"])
def test_a_moved_pin_is_never_brought_up(forge, service):
    """A set that pins another image than the container runs is refused, both named: a new version
    is an upgrade's to bring up."""
    forge.comes_up()
    compose = forge.set / "docker-compose.yml"
    text = compose.read_text(encoding="utf-8")
    now = yaml.safe_load(text)["services"][service]["image"]
    moved = now[:-64] + "0" * 64
    compose.write_text(text.replace(now, moved), encoding="utf-8")
    forge.install()
    _refused(forge, "upgrade it", now, moved)


def test_a_set_that_does_not_come_up_gives_way_to_the_one_before(forge):
    """When Gitea does not start from the new set, it is brought up again from the set before,
    which stays the current one, and the run fails, naming both. homelab-apply then runs it a
    second time, to the same end. Once the set is put right, it comes up and both others go."""
    before = forge.comes_up()
    forge.install("config/app.ini", _BROKEN)

    for _ in range(2):
        done = forge.bring_up()

        assert done.returncode == 1, done.stdout
        assert "the forge did not come up from" in done.stderr
        assert f"so it runs from the one before it, {before}." in done.stderr
        assert forge.gitea() == {"service": "gitea", "image": forge.gitea()["image"],
                                 "set": str(before), "state": "healthy"}
        assert forge.current() == before

    settings = forge.set / "config/app.ini"
    settings.write_text(settings.read_text(encoding="utf-8").replace(_BROKEN, "; put right\n"),
                        encoding="utf-8")
    forge.install()
    after = forge.comes_up()
    assert sorted(path.name for path in forge.sets.iterdir()) == sorted([after.name, "current"])


def test_a_first_set_that_does_not_come_up_says_there_is_no_other(forge):
    """With no set before it to go back to, a set that does not come up fails, saying so, and is
    never called the current one."""
    forge.install("config/app.ini", _BROKEN)

    done = forge.bring_up()

    assert done.returncode == 1
    assert "there is no other set to bring it up from" in done.stderr
    assert not os.path.lexists(forge.sets / "current")


def test_a_forge_that_comes_up_from_neither_set_says_so(forge):
    """When the set before does not come up either, the run fails, saying the forge is down."""
    before = forge.comes_up()
    with (before / "config/app.ini").open("a", encoding="utf-8") as settings:
        settings.write(_BROKEN)
    forge.install("config/app.ini", f"; another\n{_BROKEN}")

    done = forge.bring_up()

    assert done.returncode == 1
    assert f"nor from the set before it, {before}." in done.stderr


def test_a_container_a_dead_run_never_started_is_removed(forge):
    """The container a killed run made and never started, on which compose's next ``up`` fails, is
    removed, so this run brings the new set up."""
    containers = forge.containers()
    forge.stand({**containers, "left": {**containers["gitea"], "state": "created"}})

    frozen = forge.comes_up()

    assert forge.current() == frozen
    assert "left" not in forge.containers()


def test_it_waits_for_its_turn(forge):
    """While the forge's lock is held, as the nightly copy holds it with Gitea stopped, it asks
    Docker nothing and does not give up; once the lock is let go, it comes up."""
    with (forge.state / "lock").open("w", encoding="utf-8") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        with pytest.raises(subprocess.TimeoutExpired):
            forge.bring_up(timeout=1)
        assert forge.calls.read_text(encoding="utf-8") == ""
    assert forge.comes_up() == forge.current()


def test_it_takes_no_argument(forge):
    """An argument is a usage error, and Docker is asked nothing."""
    done = forge.bring_up("--now")
    assert done.returncode == 2
    assert "usage: bring-up.sh" in done.stderr
    assert forge.calls.read_text(encoding="utf-8") == ""


def test_the_set_names_no_folder_but_its_own_and_the_state_folder():
    """Each file or folder the compose file mounts is a part of the set, beside it, or root's state
    folder, the one ``common.sh`` names: none is a path another account can write."""
    compose = yaml.safe_load((GITEA / "docker-compose.yml").read_text(encoding="utf-8"))
    mounted = [volume.split(":")[0] for service in compose["services"].values()
               for volume in service["volumes"]]
    paths = [path for path in mounted if path not in compose["volumes"]]
    paths += [secret["file"] for secret in compose["secrets"].values()]
    ours = [path for path in paths if path.startswith("./")]
    assert sorted(ours) == ["./config", "./secret-check"]
    assert all((GITEA / path).is_dir() for path in ours)
    assert [path for path in paths if path not in ours
            and not path.startswith(f"{_STATE}/")] == []
    common = (GITEA / "programs/common.sh").read_text(encoding="utf-8")
    assert f"\nstate={_STATE}\n" in common
