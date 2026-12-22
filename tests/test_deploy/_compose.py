"""The compose files as the deploy tests read them: the bundled services from the ONE file
that declares them, and every committed compose file by one walk.

``docker-compose.yml``'s ``nginx`` service is the repo's only statement of
which nginx it ships, so the deploy tests that run ``nginx -t`` (or stand a
proxy up) read the tag from there instead of restating it: a Dependabot bump
of the compose (``#434`` moved it 1.27 -> 1.29 while two test modules still
said 1.27) then moves the tested parser in the same commit, with no second
spelling to fall behind.  ``test_valkey_store.py``, ``test_provision_roles.py``
and ``test_bundled_nginx.py`` start the ``valkey``, ``db`` and ``nginx`` services,
locked down as that file declares each (:func:`hardening_args`), for the same
reason.

:func:`committed_services` is the one walk of every committed compose file and its services
(CLAUDE.md rule 14, task#4401): the census of pinned images
(``test_image_supply_chain/_helpers.py``'s ``_compose_images``) and the census of the host
scan's label (``test_deploy_configs.py``'s ``TestTheHostScanSkipsTheAppImage``) both read it,
so they cannot disagree on which files and services exist.  A test that grades one named
file still reads that file itself.

What this is NOT: the version fronting production.  The prod override parks
the bundled service and the shared ``/opt/docker/nginx`` container proxies
Shekel; its tag lives in ``/opt/docker/docker-compose.yml``, outside this
repo, and on 2026-09-20 it ran ``nginx:1.31.6`` against the bundled
``1.29-alpine`` here -- so the shared-vhost parse test grades the config
under a different minor line than production parses it with.  Nothing in
this repo establishes that parity; the docstring states the gap rather
than a wish.

It also renders the compose files as compose merges them (:func:`config`), the one way the
tests read the production override on top of the base file, since there is no in-Python
equivalent of compose's merge: :func:`render_production_compose` is that render of
production's two files.  The tests that grade the merge (hardening, TLS, secrets, the image
pin, each service's credentials) render it here, so the environment it needs has one home
(:func:`production_compose_environment`): a variable a compose file comes to require, or one
renamed, as the pin was (``SHEKEL_IMAGE_DIGEST`` to ``SHEKEL_IMAGE``, ruling D11), is one
line here rather than one per module.
"""
from __future__ import annotations

import subprocess
from pathlib import Path

import yaml

from tests.test_deploy._repository import image_address

REPO_ROOT = Path(__file__).resolve().parents[2]
BASE_COMPOSE = REPO_ROOT / "docker-compose.yml"

#: Production's override, which compose merges over the base file.
PROD_COMPOSE_OVERRIDE = REPO_ROOT / "deploy" / "docker-compose.prod.yml"

#: The dev stack's compose file, which stands alone.
DEV_COMPOSE = REPO_ROOT / "docker-compose.dev.yml"

#: How long one ``docker compose config`` may take; it renders YAML and starts nothing.
RENDER_TIMEOUT_S = 60


class _ComposeLoader(yaml.SafeLoader):  # pylint: disable=too-many-ancestors
    """PyYAML's safe loader, taught the merge tag compose reads and YAML does not:
    ``!override``, on a list an override puts in place of the base file's rather than merge
    with it (``deploy/docker-compose.prod.yml``'s app volumes).  The tagged list is read as the
    list it is, as compose reads it within the one file.  A file that comes to tag a mapping,
    or to use ``!reset``, fails its parse here by name until this is taught that too.

    Pylint: too-many-ancestors (9/7): PyYAML builds its loaders from six mixins, which a
    subclass inherits, and a subclass is how PyYAML gives one loader a constructor without
    giving it to every ``yaml.safe_load``.
    """


_ComposeLoader.add_constructor(
    "!override", lambda loader, node: loader.construct_sequence(node, deep=True))


def load_compose(path: Path) -> dict[str, object]:
    """Return the compose file at ``path`` as parsed, its anchors resolved, compose's
    ``!override`` read as the list it tags (:class:`_ComposeLoader`) and nothing
    interpolated: the one parse of a compose file that may carry the tag."""
    return yaml.load(path.read_text(encoding="utf-8"), Loader=_ComposeLoader)


def service(name: str) -> dict[str, object]:
    """Return ``docker-compose.yml``'s service ``name`` as parsed.

    Raises:
        KeyError: The compose no longer declares the service -- the tests
            that call this have nothing to test.
    """
    return load_compose(BASE_COMPOSE)["services"][name]


def hardening_args(declared: dict) -> list[str]:
    """Return ``docker run``'s arguments for what the service ``declared`` locks down, as
    :func:`service` reads it: its read-only root and the tmpfs mounts that open it, its
    dropped capabilities and its security options."""
    args = ["--read-only"] if declared["read_only"] else []
    for flag, key in (("--tmpfs", "tmpfs"), ("--cap-drop", "cap_drop"),
                      ("--security-opt", "security_opt")):
        args += [word for value in declared[key] for word in (flag, value)]
    return args


def volume(name: str) -> dict[str, object]:
    """Return ``docker-compose.yml``'s top-level volume ``name`` as parsed.

    Raises:
        KeyError: The compose no longer declares the volume -- the tests
            that call this have nothing to test.
    """
    return load_compose(BASE_COMPOSE)["volumes"][name]


def committed_services() -> tuple[list[str], dict[tuple[str, str], dict[str, object]]]:
    """Every committed compose file (``git ls-files``, so a new one anywhere in the tree is
    read too) and each service's definition as parsed, by ``(compose file, service)``.

    A file whose ``services:`` is empty or absent defines none.  The ``git`` call has no
    timeout of its own: the per-test timeout (``pytest.ini``) bounds it.
    """
    listed = subprocess.run(
        ["git", "-C", str(REPO_ROOT), "ls-files", "--", "*compose*.yml", "*compose*.yaml"],
        capture_output=True, text=True, check=True,
    )
    files = listed.stdout.split()
    services: dict[tuple[str, str], dict[str, object]] = {}
    for name in files:
        defined = load_compose(REPO_ROOT / name).get("services") or {}
        services.update({(name, service): spec for service, spec in defined.items()})
    return files, services


def bundled_nginx_image() -> str:
    """Return the ``image:`` of ``docker-compose.yml``'s ``nginx`` service.

    Returns:
        The tag as written, e.g. ``"nginx:1.29-alpine"``.

    Raises:
        KeyError: The compose no longer declares an ``nginx`` service or its
            ``image`` -- the tests that call this have nothing to test.
    """
    return service("nginx")["image"]


# Read once at import: the image every ``nginx -t`` and proxy test runs.
NGINX_TEST_IMAGE = bundled_nginx_image()


def production_compose_environment() -> dict[str, str]:
    """A fresh environment holding a synthetic value for every variable the two
    files require with ``${VAR:?...}``, the pin among them, and nothing of the
    caller's.

    The values reach no container: ``config`` only renders the merged YAML.  The
    pin, ``SHEKEL_IMAGE``, has the shape the deploy writes, the image's full
    reference: the address a new image is pulled from and a digest of zeros,
    which names no image, so nothing can pull it.  Built per call, so a deploy
    script the address cannot be read from fails the test that renders, not
    the import of every module reading this one.  A test of a missing variable
    deletes it from the copy it is handed.

    Returns:
        The environment, a new dict on every call.
    """
    return {
        "PATH": "/usr/local/bin:/usr/local/sbin:/usr/bin:/usr/sbin:/bin:/sbin",
        "POSTGRES_PASSWORD": "test-postgres-password",
        "SECRET_KEY": "test-secret-key",
        "APP_ROLE_PASSWORD": "test-app-role-password",
        "OWNER_ROLE_PASSWORD": "test-owner-role-password",
        # The Valkey password the app and the valkey service interpolate.
        "SHEKEL_VALKEY_PASSWORD": "test-valkey-password",
        "SHEKEL_IMAGE": f"{image_address()}@sha256:{'0' * 64}",
    }


def config(*files: Path, env: dict[str, str] | None = None,
           profiles: tuple[str, ...] = ()) -> subprocess.CompletedProcess[str]:
    """Render ``files`` merged, as ``docker compose -f ... config`` does at deploy time.

    ``--env-file /dev/null`` keeps a ``.env`` at the checkout's root out of the
    render, so no developer's real values reach a test's output.  The caller
    judges the exit status (a test of a refused render asserts it is not 0).

    Args:
        files: The compose files, in the order compose merges them.
        env: The whole environment the render sees;
            :func:`production_compose_environment`'s when omitted.
        profiles: Profiles to activate, each passed as ``--profile``.

    Returns:
        The completed process, its stdout the merged YAML when it exits 0.
    """
    command = ["docker", "compose", "--env-file", "/dev/null"]
    for profile in profiles:
        command += ["--profile", profile]
    for path in files:
        command += ["-f", str(path)]
    return subprocess.run(
        [*command, "config"], capture_output=True, text=True, timeout=RENDER_TIMEOUT_S,
        check=False, cwd=str(REPO_ROOT),
        env=production_compose_environment() if env is None else env,
    )


def render_production_compose(env: dict[str, str]) -> subprocess.CompletedProcess[str]:
    """Render production's two files, the base file and the override, under ``env``
    (:func:`config`).

    Args:
        env: The whole environment the render sees, as
            :func:`production_compose_environment` builds it.

    Returns:
        The completed process, its stdout the merged YAML when it exits 0.
    """
    return config(BASE_COMPOSE, PROD_COMPOSE_OVERRIDE, env=env)


def rendered_text(*files: Path, profiles: tuple[str, ...] = ()) -> str:
    """Return ``files`` merged and rendered (:func:`config`), as compose prints it.

    Raises:
        AssertionError: The render failed, with compose's output.
    """
    result = config(*files, profiles=profiles)
    assert result.returncode == 0, (
        f"docker compose config failed for {[path.name for path in files]}"
        f" (profiles {list(profiles)}):\n"
        f"  stdout: {result.stdout}\n  stderr: {result.stderr}")
    return result.stdout


def rendered(*files: Path) -> dict[str, object]:
    """Return ``files`` merged and rendered (:func:`config`), parsed.

    Raises:
        AssertionError: The render failed, with compose's output.
    """
    return yaml.safe_load(rendered_text(*files))
