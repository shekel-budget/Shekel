"""A copy of the forge is put back whole, or the forge is left as it was, or it stays down until
the copy is put back again (``forge/gitea/programs/put-back.sh``, task#6280).

Each test runs ``put-back.sh`` as the package installs it, in a folder of its own, on a real
repository, with a stand-in for Docker (``_installed.py``) that keeps what the live database's
volume holds. What PostgreSQL and Gitea do with a copy put back, across a major of the one and a
release of the other, and with one killed part-way, was measured on a throwaway forge, 2026-12-23.
"""
from __future__ import annotations

import fcntl
import os
import pathlib
import shutil
import signal
import subprocess
import time

import pytest

from tests._empty import EMPTY_LIST
from tests.test_forge._installed import BROKEN, Forge, held

_LATER = "the dump of what came later."


@pytest.fixture(name="forge")
def _forge(tmp_path):
    """A ``Forge`` whose one copy is of an earlier day: since then its database and its data folder
    were written to, and its set changed. ``then`` holds the data folder and the set of the copy,
    ``since`` the data folder as it is now."""
    forge = Forge(tmp_path)
    forge.furnish()
    forge.stand_in("systemctl", 'raise SystemExit("systemctl: not expected")')
    before = forge.comes_up()
    assert forge.run("backup.sh").returncode == 0
    [forge.copy] = forge.copies.iterdir()
    forge.then = {"data": held(forge.state / "data"), "set": held(before)}
    forge.volume.write_text(_LATER, encoding="utf-8")
    (forge.state / "data/pushed-later").touch()
    forge.since = held(forge.state / "data")
    forge.install("secret-check/known-findings", "# another\n")
    forge.comes_up()
    forge.calls.write_text("", encoding="utf-8")
    return forge


def _replaced(forge: Forge) -> list[pathlib.Path]:
    """The data folders set aside."""
    return sorted(forge.state.glob("data.*"))


def _is_back(forge: Forge) -> None:
    """The forge is up, whole, on the copy: its database, its data folder, and its set, which is
    the current one and the only one."""
    assert forge.volume.read_text(encoding="utf-8") == "the dump"
    assert held(forge.state / "data") == forge.then["data"]
    ran_by = pathlib.Path(forge.one()["set"])
    assert (ran_by.parent, held(ran_by)) == (forge.sets, forge.then["set"])
    assert forge.current() == ran_by
    assert sorted(path.name for path in forge.sets.iterdir()) == sorted([ran_by.name, "current"])
    assert [forge.one(name)["state"] for name in ("gitea", "gitea-db")] == ["healthy"] * 2


def _untouched(forge: Forge, containers: dict) -> None:
    """The live forge is as it was before, ``containers`` its containers, with nothing set
    aside."""
    assert forge.containers() == containers
    assert forge.volume.read_text(encoding="utf-8") == _LATER
    assert held(forge.state / "data") == forge.since
    assert not _replaced(forge)


def _killed_at(forge: Forge, at: str) -> None:
    """Put the copy back, killed outright, with all it started, as Docker begins ``at``."""
    forge.go_wrong(**{at.replace(" ", "_"): "hang"})
    with subprocess.Popen((str(forge.installed / "put-back.sh"), str(forge.copy)),
                          env=forge.environment, stdout=subprocess.DEVNULL,
                          stderr=subprocess.DEVNULL, start_new_session=True) as running:
        end = time.monotonic() + 10
        while not (forge.world / "hung").exists():
            assert time.monotonic() < end and running.poll() is None, "it never got there"
            time.sleep(0.01)
        os.killpg(running.pid, signal.SIGKILL)


def test_a_copy_is_put_back_by_the_set_it_holds(forge):
    """The forge comes up on the copy's database and data folder, from the set in the copy. The
    data folder it replaced is set aside as it was, and its path, alone, is on standard output. The
    copy is as it was too."""
    copy = held(forge.copy)

    done = forge.run("put-back.sh", forge.copy)

    assert done.returncode == 0, done.stderr
    _is_back(forge)
    [replaced] = _replaced(forge)
    assert replaced.name.startswith("data.replaced-20")
    assert held(replaced) == forge.since
    assert done.stdout == f"{replaced}\n"
    assert f"put-back: putting {forge.copy} back, by {forge.current()}" in done.stderr
    assert "what was written since is lost from it" in done.stderr
    assert held(forge.copy) == copy


def test_every_folder_set_aside_is_named_until_it_is_removed(forge):
    """One that fails once the data is in place names the folder it set aside. The next names that
    one too, beside its own, which is on standard output alone; and one that is refused names both.
    A folder that is gone is named no more."""
    forge.go_wrong(port="held")
    failed = forge.run("put-back.sh", forge.copy)
    [first] = _replaced(forge)
    assert (failed.returncode, failed.stdout) == (1, "")
    aside = "put-back: data folders set aside, each to be removed once nothing in it is wanted:\n"
    assert failed.stderr.endswith(f"{aside}put-back: {first}\n")
    forge.go_wrong()

    passed = forge.run("put-back.sh", forge.copy)
    assert passed.returncode == 0, passed.stderr
    [second] = set(_replaced(forge)) - {first}
    assert passed.stdout == f"{second}\n"
    assert passed.stderr.endswith(f"{aside}put-back: {first}\n")
    assert str(second) not in passed.stderr

    forge.go_wrong(read="fails")
    refused = forge.run("put-back.sh", forge.copy)
    assert refused.returncode == 1
    assert refused.stderr.endswith(f"{aside}put-back: {first}\nput-back: {second}\n")

    shutil.rmtree(first)
    shutil.rmtree(second)
    assert "set aside" not in forge.run("put-back.sh", forge.copy).stderr


def test_a_copy_is_put_back_by_another_set(forge):
    """Given a set, it comes up from that one, frozen, on the images it pins, which are got before
    anything is changed."""
    moved = forge.pin("gitea", "db")
    forge.then["set"] = held(forge.set)

    done = forge.run("put-back.sh", forge.copy, forge.set)

    assert done.returncode == 0, done.stderr
    _is_back(forge)
    assert [forge.one("gitea")["image"], forge.one("gitea-db")["image"]] == moved
    does = [call.split(" ", 5)[-1] for call in forge.asked()]
    assert does.index("pull --quiet --policy missing") < does.index("rm --stop --force gitea")


def test_the_installed_set_cut_short_is_never_run(forge):
    """Given the installed set while pacman finds a file of it changed, as an install cut short
    leaves one, it refuses, naming the file, and the live forge is as it was: the secret check cut
    after 144 lines passes a push holding a key (measured 2026-12-22)."""
    containers = forge.containers()
    sets = sorted(forge.sets.iterdir())
    check = forge.set / "secret-check/pre-receive.sh"
    lines = check.read_text(encoding="utf-8").splitlines(keepends=True)
    check.write_text("".join(lines[:144]), encoding="utf-8")

    done = forge.run("put-back.sh", forge.copy, forge.set)

    assert done.returncode == 1
    assert "pacman does not find the package homelab-forge whole" in done.stderr
    assert f"{check} (SHA256 checksum mismatch)" in done.stderr
    assert "put-back: nothing was changed, and Gitea is as it was." in done.stderr
    _untouched(forge, containers)
    assert sorted(forge.sets.iterdir()) == sets


def test_a_new_machine_is_filled_from_a_copy(forge):
    """With no container, no volume and an empty data folder, as on a rebuilt machine, the copy
    goes in, and nothing is set aside or said to be."""
    forge.stand({})
    forge.volume.unlink()
    shutil.rmtree(forge.state / "data")
    (forge.state / "data").mkdir()

    done = forge.run("put-back.sh", forge.copy)

    assert done.returncode == 0, done.stderr
    _is_back(forge)
    assert (_replaced(forge), done.stdout) == ([], "")


@pytest.mark.parametrize(("part", "says"), [
    ("gitea.dump", "holds no gitea.dump, so it is not a whole copy"),
    ("data", "holds no data, so it is not a whole copy"),
    ("refs", "holds no refs, so it is not a whole copy"),
    ("set", "/set is not a set"),
    ("set/docker-compose.live.yml", "/set is not a set"),
    ("data/git/repositories/josh/one.git", "no repository under"),
    ("", "holds no gitea.dump, so it is not a whole copy"),
])
def test_a_copy_without_a_part_changes_nothing(forge, part, says):
    """A copy with a part missing, or a folder that is not there at all, is refused by name, and
    the live forge is as it was."""
    containers = forge.containers()
    copy = pathlib.Path(shutil.copytree(forge.copy, forge.root / "restored"))
    (copy / part).rename(forge.root / "gone")

    done = forge.run("put-back.sh", copy)

    assert done.returncode == 1
    assert says in done.stderr
    _untouched(forge, containers)


@pytest.mark.parametrize(("part", "text", "says"), [
    ("gitea.dump", "the dump of tod", "does not read to its end, so nothing was changed"),
    ("refs", "josh/one.git\njosh/two.git\n", "the repositories' refs differ from the copy's list"),
])
def test_a_copy_cut_short_changes_nothing(forge, part, text, says):
    """A dump that ends too soon, or repositories that are not the ones the copy lists, is found
    before anything is changed, and the live forge is as it was."""
    containers = forge.containers()
    copy = pathlib.Path(shutil.copytree(forge.copy, forge.root / "restored"))
    (copy / part).write_text(text, encoding="utf-8")

    done = forge.run("put-back.sh", copy)

    assert done.returncode == 1
    assert says in done.stderr
    _untouched(forge, containers)


@pytest.mark.parametrize("fault", ["pull", "read"])
def test_an_image_that_cannot_be_had_or_cannot_read_it_changes_nothing(forge, fault):
    """When an image of the set cannot be got, or its PostgreSQL cannot read the dump, the live
    forge is as it was."""
    containers = forge.containers()
    forge.go_wrong(**{fault: "fails"})

    assert forge.run("put-back.sh", forge.copy).returncode != 0

    _untouched(forge, containers)


def test_one_killed_before_giteas_container_goes_has_changed_nothing(forge):
    """While Gitea's container stands, the forge is as it was: its database, its data folder, and
    the set it runs from, which is there and is still the current one. So the next bring-up finds
    it up."""
    containers, ran_by = forge.containers(), forge.current()

    _killed_at(forge, "rm gitea")

    assert forge.containers() == containers
    assert forge.volume.read_text(encoding="utf-8") == _LATER
    assert held(forge.state / "data") == forge.since
    assert forge.current() == ran_by == pathlib.Path(forge.one()["set"])
    assert forge.comes_up() == ran_by
    assert forge.containers() == containers


@pytest.mark.parametrize("at", ["rm db", "volume rm", "volume create", "up gitea db", "load",
                                "make gitea"])
def test_one_killed_part_way_is_finished_by_the_next(forge, at):
    """Killed outright, with all it started, once Gitea's container is gone: before the database's
    goes, before or after its volume does, before it is up, while it is loaded, or before Gitea is
    made again. The bring-up then refuses to start anything, and the same put-back, run again,
    finishes. The live data folder is set aside once, as it was."""
    _killed_at(forge, at)
    standing = forge.containers()
    assert "gitea" not in [one["name"] for one in standing.values()]
    # Gitea is made last: on the copy's data, once its database holds the dump.
    in_place = (held(forge.state / "data"), forge.volume.exists() and forge.volume.read_text())
    assert (in_place == (forge.then["data"], "the dump")) == (at == "make gitea")

    refused = forge.run("bring-up.sh")

    assert refused.returncode == 1
    assert "put a copy back first" in refused.stderr
    assert forge.containers() == standing
    assert forge.run("put-back.sh", forge.copy).returncode == 0
    _is_back(forge)
    assert forge.since in [held(path) for path in _replaced(forge)]
    assert all(path.name.startswith("data.replaced-") for path in _replaced(forge))


def test_one_that_fails_part_way_says_gitea_is_down(forge):
    """When the dump does not load, the run fails, saying Gitea is down and what to do; that, done,
    finishes."""
    forge.go_wrong(load="fails")

    done = forge.run("put-back.sh", forge.copy)

    assert done.returncode != 0
    assert "put-back: the copy is part-way back, and Gitea is down" in done.stderr
    assert "run this again" in done.stderr
    assert held(forge.state / "data") == forge.since
    assert not _replaced(forge)
    forge.go_wrong()
    assert forge.run("put-back.sh", forge.copy).returncode == 0
    _is_back(forge)


def test_a_forge_that_does_not_come_up_on_the_copy_says_so(forge):
    """When Gitea does not start from the set, the run fails, saying the copy is in place and where
    to look. That set is the current one and the only one: the one before it was for the data that
    was there before."""
    forge.install("config/app.ini", BROKEN)

    done = forge.run("put-back.sh", forge.copy, forge.set)

    assert done.returncode == 1
    assert "put-back: the copy is in place, but the forge did not come up on it" in done.stderr
    assert "docker logs gitea says why" in done.stderr
    assert "part-way" not in done.stderr
    assert held(forge.current()) == held(forge.set)
    assert sorted(path.name for path in forge.sets.iterdir()) == sorted(
        [forge.current().name, "current"])


def test_after_a_rollback_of_the_root_it_changes_nothing(forge):
    """While the forge's folder is in the old ``/``, and what stands in its place cannot be
    written, a copy put back from there is refused before anything goes: the database holds what
    was written since the copy."""
    containers = forge.containers()
    old = forge.root / "old"
    forge.state.rename(old)
    forge.state.mkdir(mode=0o555)

    done = forge.run("put-back.sh", old / "copies" / forge.copy.name)

    assert done.returncode == 1
    assert f"put-back: {forge.state} cannot be written" in done.stderr
    assert forge.asked() == EMPTY_LIST
    assert forge.containers() == containers
    assert forge.volume.read_text(encoding="utf-8") == _LATER
    assert held(old / "data") == forge.since


def test_it_waits_for_its_turn(forge):
    """While the forge's lock is held, it asks Docker nothing and does not give up; once the lock
    is let go, it puts the copy back."""
    with (forge.state / "lock").open("w", encoding="utf-8") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        with pytest.raises(subprocess.TimeoutExpired):
            forge.run("put-back.sh", forge.copy, timeout=1)
        assert forge.asked() == EMPTY_LIST
    assert forge.run("put-back.sh", forge.copy).returncode == 0
    _is_back(forge)


@pytest.mark.parametrize("count", [0, 3])
def test_it_needs_a_copy(forge, count):
    """No copy, or more than a copy and a set, is a usage error, and Docker is asked nothing."""
    done = forge.run("put-back.sh", *[forge.copy] * count)
    assert done.returncode == 2
    assert "usage: homelab-forge-put-back COPY [SET]" in done.stderr
    assert forge.asked() == EMPTY_LIST
