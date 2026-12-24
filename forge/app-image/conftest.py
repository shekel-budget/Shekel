"""Puts homelab-apply's modules, ``forge/host``, on ``sys.path`` for the builder's tests: the
builder imports some of them by their flat names, as it does once production's package has
installed its copies beside it, and the tests use its throwaway repository.  ``.pylintrc``'s
``init-hook`` gives pylint the same.  Then the fixtures the builder's tests share."""

import sys
from collections.abc import Callable
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "host"))

# Pylint: wrong-import-position -- these imports are found through the path set above.
from builds import Record  # pylint: disable=wrong-import-position
# Pylint: wrong-import-position -- the same path.
from stand_ins import FakeDocker, fake_docker  # pylint: disable=wrong-import-position


@pytest.fixture(name="docker")
def _docker(tmp_path: Path) -> FakeDocker:
    """A Docker of the test's own, holding no image."""
    return fake_docker(tmp_path / "docker")


@pytest.fixture(name="record")
def _record(tmp_path: Path, docker: FakeDocker) -> Record:
    """An empty record of builds, whose images are ``docker``'s."""
    folder = tmp_path / "builds"
    folder.mkdir()
    return Record(folder, docker.asked)


@pytest.fixture(name="write_drive")
def _write_drive(tmp_path: Path) -> Callable[[bytes], Path]:
    """Writes the drive of a machine that left it ``content``: its path."""
    def write(content: bytes) -> Path:
        """Write the drive holding ``content``, then zeros, as the machine's own is."""
        drive = tmp_path / "drive.tar"
        drive.write_bytes(content + bytes(64 * 1024))
        return drive
    return write
