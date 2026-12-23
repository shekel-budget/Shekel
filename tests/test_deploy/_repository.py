"""The repository Shekel's deploy names, read from the one line of ``deploy/shekel-deploy.sh``
that names it (ruling D12, ruling#4384 point 2), and what the script builds from it: the address a
new target is pulled from and the identity cosign must find on the image's signature.

A test that needs the repository reads it here rather than spelling it, so a move of the code
is the script's one line.  ``test_image_signing``'s ``TestTheDeployNamesTheRepositoryOnce``
holds that line to the ``owner/name`` this checkout's ``origin`` names (:func:`checked_out`),
on whichever host serves it (ruling#5136), which fails CI until the deploy moves with a renamed
repository; the deploy's behaviour tests drive the script and expect the address and the
identity built here.  Those two are built a second time here, by the rule the script's comments
state, on purpose: read back from the script, they would grade nothing.
"""
from __future__ import annotations

import re
import subprocess

from tests._repo_root import REPO_ROOT

#: The deploy script, which names the repository once.
DEPLOY_SCRIPT = REPO_ROOT / "deploy" / "shekel-deploy.sh"

#: The functions the script runs, which it sources from beside itself (ruling#3544).
DEPLOY_LIB = REPO_ROOT / "deploy" / "_shekel_deploy_lib.sh"

#: The refusals a failed deploy ends with, which the script sources from beside itself too.
DEPLOY_REFUSALS = REPO_ROOT / "deploy" / "_shekel_deploy_refusals.sh"

#: The deploy's run, from its target to its end, which the script sources from beside itself too.
DEPLOY_RUN = REPO_ROOT / "deploy" / "_shekel_deploy_run.sh"

#: The database's move to another PostgreSQL major (ruling#5624), which the script sources from
#: beside itself too.
DEPLOY_MAJOR = REPO_ROOT / "deploy" / "_shekel_deploy_major.sh"

#: The restore's run (ruling#5486), which the script sources from beside itself too.
DEPLOY_RESTORE = REPO_ROOT / "deploy" / "_shekel_deploy_restore.sh"

#: What production's ``shekel-deploy`` runs: it starts the script beside it as a unit of root's
#: service manager (step#5223, ruling#5376).
DEPLOY_LAUNCHER = REPO_ROOT / "deploy" / "shekel-deploy-launcher.sh"

#: The script's line naming the repository: ``REPOSITORY="owner/name"``, alone on its line.
NAMING_LINE = re.compile(r'^REPOSITORY="(?P<repository>[\w.-]+/[\w.-]+)"$', re.MULTILINE)

#: The repository a remote's URL names, on any host: the last two parts of its path, after the
#: host's ``/`` or, written as scp writes it, its ``:``, less a ``.git`` and a ``/`` at its end.
#: ``tools.release``'s reading takes a GitHub address alone, as the release reads GitHub.
ORIGIN_REPOSITORY = re.compile(r"(?P<repository>[^/:]+/[^/:]+?)(?:\.git)?/?$")


def named() -> str:
    """``owner/name``, the repository the deploy script names on its one line.

    Raises:
        AssertionError: when the script holds no such line, or more than one.
    """
    lines = NAMING_LINE.findall(DEPLOY_SCRIPT.read_text(encoding="utf-8"))
    assert len(lines) == 1, (
        f"{DEPLOY_SCRIPT} names the repository on {len(lines)} lines shaped "
        f'REPOSITORY="owner/name", where it names it on exactly one: {lines}'
    )
    return lines[0]


def image_address() -> str:
    """Where the script pulls a new target from by default: GHCR's package of the repository,
    in the lowercase GHCR names a package in."""
    return f"ghcr.io/{named().lower()}"


def signing_identity() -> str:
    """The one signer the script accepts: the image-build workflow of the repository, as it
    runs on ``main``, which is the whole of the SAN keyless signing writes into the
    certificate."""
    return f"https://github.com/{named()}/.github/workflows/docker-publish.yml@refs/heads/main"


def repository_in(url: str) -> str | None:
    """``owner/name``, the repository the remote ``url`` names on any host, or None when its
    path holds no two parts (:data:`ORIGIN_REPOSITORY`)."""
    found = ORIGIN_REPOSITORY.search(url)
    return None if found is None else found["repository"]


def checked_out() -> str:
    """``owner/name``, the repository this checkout fetches as ``origin``, whichever host
    serves it: in CI, the repository CI runs in, on GitHub or on this computer's Gitea.

    Raises:
        AssertionError: when the checkout has no ``origin``, or its URL names no
            ``owner/name``.
    """
    read = subprocess.run(["git", "remote", "get-url", "origin"], cwd=REPO_ROOT,
                          capture_output=True, text=True, timeout=30, check=False)
    assert read.returncode == 0, f"this checkout has no remote origin: {read.stderr.strip()}"
    url = read.stdout.strip()
    repository = repository_in(url)
    assert repository is not None, f"origin is {url!r}, which names no owner/name"
    return repository
