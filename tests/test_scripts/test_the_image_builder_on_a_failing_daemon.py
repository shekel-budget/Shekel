"""The image builder, run whole, on a daemon that fails it, with a stub ``docker`` for one.

``scripts/build_test_db_image.py`` verifies the cached image on every ``scripts/test.sh`` run,
so how it ends when a cluster does not start decides whether a damaged image is rebuilt or
kept for ever, and whether a good one is thrown away.  These run the script as a process,
since what a signal leaves behind only a process can show (plan#4640's review).
"""
from __future__ import annotations

import os
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from collections.abc import Iterator
from pathlib import Path

import pytest

from tests.test_scripts._stub_docker import MADE, Behaviour, Stub

_REPO_ROOT = Path(__file__).resolve().parents[2]
_SCRIPT = _REPO_ROOT / "scripts/build_test_db_image.py"


@pytest.fixture(name="runtime")
def _runtime(monkeypatch: pytest.MonkeyPatch) -> Iterator[Path]:
    """A SHORT throwaway ``XDG_RUNTIME_DIR`` (a socket path holds 107 bytes), no readiness
    wait, and neither sanction of a daemon that is not rootless, as ``CI`` is one."""
    runtime = Path(tempfile.mkdtemp(prefix="skib", dir="/tmp"))
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(runtime))
    monkeypatch.setenv("READINESS_TIMEOUT_SECONDS", "0")
    for name in ("CI", "SHEKEL_ALLOW_HOST_DOCKER", "DOCKER_HOST"):
        monkeypatch.delenv(name, raising=False)
    yield runtime
    shutil.rmtree(runtime, ignore_errors=True)


def _builder(tmp_path: Path, behaviour: Behaviour) -> tuple[Stub, subprocess.Popen[str]]:
    """Start the builder on a stub daemon that holds its image and behaves as asked."""
    stub = Stub(tmp_path)
    stub.write(behaviour)
    # Pylint: ``consider-using-with`` -- each case signals it or reads it to its end.
    running = subprocess.Popen(  # pylint: disable=consider-using-with
        [sys.executable, str(_SCRIPT)], text=True, cwd=_REPO_ROOT,
        stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        env={**os.environ, "PATH": f"{stub.binaries}:/usr/bin:/bin"},
    )
    return stub, running


def _discarded(stub: Stub) -> bool:
    """Whether the builder threw the cached image away, its first act on a verdict."""
    return any(call.startswith("rmi -f shekel-test-db:") for call in stub.calls())


def test_an_image_whose_cluster_ends_by_itself_is_discarded_to_be_rebuilt(
        tmp_path: Path, runtime: Path) -> None:
    """Postgres exits on a damaged cluster, so its container is gone before it accepts a
    connection: a VERDICT.  Kept, the image failed every later run on its key the same way
    until someone forced a rebuild.  The rebuild itself then fails here, as the stub's
    daemon starts no bake."""
    stub, running = _builder(tmp_path, Behaviour(ready=False, ends=True))
    with running:
        _, said = running.communicate(timeout=90)
    assert "cached image rejected" in said, said
    assert "ended before it accepted connections" in said
    assert _discarded(stub)
    assert not list(runtime.glob("shekel-cluster-*"))


def test_an_image_whose_cluster_is_still_starting_at_the_cap_is_kept(
        tmp_path: Path, runtime: Path) -> None:
    """A slow host is a FAULT: the container is still there, so nothing is known about the
    image, which is kept, and the run stops saying so."""
    stub, running = _builder(tmp_path, Behaviour(ready=False))
    with running:
        _, said = running.communicate(timeout=30)
    assert running.returncode == 1
    assert "could not be started" in said and "did not accept connections" in said, said
    assert not _discarded(stub)
    assert not stub.made.exists() and not list(runtime.glob("shekel-cluster-*"))


@pytest.mark.usefixtures("runtime")
def test_a_daemon_that_is_not_rootless_is_refused_before_anything_is_asked_of_it(
        tmp_path: Path) -> None:
    """The system daemon runs production: the builder exits 2 having asked it only what it
    is, where it once baked there and then refused to verify the image it had left."""
    stub, running = _builder(tmp_path, Behaviour(rootless=False))
    with running:
        _, said = running.communicate(timeout=30)
    assert running.returncode == 2
    assert "refuses this daemon" in said, said
    assert stub.calls() == ["info --format {{.SecurityOptions}}"]


@pytest.mark.parametrize("signum", [signal.SIGTERM, signal.SIGHUP], ids=["TERM", "HUP"])
def test_a_signal_in_the_verification_leaves_no_container_and_no_socket_directory(
        tmp_path: Path, runtime: Path, signum: signal.Signals) -> None:
    """A closed terminal or a ``timeout`` ends the builder while it asks the started cluster
    a question: it removes that cluster first, whose container holds its data in memory,
    then ends with the status a shell gives the signal."""
    stub, running = _builder(tmp_path, Behaviour(slow="exec"))
    with running:
        deadline = time.monotonic() + 30
        while not any(" psql " in call for call in stub.calls()):
            assert time.monotonic() < deadline, stub.calls()
            assert running.poll() is None, running.communicate()
            time.sleep(0.05)
        assert stub.made.exists() and list(runtime.glob("shekel-cluster-*"))
        running.send_signal(signum)
        _, said = running.communicate(timeout=30)
    assert running.returncode == 128 + signum, said
    assert f"rm -fv {MADE}" in stub.calls()
    assert not stub.made.exists() and not list(runtime.glob("shekel-cluster-*"))
