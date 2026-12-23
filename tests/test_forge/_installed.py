"""The forge's package as it is installed, its state folder and the containers standing, in a
test's folder, for the tests of its programs (``forge/gitea/programs/``, step#5338).

The programs and the approved set are laid out as the package lays them out and run as they are,
but for two things replaced in them: the state folder's path, and ``--reflink=always``, since a
test's folder may be on a filesystem with no reflinks. ``homelab-apply-hold`` is
``forge/host/alone.py`` itself with a throwaway lock. ``docker`` (``_docker.py``) and ``pacman``,
which compares each installed file with what was installed, are stand-ins, first on ``PATH``. What
Docker itself does with a set was measured on a throwaway forge, 2026-12-23. pacman's own answer is
the package's test.
"""
from __future__ import annotations

import json
import os
import pathlib
import shutil
import stat
import subprocess
import sys

import yaml

from tests.test_forge._docker import BROKEN, Docker

ROOT = pathlib.Path(__file__).resolve().parents[2]
GITEA = ROOT / "forge/gitea"
#: The state folder, as ``common.sh`` and the live forge's compose file each name it.
STATE = "/var/lib/homelab-forge"
#: Gitea's secrets.
SECRETS = ("secret_key", "internal_token", "jwt_secret")
#: The compose files of a set.
COMPOSE = ("docker-compose.yml", "docker-compose.live.yml", "docker-compose.throwaway.yml")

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

_DOCKER = '''
import runpy, sys
sys.argv = [{docker!r}, {world!r}, *sys.argv[1:]]
runpy.run_path({docker!r}, run_name="__main__")
'''


def held(folder: pathlib.Path) -> dict[str, tuple[int, bytes | None]]:
    """Each path in ``folder``, and ``folder`` itself, to its mode and, for a file, its content."""
    return {str(path.relative_to(folder)): (stat.S_IMODE(path.stat().st_mode),
                                            path.read_bytes() if path.is_file() else None)
            for path in (folder, *folder.rglob("*"))}


class Forge:
    """The installed package, its state folder and the containers standing, all in one folder."""

    def __init__(self, root: pathlib.Path):
        """Install the package, with Gitea's data in place and its two containers made from
        another folder, as they are before the forge first runs from a set."""
        self.root = root
        self.installed = root / "usr/lib/homelab-forge"
        self.set = self.installed / "set"
        self.state = root / "state"
        self.world = root / "docker"
        for folder in (self.state / "data", self.copies, self.door.parent, self.world):
            folder.mkdir(parents=True)
        (self.state / "data/gitea.txt").touch()
        self.calls.touch()
        self.go_wrong()
        self._lay_out()
        bin_dir = root / "bin"
        bin_dir.mkdir()
        self.environment = {**os.environ, "PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}"}
        self.stand_in("docker", _DOCKER.format(docker=str(ROOT / "tests/test_forge/_docker.py"),
                                               world=str(self.world)))
        self.stand_in("pacman", _PACMAN.format(record=str(self.record)))
        self.stand_in("homelab-apply-hold", _HOLD.format(host=str(ROOT / "forge/host"),
                                                         lock=str(self.door)))
        services = yaml.safe_load((self.set / COMPOSE[0]).read_text())["services"]
        self.volume.write_text("the dump", encoding="utf-8")
        self.stand({name: {"project": "gitea", "service": name, "image": service["image"],
                           "name": {"db": "gitea-db"}.get(name, name), "set": "/a/clone",
                           "state": "healthy"} for name, service in services.items()})

    @property
    def sets(self) -> pathlib.Path:
        """The folder of frozen sets."""
        return self.state / "sets"

    @property
    def copies(self) -> pathlib.Path:
        """The folder of nightly copies."""
        return self.state / "copies"

    @property
    def door(self) -> pathlib.Path:
        """The lock ``homelab-apply-hold`` takes."""
        return self.root / "door/lock"

    @property
    def calls(self) -> pathlib.Path:
        """The file of every command Docker was given."""
        return self.world / "calls"

    @property
    def volume(self) -> pathlib.Path:
        """What the live database holds, as ``_docker.py`` keeps it."""
        return self.world / "volume"

    @property
    def record(self) -> pathlib.Path:
        """What pacman holds of the package: each file, and what was installed as it."""
        return self.root / "installed.json"

    def stand_in(self, command: str, text: str) -> None:
        """Have the Python ``text`` be ``command`` for the programs."""
        path = self.root / "bin" / command
        path.write_text(f"#!{sys.executable} -B\n{text}", encoding="utf-8")
        path.chmod(0o755)

    def _lay_out(self) -> None:
        """The programs, and the set beside them, as the package installs them."""
        self.set.mkdir(parents=True)
        for program in (GITEA / "programs").glob("*.sh"):
            shutil.copy2(program, self.installed)
        for file in COMPOSE:
            shutil.copy2(GITEA / file, self.set)
        for folder in ("config", "secret-check"):
            shutil.copytree(GITEA / folder, self.set / folder)
        (self.set / "secret-check/gitleaks").write_text("the pinned build\n", encoding="utf-8")
        for path, here, there in (
                (self.installed / "common.sh", STATE, str(self.state)),
                (self.set / COMPOSE[1], STATE, str(self.state)),
                (self.installed / "backup.sh", "--reflink=always", "--reflink=auto")):
            text = path.read_text(encoding="utf-8")
            assert here in text, path
            path.write_text(text.replace(here, there), encoding="utf-8")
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

    def pin(self, *services: str) -> list[str]:
        """Have the installed set pin another image for each of ``services``; those images."""
        compose = self.set / COMPOSE[0]
        text = compose.read_text(encoding="utf-8")
        moved = []
        for service in services:
            now = yaml.safe_load(text)["services"][service]["image"]
            moved.append(now[:-64] + "0" * 64)
            text = text.replace(now, moved[-1])
        compose.write_text(text, encoding="utf-8")
        self.install()
        return moved

    def furnish(self) -> None:
        """Give the forge the empty repository josh/one.git and Gitea's secrets, and have
        ``check-gitea.sh``, which needs a running Gitea, be a stand-in that notes its arguments
        and its token in ``noted``, and fails once ``broken`` is there."""
        subprocess.run(("git", "init", "-q", "--bare",
                        self.state / "data/git/repositories/josh/one.git"), check=True)
        (self.state / "secrets").mkdir()
        for name in SECRETS:
            (self.state / "secrets" / name).write_text(f"the {name}", encoding="utf-8")
        (self.installed / "check-gitea.sh").write_text(
            f'#!/bin/bash\nprintf "%s\\n" "$@" "$GITEA_TOKEN" >{self.root}/noted\n'
            f"! [[ -e {self.root}/broken ]]\n", encoding="utf-8")
        self.install()

    def go_wrong(self, **faults: object) -> None:
        """Have ``faults`` alone go wrong in Docker, by the names ``_docker.py`` asks for, an
        underscore for each space."""
        (self.world / "faults.json").write_text(json.dumps(
            {name.replace("_", " "): fault for name, fault in faults.items()}), encoding="utf-8")

    def stand(self, containers: dict[str, dict[str, str]]) -> None:
        """Have ``containers`` be the ones Docker holds."""
        (self.world / "containers.json").write_text(json.dumps(containers), encoding="utf-8")

    def containers(self) -> dict[str, dict[str, str]]:
        """The containers Docker holds, by id."""
        return Docker(self.world).containers()

    def one(self, name: str = "gitea") -> dict[str, str]:
        """The live forge's container called ``name``, Gitea's when none is said."""
        [one] = [one for one in self.containers().values() if one["name"] == name]
        return one

    def run(self, program: str, *arguments: object, **how: object) -> subprocess.CompletedProcess:
        """Run the installed ``program``, its exit status unchecked; ``how`` is subprocess's."""
        return subprocess.run((str(self.installed / program), *map(str, arguments)), check=False,
                              capture_output=True, text=True,
                              **{"env": self.environment, **how})

    def comes_up(self) -> pathlib.Path:
        """Bring it up, which must succeed; the set Gitea then runs from."""
        done = self.run("bring-up.sh")
        assert done.returncode == 0, done.stderr
        assert self.one()["state"] == "healthy"
        return pathlib.Path(self.one()["set"])

    def current(self) -> pathlib.Path:
        """The set the state folder names as the one Gitea last came up whole from."""
        return (self.sets / "current").resolve(strict=True)

    def asked(self) -> list[str]:
        """Each command Docker was given, in order."""
        return self.calls.read_text(encoding="utf-8").splitlines()


__all__ = ["BROKEN", "COMPOSE", "GITEA", "ROOT", "SECRETS", "STATE", "Forge", "held"]
