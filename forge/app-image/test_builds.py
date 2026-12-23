"""Root's record of builds (``builds.py``): what is in it, and what leaves it."""

from pathlib import Path

import pytest

import remove_old_builds
from builds import ARCHIVE, KEPT, Record, image_name, new_stamp
from refusal import Refusal
from stand_ins import FakeDocker

COMMIT = "0123456789abcdef0123456789abcdef01234567"
DIGEST = "sha256:" + "ab" * 32
# Two more builds than are kept, the oldest first.
STAMPS = [f"2026122{day}T170000Z" for day in range(KEPT + 2)]


def _add(record: Record, docker: FakeDocker, stamp: str) -> Path:
    """Put the build ``stamp`` in ``record``, its image in ``docker``: its folder."""
    (record.begin(stamp) / ARCHIVE).write_bytes(b"an archive")
    docker.hold(image_name(stamp))
    return record.add(stamp, COMMIT, DIGEST)


def test_a_build_is_a_folder_saying_what_it_is(record: Record, docker: FakeDocker) -> None:
    """A build's folder holds its archive, its commit, and the reference a deploy runs it by,
    under a name that says when it was built; and it is in the record only once it holds all
    three."""
    stamp = new_stamp()
    partial = record.begin(stamp)
    assert record.kept() == []
    partial.rmdir()
    folder = _add(record, docker, stamp)
    assert record.kept() == [stamp] == [folder.name]
    assert {path.name: path.read_text(encoding="utf-8") for path in folder.iterdir()} == {
        "image.tar": "an archive", "commit": f"{COMMIT}\n",
        "reference": f"shekel.invalid/app@{DIGEST}\n"}
    assert [path.name for path in record.folder.iterdir()] == [stamp]


def test_the_newest_builds_are_kept_and_older_ones_leave_docker_too(
        record: Record, docker: FakeDocker) -> None:
    """The newest five stay.  Each older one goes, its image out of Docker with it; and with no
    more than five, none does."""
    for stamp in STAMPS[:KEPT]:
        _add(record, docker, stamp)
    assert record.remove_old() == []
    for stamp in STAMPS[KEPT:]:
        _add(record, docker, stamp)
    assert record.remove_old() == [f"build {stamp} is removed" for stamp in STAMPS[:2]]
    assert record.kept() == STAMPS[2:]
    assert sorted(docker.images()) == [image_name(stamp) for stamp in STAMPS[2:]]
    assert sorted(path.name for path in record.folder.iterdir()) == STAMPS[2:]


def test_an_old_build_a_container_uses_is_kept(record: Record, docker: FakeDocker) -> None:
    """Production may run a build older than the newest five: Docker says a container uses it, and
    its folder and image stay, while the other old one goes."""
    for stamp in STAMPS:
        _add(record, docker, stamp)
    docker.tell("used", image_name(STAMPS[0]))
    kept, removed = record.remove_old()
    assert kept.startswith(f"build {STAMPS[0]} is kept: ") and "container 0123 is using" in kept
    assert removed == f"build {STAMPS[1]} is removed"
    assert record.kept() == [STAMPS[0], *STAMPS[2:]]
    assert image_name(STAMPS[0]) in docker.images()


def test_an_old_build_whose_image_is_gone_is_removed(record: Record, docker: FakeDocker) -> None:
    """A removal cut short after Docker removed the image left the folder: the next one takes
    it."""
    for stamp in STAMPS[:KEPT + 1]:
        _add(record, docker, stamp)
    assert docker.asked.remove(image_name(STAMPS[0])) is None
    assert record.remove_old() == [f"build {STAMPS[0]} is removed"]


def test_nothing_is_removed_while_docker_does_not_answer(
        record: Record, docker: FakeDocker, capsys: pytest.CaptureFixture[str]) -> None:
    """A Docker that is down says nothing of who uses an image, so no build goes, and the command
    says so and fails."""
    for stamp in STAMPS:
        _add(record, docker, stamp)
    docker.tell("down")
    with pytest.raises(Refusal, match="failed to connect to the docker API"):
        record.remove_old()
    assert remove_old_builds.main(record) == 1
    assert "old builds were not removed: docker image ls" in capsys.readouterr().err
    assert record.kept() == STAMPS


def test_the_command_says_what_it_did_with_each_old_build(
        record: Record, docker: FakeDocker, capsys: pytest.CaptureFixture[str]) -> None:
    """The unit's journal then holds when each build went."""
    for stamp in STAMPS:
        _add(record, docker, stamp)
    assert remove_old_builds.main(record) == 0
    assert capsys.readouterr().out.splitlines() == [
        f"build {stamp} is removed" for stamp in STAMPS[:2]]


def test_what_was_cut_short_is_cleared_and_no_build_is(
        record: Record, docker: FakeDocker) -> None:
    """A build cut short left its folder, and its image if Docker had loaded it: both go, and the
    record stays as it was."""
    _add(record, docker, STAMPS[0])
    for stamp in STAMPS[1:3]:
        (record.begin(stamp) / ARCHIVE).write_bytes(b"part of an archive")
    docker.hold(image_name(STAMPS[1]))
    record.clear()
    assert [path.name for path in record.folder.iterdir()] == [STAMPS[0]]
    assert list(docker.images()) == [image_name(STAMPS[0])]


def test_what_cannot_be_cleared_is_named_and_left(
        record: Record, docker: FakeDocker, capsys: pytest.CaptureFixture[str]) -> None:
    """Clearing never fails a build or hides why one failed: what Docker will not give up is said
    and left for the next build."""
    partial = record.begin(STAMPS[0])
    docker.tell("down")
    record.clear()
    said = capsys.readouterr().out
    assert said.startswith(f"{partial} is left: docker image ls") and partial.is_dir()
