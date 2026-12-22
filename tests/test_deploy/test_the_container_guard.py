"""The deploy tests' container guard (``tests/test_deploy/conftest.py``) asks the test cluster's
rule where their containers may go (``scripts/private_cluster.py``'s ``daemon``), and is the one
place a ``docker``-marked test skips (finding#4423, finding#4712).

Each case runs the guard's hook over stand-in items with the real rule, faking only the daemon's
answer to "are you rootless" (``private_cluster.asked_rootless``), so no docker is run and no
daemon is reached.
"""

from __future__ import annotations

import os
import socket
import sys
import tempfile
from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import Path

import pytest

from scripts import private_cluster
from tests.test_deploy import conftest as guard


@dataclass
class _Item:
    """A collected test as the guard reads one: its keywords, and the marks the guard adds."""

    keywords: dict[str, object]
    added: list[pytest.MarkDecorator] = field(default_factory=list)

    def add_marker(self, marker: pytest.MarkDecorator) -> None:
        """Record ``marker``, as ``pytest.Item.add_marker`` would add it."""
        self.added.append(marker)


def _docker_test() -> _Item:
    """A stand-in for a ``docker``-marked test."""
    return _Item({"docker": True, "test_runs_a_container": True})


def _plain_test() -> _Item:
    """A stand-in for a test with no ``docker`` mark."""
    return _Item({"test_reads_a_file": True})


@pytest.fixture(name="environment")
def _environment(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> pytest.MonkeyPatch:
    """Clear what the rule reads (``DOCKER_HOST``, ``CI``, ``SHEKEL_ALLOW_HOST_DOCKER``) and give
    it an empty ``XDG_RUNTIME_DIR``, so no rootless socket is found unless a case makes one.

    Each variable is set before it is deleted, so its value before the case, or its absence, is
    what the monkeypatch restores: the guard writes ``DOCKER_HOST`` into ``os.environ`` itself,
    and a deletion of an absent variable records nothing to undo it with.
    """
    for name in ("DOCKER_HOST", "CI", "SHEKEL_ALLOW_HOST_DOCKER"):
        monkeypatch.setenv(name, "")
        monkeypatch.delenv(name)
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(tmp_path))
    return monkeypatch


@pytest.fixture(name="rootless_socket")
def _rootless_socket(environment: pytest.MonkeyPatch) -> Iterator[Path]:
    """A rootless daemon's socket, ``docker.sock``, in a new ``XDG_RUNTIME_DIR``, where the rule
    finds one when ``DOCKER_HOST`` is unset.

    The directory is a short one of its own: a unix socket's path must fit in 107 bytes, which a
    pytest ``tmp_path`` under xdist need not.
    """
    with tempfile.TemporaryDirectory() as runtime:
        path = Path(runtime) / "docker.sock"
        with socket.socket(socket.AF_UNIX) as listener:
            listener.bind(str(path))
        environment.setenv("XDG_RUNTIME_DIR", runtime)
        yield path


def _answers(environment: pytest.MonkeyPatch, rootless: bool | None) -> list[str]:
    """Make the daemon answer ``rootless`` when the rule asks it, and return the list each
    question is recorded in, the endpoint it was asked of."""
    asked: list[str] = []

    def answer() -> bool | None:
        asked.append(private_cluster.endpoint())
        return rootless

    environment.setattr(private_cluster, "asked_rootless", answer)
    return asked


@pytest.mark.parametrize(
    "replaced_sanction",
    [{"CI": "false"}, {"DOCKER_HOST": "tcp://127.0.0.1:2375"}],
    ids=["ci-false", "a-tcp-address"],
)
def test_a_daemon_that_is_not_rootless_skips_every_docker_test_with_the_rule_s_reason(
    environment: pytest.MonkeyPatch, replaced_sanction: dict[str, str],
) -> None:
    """A daemon that says it is not rootless, with no sanction, skips each ``docker``-marked
    test, its reason the rule's refusal, and leaves the others alone.

    The two cases are the runs the copy this guard replaced admitted: it read ``CI`` by its
    presence, so ``CI=false`` sanctioned containers on the production daemon, and it judged the
    daemon by its address, so any endpoint but the default socket passed for isolated.
    """
    for name, value in replaced_sanction.items():
        environment.setenv(name, value)
    _answers(environment, rootless=False)
    docker_test, plain_test = _docker_test(), _plain_test()

    guard.pytest_collection_modifyitems([docker_test, plain_test])

    assert [marker.mark.name for marker in docker_test.added] == ["skip"]
    reason = docker_test.added[0].mark.kwargs["reason"]
    assert "is not rootless" in reason, reason
    assert "SHEKEL_ALLOW_HOST_DOCKER=1" in reason, "the skip must name the way past it"
    assert not plain_test.added


def test_a_rootless_daemon_found_by_the_rule_is_the_one_the_tests_reach(
    environment: pytest.MonkeyPatch, rootless_socket: Path,
) -> None:
    """With ``DOCKER_HOST`` unset, the rule finds the rootless daemon's socket and asks it; the
    guard admits the ``docker``-marked test and exports that socket, so the test's own ``docker``
    commands reach the daemon that was asked rather than docker's default.
    """
    asked = _answers(environment, rootless=True)
    docker_test = _docker_test()

    guard.pytest_collection_modifyitems([docker_test])

    assert asked == [f"unix://{rootless_socket}"]
    assert not docker_test.added
    assert os.environ["DOCKER_HOST"] == f"unix://{rootless_socket}"


def test_ci_admits_the_docker_tests_on_its_own_default_daemon(
    environment: pytest.MonkeyPatch,
) -> None:
    """On CI, whose daemon is a throwaway nothing observes, a daemon that is not rootless admits
    the ``docker``-marked tests, so none of them can skip there, and docker's default, which the
    rule names as ``""``, is left to docker: no ``DOCKER_HOST`` is exported.
    """
    environment.setenv("CI", "true")
    _answers(environment, rootless=False)
    docker_test = _docker_test()

    guard.pytest_collection_modifyitems([docker_test])

    assert not docker_test.added
    assert "DOCKER_HOST" not in os.environ


def test_a_run_that_selected_no_docker_test_asks_no_daemon(
    environment: pytest.MonkeyPatch,
) -> None:
    """A routine run, which ``-m "not docker"`` or a CI shard has already narrowed to tests with no
    ``docker`` mark, asks the rule nothing and marks nothing.
    """
    asked = _answers(environment, rootless=False)
    plain_test = _plain_test()

    guard.pytest_collection_modifyitems([plain_test])

    assert not asked
    assert not plain_test.added


def test_the_guard_runs_once_the_marker_expression_and_the_shard_have_narrowed_the_run(
    pytestconfig: pytest.Config,
) -> None:
    """In this very run, pytest calls the guard's hook after its own marks' (``-m``) and after
    ``tests/conftest.py``'s, the CI shard's: called before either, it would ask a daemon for
    ``docker``-marked tests the run does not hold.  pluggy keeps a hook's implementations last
    called first.
    """
    held = pytestconfig.hook.pytest_collection_modifyitems.get_hookimpls()
    called = [implementation.plugin for implementation in reversed(held)]
    marks = pytestconfig.pluginmanager.get_plugin("mark")
    shard = sys.modules["tests.conftest"]

    assert called.index(guard) > called.index(marks)
    assert called.index(guard) > called.index(shard)
