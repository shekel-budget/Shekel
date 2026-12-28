"""The forge is brought up from a frozen copy of its installed set, whole or not at all
(``forge/gitea/programs/``, step#5338).

Each test runs ``bring-up.sh`` as the package installs it, in a folder of its own, with stand-ins
for Docker and pacman (``_installed.py``). What Docker itself does with a set (makes Gitea's
container again and not the database's, sees one that will not start, leaves one behind when it is
killed) was measured on a throwaway forge, 2026-12-23.
"""
from __future__ import annotations

import fcntl
import os
import subprocess

import pytest
import yaml

from tests._empty import EMPTY_LIST
from tests.test_forge._installed import BROKEN, COMPOSE, GITEA, STATE, Forge, held


@pytest.fixture(name="forge")
def _forge(tmp_path):
    """A ``Forge`` with the package installed, not yet brought up from a set."""
    return Forge(tmp_path)


def _refused(forge: Forge, *said: str) -> None:
    """Bringing it up exits 1, says each of ``said``, and leaves the containers and the current
    set as they were, having asked Docker to change nothing."""
    before = forge.containers()
    current = os.path.lexists(forge.sets / "current") and forge.current()
    forge.calls.write_text("", encoding="utf-8")
    done = forge.run("bring-up.sh")
    assert done.returncode == 1, done.stdout
    for line in said:
        assert line in done.stderr, done.stderr
    assert forge.containers() == before
    assert (os.path.lexists(forge.sets / "current") and forge.current()) == current
    changing = [call for call in forge.asked()
                if " up " in call or call.startswith("rm ")]
    assert not changing


def test_gitea_comes_up_from_a_frozen_copy_of_the_installed_set(forge):
    """Gitea's container is made from a folder of ``sets/`` holding every file of the installed
    set, byte for byte and mode for mode, never from the folder pacman writes; that set is the
    current one and the only one. A file the package then changes is not changed in it."""
    installed = held(forge.set)

    frozen = forge.comes_up()

    assert frozen.parent == forge.sets
    assert held(frozen) == installed
    assert forge.current() == frozen
    assert sorted(path.name for path in forge.sets.iterdir()) == sorted([frozen.name, "current"])
    assert str(forge.set) not in forge.calls.read_text(encoding="utf-8")
    forge.install("secret-check/known-findings", "# another\n")
    assert held(frozen) == installed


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

    assert held(frozen) == held(forge.set)
    assert not partial.exists()


def test_an_empty_data_folder_is_refused(forge):
    """With nothing in Gitea's data folder it refuses, naming it: Gitea would start on no
    repositories beside a full database. It says to put a copy back, but not after a rollback of
    ``/``, when the forge's own folder is in the old one and that would lose what came later."""
    (forge.state / "data/gitea.txt").unlink()
    _refused(forge, f"{forge.state}/data is empty",
             "put a copy back first, unless / was rolled back",
             'forge/gitea/README.md, "After a rollback of /"')


def test_a_state_folder_that_cannot_be_written_is_told_as_it_is(forge):
    """After a rollback of ``/`` the forge's own folder is in the old one, and what stands in its
    place cannot be written, by root either (measured 2026-12-23). It says so and names the
    runbook's section, asks Docker nothing, and never says to put a copy back: nothing is lost."""
    forge.state.rename(forge.root / "old")
    forge.state.mkdir(mode=0o555)
    forge.calls.write_text("", encoding="utf-8")

    done = forge.run("bring-up.sh")

    assert done.returncode == 1
    assert f"bring-up: {forge.state} cannot be written" in done.stderr
    assert 'forge/gitea/README.md, "After a rollback of /"' in done.stderr
    assert "put a copy back" not in done.stderr
    assert forge.asked() == EMPTY_LIST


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
    now = forge.one({"db": "gitea-db"}.get(service, service))["image"]
    [moved] = forge.pin(service)
    _refused(forge, "upgrade it", now, moved)


def test_a_service_of_a_new_image_is_an_upgrade_s_to_make(forge):
    """A set that adds a service, of an image nothing here runs, is refused as a moved pin is. It
    never says to put a copy back: the forge is whole, and would lose what was written since."""
    forge.comes_up()
    forge.serve("cache:1@sha256:" + "0" * 64)
    _refused(forge, "upgrade it", "installed: cache:1@sha256:")
    assert "put a copy back" not in forge.run("bring-up.sh").stderr


def test_a_service_comes_and_goes_with_the_set(forge):
    """A set that adds a service of an image the forge runs already is brought up, its container
    made; and one that has it no longer is too, its container removed. The database's stays."""
    forge.comes_up()
    database = forge.one("gitea-db")

    forge.serve(database["image"])
    forge.comes_up()
    assert forge.one("gitea-cache-1")["state"] == "healthy"

    forge.serve(None)
    forge.comes_up()
    assert sorted(one["name"] for one in forge.containers().values()) == ["gitea", "gitea-db"]
    assert forge.one("gitea-db") == database


def test_a_dropped_service_of_an_image_of_its_own_is_no_upgrade(forge):
    """When a service the set no longer has ran an image nothing else here runs, no pin has moved:
    the set is brought up, and that service's container is removed."""
    containers = forge.containers()
    forge.stand({**containers, "cache": {
        **containers["db"], "service": "cache", "name": "gitea-cache-1", "image": "cache:1"}})

    forge.comes_up()

    assert sorted(one["name"] for one in forge.containers().values()) == ["gitea", "gitea-db"]


def test_a_gitea_under_the_name_compose_gave_it_is_brought_up(forge):
    """A bring-up killed after compose removed Gitea's container, and before it gave the new one
    that name, leaves the new one never started, under another (measured 2026-12-23). The next run
    brings the forge up."""
    containers = forge.containers()
    containers["gitea"].update(name="1c131275f80a_gitea", state="created")
    forge.stand(containers)

    assert forge.comes_up() == forge.current()

    assert sorted(one["name"] for one in forge.containers().values()) == ["gitea", "gitea-db"]


def test_a_moved_pin_starts_a_forge_that_was_left_stopped(forge):
    """An upgrade killed while Gitea was stopped for it leaves the containers standing, stopped,
    and Docker starts neither at a boot. The bring-up starts both as they stand, of the images they
    were made from, and refuses the moved pin as before."""
    before = forge.comes_up()
    forge.pin("gitea", "db")
    containers = forge.containers()
    forge.stand({key: {**one, "state": "exited"} for key, one in containers.items()})

    done = forge.run("bring-up.sh")

    assert done.returncode == 1
    assert "upgrade it" in done.stderr
    assert forge.containers() == containers
    assert {one["state"] for one in containers.values()} == {"healthy"}
    assert forge.current() == before


def test_a_set_that_does_not_come_up_gives_way_to_the_one_before(forge):
    """When Gitea does not start from the new set, it is brought up again from the set before,
    which stays the current one, and the run fails, naming both. homelab-apply then runs it a
    second time, to the same end. Once the set is put right, it comes up and both others go."""
    before = forge.comes_up()
    forge.install("config/app.ini", BROKEN)

    for _ in range(2):
        done = forge.run("bring-up.sh")

        assert done.returncode == 1, done.stdout
        assert "the forge did not come up from" in done.stderr
        assert f"so it runs from the one before it, {before}." in done.stderr
        assert (forge.one()["set"], forge.one()["state"]) == (str(before), "healthy")
        assert forge.current() == before

    settings = forge.set / "config/app.ini"
    settings.write_text(settings.read_text(encoding="utf-8").replace(BROKEN, "; put right\n"),
                        encoding="utf-8")
    forge.install()
    after = forge.comes_up()
    assert sorted(path.name for path in forge.sets.iterdir()) == sorted([after.name, "current"])


def test_a_first_set_that_does_not_come_up_says_there_is_no_other(forge):
    """With no set before it to go back to, a set that does not come up fails, saying so, and is
    never called the current one."""
    forge.install("config/app.ini", BROKEN)

    done = forge.run("bring-up.sh")

    assert done.returncode == 1
    assert "there is no other set to bring it up from" in done.stderr
    assert not os.path.lexists(forge.sets / "current")


def test_a_forge_that_comes_up_from_neither_set_says_so(forge):
    """When the set before does not come up either, the run fails, saying the forge is down."""
    before = forge.comes_up()
    with (before / "config/app.ini").open("a", encoding="utf-8") as settings:
        settings.write(BROKEN)
    forge.install("config/app.ini", f"; another\n{BROKEN}")

    done = forge.run("bring-up.sh")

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
            forge.run("bring-up.sh", timeout=1)
        assert forge.asked() == EMPTY_LIST
    assert forge.comes_up() == forge.current()


def test_it_takes_no_argument(forge):
    """An argument is a usage error, and Docker is asked nothing."""
    done = forge.run("bring-up.sh", "--now")
    assert done.returncode == 2
    assert "usage: bring-up.sh" in done.stderr
    assert forge.asked() == EMPTY_LIST


def test_the_set_names_no_folder_but_its_own_and_the_state_folder():
    """Each file or folder the live forge mounts is a part of the set, beside its compose files, or
    in root's state folder, the one ``common.sh`` names: none is a path another account can write.
    The file every forge shares names the set's parts alone."""
    shared, live = (yaml.safe_load((GITEA / file).read_text(encoding="utf-8"))
                    for file in COMPOSE[:2])
    paths = {file: [volume.split(":")[0] for service in compose["services"].values()
                    for volume in service.get("volumes", [])
                    if volume.split(":")[0] not in shared["volumes"]]
             + [secret["file"] for secret in compose.get("secrets", {}).values()]
             for file, compose in (("shared", shared), ("live", live))}
    assert sorted(paths["shared"]) == ["./config", "./secret-check"]
    assert all((GITEA / path).is_dir() for path in paths["shared"])
    assert paths["live"] and all(path.startswith(f"{STATE}/") for path in paths["live"])
    common = (GITEA / "programs/common.sh").read_text(encoding="utf-8")
    assert f"\nstate={STATE}\n" in common
