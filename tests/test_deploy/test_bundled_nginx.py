"""The bundled Nginx (README Quick Start), started as ``docker-compose.yml`` starts it: it
comes up, its own healthcheck passes, and it serves (finding plan#4685).

``nginx -t`` (``test_deploy_configs.py``) reads the file as root with a writable root
filesystem, so it passes a service that cannot start as its own user on a read-only one.  Here
the container is the ``nginx`` service as the compose file declares it: its image, its user, its
read-only root with its tmpfs mounts, its dropped capabilities, its security options, its bind
of ``nginx.conf`` and its healthcheck, which docker runs.  Not its resource caps (a rootless
daemon need not delegate the cgroup controllers they use) and not the static files' volume,
which only the app container fills.  Behind it a stub stands where Gunicorn does, named ``app``
on their network.

``docker``-marked: ``scripts/test.sh`` deselects them unless asked
(``PYTEST_MARKER_EXPR=docker``), CI runs them, and this package's conftest refuses the system
daemon outside CI.  A container that does not start FAILS the test rather than skipping it.
"""
from __future__ import annotations

import secrets
import subprocess
import time
from collections.abc import Iterator
from pathlib import Path

import pytest

from tests.test_deploy._compose import REPO_ROOT, hardening_args, service
from tests.test_deploy._dockerfile import python_base_image
from tests.test_deploy.test_proxy_trust_and_headers import _echo_upstream

pytestmark = pytest.mark.docker

#: The nginx service as ``docker-compose.yml`` declares it.
_NGINX = service("nginx")
#: Its one bind mount, ``nginx.conf``, as ``source:target:ro``.
(_CONF,) = [mount for mount in _NGINX["volumes"] if mount.startswith("./")]
#: Its healthcheck, which docker runs by the container's shell.
_HEALTHCHECK_FORM, _HEALTHCHECK = _NGINX["healthcheck"]["test"]
#: The container port its one published port leads to.
_PORT = _NGINX["ports"][0].rpartition(":")[2]
#: The client, run by the stub upstream's own Python: asks the address it is given for a page, and
#: prints the answer's status line and its headers.
_ASK = """
import sys, urllib.request
with urllib.request.urlopen(sys.argv[1]) as answer:
    print(f"HTTP/{answer.version / 10}", answer.status, answer.reason)
    print(answer.headers)
"""
#: How long one docker command may take, a cold pull of the pinned image included.
_DOCKER_TIMEOUT_S = 60
#: How long a started Nginx has to be reported healthy.
_READY_S = 15.0


def _docker(*args: str) -> subprocess.CompletedProcess[str]:
    """Run ``docker`` with ``args``, its output captured; its exit status is the caller's."""
    return subprocess.run(["docker", *args], capture_output=True, text=True,
                          timeout=_DOCKER_TIMEOUT_S, check=False)


def _made(*args: str) -> None:
    """Run ``docker`` with ``args``.

    Raises:
        AssertionError: when it fails, with its error.
    """
    done = _docker(*args)
    assert done.returncode == 0, f"docker {' '.join(args[:2])}: {done.stderr}"


def _await_healthy(name: str) -> None:
    """Wait for docker to report ``name`` healthy.

    Raises:
        AssertionError: when the container stops, or is not healthy within :data:`_READY_S`,
            with its state and its log.
    """
    deadline = time.monotonic() + _READY_S
    state = ""
    while state != "running healthy":
        assert time.monotonic() <= deadline and not state.startswith("exited"), (
            f"the bundled Nginx is '{state}':\n{_docker('logs', name).stderr}"
            f"{_docker('inspect', '--format', '{{json .State.Health.Log}}', name).stdout}")
        time.sleep(0.2)
        state = _docker("inspect", "--format", "{{.State.Status}} {{.State.Health.Status}}",
                        name).stdout.strip()


@pytest.fixture(name="stack")
def _stack() -> Iterator[tuple[str, str]]:
    """The stub upstream and the Nginx service in front of it, on a network of their own; the
    two containers' names, removed with the network afterwards."""
    suffix = secrets.token_hex(4)
    network, app, nginx = (f"shekel-test-bundled-{part}-{suffix}"
                           for part in ("net", "app", "nginx"))
    source, _, target = _CONF.partition(":")
    assert _HEALTHCHECK_FORM == "CMD-SHELL", f"a healthcheck run as {_HEALTHCHECK_FORM}"
    try:
        _made("network", "create", network)
        _made("run", "--detach", "--name", app, "--network", network, "--network-alias", "app",
              "--volume", f"{Path(_echo_upstream.__file__)}:/upstream.py:ro",
              python_base_image(), "python", "/upstream.py")
        # Every second, for the declared 30: the first check runs one interval after the start.
        _made("run", "--detach", "--name", nginx, "--network", network,
              "--user", _NGINX["user"], *hardening_args(_NGINX),
              "--volume", f"{REPO_ROOT / source}:{target}",
              "--health-cmd", _HEALTHCHECK, "--health-interval", "1s", _NGINX["image"])
        yield app, nginx
    finally:
        _docker("rm", "--force", nginx, app)
        _docker("network", "rm", network)


def test_the_service_as_declared_is_healthy_and_serves_the_app(stack):
    """Docker reports the service healthy, and ``/login`` asked of it over the network answers
    200 with the header the upstream alone sets: Nginx started as its own user, its healthcheck
    reached it, and it proxied the request."""
    app, nginx = stack
    _await_healthy(nginx)
    answer = _docker("exec", app, "python", "-c", _ASK, f"http://{nginx}:{_PORT}/login")
    assert answer.returncode == 0, answer.stderr
    assert "HTTP/1.1 200 OK" in answer.stdout
    assert f"{_echo_upstream.SAW_FORWARDED_FOR}: " in answer.stdout
