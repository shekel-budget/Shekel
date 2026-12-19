"""The helpers and constants every part of this package shares: the module-level helpers of
``tests/test_deploy/test_docker_secrets_and_env_hygiene.py``, moved verbatim by ``tools/split``.
"""

from __future__ import annotations

import shutil
import subprocess

from tests._repo_root import REPO_ROOT


# ── Files under assertion ──────────────────────────────────────────
ENV_EXAMPLE = REPO_ROOT / ".env.example"


ENV_DEV = REPO_ROOT / ".env.dev"


GITIGNORE = REPO_ROOT / ".gitignore"


APP_CONFIG = REPO_ROOT / "app" / "config.py"


DOCKER_COMPOSE_PROD = REPO_ROOT / "deploy" / "docker-compose.prod.yml"


RUNBOOK_SECRETS = REPO_ROOT / "docs" / "runbook_secrets.md"


# The sentinel token shipped in .env.example's DATABASE_URL template.
# Mirrors ``_DATABASE_URL_SENTINEL`` in app/config.py; cross-referenced
# here as a string literal so a regression that renames the constant on
# one side without the other surfaces as a test failure (rather than as
# a silent acceptance of the leaked default at runtime).
ENV_EXAMPLE_DB_URL_SENTINEL = "REPLACE-ME-WITH-THE-OWNER-ROLE-PASSWORD"


# Subprocess timeout for ``docker compose config`` invocations.
DOCKER_SUBPROCESS_TIMEOUT_S = 60


def _docker_available() -> bool:
    """Return True when ``docker`` is on PATH and ``docker info`` succeeds."""
    if shutil.which("docker") is None:
        return False
    try:
        result = subprocess.run(
            ["docker", "info"],
            capture_output=True,
            text=True,
            timeout=DOCKER_SUBPROCESS_TIMEOUT_S,
            check=False,
        )
    except (subprocess.TimeoutExpired, OSError):
        return False
    return result.returncode == 0


def _service_secret_names(compose: dict[str, object], service: str) -> set[str]:
    """Return the set of secret names a compose service grants access to.

    Accepts both Compose secret syntaxes because they are
    behaviourally identical for access-grant purposes -- the service
    can read ``/run/secrets/<name>`` either way:

    * short form -- ``secrets: [secret_key, ...]`` (list of str);
    * long form  -- ``secrets: [{source: secret_key, target: ...,
      uid: ..., gid: ..., mode: ...}, ...]`` (list of mappings).

    Commit 4e551f5 moved the prod override to the long form to add
    ``uid``/``gid``/``mode`` fields, which compose ignores for a file
    secret outside Swarm (it warns so on every ``config``, measured
    2026-11-11 on compose 5.7.0), so card plan#2166 removed them: the
    container sees the host file's own owner and mode.  The secret is
    mounted either way; only the YAML spelling differs.  Asserting on
    this parsed name set keeps the deploy tests
    coupled to behaviour rather than to one of two valid spellings
    (testing-standards.md: test behaviour, not implementation).

    Args:
        compose: a parsed docker-compose document (the override file
            on its own, or the merged ``docker compose config``
            output).
        service: the service name to inspect (e.g. ``"app"``).

    Returns:
        The set of top-level secret names ``service`` can read at
        ``/run/secrets/<name>``.  Empty when the service is absent or
        declares no ``secrets:`` block -- the caller asserts on
        membership, so an empty set fails the access-grant check with
        a clear message.
    """
    services = compose.get("services")
    if not isinstance(services, dict):
        return set()
    service_def = services.get(service)
    if not isinstance(service_def, dict):
        return set()
    raw = service_def.get("secrets")
    if raw is None:
        return set()
    names: set[str] = set()
    for entry in raw:
        if isinstance(entry, str):
            names.add(entry)
        elif isinstance(entry, dict):
            source = entry.get("source")
            if isinstance(source, str):
                names.add(source)
    return names
