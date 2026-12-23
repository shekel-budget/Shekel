"""Fail-closed collection guard for the ``docker``-marked deploy tests.

The tests marked ``@pytest.mark.docker`` in this package stand up real
containers (or drive ``docker compose`` / ``docker run``) against
whatever daemon the ``docker`` CLI points at.  On the maintainer's
homelab box the default daemon IS the production daemon that the
wud/cadvisor/alloy observability stack watches, so running these tests
there spams that stack with ephemeral ``shekel-test-*`` container events.

``scripts/test.sh`` already default-excludes them with ``-m "not
docker"``, but that only protects runs that go through the wrapper.  This
conftest is the fail-closed backstop for a *bare* ``pytest`` -- an IDE
test runner, ``pytest tests/test_deploy`` from muscle memory, or the
explicit ``PYTEST_MARKER_EXPR=docker`` opt-in.

**Where these containers may go is the test cluster's rule**
(``scripts/private_cluster.py``'s ``daemon``), asked here rather than
copied (finding#4423): a daemon that says it is rootless, or any daemon
on CI or under ``SHEKEL_ALLOW_HOST_DOCKER=1``.  The copy this replaced
judged the daemon by its address and took ``CI=false`` for CI.  When the
rule refuses, every ``docker``-marked test is skipped with its reason,
which is the one place these tests skip: a test the rule admits never
skips, so on CI, which the rule always admits, a container that cannot
start or an image that cannot be had fails the run instead of thinning it
(finding#4712, finding#1267).

See docs/test-harness-isolation.md.
"""
from __future__ import annotations

import os

import pytest

from scripts import private_cluster


@pytest.hookimpl(trylast=True)
def pytest_collection_modifyitems(items: list[pytest.Item]) -> None:
    """Admit the ``docker``-marked tests to the daemon the test cluster's
    rule chooses, or skip each of them with the rule's refusal.

    Runs after the marker expression and the CI shard have narrowed
    ``items``, so a run that selected no ``docker``-marked test asks no
    daemon.  An admitted run's choice is exported as ``DOCKER_HOST``
    when it names an endpoint: the rule asked that daemon, so every
    ``docker`` command the tests run must reach it too, where a bare
    ``pytest`` with ``DOCKER_HOST`` unset would reach docker's default.
    The tests are marked skipped, not deselected, so the reason is
    visible in the report.
    """
    docker_items = [item for item in items if "docker" in item.keywords]
    if not docker_items:
        return
    try:
        named = private_cluster.daemon()
    except private_cluster.ClusterError as refused:
        skip_marker = pytest.mark.skip(
            reason=f"docker-marked tests go where a test cluster may: {refused}"
        )
        for item in docker_items:
            item.add_marker(skip_marker)
        return
    if named:
        os.environ["DOCKER_HOST"] = named
