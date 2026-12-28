"""The forge is upgraded on a copy first, and is as it was until that has passed
(``forge/gitea/programs/upgrade.sh``, task#6280).

Each test runs ``upgrade.sh``, and the programs it runs, as the package installs them, in a folder
of its own, on a real repository, with stand-ins for Docker, ``check-gitea.sh`` and systemd
(``_installed.py``). Real upgrades, of Gitea by a release and of PostgreSQL by a minor and a major,
were measured on a throwaway forge, 2026-12-23.
"""
from __future__ import annotations

import contextlib
import os
import pathlib
import re
import shutil
import signal
import subprocess
import time
from collections.abc import Callable, Iterator

import pytest

from tests._empty import EMPTY_LIST
from tests.test_forge._installed import BROKEN, Forge, held

#: systemd, starting the unit, which waits for the forge's lock: noted, and refused while another
#: holds it.
_SYSTEMCTL = '''
import fcntl, pathlib, sys
assert sys.argv[1:] == ["start", "homelab-forge.service"], sys.argv
with open({lock!r}, "w") as lock:
    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
pathlib.Path({noted!r}).touch()
sys.exit(pathlib.Path({fails!r}).exists())
'''


@pytest.fixture(name="forge")
def _forge(tmp_path):
    """A ``Forge`` up from its set, and an installed set that pins another image for each service.
    ``before`` holds its containers, ``data`` its data folder, and ``pins`` the new images."""
    forge = Forge(tmp_path)
    forge.furnish()
    forge.started = tmp_path / "started"
    forge.stand_in("systemctl", _SYSTEMCTL.format(
        lock=str(forge.state / "lock"), noted=str(forge.started),
        fails=str(tmp_path / "unit-fails")))
    forge.old = forge.comes_up()
    forge.pins = forge.pin("gitea", "db")
    forge.before = forge.containers()
    forge.data = held(forge.state / "data")
    forge.calls.write_text("", encoding="utf-8")
    return forge


def _images(forge: Forge) -> list[str]:
    """The images Gitea and its database run."""
    return [forge.one("gitea")["image"], forge.one("gitea-db")["image"]]


def _left(forge: Forge) -> list[str]:
    """What stands in the state folder that is not there between upgrades."""
    return sorted(set(os.listdir(forge.state)) - {"data", "secrets", "copies", "sets", "lock"})


def _is_upgraded(forge: Forge) -> pathlib.Path:
    """The forge is up on the new images with all it held, and nothing is left; the copy to go back
    to, the newest, which holds the set it ran by before."""
    assert _images(forge) == forge.pins
    assert {one["state"] for one in forge.containers().values()} == {"healthy"}
    assert len(forge.containers()) == 2
    assert forge.volume.read_text(encoding="utf-8") == "the dump"
    assert held(forge.state / "data") == forge.data
    assert held(forge.current()) == held(forge.set)
    assert _left(forge) == EMPTY_LIST
    copy = max(forge.copies.iterdir())
    assert held(copy / "data") == forge.data
    return copy


def _as_it_was(forge: Forge) -> None:
    """The forge is up in the containers it was in, on what it held, and nothing is left."""
    standing = forge.containers()
    assert standing.keys() == forge.before.keys()
    assert {key: one["image"] for key, one in standing.items()} == {
        key: one["image"] for key, one in forge.before.items()}
    assert {one["state"] for one in standing.values()} == {"healthy"}
    assert forge.volume.read_text(encoding="utf-8") == "the dump"
    assert held(forge.state / "data") == forge.data
    assert _left(forge) == EMPTY_LIST
    assert not forge.started.exists()


def test_the_forge_moves_once_a_copy_of_it_has_passed(forge):
    """The new images are got while Gitea runs. Then it is stopped and copied, and the new set is
    checked on a second copy of that, in every repository, before a live container is removed. The
    forge comes up on the new images with all it held, the unit is started once the lock is let
    go, and it says how to go back."""
    done = forge.run("upgrade.sh")

    assert done.returncode == 0, done.stderr
    copy = _is_upgraded(forge)
    assert held(copy / "set") != held(forge.set)
    assert forge.started.exists()
    does = [call.replace(str(forge.root), "") for call in forge.asked()]
    first = [next(number for number, call in enumerate(does) if part in call)
             for part in (" pull ", "stop gitea", "pg_dump", "throwaway.yml up",
                          "rm --stop --force gitea")]
    assert first == sorted(first)
    checked = {call.split(" ")[2] for call in does if "throwaway.yml" in call}
    assert checked == {f"/state/sets/{forge.current().name}/docker-compose.yml"}
    assert (forge.root / "noted").read_text(encoding="utf-8").splitlines() == [
        "gitea-restore-check-gitea-1", "shekel-session", "josh/one.git", "a-token"]
    old = ", ".join(sorted(one["image"] for one in forge.before.values()))
    assert f"upgrade: from: {old}\n" in done.stdout
    assert f"upgrade: to: {', '.join(sorted(forge.pins))}\n" in done.stdout
    assert done.stdout.endswith(f"upgrade: homelab-forge-put-back {copy}\n")


def test_the_copy_it_names_puts_the_old_version_back(forge):
    """The command it ends with brings the old images back, on what the forge held then."""
    copy = forge.run("upgrade.sh").stdout.splitlines()[-1].split()[-1]
    forge.volume.write_text("the dump of what the new version made.", encoding="utf-8")

    done = forge.run("put-back.sh", copy)

    assert done.returncode == 0, done.stderr
    assert sorted(_images(forge)) == sorted(one["image"] for one in forge.before.values())
    assert forge.volume.read_text(encoding="utf-8") == "the dump"


def test_the_copy_it_names_is_there_for_as_long_as_it_says(forge):
    """It says how many newer copies are made before the one it names is removed. That one is there
    until the last of them, and gone with it."""
    said = forge.run("upgrade.sh").stdout
    [count] = re.findall(r"The copy it names is removed once (\d+) newer ones are made", said)
    [copy] = forge.copies.iterdir()
    copy = copy.rename(forge.copies / "2026-01-01T064000Z")

    for night in range(2, int(count) + 2):
        assert copy.exists(), night
        before = set(forge.copies.iterdir())
        assert forge.run("backup.sh").returncode == 0
        [made] = set(forge.copies.iterdir()) - before
        made.rename(forge.copies / f"2026-01-0{night}T064000Z")

    assert not copy.exists()


def test_an_upgrade_that_adds_a_service_can_be_gone_back_from(forge):
    """A set that adds a service of a new image is upgraded to, its container made. The copy the
    upgrade names then brings the forge back without it, and the set without it comes up on
    that."""
    forge.serve("cache:1@sha256:" + "0" * 64)

    done = forge.run("upgrade.sh")

    assert done.returncode == 0, done.stderr
    assert forge.one("gitea-cache-1")["state"] == "healthy"
    assert forge.run("put-back.sh", done.stdout.split()[-1]).returncode == 0
    assert sorted(_images(forge)) == sorted(one["image"] for one in forge.before.values())
    assert len(forge.containers()) == 2
    shutil.rmtree(forge.set)
    shutil.copytree(forge.current(), forge.set)
    forge.install()
    assert forge.comes_up() == forge.current()


def test_with_no_pin_to_move_it_does_nothing(forge):
    """When the forge runs the installed set's images, it says so and ends well: Gitea is not
    stopped, no copy is made, and the unit is left alone."""
    assert forge.run("upgrade.sh").returncode == 0
    copies = list(forge.copies.iterdir())
    forge.started.unlink()
    before = forge.containers()
    forge.calls.write_text("", encoding="utf-8")

    done = forge.run("upgrade.sh")

    assert done.returncode == 0, done.stderr
    assert "so there is nothing to upgrade" in done.stdout
    assert forge.containers() == before
    assert not [call for call in forge.asked() if call.startswith("stop") or " up " in call]
    assert list(forge.copies.iterdir()) == copies
    assert not forge.started.exists()


@pytest.mark.parametrize(("wrong", "says"), [
    ("altered", "pacman does not find the package homelab-forge whole"),
    ("missing", "no container is made for gitea"),
])
def test_it_refuses_before_gitea_is_stopped(forge, wrong, says):
    """A package pacman does not find whole, or a forge with no container for a service, is
    refused, and the containers are as they were."""
    if wrong == "altered":
        with (forge.set / "config/app.ini").open("a", encoding="utf-8") as settings:
            settings.write("; cut")
    else:
        forge.stand({key: one for key, one in forge.before.items() if one["name"] != "gitea"})
    before = forge.containers()

    done = forge.run("upgrade.sh")

    assert done.returncode == 1
    assert says in done.stderr
    assert forge.containers() == before
    assert not list(forge.copies.iterdir())


@pytest.mark.parametrize(("wrong", "says"), [
    ({"pull": "fails"}, "failed to resolve reference"),
    ({"dump": "fails"}, "pg_dump: error"),
    ({"refs": "none"}, "names no repository"),
    ({"read": "fails"}, "does not read to its end, so nothing was changed"),
    ("settings", "the new set failed its check on a copy of the forge"),
    ("checks", "the new set failed its check on a copy of the forge"),
], ids=["pull", "dump", "refs", "read", "settings", "checks"])
def test_an_upgrade_that_fails_before_its_move_leaves_the_forge_as_it_was(forge, wrong, says):
    """An image that cannot be got, a copy that fails, a set Gitea does not start from, a
    repository that fails its checks, or a dump the new PostgreSQL cannot read: each ends with
    Gitea up in the container it was in."""
    if wrong == "settings":
        forge.install("config/app.ini", BROKEN)
    elif wrong == "checks":
        (forge.root / "broken").touch()
    else:
        forge.go_wrong(**wrong)

    done = forge.run("upgrade.sh")

    assert done.returncode != 0, done.stdout
    assert says in done.stderr
    _as_it_was(forge)


def test_an_upgrade_that_fails_in_its_move_never_starts_the_old_version(forge):
    """When the new version passed its check and does not come up live, the run fails, names the
    data folder it set aside, and says how to put the copy back. No container of the old images is
    made on what the new one may have changed, and that command brings the forge back."""
    forge.go_wrong(make_gitea="fails")

    done = forge.run("upgrade.sh")

    assert done.returncode == 1
    [copy] = forge.copies.iterdir()
    assert "upgrade: the upgrade stopped after its move began" in done.stderr
    assert done.stderr.endswith(f"upgrade: homelab-forge-put-back {copy}\n")
    [replaced] = forge.state.glob("data.replaced-*")
    assert f"\nput-back: {replaced}\n" in done.stderr
    old = {one["image"] for one in forge.before.values()}
    assert not old & {one["image"] for one in forge.containers().values()}
    assert not forge.started.exists()
    forge.go_wrong()
    assert forge.run("put-back.sh", copy).returncode == 0
    assert set(_images(forge)) == old


def test_no_later_run_starts_the_old_version_after_a_failed_move(forge):
    """Another program takes Gitea's port while it is down for the move, so the new version passed
    its check and is not started. The unit, run at each boot, does not bring it up either, and says
    there is no other set: both containers stay on the new images, on all the forge held. Once the
    port is let go, the unit brings the new version up."""
    forge.go_wrong(port="held")
    assert forge.run("upgrade.sh").returncode == 1

    for _ in range(2):
        done = forge.run("bring-up.sh")

        assert done.returncode == 1
        assert "there is no other set to bring it up from" in done.stderr
        assert _images(forge) == forge.pins
        assert forge.one()["state"] == "created"

    forge.go_wrong()
    assert held(forge.comes_up()) == held(forge.set)
    assert _images(forge) == forge.pins
    assert forge.volume.read_text(encoding="utf-8") == "the dump"
    assert held(forge.state / "data") == forge.data


def test_a_forge_that_does_not_come_up_as_it_is_is_not_upgraded(forge):
    """When the forge does not come up by the set it runs from, it is refused before a copy is
    begun."""
    forge.go_wrong(up_gitea="fails")

    done = forge.run("upgrade.sh")

    assert done.returncode == 1
    assert "the forge does not come up as it is, so it is not upgraded" in done.stderr
    assert not list(forge.copies.iterdir())
    _as_it_was(forge)


def _when(ready: Callable[[], bool]) -> None:
    """Wait until ``ready``, ten seconds at most."""
    end = time.monotonic() + 10
    while not ready():
        assert time.monotonic() < end, "it never got there"
        time.sleep(0.01)


@contextlib.contextmanager
def _in_its_check(forge: Forge) -> Iterator[subprocess.Popen]:
    """``upgrade.sh``, running, in a session of its own, once its check of the copy has begun, in
    ``check-gitea.sh``, which goes on until ``go-on`` is there."""
    (forge.installed / "check-gitea.sh").write_text(
        f"#!/bin/bash\ntouch {forge.root}/checking\n"
        f"until [[ -e {forge.root}/go-on ]]; do sleep 0.05; done\n", encoding="utf-8")
    forge.install()
    with subprocess.Popen((str(forge.installed / "upgrade.sh"),), env=forge.environment,
                          stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                          start_new_session=True) as running:
        try:
            _when((forge.root / "checking").exists)
            assert forge.one()["state"] == "exited"
            yield running
        finally:
            with contextlib.suppress(ProcessLookupError):
                os.killpg(running.pid, signal.SIGKILL)


def test_an_upgrade_told_to_stop_ends_its_check_and_starts_gitea(forge):
    """Told to stop, alone, while its check runs, it waits for the check to end, so nothing it
    started is still at work, and then has Gitea up as it was. It does not go on to the move,
    though the check passed."""
    with _in_its_check(forge) as running:
        running.send_signal(signal.SIGTERM)
        time.sleep(0.3)
        assert running.poll() is None
        assert forge.one()["state"] == "exited"
        (forge.root / "go-on").touch()
        assert running.wait(20) == 1
    _as_it_was(forge)


def test_an_upgrade_killed_in_its_check_is_run_again(forge):
    """Killed outright in its check, it leaves Gitea stopped. The unit starts it as it was, still
    refusing the new pins; and the upgrade, run again with Gitea stopped, goes through, on a new
    second copy and not on what the check had begun to write in."""
    with _in_its_check(forge) as running:
        os.killpg(running.pid, signal.SIGKILL)
    (forge.root / "go-on").touch()
    stopped = {key: one for key, one in forge.containers().items() if one["project"] == "gitea"}
    assert _left(forge) == ["rehearsal"]
    (forge.state / "rehearsal/refs").write_text("written in\n", encoding="utf-8")

    refused = forge.run("bring-up.sh")

    assert (refused.returncode, forge.one()["state"]) == (1, "healthy")
    assert "upgrade it" in refused.stderr
    forge.stand(stopped)
    done = forge.run("upgrade.sh")
    assert done.returncode == 0, done.stderr
    _is_upgraded(forge)


def test_a_unit_that_fails_after_it_is_said(forge):
    """When the forge is upgraded and its unit then fails, the run fails, saying both."""
    (forge.root / "unit-fails").touch()

    done = forge.run("upgrade.sh")

    assert done.returncode == 1
    assert "the forge is upgraded and up, but homelab-forge.service failed" in done.stderr
    _is_upgraded(forge)


def test_it_takes_no_argument(forge):
    """An argument is a usage error, and Docker is asked nothing."""
    done = forge.run("upgrade.sh", "--now")
    assert done.returncode == 2
    assert "usage: homelab-forge-upgrade" in done.stderr
    assert forge.asked() == EMPTY_LIST
