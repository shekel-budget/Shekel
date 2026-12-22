"""``install-tools.sh``, run from a folder whose ``tools.txt`` names downloads on this disk."""

import hashlib
import io
import shutil
import subprocess
import tarfile
from dataclasses import dataclass
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent


@dataclass
class Tools:
    """A copy of the installer with a list of its own, and the folder it installs into."""

    folder: Path

    @property
    def installed(self) -> Path:
        """Where the tools are installed."""
        return self.folder / "bin"

    def publish(self, name: str, file: str, content: bytes, pinned: bytes | None = None) -> None:
        """List the tool ``name``, downloaded as ``file`` holding ``content``, pinned by the
        sha256 of ``pinned`` when that is not what it holds."""
        (self.folder / file).write_bytes(content)
        sha256 = hashlib.sha256(content if pinned is None else pinned).hexdigest()
        with (self.folder / "tools.txt").open("a", encoding="utf-8") as tools:
            tools.write(f"# {name} is a tool.\n{name} {sha256} file://{self.folder / file}\n")

    def install(self, *names: str) -> subprocess.CompletedProcess[str]:
        """Run the installer for ``names``."""
        return subprocess.run([self.folder / "install-tools.sh", self.installed, *names],
                              check=False, capture_output=True, text=True, timeout=60)


@pytest.fixture(name="tools")
def _tools(tmp_path: Path) -> Tools:
    """The installer beside an empty list."""
    shutil.copy(HERE / "install-tools.sh", tmp_path)
    return Tools(tmp_path)


def _archive(*names: str) -> bytes:
    """A gzipped tar of files at ``names``, each holding its own name."""
    packed = io.BytesIO()
    with tarfile.open(fileobj=packed, mode="w:gz") as archive:
        for name in names:
            entry = tarfile.TarInfo(name)
            entry.size = len(name)
            archive.addfile(entry, io.BytesIO(name.encode()))
    return packed.getvalue()


def test_a_binary_and_one_inside_an_archive_are_installed(tools: Tools) -> None:
    """Both forms a release takes, each runnable, an older one replaced, nothing else left."""
    tools.publish("plain", "plain-linux-x64", b"plain's bytes")
    tools.publish("packed", "packed-1.tar.gz", _archive("packed-1/README", "packed-1/packed"))
    tools.installed.mkdir()
    (tools.installed / "plain").write_bytes(b"older")
    ran = tools.install("plain", "packed")
    assert ran.returncode == 0, ran.stderr
    assert {path.name: path.read_bytes() for path in tools.installed.iterdir()} == {
        "plain": b"plain's bytes", "packed": b"packed-1/packed"}
    assert {path.stat().st_mode & 0o777 for path in tools.installed.iterdir()} == {0o755}


def test_a_download_that_is_not_the_pinned_one_is_not_installed(tools: Tools) -> None:
    """A release's file replaced since it was pinned leaves the older tool as it was."""
    tools.publish("plain", "plain", b"replaced", pinned=b"pinned")
    tools.installed.mkdir()
    (tools.installed / "plain").write_bytes(b"older")
    ran = tools.install("plain")
    assert ran.returncode == 1
    assert "is not the file tools.txt pins" in ran.stderr
    assert (tools.installed / "plain").read_bytes() == b"older"


@pytest.mark.parametrize("held", [("other",), ("a/packed", "b/packed")])
def test_an_archive_without_one_file_of_the_name_is_refused(
    tools: Tools, held: tuple[str, ...],
) -> None:
    """None of the name, or two, and the installer does not choose."""
    tools.publish("packed", "packed.tar.gz", _archive(*held))
    ran = tools.install("packed")
    assert (ran.returncode, list(tools.installed.iterdir())) == (1, [])
    assert "does not hold one file named packed" in ran.stderr


def test_a_tool_not_listed_and_a_call_naming_none_are_refused(tools: Tools) -> None:
    """A tool comes by the list or not at all, and a prefix of a listed name is not listed."""
    tools.publish("plain", "plain", b"bytes")
    ran = tools.install("pla")
    assert (ran.returncode, "lists no pla" in ran.stderr) == (1, True)
    assert tools.install().returncode == 2
