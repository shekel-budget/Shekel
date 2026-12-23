"""A copy of the forge is checked on a throwaway forge of its own, by the set it is given, and the
weekly test does so with the newest copy off this machine (``forge/gitea/programs/check-copy.sh``
and ``restore-check.sh``, task#6279).

The throwaway forge is ``docker-compose.yml`` with ``docker-compose.throwaway.yml``, which Docker
compose itself renders here. The programs run as the package installs them, with a stand-in for
Docker (``_installed.py``), and one for restic that restores from a folder. ``check-gitea.sh``,
which needs a running Gitea, is a stand-in too. The whole check, and what a throwaway Gitea does on
a copy, was measured on a throwaway forge, 2026-12-23.
"""
from __future__ import annotations

import datetime
import fcntl
import os
import pathlib
import shutil
import subprocess

import pytest
import yaml

from tests.test_forge._installed import BROKEN, COMPOSE, GITEA, STATE, Forge

_SECRETS = ("secret_key", "internal_token", "jwt_secret")
#: Stands in for a program: notes its arguments, and what is asked for of its environment.
_NOTED = '#!/bin/bash\nprintf "%s\\n" "$@" "${{GITEA_TOKEN-}}" >{into}\n'
#: The stand-in for restic: one snapshot of this host, and each restore a copy of a folder.
_RESTIC = '''
import json, pathlib, shutil, socket, sys
FROM = pathlib.Path({offsite!r})
asked = sys.argv[1:]
if asked == ["snapshots", "latest", "--json", "--tag", "docker-stack", "--host",
             socket.gethostname()]:
    print(json.dumps([{{"id": "5a5a"}}] if FROM.is_dir() else []))
elif asked[0] == "restore" and asked[1].startswith("5a5a:") and asked[2] == "--target":
    shutil.copytree(FROM / asked[1].removeprefix("5a5a:/"), asked[3], dirs_exist_ok=True)
else:
    sys.exit(f"restic {{asked}}: not expected")
'''


def _render(*files: str, **environment: str) -> subprocess.CompletedProcess[str]:
    """The forge's compose ``files`` as docker compose renders them, with ``environment`` alone."""
    named = [word for file in files for word in ("--file", str(GITEA / file))]
    return subprocess.run(("docker", "compose", "--env-file", os.devnull, *named, "config"),
                          check=False, capture_output=True, text=True, timeout=60,
                          env={"PATH": os.environ["PATH"], "HOME": os.environ["HOME"],
                               **environment})


def test_a_throwaway_forge_is_the_live_one_with_nothing_of_it():
    """As compose renders it, a throwaway forge has the live one's two services as they are but for
    what follows. It has no network and no port; every volume is its own project's and none stands
    outside it; the folders it mounts are the set's, and the data and secrets it is given; and no
    container has a name, a restart or a watch label, so none is the live one's or outlives it."""
    live = yaml.safe_load(_render(*COMPOSE[:2]).stdout)
    done = _render(COMPOSE[0], COMPOSE[2], THROWAWAY_DATA="/a/copy", THROWAWAY_SECRETS="/its/keys")
    assert done.returncode == 0, done.stderr
    throwaway = yaml.safe_load(done.stdout)

    assert STATE not in done.stdout
    assert (live["name"], throwaway["name"]) == ("gitea", "gitea-restore-check")
    assert set(throwaway["volumes"]) == set(live["volumes"])
    assert all(volume == {"name": f"gitea-restore-check_{key}"}
               for key, volume in throwaway["volumes"].items())
    assert "networks" not in throwaway
    assert sorted(secret["file"] for secret in throwaway["secrets"].values()) == sorted(
        f"/its/keys/{name}" for name in _SECRETS)
    binds = {mount["target"]: mount["source"] for service in throwaway["services"].values()
             for mount in service["volumes"] if mount["type"] == "bind"}
    assert binds == {"/etc/gitea": str(GITEA / "config"), "/var/lib/gitea": "/a/copy",
                     "/srv/secret-check": str(GITEA / "secret-check")}
    only_live = {"container_name", "restart", "labels", "ports", "networks"}
    for name, service in throwaway["services"].items():
        assert service["network_mode"] == "none"
        assert not only_live & set(service)
        its_own = {"network_mode", "volumes"}
        assert ({key: value for key, value in service.items() if key not in its_own}
                == {key: value for key, value in live["services"][name].items()
                    if key not in its_own | only_live})


@pytest.mark.parametrize(("files", "given", "says"), [
    (COMPOSE[:1], (), "undefined secret"),
    ((COMPOSE[0], COMPOSE[2]), ("THROWAWAY_SECRETS",), "needs a data folder of its own"),
    ((COMPOSE[0], COMPOSE[2]), ("THROWAWAY_DATA",), "needs a folder of secrets"),
], ids=["shared-alone", "no-data", "no-secrets"])
def test_compose_refuses_a_forge_that_is_neither(files, given, says):
    """The file every forge shares is refused by itself, and so is a throwaway that is not given
    its data folder, or its secrets."""
    done = _render(*files, **{name: "/a/folder" for name in given})
    assert done.returncode != 0
    assert says in done.stderr


@pytest.fixture(name="forge")
def _forge(tmp_path):
    """A ``Forge`` up from its set, with its secrets, one copy of itself made, and stand-ins for
    ``check-gitea.sh`` and restic."""
    forge = Forge(tmp_path)
    repository = forge.state / "data/git/repositories/josh/one.git"
    subprocess.run(("git", "init", "-q", "--bare", repository), check=True)
    (forge.state / "secrets").mkdir()
    for name in _SECRETS:
        (forge.state / "secrets" / name).write_text(f"the {name}", encoding="utf-8")
    forge.comes_up()
    assert forge.run("backup.sh").returncode == 0
    [forge.copy] = forge.copies.iterdir()
    forge.noted = tmp_path / "noted"
    (forge.installed / "check-gitea.sh").write_text(_NOTED.format(into=forge.noted),
                                                    encoding="utf-8")
    forge.calls.write_text("", encoding="utf-8")
    return forge


@pytest.fixture(name="restored")
def _restored(forge, tmp_path):
    """The copy, restored where the throwaway Gitea may write into it."""
    return pathlib.Path(shutil.copytree(forge.copy, tmp_path / "restored"))


def _check(forge: Forge, copy: pathlib.Path, by: pathlib.Path | None = None,
           **how: object) -> subprocess.CompletedProcess:
    """Run ``check-copy.sh`` on ``copy`` with the live secrets, by its own set or by ``by``."""
    return forge.run("check-copy.sh", copy, forge.state / "secrets", by or copy / "set", **how)


def _left(forge: Forge) -> list[str]:
    """The throwaway forge's containers that stand."""
    return [one["name"] for one in forge.containers().values() if one["project"] != "gitea"]


def test_a_copy_is_checked_by_the_set_it_is_given(forge, restored):
    """Each container of the check is made from the set it is given, the copy's own here, and none
    of the live forge's is asked anything. ``check-gitea.sh`` gets the throwaway Gitea, the
    sessions' account with a token made in it, and every repository of the copy; and nothing of the
    throwaway forge is left."""
    live = forge.containers()

    done = _check(forge, restored)

    assert done.returncode == 0, done.stderr
    assert forge.noted.read_text(encoding="utf-8").splitlines() == [
        "gitea-restore-check-gitea-1", "shekel-session", "josh/one.git", "a-token"]
    assert (forge.containers(), _left(forge)) == (live, [])
    composed = [call.split(" ", 5) for call in forge.asked() if call.startswith("compose ")]
    assert {call[2] for call in composed} == {str(restored / "set" / COMPOSE[0])}
    does = [call[5] for call in composed if call[4] == str(restored / "set" / COMPOSE[2])]
    down = "down --volumes --remove-orphans --timeout 0"
    up = "up --detach --wait --wait-timeout 180 --pull never"
    assert (does[:3], does[-1]) == ([down, "pull --quiet --policy missing", f"{up} db"], down)
    assert [call.split(" ")[0] for call in forge.asked() if not call.startswith("compose ")] == [
        "run", "run"]


def test_a_copy_is_checked_by_another_set(forge, restored):
    """Given a set that is not the copy's, as before an upgrade, it runs the copy by that one: a
    set Gitea does not start from fails the check, saying what Gitea says, and nothing is left."""
    forge.install("config/app.ini", BROKEN)

    done = _check(forge, restored, by=forge.set)

    assert done.returncode == 1
    assert "check-copy: the throwaway Gitea did not come up healthy." in done.stderr
    assert "gitea says why" in done.stderr
    assert not forge.noted.exists()
    assert _left(forge) == []
    assert _check(forge, restored).returncode == 0


@pytest.mark.parametrize(("part", "says"), [
    ("refs", "the repositories' refs differ from the copy's list"),
    ("gitea.dump", "pg_restore: error"),
])
def test_a_copy_that_is_not_as_it_was_made_fails(forge, restored, part, says):
    """A list of refs the repositories do not match fails the check before anything is started, and
    a dump that does not load fails it before Gitea is; nothing is left."""
    with (restored / part).open("a", encoding="utf-8") as file:
        file.write("josh/two.git\n")

    done = _check(forge, restored)

    assert done.returncode != 0
    assert says in done.stderr
    started = [call.rsplit(" ", 1)[1] for call in forge.asked() if " up " in call]
    assert started == {"refs": [], "gitea.dump": ["db"]}[part]
    assert _left(forge) == []


def test_a_backup_itself_is_never_checked(forge):
    """A copy in the folder of copies is refused, by a link to it too: the throwaway Gitea writes
    into the copy it runs on."""
    link = forge.root / "link"
    link.symlink_to(forge.copy)
    for copy in (forge.copy, link):
        done = _check(forge, copy)
        assert done.returncode == 1
        assert f"check-copy: {forge.copy} is a backup" in done.stderr
    assert forge.asked() == []


@pytest.mark.parametrize("gone", ["gitea.dump", "data", "refs", "set", *_SECRETS])
def test_a_copy_without_a_part_is_refused(forge, restored, gone):
    """A copy with a part missing, its set among them, or secrets with one missing, is refused by
    name before Docker is asked anything."""
    where = forge.state / "secrets" if gone in _SECRETS else restored
    (where / gone).rename(forge.root / "gone")

    done = _check(forge, restored)

    assert done.returncode == 1
    assert (f"{restored}/set is not a set" if gone == "set" else f"holds no {gone}") in done.stderr
    assert forge.asked() == []


def test_what_a_killed_check_left_goes_first(forge, restored):
    """The containers of a check that was killed, one of them never started, are removed before the
    next begins: on such a one compose's ``up`` fails."""
    left = {"project": "gitea-restore-check", "service": "gitea", "image": "old", "set": "/old",
            "state": "created", "name": "gitea-restore-check-gitea-1"}
    forge.stand({**forge.containers(), "left": left})

    done = _check(forge, restored)

    assert done.returncode == 0, done.stderr
    assert "left" not in forge.containers()


def test_the_check_waits_for_its_turn(forge, restored):
    """While the forge's lock is held, it asks Docker nothing and does not give up."""
    with (forge.state / "lock").open("w", encoding="utf-8") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        with pytest.raises(subprocess.TimeoutExpired):
            _check(forge, restored, timeout=1)
        assert forge.asked() == []
    assert _check(forge, restored).returncode == 0


@pytest.mark.parametrize("count", [0, 2, 4])
def test_the_check_needs_a_copy_its_secrets_and_a_set(forge, count):
    """Any other number of arguments is a usage error, and Docker is asked nothing."""
    done = forge.run("check-copy.sh", *[forge.copy] * count)
    assert done.returncode == 2
    assert "usage: check-copy.sh COPY SECRETS SET" in done.stderr
    assert forge.asked() == []


class Offsite:
    """The off-site repository's one snapshot, and the weekly test run on it."""

    def __init__(self, forge: Forge):
        """The snapshot holds ``forge``'s copies and secrets as they are now."""
        self.forge = forge
        self.work = forge.root / "cache"
        self.work.mkdir()
        self.holds = forge.root / "offsite"
        self.state = self.holds / str(forge.state).lstrip("/")
        for part in ("copies", "secrets"):
            shutil.copytree(forge.state / part, self.state / part)
        forge.stand_in("restic", _RESTIC.format(offsite=str(self.holds)))
        (forge.installed / "check-copy.sh").write_text(
            f'#!/bin/bash\nls -A "$1" "$2" "$3" >{forge.root}/listed\n'
            + _NOTED.format(into=forge.noted).split("\n", 1)[1], encoding="utf-8")

    def copy(self, hours: float) -> str:
        """Name the snapshot's one copy as made ``hours`` ago; its name."""
        [now] = (self.state / "copies").iterdir()
        made = datetime.datetime.now(datetime.UTC) - datetime.timedelta(hours=hours)
        return now.rename(now.with_name(made.strftime("%Y-%m-%dT%H%M%SZ"))).name

    def test(self) -> subprocess.CompletedProcess:
        """Run ``restore-check.sh`` as its unit does, in a folder where a run that was killed left
        a copy newer than any, and which it must leave empty."""
        (self.work / "copies/2099-01-01T064000Z").mkdir(parents=True)
        done = self.forge.run("restore-check.sh", env={**self.forge.environment,
                                                       "CACHE_DIRECTORY": str(self.work)})
        assert not list(self.work.iterdir())
        return done


@pytest.fixture(name="offsite")
def _offsite(forge):
    """The off-site repository, holding the forge's copy and secrets."""
    return Offsite(forge)


def test_the_weekly_test_checks_the_newest_copy_by_its_own_set(forge, offsite):
    """Of the snapshot's copies, the newest is restored with the secrets and checked by the set it
    holds. What a killed run left is no part of it, and the folder is emptied after."""
    newest = offsite.copy(hours=47)
    older = offsite.state / "copies/2026-01-01T064000Z"
    shutil.copytree(offsite.state / "copies" / newest, older)

    done = offsite.test()

    assert done.returncode == 0, done.stderr
    copy = offsite.work / "copies" / newest
    assert forge.noted.read_text(encoding="utf-8").splitlines() == [
        str(copy), str(offsite.work / "secrets"), str(copy / "set"), ""]
    listed = (forge.root / "listed").read_text(encoding="utf-8").split()
    assert {"gitea.dump", "refs", *_SECRETS, *COMPOSE} <= set(listed)


@pytest.mark.parametrize(("wrong", "says"), [
    ("old", "hours old: is gitea-backup.timer running?"),
    ("secret", "the restored jwt_secret differs from the live one"),
    ("no-copy", "holds no copy in"),
    ("no-snapshot", "named no docker-stack snapshot of this host"),
])
def test_the_weekly_test_fails_before_the_check(forge, offsite, wrong, says):
    """A newest copy of 48 hours or more, a restored secret that is not the live one, a snapshot
    with no copy, and no snapshot each fail the test, saying so, and no copy is checked."""
    if wrong == "old":
        offsite.copy(hours=48)
    elif wrong == "secret":
        (offsite.state / "secrets/jwt_secret").write_text("another", encoding="utf-8")
    elif wrong == "no-copy":
        shutil.rmtree(offsite.state / "copies")
        (offsite.state / "copies").mkdir()
    else:
        shutil.rmtree(offsite.holds)

    done = offsite.test()

    assert done.returncode == 1
    assert f"restore-check: {'' if wrong != 'no-copy' else 'snapshot 5a5a '}" in done.stderr
    assert says in done.stderr
    assert not forge.noted.exists()


def test_the_weekly_test_runs_only_by_its_unit(forge):
    """Without the folder its unit makes, it stops before it asks restic or Docker anything."""
    environment = {key: value for key, value in forge.environment.items()
                   if key != "CACHE_DIRECTORY"}
    done = forge.run("restore-check.sh", env=environment)
    assert done.returncode != 0
    assert "run me as gitea-restore-check.service" in done.stderr
    assert forge.asked() == []
