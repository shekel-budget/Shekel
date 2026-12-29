"""The nightly copy of the forge is whole or has no copy's name, and Gitea is up again however the
copy ends (``forge/gitea/programs/backup.sh``, task#6279).

Each test runs ``backup.sh`` as the package installs it, in a folder of its own, on a real
repository, with a stand-in for Docker (``_installed.py``). A copy that is stopped part-way is told
so as its unit has it told, the script alone (``KillMode=mixed``); what systemd and Docker do then
was measured with the unit on a throwaway forge, 2026-12-23.
"""
from __future__ import annotations

import contextlib
import datetime
import fcntl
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
from tests.test_forge._installed import GITEA, Forge, held

_GIT = {"GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1"}


@pytest.fixture(name="forge")
def _forge(tmp_path):
    """A ``Forge`` that is up from its set, holding the repository josh/one.git with one branch."""
    forge = Forge(tmp_path)
    repository = forge.state / "data/git/repositories/josh/one.git"
    tree = "4b825dc642cb6eb9a060e54bf8d69288fbee4904"
    environment = {**os.environ, **_GIT}
    for name in ("AUTHOR", "COMMITTER"):
        environment |= {f"GIT_{name}_NAME": "t", f"GIT_{name}_EMAIL": "t@example.com"}
    subprocess.run(("git", "init", "-q", "--bare", repository), check=True, env=environment)
    git = ("git", "--git-dir", repository)
    subprocess.run((*git, "hash-object", "-w", "-t", "tree", os.devnull), check=True,
                   capture_output=True, env=environment)
    commit = subprocess.run((*git, "commit-tree", tree, "-m", "first"), check=True, text=True,
                            capture_output=True, env=environment).stdout.strip()
    subprocess.run((*git, "update-ref", "refs/heads/main", commit), check=True, env=environment)
    forge.comes_up()
    forge.commit = commit
    return forge


def _named(forge: Forge) -> list[pathlib.Path]:
    """The copies with a copy's name, oldest first."""
    return sorted(path for path in forge.copies.iterdir() if not path.name.startswith("."))


def _whole(forge: Forge, copy: pathlib.Path, by: pathlib.Path) -> None:
    """``copy`` holds the dump, Gitea's data folder, its list of refs and the set ``by``."""
    assert re.fullmatch(r"\d{4}-\d\d-\d\dT\d{6}Z", copy.name)
    assert sorted(path.name for path in copy.iterdir()) == ["data", "gitea.dump", "refs", "set"]
    assert (copy / "gitea.dump").read_text(encoding="utf-8") == "the dump"
    assert held(copy / "data") == held(forge.state / "data")
    assert held(copy / "set") == held(by)
    assert (copy / "refs").read_text(encoding="utf-8").splitlines() == [
        "josh/one.git", f"josh/one.git {forge.commit} refs/heads/main"]


def test_a_copy_holds_what_it_takes_to_stand_the_forge_up(forge):
    """A night's copy holds the dump, the data, the refs and the set Gitea ran by, byte for byte
    and mode for mode, made with Gitea stopped; and Gitea is up again, in the container it was
    in."""
    before = forge.one()

    done = forge.run("backup.sh")

    assert done.returncode == 0, done.stderr
    [copy] = _named(forge)
    _whole(forge, copy, forge.current())
    assert forge.one() == {**before, **{key: forge.one()[key] for key in ("until", "exit")}}
    assert f"backup: {copy} made; repositories in it: 1" in done.stdout
    assert [path.name for path in forge.copies.iterdir()] == [copy.name]


def test_the_copy_before_an_upgrade_leaves_gitea_stopped(forge):
    """``--leave-stopped`` makes the same copy, never starts Gitea again, and prints the copy's
    path, which the upgrade reads, alone."""
    forge.calls.write_text("", encoding="utf-8")

    done = forge.run("backup.sh", "--leave-stopped")

    assert done.returncode == 0, done.stderr
    [copy] = _named(forge)
    assert done.stdout == f"{copy}\n"
    _whole(forge, copy, forge.current())
    assert forge.one()["state"] == "exited"
    assert not [call for call in forge.asked() if " up " in call]


def test_the_set_is_the_one_gitea_runs_by(forge):
    """When the bring-up was killed after Gitea came up from a new set and before that was
    recorded, ``sets/current`` names the set before. The copy holds the set Gitea runs by: after an
    upgrade, the other could not run its data."""
    before = forge.current()
    aside = forge.root / before.name
    shutil.copytree(before, aside)
    forge.install("secret-check/known-findings", "# another\n")
    after = forge.comes_up()
    aside.rename(before)
    (forge.sets / "current").unlink()
    (forge.sets / "current").symlink_to(before.name)

    assert forge.run("backup.sh").returncode == 0

    [copy] = _named(forge)
    assert held(copy / "set") == held(after) != held(forge.current())
    assert pathlib.Path(forge.one()["set"]) == after


def test_a_gitea_made_through_the_link_is_copied_with_the_set_it_names(forge):
    """compose given ``sets/current`` by hand writes that path on Gitea's container. The copy holds
    the set the link names, never the link, which would lead nowhere from the copy."""
    containers = forge.containers()
    for one in containers.values():
        one["set"] = str(forge.sets / "current")
    forge.stand(containers)

    done = forge.run("backup.sh")

    assert done.returncode == 0, done.stderr
    [copy] = _named(forge)
    assert not (copy / "set").is_symlink()
    assert held(copy / "set") == held(forge.current())


def test_a_gitea_that_runs_from_no_frozen_set_is_not_copied(forge):
    """A Gitea made from another folder, as one no bring-up has made, is left as it is: a set
    copied from there is one nobody froze."""
    containers = forge.containers()
    for one in containers.values():
        one["set"] = "/a/clone"
    forge.stand(containers)

    done = forge.run("backup.sh")

    assert done.returncode == 1
    assert "backup: Gitea runs by /a/clone, which is no frozen set" in done.stderr
    assert forge.containers() == containers
    assert not list(forge.copies.iterdir())


@pytest.mark.parametrize("name", ["gitea", "gitea-db"])
def test_a_stopped_forge_is_left_as_it_is(forge, name):
    """With Gitea or its database stopped, no copy is made, and it is left stopped."""
    containers = forge.containers()
    next(one for one in containers.values() if one["name"] == name)["state"] = "exited"
    forge.stand(containers)

    done = forge.run("backup.sh")

    assert done.returncode == 1
    assert "is not running, so no copy is made" in done.stderr
    assert forge.containers() == containers
    assert not list(forge.copies.iterdir())


@pytest.mark.parametrize("gone", [("gitea",), ("db",), ("db", "gitea")])
def test_a_forge_with_no_container_says_to_put_a_copy_back(forge, gone):
    """With no container for Gitea or its database, as while a copy is part-way back, no copy is
    made, and what it says, which the alert sends, is that alone: which has none and what to do."""
    containers = {key: one for key, one in forge.containers().items()
                  if one["service"] not in gone}
    forge.stand(containers)

    done = forge.run("backup.sh")

    assert done.returncode == 1
    assert done.stderr == (f"backup: no container is made for {', '.join(gone)}, so the forge is"
                           " left as it is: put a copy back first.\n")
    assert forge.containers() == containers
    assert not list(forge.copies.iterdir())


def test_a_gitea_under_the_name_compose_gave_it_is_not_missing(forge):
    """A bring-up killed after compose removed Gitea's container, and before it gave the new one
    that name, leaves the new one never started, under another. No copy is made, and it says Gitea
    is not running, never to put a copy back: the forge has lost nothing."""
    containers = forge.containers()
    next(one for one in containers.values() if one["service"] == "gitea").update(
        name="1c131275f80a_gitea", state="created")
    forge.stand(containers)

    done = forge.run("backup.sh")

    assert done.returncode == 1
    assert done.stderr == (
        "backup: Gitea is not running, so no copy is made and it is left stopped.\n")
    assert forge.containers() == containers


def test_a_docker_that_does_not_answer_is_not_a_missing_container(forge):
    """When Docker cannot be asked, the run fails by Docker's own words and never says to put a
    copy back, which over a forge that is whole would lose what was written since the copy."""
    forge.stand_in("docker", 'import sys\nsys.exit("failed to connect to the docker API")\n')

    done = forge.run("backup.sh")

    assert done.returncode == 1
    assert done.stderr == "failed to connect to the docker API\n"
    assert not list(forge.copies.iterdir())


@pytest.mark.parametrize("arguments", [(), ("--leave-stopped",)], ids=["nightly", "upgrade"])
@pytest.mark.parametrize(("fault", "says"), [
    ({"dump": "fails"}, "pg_dump: error"),
    ({"stop_exits": 137}, "Gitea did not stop cleanly (exit code 137)"),
    ({"refs": "none"}, "the copy's list of refs names no repository"),
], ids=["dump", "torn", "no-refs"])
def test_a_copy_that_fails_has_no_name_and_gitea_is_up(forge, arguments, fault, says):
    """When the dump fails, Gitea is killed as it stops, or the list of refs is empty, the run
    fails, no copy is named, and Gitea is started again, before an upgrade too."""
    forge.go_wrong(**fault)

    done = forge.run("backup.sh", *arguments)

    assert done.returncode != 0, done.stdout
    assert says in done.stderr
    assert not _named(forge)
    assert forge.one()["state"] == "healthy"


def test_a_gitea_that_does_not_come_up_again_fails_the_run(forge):
    """When Gitea is not healthy after its copy, the run fails, saying so, and the copy, which is
    not yet whole, has no name."""
    forge.go_wrong(up="fails")

    done = forge.run("backup.sh")

    assert done.returncode == 1
    assert "backup: Gitea did not come up again" in done.stderr
    assert not _named(forge)


@contextlib.contextmanager
def _running(forge: Forge, *arguments: str) -> Iterator[subprocess.Popen]:
    """``backup.sh``, running. What it leaves running is killed at the end, as its unit does."""
    unit = (GITEA / "programs/gitea-backup.service").read_text(encoding="utf-8")
    assert "\nKillMode=mixed\n" in unit, "the unit tells more than the script to stop"
    with subprocess.Popen((str(forge.installed / "backup.sh"), *arguments), env=forge.environment,
                          stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                          start_new_session=True) as running:
        try:
            yield running
        finally:
            with contextlib.suppress(ProcessLookupError):
                os.killpg(running.pid, signal.SIGKILL)


def _when(ready: Callable[[], bool]) -> None:
    """Wait until ``ready``, ten seconds at most."""
    end = time.monotonic() + 10
    while not ready():
        assert time.monotonic() < end, "it never got there"
        time.sleep(0.01)


@pytest.mark.parametrize(("at", "arguments"), [
    ("dump", ()), ("up", ()), ("dump", ("--leave-stopped",))],
    ids=["dump", "start", "upgrade-dump"])
def test_a_copy_stopped_part_way_starts_gitea_and_the_next_is_whole(forge, at, arguments):
    """Told to stop while it dumps the database, or while Gitea is starting again, the script has
    Gitea up before it ends and leaves no copy with a name. The next run makes one and removes what
    this one left."""
    forge.go_wrong(**{at: "hang"})
    with _running(forge, *arguments) as running:
        _when((forge.world / "hung").exists)
        assert forge.one()["state"] == "exited"
        running.send_signal(signal.SIGTERM)
        assert running.wait(20) == -signal.SIGTERM
        assert forge.one()["state"] == "healthy"
    assert not _named(forge)
    assert [path.name[:9] for path in forge.copies.iterdir()] == [".partial-"]

    assert forge.run("backup.sh").returncode == 0

    [copy] = _named(forge)
    _whole(forge, copy, forge.current())
    assert list(forge.copies.iterdir()) == [copy]


def test_a_copy_stopped_while_gitea_stops_leaves_it_up(forge):
    """Docker finishes a stop whose caller is gone, and a start sent before it has is lost. Told to
    stop then, the script waits for the stop, then starts Gitea, which stays up."""
    forge.go_wrong(stop_takes=1)
    with _running(forge) as running:
        _when(lambda: forge.one()["state"] == "stopping")
        running.send_signal(signal.SIGTERM)
        assert running.wait(20) == -signal.SIGTERM
        time.sleep(max(0.0, forge.one()["until"] - time.time()))
        assert forge.one()["state"] == "healthy"
    assert not _named(forge)


def test_the_newest_three_are_kept(forge):
    """Of the copies there are, the newest three stay, this night's among them."""
    now = datetime.datetime.now(datetime.UTC)
    before = [f"{now - datetime.timedelta(days=ago):%Y-%m-%d}T064000Z" for ago in (3, 2, 1)]
    for name in before:
        (forge.copies / name).mkdir()

    assert forge.run("backup.sh").returncode == 0

    names = [path.name for path in _named(forge)]
    assert names[:2] == before[1:]
    assert len(names) == 3
    _whole(forge, forge.copies / names[2], forge.current())


def test_a_copy_made_after_the_clock_was_set_back_is_kept(forge):
    """Copies named for a time still to come, as ones made while the clock was ahead, sort after
    this run's. This run's is kept all the same, with the newest two of the others."""
    for day in ("20", "21", "22"):
        (forge.copies / f"2099-12-{day}T064000Z").mkdir()

    done = forge.run("backup.sh")

    assert done.returncode == 0, done.stderr
    made, *others = _named(forge)
    assert [path.name for path in others] == ["2099-12-21T064000Z", "2099-12-22T064000Z"]
    assert f"backup: {made} made;" in done.stdout
    _whole(forge, made, forge.current())


def test_it_waits_for_its_turn(forge):
    """While the forge's lock is held, as a bring-up or an upgrade holds it, it asks Docker nothing
    and does not give up; once the lock is let go, it makes its copy."""
    forge.calls.write_text("", encoding="utf-8")
    with (forge.state / "lock").open("w", encoding="utf-8") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        with pytest.raises(subprocess.TimeoutExpired):
            forge.run("backup.sh", timeout=1)
        assert forge.asked() == EMPTY_LIST
    assert forge.run("backup.sh").returncode == 0
    assert len(_named(forge)) == 1
