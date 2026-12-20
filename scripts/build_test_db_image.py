#!/usr/bin/env python3
"""Bake the test template database into a tagged docker image.

The test suite clones a per-worker database from ``shekel_test_template``
for every test.  That template was built by :mod:`scripts.build_test_template`
against a long-lived shared container, which is why the suite carried a slot
lock, a restart flag, a live-backend probe, ``TEST_DB_PREFIX`` and
``TEST_TEMPLATE_DATABASE``: one postmaster, many worktrees.  Each RUN now has
its own container and every one of those has been deleted
(``balance:X-br-4``).

This script builds the artifact that makes that affordable: an image that
already holds a cluster with the template in it, so starting a run costs a
container boot rather than a migration replay.  The bake itself runs as a run
does, in memory and non-durable (plan#4640, ruling plan#4660), and the disk
takes only the finished cluster, copied into the image as it is saved.

The cluster holds one thing beside the template: the ``shekel_app`` role,
created BEFORE the template is built (:data:`_APP_ROLE`, plan#3636), as
production's database container creates it
(``deploy/postgres/provision_roles.sh``) before the deploy migrates.  A role
belongs to the cluster rather than to a database, so every run's cluster
holds it from its start and no test creates or drops it.

THREE THINGS HERE WERE MEASURED, NOT ASSUMED, and each would have produced a
silently wrong image:

1. THE SAVED CLUSTER MUST SIT OUTSIDE THE IMAGE'S DECLARED VOLUME, and outside
   the memory it was built in.  The upstream image declares ``VOLUME
   /var/lib/postgresql`` and defaults ``PGDATA`` to
   ``/var/lib/postgresql/18/docker``, inside it -- and ``docker commit`` does
   not capture a mount's contents, a volume's or a tmpfs's.  Committing a
   container built the default way yields an image with an EMPTY cluster and no
   error anywhere.  Measured: a marker database created before the commit was
   simply gone afterwards.  So the bake's container copies the cluster to
   ``BAKED_PGDATA``, in no mount, before it ends (:mod:`scripts._bake_container`),
   and every start, the verification's included, copies it from there into
   memory (``scripts/private_cluster.py``, the home of both paths).

2. THE CLUSTER MUST BE SHUT DOWN CLEANLY BEFORE IT IS COPIED.  When the commit
   took the cluster where it ran, relying on ``docker stop`` alone lost the
   template once and kept it once -- a race, measured both ways.  ``pg_ctl -m
   fast -w`` is deterministic and also cuts cold start from 5,896 ms to 292 ms,
   because a cleanly-stopped cluster does not replay WAL on every boot.  The
   copy runs only once postgres has exited 0, and the commit only once the copy
   has (:func:`_wait_stopped`).  That rules out a crash and a failed copy, not
   an immediate stop, which exits 0 too: the crash-recovery check in
   :func:`_verify_image` is what proves the shutdown was clean.

   Do NOT re-derive the reason as "SIGTERM means a smart shutdown".  An
   earlier version of this paragraph said exactly that and it is wrong for
   this image: ``docker image inspect`` reports ``StopSignal=SIGINT``, which
   is PostgreSQL's FAST shutdown.  The likelier cause of the lost template is
   the initdb window described at :func:`_wait_ready` -- a shutdown issued
   while the entrypoint's temporary server is up stops that server rather
   than the real one.  The remedy is unchanged; the explanation was not.

3. THE CACHE KEY IS AN OPTIMISATION, NOT THE CORRECTNESS ARGUMENT.  The
   template is NOT a function of the migrations alone:
   :func:`scripts.build_test_template._populate_template` re-applies in-code
   trigger definitions AFTER ``alembic upgrade``, deliberately, so the latest
   definition wins over the migration-frozen one.  Editing
   ``app/audit_infrastructure.py`` or ``app/opening_infrastructure/`` changes
   the template without touching ``migrations/`` at all.  A key that hashed
   only the migrations would go stale silently, which is the one failure mode
   that would corrupt results rather than merely slow them.  So the key covers
   every input that runs during the build (:data:`KEY_INPUTS`), and -- more importantly -- the
   image is VERIFIED after it is committed, by starting it and re-running the
   builder's own assertions.  A wrong key then costs a rebuild or a loud
   refusal, never a silent wrong-schema run.

Usage::

    python scripts/build_test_db_image.py            # build if absent
    python scripts/build_test_db_image.py --force    # rebuild regardless
    python scripts/build_test_db_image.py --print-tag  # just resolve the tag

Exit codes: 0 on success (image present and verified), 1 on a build or
verification failure, 2 on a usage or environment problem.

A build, never a cache hit or ``--print-tag``, ends by pruning stale images of earlier keys
(:mod:`scripts.prune_test_db_images`, imported only then). At run time nothing the prune meets
fails the build; a prune module that cannot import fails that one invocation, after the bake.
"""
from __future__ import annotations

import argparse
import contextlib
import hashlib
import json
import os
import re
import signal
import subprocess
import sys
import time
from collections.abc import Iterator
from pathlib import Path
from types import FrameType, ModuleType
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from scripts.private_cluster import Cluster

_REPO_ROOT = Path(__file__).resolve().parents[1]
# ``scripts`` and ``app`` resolve only from the repo root, which is not on the
# path when this runs as ``python scripts/build_test_db_image.py``.
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

# Where the postgres build the suite runs on is pinned: production's own line
# (:func:`base_image`).
_COMPOSE = "docker-compose.yml"
_COMPOSE_POSTGRES = re.compile(r"^ *image: *(postgres:\S+@sha256:[0-9a-f]{64}) *$", re.M)

_IMAGE_REPO = "shekel-test-db"
# The baked template's name.  ONE spelling in this file: ``_verify_image``
# asked for it by literal in five places, so a rename elsewhere would have left
# the verifier reporting "the commit did not capture it" -- a diagnosis naming
# the wrong cause -- and ``main`` discarding a good image on every invocation,
# forever.  ``tests/_worker_database.py`` and ``scripts/build_test_template.py``
# spell the same constant; all THREE must agree.
_TEMPLATE_DATABASE = "shekel_test_template"
# The copy of the template :func:`_verify_image` asks its questions of.  The
# template takes no connections (``scripts/build_test_template.py``'s last
# step, ruling plan#3870), so the verifier reads what a test reads: a clone.
_VERIFY_COPY_DATABASE = "shekel_test_template_verify"

# Inputs the key covers no matter what the builder imports.  These shape the
# template without being reachable by reading its import block: the migration
# chain itself, alembic's own configuration (``migrations/env.py`` sets
# ``version_table_schema``), the ORM classes ``ref_seeds`` seeds THROUGH, the
# builder script, the two modules that say how the bake's cluster runs and where
# the image holds it, and THIS file, whose bake makes the cluster the template
# is built in -- the role the template's grants name among it (:data:`_APP_ROLE`).
# Without it, two trees whose bakes differ derive one tag and share one image:
# a tree whose role fixture still drops the role would then meet a template
# holding grants to it, which refuse the drop.
_FIXED_KEY_INPUTS = (
    "migrations/versions",
    "migrations/env.py",
    "alembic.ini",
    "app/models",
    "scripts/build_test_template.py",
    "scripts/build_test_db_image.py",
    "scripts/_bake_container.py",
    "scripts/private_cluster.py",
)

_TEMPLATE_BUILDER = "scripts/build_test_template.py"

# Modules the builder imports from this repository (``app`` and ``scripts``),
# parsed out of the builder itself.
REPO_IMPORT = re.compile(
    r"^(?:from|import)\s+((?:app|scripts)(?:\.[A-Za-z_][A-Za-z0-9_]*)*)", re.M
)


def key_inputs() -> tuple[str, ...]:
    """Return every path whose content determines the baked template.

    HAND-ENUMERATING THIS WAS WRONG AND WAS MEASURED WRONG.  The first
    version listed four modules by hand -- and missed
    ``app/append_only_infrastructure.py``, which
    ``build_test_template._populate_template`` also re-applies after
    ``alembic upgrade``.  A review changed ``APPEND_ONLY_TABLES`` to attach
    three more triggers to a fourth table and the cache key did not move, so
    the stale image would have been reused and the verifier never run.  That
    is a set defined by recollection, and this repo has paid for that shape
    before.

    So the repository half is DERIVED from the builder's own import block:
    the census comes from the file that does the work, and a future import
    lands in the key without anyone remembering to add it.  It reads
    ``scripts`` imports as well as ``app`` ones because the build's verdict
    is an input too: ``scripts/schema_parity.py`` (finding plan#1858)
    decides whether a template is built at all, and a change to what it
    compares must re-run it rather than reuse an image it never judged.
    The rest is fixed because it shapes the template without appearing
    there -- see :data:`_FIXED_KEY_INPUTS`.

    Deriving still cannot see a TRANSITIVE import, which is why
    ``app/models`` is in the fixed half and why the key is only an
    optimisation: :func:`_verify_image` refuses a stale artifact whatever the
    key said, and it now runs on every invocation rather than only after a
    build.

    ``from app import create_app`` resolves to the WHOLE ``app`` package, so
    any ``app/**/*.py`` edit moves the key and forces a rebuild.  That is
    deliberate: it costs 8.5 s (measured 2026-09-05) and it makes transitive
    imports -- which parsing one file's import block cannot see -- stop
    mattering.  Over-hashing wastes seconds; under-hashing ships a stale
    template, which is the failure this whole script exists to prevent.

    Returns:
        Repo-relative paths, sorted and deduplicated.

    Raises:
        BuildError: When the builder cannot be read.
    """
    builder = _REPO_ROOT / _TEMPLATE_BUILDER
    if not builder.exists():
        raise BuildError(f"{_TEMPLATE_BUILDER} is missing; cannot derive the key")
    found: set[str] = set(_FIXED_KEY_INPUTS)
    for dotted in REPO_IMPORT.findall(builder.read_text(encoding="utf-8")):
        relative = dotted.replace(".", "/")
        if (_REPO_ROOT / f"{relative}.py").exists():
            found.add(f"{relative}.py")
        elif (_REPO_ROOT / relative).is_dir():
            found.add(relative)
    return tuple(sorted(found))


# Kept as a name because the tests and the error messages refer to it; it is
# now computed rather than declared.
KEY_INPUTS = key_inputs()

_READY_TIMEOUT_SECONDS = 60

# The least-privilege runtime role, created in the bake cluster before the
# template exists (:func:`build`), as production's database container
# creates it (``deploy/postgres/provision_roles.sh``) before the deploy
# migrates (``scripts/deploy.sh`` step 3).  Created first, the migration
# replay and the template's re-applied grants take their role-present branch
# as a deploy's do, so the template ships the audit log's grants to it.  Each
# test grants it anything more only inside its own clone, which goes with
# that clone.  It is a login with a password, as production's is; no test
# signs in with it, as each reaches the role by ``SET ROLE``.
_APP_ROLE = "shekel_app"
_CREATE_APP_ROLE_SQL = (
    f"CREATE ROLE {_APP_ROLE} WITH LOGIN PASSWORD 'test-shekel-app-password'"
)
# How much of the template builder's own log a failure report quotes: enough to
# show the last migration revision it ran and whatever it logged after that.
_FAILED_BUILD_LOG_LINES = 40


class BuildError(RuntimeError):
    """A step of the bake failed, with a message naming which one."""


class DockerError(BuildError):
    """A docker command itself failed, so no verdict about the image exists.

    Separate from its parent because the two demand OPPOSITE responses and
    conflating them cost the cache.  ``main`` rebuilds when verification
    returns a verdict of "stale"; a container that never STARTED returns no
    verdict at all, and rebuilding on it treats an infrastructure fault as
    evidence about the image.  Measured on the rootless daemon, where
    ~30% of container starts failed a host-port bind: every invocation
    reported "cached image rejected", rebuilt for 9 s, and buried the real
    error, so the cache never once served its purpose.

    A subclass, not a sibling, so the outer ``except BuildError`` in
    ``main`` still reports it and exits non-zero.
    """


def _run(
    command: list[str], *, capture: bool = True, check: bool = True
) -> subprocess.CompletedProcess[str]:
    """Run a command, raising :class:`BuildError` with its stderr on failure.

    Args:
        command: argv to execute.
        capture: Capture stdout/stderr rather than inheriting them.
        check: Raise when the command exits non-zero.

    Returns:
        The completed process.

    Raises:
        DockerError: When ``check`` and the command exited non-zero.

            This is the DEFAULT classification, not a proof: ``_run`` sees an
            exit status and nothing else, and `docker exec psql` exits
            non-zero both for an unreachable daemon and for a missing
            relation.  A caller that knows it asked a question ABOUT THE
            IMAGE must catch this and re-raise :class:`BuildError` -- see
            ``ask`` inside :func:`_verify_image`.
    """
    result = subprocess.run(
        command, capture_output=capture, text=True, check=False
    )
    if check and result.returncode != 0:
        detail = (result.stderr or result.stdout or "").strip()
        raise DockerError(
            f"{' '.join(command[:3])}... exited {result.returncode}: {detail}"
        )
    return result


def base_image() -> str:
    """The postgres build the template is baked on, and every run's cluster boots: the one
    production runs, read from ``docker-compose.yml``, where alone it is pinned.  A copy of
    the pin here was one nothing moved, and the suite tested a build production did not run.

    Raises:
        BuildError: When that file pins no postgres image by digest, or more than one.
    """
    pinned = _COMPOSE_POSTGRES.findall((_REPO_ROOT / _COMPOSE).read_text(encoding="utf-8"))
    if len(pinned) != 1:
        raise BuildError(f"{_COMPOSE} pins {len(pinned)} postgres images by digest, not one, "
                         "so which build the suite runs on is not known")
    return pinned[0]


def cache_key() -> str:
    """Return a short hex digest of every input that determines the template.

    Returns:
        Twelve hex characters, stable across machines for identical content.

    Raises:
        BuildError: When a declared input does not exist -- a renamed module
            must update :data:`KEY_INPUTS`, because silently dropping an
            input from the key is exactly the staleness this guards against.
    """
    digest = hashlib.sha256()
    for relative in key_inputs():
        target = _REPO_ROOT / relative
        if not target.exists():
            raise BuildError(
                f"key input {relative!r} does not exist. If it moved, update "
                "KEY_INPUTS -- an input silently dropped from the key is a "
                "silently stale image."
            )
        files = (
            sorted(path for path in target.rglob("*.py") if path.is_file())
            if target.is_dir()
            else [target]
        )
        if target.is_dir() and not files:
            raise BuildError(f"key input {relative!r} contains no .py files")
        for path in files:
            digest.update(str(path.relative_to(_REPO_ROOT)).encode())
            digest.update(path.read_bytes())
    digest.update(base_image().encode())
    return digest.hexdigest()[:12]


def migration_head() -> str:
    """Return the head revision of the migration chain.

    Computed from the files rather than by importing alembic, so it costs no
    app import and works against a bare checkout; each file is read by
    :mod:`scripts.migration_chain`, the one parser of a revision id, imported
    here so ``--print-tag`` stays stdlib-only.  The head is the revision that
    no other revision names as its ``down_revision``.

    Returns:
        The head revision id.

    Raises:
        BuildError: When the chain has no head or more than one -- both mean
            the schema this image would be verified against is not
            well-defined, and guessing would defeat the check.
    """
    # Pylint: ``import-outside-toplevel`` -- deferred on purpose; see the docstring.
    from scripts import migration_chain  # pylint: disable=import-outside-toplevel
    revisions: set[str] = set()
    parents: set[str] = set()
    versions = _REPO_ROOT / migration_chain.VERSIONS
    for path in sorted(versions.glob("*.py")):
        text = path.read_text(encoding="utf-8")
        found = migration_chain.revision(text)
        if found:
            revisions.add(found)
        parents.update(migration_chain.down_revisions(text))
    heads = revisions - parents
    if len(heads) != 1:
        raise BuildError(
            f"migration chain has {len(heads)} heads ({sorted(heads)}); the "
            "schema to verify against is not well-defined"
        )
    return heads.pop()


def image_tag(key: str | None = None) -> str:
    """Return the image reference for a cache key.

    Args:
        key: Cache key; computed when omitted.

    Returns:
        A ``repo:tag`` reference.
    """
    return f"{_IMAGE_REPO}:{key or cache_key()}"


def image_exists(tag: str) -> bool:
    """Return whether the image is present locally.

    Args:
        tag: Image reference.

    Returns:
        True when ``docker image inspect`` succeeds.
    """
    return _run(["docker", "image", "inspect", tag], check=False).returncode == 0


def _wait_ready(container: str) -> None:
    """Block until PostgreSQL accepts connections, or fail loud.

    Args:
        container: Container name.

    Raises:
        BuildError: When the cluster is not ready within the timeout.
    """
    deadline = time.monotonic() + _READY_TIMEOUT_SECONDS
    while time.monotonic() < deadline:
        # ``-h 127.0.0.1`` forces TCP, and that is the whole point.  The
        # upstream entrypoint runs a TEMPORARY server during initdb which
        # listens on the unix socket ONLY, so a socket-based ``pg_isready``
        # succeeds against a cluster that is still initialising.  A shutdown
        # issued in that window stops the TEMP server; the entrypoint then
        # starts the real one and the container never stops.  Measured: a
        # container still running 60 s after a clean shutdown was requested.
        # The template build hid this because building takes long enough for
        # init to finish first -- a race won by accident, not a guarantee.
        probe = _run(
            [
                "docker", "exec", container, "pg_isready", "-q",
                "-h", "127.0.0.1", "-U", _private_cluster().USER,
            ],
            check=False,
        )
        if probe.returncode == 0:
            return
        time.sleep(0.2)
    raise BuildError(
        f"{container} did not accept connections within "
        f"{_READY_TIMEOUT_SECONDS}s"
    )


def _wait_stopped(container: str) -> None:
    """Block until the bake's container has ended, and refuse one that ended badly.

    It exits 0 only when postgres did not crash AND the copy of its cluster
    finished (:mod:`scripts._bake_container`).  An immediate stop exits 0 too,
    and is refused after the commit, by :func:`_verify_image`.

    Args:
        container: Container name.

    Raises:
        BuildError: When it is still running after the timeout, which means
            the cluster never shut down, or when it ended on any other status;
            committing either would save no cluster or part of one.
    """
    deadline = time.monotonic() + _READY_TIMEOUT_SECONDS
    while time.monotonic() < deadline:
        state = _run(
            [
                "docker", "inspect", "-f",
                "{{.State.Running}} {{.State.ExitCode}}", container,
            ],
            check=False,
        ).stdout.split()
        if state == ["false", "0"]:
            return
        if state[:1] == ["false"]:
            log = _run(["docker", "logs", "--tail", "20", container], check=False)
            raise BuildError(
                f"{container} exited {state[1]}: its cluster did not shut down "
                "cleanly, or could not be copied into the image. The end of its "
                f"log:\n{(log.stdout + log.stderr).strip()}"
            )
        time.sleep(0.2)
    raise BuildError(
        f"{container} was still running {_READY_TIMEOUT_SECONDS}s after a "
        "shutdown was requested; committing it would save no cluster"
    )


def _mapped_port(container: str) -> str:
    """Return the host port docker assigned to the cluster.

    Args:
        container: Container name.

    Returns:
        The host port as a string.

    Raises:
        BuildError: When no port mapping is published.
    """
    mapping = _run(["docker", "port", container, "5432/tcp"]).stdout.strip()
    if not mapping or ":" not in mapping:
        raise BuildError(f"no published port for {container}: {mapping!r}")
    return mapping.rsplit(":", 1)[1]


def template_checks() -> tuple[tuple[str, str, int], ...]:
    """Return the ``(label, sql, expected)`` checks a HEAD-built database is graded by.

    The list is :func:`scripts._template_checks.template_checks`' (split out
    at plan step ``balance:X-bi-6-4d-2``, when this file reached pylint's
    1000-line cap); this is its door here, raising the bake's own
    :class:`BuildError`, and ``tests/test_scripts/test_init_database_one_transaction.py``
    grades a first boot by the same list through it.

    Returns:
        The checks, each family's count from its producer's own constant.

    Raises:
        BuildError: When a producer's constant cannot be read.
    """
    # Pylint: import-outside-toplevel -- ``--print-tag`` imports nothing beyond
    # the standard library (``test_print_tag_imports_nothing_beyond_the_standard_library``),
    # and ``scripts`` is not; only a verification reaches this.
    # pylint: disable=import-outside-toplevel
    from scripts._template_checks import TemplateCheckError
    from scripts._template_checks import template_checks as checks

    try:
        return checks()
    except TemplateCheckError as exc:
        raise BuildError(str(exc)) from exc


def _builder_failure(stdout: str, stderr: str) -> str:
    """Return the report for a failed ``build_test_template.py`` run.

    BOTH streams (ruling **R-BAL121**).  The builder runs the chain through the
    deploy's own runner, so ``migrations/env.py`` leaves its logging to the
    app: each migration revision is logged as the app's JSON on STDOUT, and
    the traceback goes to stderr.  Quoting only stderr would drop the line
    that names the revision that was running when the build failed.

    Args:
        stdout: The builder's standard output.
        stderr: Its standard error.

    Returns:
        The last :data:`_FAILED_BUILD_LOG_LINES` lines of stdout, then stderr.
    """
    log_tail = stdout.strip().splitlines()[-_FAILED_BUILD_LOG_LINES:]
    return (
        "build_test_template.py failed.\n"
        f"Its log (stdout, last {_FAILED_BUILD_LOG_LINES} lines):\n"
        + "\n".join(log_tail)
        + "\nIts error (stderr):\n"
        + stderr.strip()
    )


def _private_cluster() -> ModuleType:
    """The throwaway cluster's one home (``scripts/private_cluster.py``), imported when a
    command first needs a daemon or a cluster.

    Deferred so ``--print-tag``, which other worktrees' prunes run, imports nothing beyond the
    standard library (``test_print_tag_imports_nothing_beyond_the_standard_library``).

    Returns:
        The module.
    """
    # Pylint: ``import-outside-toplevel`` -- deferred on purpose; see the docstring.
    import scripts.private_cluster as cluster  # pylint: disable=import-outside-toplevel
    return cluster


@contextlib.contextmanager
def _started(tag: str) -> Iterator[Cluster]:
    """The image ``tag`` started AS A RUN STARTS IT (ruling plan#4660), for as long as the
    ``with`` lasts: through ``scripts/private_cluster.py``'s start, in memory and non-durable,
    owned by a token this makes and stopped by it on every way out but a KILL
    (:func:`_end_on_signal`), so the baked image has one way to start.  Anything the stop
    could not remove is named on stderr, never dropped.

    Args:
        tag: Image reference to start.

    Yields:
        The started cluster.

    Raises:
        BuildError: When the cluster ended by itself before it accepted a question.  A
            VERDICT: the image cannot run one, so ``main`` rebuilds it.
        DockerError: When it did not start for any other reason, docker's refusal or a
            cluster still starting at the cap.  A FAULT: it says nothing about the image.
    """
    cluster_home = _private_cluster()
    token = cluster_home.new_token()
    try:
        try:
            cluster = cluster_home.start(
                f"shekel-verify-{tag.rsplit(':', 1)[1]}-{os.getpid()}", token, tag
            )
        except cluster_home.ClusterEnded as ended:
            raise BuildError(f"{tag} holds a cluster that cannot run: {ended}") from ended
        except cluster_home.ClusterError as unstarted:
            raise DockerError(f"{tag} could not be started: {unstarted}") from unstarted
        yield cluster
    finally:
        for survivor in cluster_home.stop(token):
            print(f"  {survivor}", file=sys.stderr)


def _verify_image(tag: str) -> None:
    """Start the committed image and re-run the builder's own assertions.

    This is the correctness argument, and the reason the cache key is only an
    optimisation.  It also catches the class of failure that the clean-
    shutdown requirement exists for: a commit taken over a crash-recovery
    cluster loses its most recent ``CREATE DATABASE``, so the template is
    simply absent and nothing else would notice until a suite run failed
    confusingly.  The image is started as a run starts it (:func:`_started`).

    The template takes no connections, so every question about its contents
    is asked of a copy (:data:`_VERIFY_COPY_DATABASE`), made as each test's
    database is made.  The copy goes with the cluster, so nothing drops it.

    Args:
        tag: Image reference to verify.

    Raises:
        BuildError: When the image does not contain a usable template -- a
            verdict, on which ``main`` rebuilds.
        DockerError: When docker itself failed, or the image did not start,
            so no verdict was reached.
    """
    with _started(tag) as cluster:

        def ask(database: str, sql: str) -> str:
            """Return one scalar from the committed image, or run one statement.

            Re-raises a failed statement as :class:`BuildError`.  ``_run`` cannot
            draw this line: it sees an exit status, and `docker exec` exits
            non-zero both when the DAEMON is unreachable (a fault) and when
            psql rejects the SQL because a relation is missing (a verdict --
            the image is wrong and must be rebuilt).  Only the caller knows
            it asked a question about the image's contents.

            Args:
                database: Database to query inside the committed image.
                sql: A query returning exactly one scalar, or a statement
                    returning none.

            Returns:
                The scalar, stripped; for a statement, psql's command tag.

            Raises:
                BuildError: When the query fails, which means the image does
                    not have the shape this verification requires.
                DockerError: When `docker exec` could not run at all.
            """
            command = ["docker", *_private_cluster().in_container(
                cluster.container, "psql", "-d", database, "-tAc", sql)]
            probe = _run(command, check=False)
            if probe.returncode != 0:
                detail = (probe.stderr or probe.stdout or "").strip()
                raise BuildError(
                    f"{tag} could not answer {sql!r} against {database!r}: "
                    f"{detail}. The image does not match this tree -- it is "
                    "rebuilt rather than reported."
                )
            return probe.stdout.strip()

        present = ask(
            "postgres",
            "SELECT count(*) FROM pg_database "
            f"WHERE datname = '{_TEMPLATE_DATABASE}'",
        )
        if present != "1":
            raise BuildError(
                f"{tag} has no template database (got {present!r}). The "
                "commit did not capture it -- check that BAKED_PGDATA is in "
                "no mount and that the cluster was shut down cleanly before "
                "it was copied there."
            )
        # A clone of the template, as each test's database is; ``ask`` reports
        # a refused copy as a verdict on the image.
        ask(
            "postgres",
            f"CREATE DATABASE {_VERIFY_COPY_DATABASE} "
            f"TEMPLATE {_TEMPLATE_DATABASE}",
        )

        # EXISTENCE IS NOT ENOUGH, and an earlier draft of this function
        # stopped there while the module docstring claimed it "re-runs the
        # builder's own assertions".  An empty database called
        # shekel_test_template would have passed.  These four are what make
        # the cache key an optimisation rather than the correctness
        # argument: a stale or truncated image is refused here, loudly,
        # whatever the key said.
        head = migration_head()
        # Ask whether the table exists before selecting from it.  An empty
        # database called shekel_test_template otherwise fails with psql's
        # raw `relation "alembic_version" does not exist`, which is true but
        # tells the reader nothing about what to do; measured on a
        # deliberately empty probe image.
        if ask(_VERIFY_COPY_DATABASE, "SELECT to_regclass('alembic_version')") == "":
            raise BuildError(
                f"{tag} has a template database with no alembic_version "
                "table, so it was never migrated. The template is empty -- "
                "check that build_test_template.py actually ran, and rebuild "
                "with --force."
            )
        stamped = ask(_VERIFY_COPY_DATABASE, "SELECT version_num FROM alembic_version")
        if stamped != head:
            raise BuildError(
                f"{tag} is stamped {stamped!r} but the migration chain's head "
                f"is {head!r}. The image is STALE -- it was baked against a "
                "different schema. Rebuild with --force."
            )
        # EXACT counts, from the producer's own constants -- not ``> 0``.
        # An earlier version accepted any positive count, and a probe image
        # carrying 1 of 19 account types and 50 of 52 audit triggers passed.
        # This function is the design's safety net for a wrong cache key, so
        # a threshold weaker than the builder's own assertions defeats it:
        # a template missing an entire trigger family would sail through.
        # The counts are IMPORTED rather than restated, so there is one home
        # for each of them, and the list itself has one home too
        # (:func:`template_checks`), which a first boot is graded by as well.
        for label, sql, expected in template_checks():
            answer = ask(_VERIFY_COPY_DATABASE, sql)
            if answer != str(expected):
                raise BuildError(
                    f"{tag} failed verification ({label}): got {answer!r}, "
                    f"expected {expected}. The image does not match this "
                    "tree -- rebuild with --force."
                )
        log_rows = ask(_VERIFY_COPY_DATABASE, "SELECT count(*) FROM system.audit_log")
        if log_rows != "0":
            raise BuildError(
                f"{tag} ships {log_rows} audit_log rows; the template must "
                "start from a known zero or every clone inherits them."
            )
        recovered = _run(["docker", "logs", cluster.container], check=False)
        if "was not properly shut down" in (recovered.stdout + recovered.stderr):
            raise BuildError(
                f"{tag} boots into crash recovery, so it was committed over "
                "an unclean shutdown. The template may be missing writes; "
                "rebuild with --force."
            )


def build(tag: str) -> None:
    """Bake the template into ``tag``.

    Args:
        tag: Image reference to create.

    Raises:
        BuildError: When any step fails.
    """
    # The PID suffix is load-bearing in a repo where several checkouts run
    # at once.  The cache key is a CONTENT hash, so two worktrees on the same
    # branch derive the SAME key by construction -- and each of these helpers
    # opens with an unconditional `docker rm -f` on its own name.  Without a
    # per-process suffix the second invocation's first act destroys the
    # first's live bake container mid-migration-replay, and neither takes any
    # lock.
    container = f"shekel-bake-{tag.rsplit(':', 1)[1]}-{os.getpid()}"
    _run(["docker", "rm", "-fv", container], check=False)
    postgres = base_image()
    print(f"  starting build container from {postgres.split('@', maxsplit=1)[0]}")
    # Pylint: ``import-outside-toplevel`` -- deferred as :func:`_private_cluster`'s is.
    import scripts._bake_container as bake  # pylint: disable=import-outside-toplevel
    host_port = bake.host_port()
    cluster_home = _private_cluster()
    try:
        try:
            _run(
                [
                    "docker", "run", "-d", "--name", container,
                    *bake.run_arguments(postgres, host_port),
                ]
            )
        except DockerError as exc:
            # Name the port, because the docker error alone reads as a daemon
            # fault and the remedy is different: something on this host already
            # holds 127.0.0.1:<port>.  A re-run picks a different one.
            raise DockerError(
                f"the bake container could not bind 127.0.0.1:{host_port}, "
                "which this process derived from its PID inside "
                f"{bake.PORT_BAND.start}-{bake.PORT_BAND.stop - 1}.  "
                "Something else on this host holds it; re-running picks a "
                f"different port.  docker said: {exc}"
            ) from exc
        _wait_ready(container)
        # The role before the template: see :data:`_APP_ROLE`.  Through
        # `docker exec`, as every question `_verify_image` asks goes.
        _run(
            [
                "docker", "exec", container, "psql", "-U", cluster_home.USER,
                "-d", "postgres", "-v", "ON_ERROR_STOP=1",
                "-c", _CREATE_APP_ROLE_SQL,
            ]
        )
        # Asked back from docker rather than reused from ``host_port``: the
        # point is to confirm the publish actually happened, and a value this
        # process already holds cannot confirm anything.
        port = _mapped_port(container)
        admin = (
            f"postgresql://{cluster_home.USER}:{cluster_home.PASSWORD}"
            f"@127.0.0.1:{port}/postgres"
        )
        print(f"  running build_test_template.py against 127.0.0.1:{port}")
        # ONE producer for the template.  A second migrate-and-seed path
        # written into this file would be rule 14's shape: two spellings of
        # one value, agreeing until they do not.
        builder = subprocess.run(
            [sys.executable, str(_REPO_ROOT / "scripts/build_test_template.py")],
            cwd=str(_REPO_ROOT),
            env={
                "PATH": "/usr/bin:/bin",
                "HOME": str(Path.home()),
                "TEST_ADMIN_DATABASE_URL": admin,
                # The builder calls ``create_app``, which refuses without the
                # pinned locale (ruling recurrence:R-R92).  The parent's value
                # is passed ONLY when it has one: an empty string would stop
                # the child's ``load_dotenv()`` supplying it from a host
                # ``.env`` (dotenv never overrides a variable already set).
                **({"LC_ALL": os.environ["LC_ALL"]}
                   if "LC_ALL" in os.environ else {}),
            },
            capture_output=True,
            text=True,
            check=False,
        )
        if builder.returncode != 0:
            raise BuildError(_builder_failure(builder.stdout, builder.stderr))
        # Quote the builder's own verification line rather than inferring
        # success from a zero exit.  It prints the counts it checked; a
        # build that somehow produced nothing would still exit 0 if its
        # assertions were skipped, and this is the cheapest place to notice.
        for line in builder.stdout.splitlines():
            if line.startswith(("  Step 3/4", "  Step 4/4", "DONE:")):
                print(f"  builder: {line.strip()}")
        print("  template built; shutting the cluster down cleanly")
        # See point 2 in the module docstring: `docker stop` alone is a race.
        #
        # This exec is NOT checked, and that is not laziness.  The container
        # ends once postgres has and its cluster is copied, which kills a
        # `docker exec` still waiting to see postgres gone.
        # Measured: exit 137 (SIGKILL) after "waiting for server to shut
        # down....", i.e. the shutdown WORKED and the messenger died with it.
        # Checking the status here would fail a successful build.
        #
        # What establishes the shutdown does not depend on this exit code.
        # The container's own status, below, rules out a crash; _verify_image,
        # refusing an image that boots into crash recovery, proves it clean.
        # The instrument is the outcome, not the command.
        _run(
            [
                "docker", "exec", "-u", "postgres", container,
                "pg_ctl", "-D", cluster_home.PGDATA, "-m", "fast", "-w", "stop",
            ],
            check=False,
        )
        _wait_stopped(container)
        print(f"  committing {tag}")
        # Untag any predecessor first so a rebuild does not leave a ~489 MB
        # dangling image behind; `docker commit` to an existing tag orphans
        # the old layers silently, and two such were already on this daemon
        # from probe bakes before anyone noticed.
        _run(["docker", "rmi", "-f", tag], check=False)
        # A commit saves the container's command and environment too: put back
        # the base image's command and name the saved cluster, so an image
        # started by hand boots it rather than running the bake's script.
        _run(
            [
                "docker", "commit", "--change", 'CMD ["postgres"]',
                "--change", f"ENV PGDATA={cluster_home.BAKED_PGDATA}", container, tag,
            ]
        )
    finally:
        _run(["docker", "rm", "-fv", container], check=False)

    print("  verifying the committed image")
    try:
        _verify_image(tag)
    except DockerError:
        # KEEP THE IMAGE.  A container that never started says nothing about
        # what was just committed, and untagging here would throw away a good
        # ~9 s bake because a host port bind lost a race -- which is exactly
        # the confusion DockerError exists to prevent.  This arm was missed on
        # the first pass and an adversarial review caught it.
        raise
    except BuildError:
        # DO NOT LEAVE A REFUSED IMAGE TAGGED.  It would be accepted by the
        # next invocation's existence check, and the failure that produced it
        # would never be seen again.
        _run(["docker", "rmi", "-f", tag], check=False)
        raise


def _prune_stale_images() -> None:
    """Remove the stale images of earlier keys; ``main`` calls this only after a build.

    Imported here so ``--print-tag``, which other worktrees' prunes run, is stdlib-only.
    """
    # Pylint: ``import-outside-toplevel`` -- deferred on purpose; see the docstring.
    import scripts.prune_test_db_images as _prune  # pylint: disable=import-outside-toplevel
    _prune.prune_stale_images(_IMAGE_REPO, _REPO_ROOT)


def main(argv: list[str] | None = None) -> int:
    """Ensure the template image exists for the current tree.

    Args:
        argv: Command-line arguments; ``sys.argv[1:]`` when omitted.

    Returns:
        Process exit code.
    """
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "--force", action="store_true", help="rebuild even if the tag exists"
    )
    parser.add_argument(
        "--print-tag",
        action="store_true",
        help="print the tag for this tree and exit without building",
    )
    parser.add_argument(
        "--json", action="store_true", help="emit a machine-readable summary"
    )
    args = parser.parse_args(argv)

    try:
        tag = image_tag()
        if args.print_tag:
            print(tag)
            return 0
        # ONE DAEMON FOR ALL OF IT: the one a run's cluster goes to, judged before
        # anything is asked of it and exported, as ``scripts/test.sh`` does, so by
        # hand with ``DOCKER_HOST`` unset nothing is baked on a daemon the
        # verification's start (``scripts/private_cluster.py``) then refuses.
        cluster_home = _private_cluster()
        try:
            chosen = cluster_home.daemon()
        except cluster_home.ClusterError as refused:
            print(f"ERROR: {refused}", file=sys.stderr)
            return 2
        if chosen:
            os.environ["DOCKER_HOST"] = chosen
        present = image_exists(tag)
        if present and not args.force:
            # VERIFY A CACHED IMAGE TOO.  An earlier version verified only
            # after a build, so a bake whose verification FAILED left the bad
            # image tagged and every later invocation short-circuited on
            # "already present" and returned 0.  Measured: a crash-recovery
            # image was accepted with exit 0 by the very run that would have
            # refused it seconds earlier.  One failed bake poisoned the tag
            # permanently, and reported success.
            print(f"{tag} already present; verifying")
            try:
                _verify_image(tag)
            except DockerError:
                # No verdict was reached, so there is nothing to conclude
                # about the image.  Report it rather than rebuilding on it.
                raise
            except BuildError as stale:
                print(f"  cached image rejected: {stale}", file=sys.stderr)
                print("  discarding it and rebuilding")
                _run(["docker", "rmi", "-f", tag], check=False)
                build(tag)
                _prune_stale_images()
            print(f"DONE: {tag} ready.")
        else:
            print(f"Building {tag}")
            build(tag)
            _prune_stale_images()
            print(f"DONE: {tag} ready.")
        if args.json:
            print(json.dumps({"tag": tag, "rebuilt": not present or args.force}))
        return 0
    except BuildError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1


def _end_on_signal(signum: int, _frame: FrameType | None) -> None:
    """End on TERM or HUP as on a Ctrl-C, by an exception, so each ``finally`` here removes
    the container it started.  Unhandled, either signal ends Python with none of them run,
    and a container keeps its cluster in memory until it is found.  A second one is
    ignored, so it cannot cut that removal short.

    Raises:
        SystemExit: Always, with the status a shell gives a command the signal ended.
    """
    for ending in (signal.SIGTERM, signal.SIGHUP):
        signal.signal(ending, signal.SIG_IGN)
    raise SystemExit(128 + signum)


if __name__ == "__main__":
    for _ending in (signal.SIGTERM, signal.SIGHUP):
        signal.signal(_ending, _end_on_signal)
    raise SystemExit(main())
