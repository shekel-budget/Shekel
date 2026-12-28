"""The fixtures the builder's tests share: a Docker, a record of builds and a machine's drive."""

from collections.abc import Callable
from pathlib import Path

import pytest

from builds import Record
from stand_ins import FakeDocker, fake_docker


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
