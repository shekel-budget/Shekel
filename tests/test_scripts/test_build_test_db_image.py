"""The test-db image's cache key covers everything that shapes the template.

``scripts/build_test_db_image.py`` bakes ``shekel_test_template`` into a
tagged image so a test run can start a container instead of replaying the
whole migration chain.  The tag is a hash of the inputs, and the tempting
version of that hash -- "the migrations" -- is WRONG in a way that corrupts
results rather than merely slowing them.

``build_test_template._populate_template`` re-applies IN-CODE trigger and
constraint definitions *after* ``alembic upgrade``, deliberately, so the
latest definition wins over the migration-frozen one.  So editing
``app/audit_infrastructure.py``, ``app/opening_infrastructure/`` or any other
module it re-applies changes the template while ``migrations/`` stays
byte-identical.  A migrations-only key would hand back a stale image and every
suite thereafter would run against the wrong triggers, green.

These tests pin that: each derived input must move the key, and every
``app`` module the builder imports must be covered.  That second assertion
is the one whose absence mattered -- the first version of this module
parametrized over a HAND-COPY of the declared inputs, so it could catch a
removal from that list and never an omission from it, and
``app/append_only_infrastructure.py`` was omitted while these tests sat
green.  They need no docker daemon and no database.

The image's CONTENTS are not asserted here; that is done at bake time by
``_verify_image``, which starts the committed image and refuses it if the
template is missing, unmigrated, stamped at anything but the migration
chain's head, off any exact count ``template_checks`` names, or shipping
audit rows.  Three deliberately-bad images were fed to it and all three
were refused.
"""
from __future__ import annotations

import ast
import contextlib
import importlib.util
import os
import subprocess
import sys
from pathlib import Path

import pytest

from scripts import private_cluster
from scripts import prune_test_db_images as _PRUNE

_REPO_ROOT = Path(__file__).resolve().parents[2]
_SCRIPT = _REPO_ROOT / "scripts/build_test_db_image.py"


def _load_module():
    """Import the builder by path, without requiring scripts/ on sys.path.

    Returns:
        The imported module object.
    """
    spec = importlib.util.spec_from_file_location("build_test_db_image", _SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules["build_test_db_image"] = module
    spec.loader.exec_module(module)
    return module


_MODULE = _load_module()


@pytest.fixture(name="events", autouse=True)
def _events_fixture(monkeypatch: pytest.MonkeyPatch) -> list[tuple[str, ...]]:
    """Stand in for the stale-image prune in EVERY test here, recording each call.

    ``main`` prunes after a build, and a test that drives ``main`` through a
    stubbed build must never reach the real prune: it lists, and REMOVES,
    images on whatever daemon ``DOCKER_HOST`` names, which under
    ``scripts/test.sh`` is this host's.

    The stand-in replaces the function ON the prune module, which is the
    attribute the builder's deferred import reads at the call, so the
    call-site tests below go red if ``main`` reaches any other function.  The
    prune module's command runner is replaced too, with one that fails the
    test, so a path that reached the real prune some other way runs nothing.

    Args:
        monkeypatch: Used to replace the prune and its command runner.

    Returns:
        The shared event log; a test's own stubs may append to it too.
    """
    log: list[tuple[str, ...]] = []
    monkeypatch.setattr(
        _PRUNE,
        "prune_stale_images",
        lambda image_repo, repo_root: log.append(("prune", image_repo, str(repo_root))),
    )

    def _refuse(command: list[str], cwd: Path | None = None) -> None:
        """Fail the test before the real prune can run any command."""
        raise AssertionError(f"a builder test reached the real prune: {command} in {cwd}")

    monkeypatch.setattr(_PRUNE, "_run", _refuse)
    # ``main`` asks which daemon it may use before anything else; no case here needs one.
    monkeypatch.setattr(private_cluster, "daemon", lambda: "")
    return log


class TestCacheKeyCoversEveryTemplateInput:
    """Every declared input moves the key, so none can go stale unnoticed."""

    def test_the_key_is_stable_for_an_unchanged_tree(self) -> None:
        """Two calls agree, or the tag would churn on every invocation."""
        assert _MODULE.cache_key() == _MODULE.cache_key()

    def test_every_declared_input_exists(self) -> None:
        """A renamed input must break loudly, not drop out of the hash."""
        for relative in _MODULE.key_inputs():
            assert (_REPO_ROOT / relative).exists(), (
                f"{relative!r} is a derived key input but does not exist; an "
                "input dropped from the key is a silently stale image"
            )

    @pytest.mark.parametrize("relative", [
        "migrations/versions",
        "migrations/env.py",
        "alembic.ini",
        "app/models",
        "scripts/build_test_template.py",
        "scripts/build_test_db_image.py",
        "scripts/_bake_container.py",
        "scripts/private_cluster.py",
    ])
    def test_every_fixed_input_is_in_the_key(self, relative: str) -> None:
        """Each input the key covers whatever the template builder imports, as a literal.

        The other cases here read their list from the key itself, so an input dropped
        from it drops out of them too, and they stay green.  The last two say how the
        bake's cluster runs and where the image holds it (step#4640): without them an
        edit to either would reuse an image baked the old way.

        Args:
            relative: The input the key must cover.
        """
        assert relative in _MODULE.key_inputs()

    def test_a_missing_input_raises_rather_than_being_skipped(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """``cache_key`` refuses a declared-but-absent input.

        That raise is the whole defence against an input quietly leaving the
        hash, and it was untested: replacing it with ``continue`` -- exactly
        the behaviour its own message warns about -- left this module at 10
        passed.

        Args:
            tmp_path: A root holding only the builder, so the key derives
                normally and then finds its inputs absent.
            monkeypatch: Used to repoint the module's repo root.
        """
        # The builder must be PRESENT, or key_inputs() raises first with
        # "cannot derive the key" and the raise under test never runs -- a
        # distinction the first version of this test got wrong.
        builder = tmp_path / "scripts/build_test_template.py"
        builder.parent.mkdir(parents=True)
        builder.write_text(
            (_REPO_ROOT / "scripts/build_test_template.py").read_text(
                encoding="utf-8"
            ),
            encoding="utf-8",
        )
        monkeypatch.setattr(_MODULE, "_REPO_ROOT", tmp_path)

        with pytest.raises(_MODULE.BuildError, match="does not exist"):
            _MODULE.cache_key()

    def test_the_builder_s_repo_imports_are_all_in_the_key(self) -> None:
        """Every ``app`` and ``scripts`` module the builder imports contributes to the key.

        This is the assertion whose ABSENCE let the first version of the key
        miss ``app/append_only_infrastructure.py``: the parametrize list was
        a hand-copy of the declared inputs, so it could catch a removal from
        that list and never an omission from it. Reading the builder's
        imports independently is what closes that.
        """
        builder = (
            _REPO_ROOT / "scripts/build_test_template.py"
        ).read_text(encoding="utf-8")
        covered = _MODULE.key_inputs()

        imported = set(_MODULE.REPO_IMPORT.findall(builder))
        # The derivation must SEE the comparison module, or this loop would
        # pass vacuously over a key that never covered it (finding#1858).
        assert "scripts.schema_parity" in imported
        for dotted in imported:
            relative = dotted.replace(".", "/")
            candidates = (relative, f"{relative}.py")
            assert any(
                candidate in covered
                or any(candidate.startswith(f"{c}/") for c in covered)
                for candidate in candidates
            ), (
                f"the builder imports {dotted!r} but nothing in the cache key "
                f"covers it ({covered}); a change to it would reuse a stale "
                "image"
            )

    @pytest.mark.parametrize("relative", _MODULE.key_inputs())
    def test_touching_an_input_changes_the_key(
        self, relative: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Editing any declared input yields a different tag.

        Copies the tree's inputs into a scratch root, points the module at
        it, and appends a comment to one file.  The repository itself is
        never modified.

        Args:
            relative: The declared input to perturb.
            tmp_path: pytest-provided scratch directory.
            monkeypatch: Used to repoint the module's repo root.
        """
        for declared in (*_MODULE.KEY_INPUTS, "docker-compose.yml"):
            source = _REPO_ROOT / declared
            target = tmp_path / declared
            target.parent.mkdir(parents=True, exist_ok=True)
            if source.is_dir():
                target.mkdir(parents=True, exist_ok=True)
                for path in source.rglob("*.py"):
                    copy = target / path.relative_to(source)
                    copy.parent.mkdir(parents=True, exist_ok=True)
                    copy.write_bytes(path.read_bytes())
            else:
                target.write_bytes(source.read_bytes())

        monkeypatch.setattr(_MODULE, "_REPO_ROOT", tmp_path)
        before = _MODULE.cache_key()

        perturbed = tmp_path / relative
        victim = (
            sorted(perturbed.rglob("*.py"))[0]
            if perturbed.is_dir()
            else perturbed
        )
        victim.write_text(
            victim.read_text(encoding="utf-8") + "\n# key probe\n",
            encoding="utf-8",
        )

        assert _MODULE.cache_key() != before, (
            f"editing {victim.relative_to(tmp_path)} did not change the cache "
            f"key, so a change to {relative!r} would reuse a stale image"
        )


class TestMigrationHead:
    """The head the baked image is verified against is well defined."""

    def test_the_chain_has_exactly_one_head(self) -> None:
        """Two heads mean the schema to verify against is ambiguous."""
        head = _MODULE.migration_head()

        assert head, "no migration head found"
        assert len(head) >= 8, f"implausible revision id {head!r}"

    def test_the_head_is_not_any_revision_s_parent(self) -> None:
        """Independent re-derivation: nothing may descend from the head.

        Computed a different way from the function under test -- by grepping
        for the head as a ``down_revision`` -- so the two would have to be
        wrong together.
        """
        head = _MODULE.migration_head()
        versions = _REPO_ROOT / "migrations/versions"

        children = [
            path.name
            for path in versions.glob("*.py")
            if f'down_revision = "{head}"' in path.read_text(encoding="utf-8")
            or f"down_revision = '{head}'" in path.read_text(encoding="utf-8")
        ]

        assert not children, (
            f"{head} is reported as the head but {children} descend from it"
        )


class TestADockerFaultIsNotAVerdictAboutTheImage:
    """A container that never started says NOTHING about the baked image.

    ``main`` verifies a cached image on every invocation and rebuilds when
    verification rejects it.  Both outcomes arrived as ``BuildError``, so a
    ``docker run`` that failed for a reason having nothing to do with the
    image -- on the rootless daemon, a host-port bind that loses a race with
    an outbound connection about 30% of the time -- was reported as "cached
    image rejected" and triggered a 9 s rebuild, every invocation, with the
    real error buried in the rebuild's output.  The cache never served its
    purpose and nothing said so.
    """

    def test_a_failed_command_raises_the_infrastructure_class(self) -> None:
        """``_run`` only ever runs docker, so its failures are faults.

        Driven through the interpreter rather than ``docker`` so the
        assertion is about the raise TYPE and holds where no daemon exists.
        """
        with pytest.raises(_MODULE.DockerError):
            # Pylint: ``protected-access`` -- ``_run`` is the builder's private
            # helper and the unit under test here: its raise TYPE is the
            # property, and no public entry point reaches it without docker.
            # pylint: disable=protected-access
            _MODULE._run([sys.executable, "-c", "raise SystemExit(3)"])

    def test_the_fault_class_is_still_a_build_error(self) -> None:
        """``main``'s outer handler must keep reporting it and exiting 1."""
        assert issubclass(_MODULE.DockerError, _MODULE.BuildError)

    def test_main_does_not_rebuild_when_the_container_would_not_start(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """The defect: an unreachable daemon read as a stale image."""
        rebuilt: list[str] = []
        monkeypatch.setattr(_MODULE, "image_tag", lambda: "shekel-test-db:deadbeef")
        monkeypatch.setattr(_MODULE, "image_exists", lambda tag: True)
        monkeypatch.setattr(_MODULE, "build", rebuilt.append)

        def _no_start(tag: str) -> None:
            """Fail the way a refused container start does."""
            raise _MODULE.DockerError("docker run -d... exited 125: bind: address already in use")

        monkeypatch.setattr(_MODULE, "_verify_image", _no_start)

        assert _MODULE.main([]) == 1
        assert not rebuilt, (
            "rebuilt on an infrastructure fault; a container that never "
            "started is not evidence that the image is stale"
        )

    def test_main_still_rebuilds_on_a_real_verdict(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """The carve-out must not disarm the rebuild it carves out of.

        Without this arm the test above passes on code that never rebuilds
        at all, which would silently un-fix the poisoned-tag defect
        ``main``'s verify-on-every-invocation exists for.
        """
        rebuilt: list[str] = []
        monkeypatch.setattr(_MODULE, "image_tag", lambda: "shekel-test-db:deadbeef")
        monkeypatch.setattr(_MODULE, "image_exists", lambda tag: True)
        monkeypatch.setattr(_MODULE, "build", rebuilt.append)
        monkeypatch.setattr(_MODULE, "_run", lambda *a, **k: None)

        def _stale(tag: str) -> None:
            """Fail the way a genuinely stale image does."""
            raise _MODULE.BuildError(f"{tag} has no template database (got '0')")

        monkeypatch.setattr(_MODULE, "_verify_image", _stale)

        assert _MODULE.main([]) == 0
        assert rebuilt == ["shekel-test-db:deadbeef"]


class TestTheBuilderUsesOnlyADaemonAClusterMayGoTo:
    """``main`` takes its daemon from ``private_cluster.daemon``, which refuses the system one.

    The bake and the verification's start must reach ONE daemon, judged before anything is
    made on it: named and not judged, a by-hand run with no rootless socket baked on the
    daemon that runs production, then refused to verify what it had left there.
    """

    def test_every_docker_command_goes_to_the_daemon_it_names(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """The daemon's answer is in ``DOCKER_HOST`` by the first docker question."""
        asked: list[str | None] = []
        monkeypatch.setenv("DOCKER_HOST", "unix:///another/docker.sock")
        monkeypatch.setattr(private_cluster, "daemon", lambda: "unix:///rootless/docker.sock")
        monkeypatch.setattr(_MODULE, "image_tag", lambda: "shekel-test-db:deadbeef")
        monkeypatch.setattr(_MODULE, "_verify_image", lambda tag: None)

        def _present(_tag: str) -> bool:
            """Record the daemon docker would be handed; the image is there."""
            asked.append(os.environ.get("DOCKER_HOST"))
            return True

        monkeypatch.setattr(_MODULE, "image_exists", _present)

        assert _MODULE.main([]) == 0
        assert asked == ["unix:///rootless/docker.sock"]


class TestStaleImagesArePrunedOnlyAfterABuild:
    """The ruling: "After each new build, the runner removes old test images".

    A new build and the rebuild of a rejected cached image are builds; a
    cache hit and ``--print-tag`` are not, and neither may remove anything.
    What the prune removes is ``tests/test_scripts/test_prune_test_db_images.py``'s
    subject; this pins only WHEN ``main`` calls it, and with what.  The event
    log records the prune module's OWN function (see the autouse fixture), so
    the two after-a-build tests also prove ``main`` reaches that function and
    not some other one the builder bound.
    """

    _TAG = "shekel-test-db:deadbeef"
    _PRUNE = ("prune", "shekel-test-db", str(_REPO_ROOT))

    def _stub(
        self, monkeypatch: pytest.MonkeyPatch, events: list[tuple[str, ...]], *, present: bool
    ) -> None:
        """Stub the tag, the existence check and the build, logging each build.

        Args:
            monkeypatch: Used to replace the builder's collaborators.
            events: The log the autouse prune stand-in writes to.
            present: Whether the image is already on the daemon.
        """
        monkeypatch.setattr(_MODULE, "image_tag", lambda: self._TAG)
        monkeypatch.setattr(_MODULE, "image_exists", lambda tag: present)
        monkeypatch.setattr(_MODULE, "build", lambda tag: events.append(("build", tag)))

    def test_a_new_build_is_followed_by_a_prune(
        self, monkeypatch: pytest.MonkeyPatch, events: list[tuple[str, ...]]
    ) -> None:
        """An absent image is built, and only then are stale ones pruned."""
        self._stub(monkeypatch, events, present=False)

        assert _MODULE.main([]) == 0
        assert events == [("build", self._TAG), self._PRUNE]

    def test_a_rebuilt_rejected_image_is_followed_by_a_prune(
        self, monkeypatch: pytest.MonkeyPatch, events: list[tuple[str, ...]]
    ) -> None:
        """A cached image verification refuses is rebuilt, then stale ones pruned."""
        self._stub(monkeypatch, events, present=True)
        monkeypatch.setattr(_MODULE, "_run", lambda *a, **k: None)

        def _stale(tag: str) -> None:
            """Fail the way a genuinely stale image does."""
            raise _MODULE.BuildError(f"{tag} has no template database (got '0')")

        monkeypatch.setattr(_MODULE, "_verify_image", _stale)

        assert _MODULE.main([]) == 0
        assert events == [("build", self._TAG), self._PRUNE]

    def test_a_cache_hit_prunes_nothing(
        self, monkeypatch: pytest.MonkeyPatch, events: list[tuple[str, ...]]
    ) -> None:
        """A verified cached image is no build, so nothing is pruned."""
        self._stub(monkeypatch, events, present=True)
        monkeypatch.setattr(_MODULE, "_verify_image", lambda tag: None)

        assert _MODULE.main([]) == 0
        assert not events

    def test_print_tag_prunes_nothing(
        self, monkeypatch: pytest.MonkeyPatch, events: list[tuple[str, ...]]
    ) -> None:
        """``--print-tag`` resolves the tag and touches nothing else."""
        self._stub(monkeypatch, events, present=False)

        assert _MODULE.main(["--print-tag"]) == 0
        assert not events

    def test_print_tag_imports_nothing_beyond_the_standard_library(self) -> None:
        """Every other worktree's prune runs THIS tree's ``--print-tag``.

        So nothing outside the standard library, ``app`` included, may be
        able to stop it answering, which is why the prune module is imported
        only after a build.  This runs the real script in a fresh interpreter
        and requires every top-level module it newly imports to be in
        ``sys.stdlib_module_names``; ``--print-tag`` reads files and runs no
        command.  A ``scripts`` module it imports, the postgres pin's one
        reader (``scripts/postgres_pin.py``), is let through by name
        (ruling#5637): anything beyond the standard library such a module
        reached would be imported too, and show here as its own top-level
        name.
        """
        probe = (
            "import runpy, sys\n"
            "before = {name.split('.')[0] for name in sys.modules}\n"
            "sys.argv = ['build_test_db_image.py', '--print-tag']\n"
            "try:\n"
            f"    runpy.run_path({str(_SCRIPT)!r}, run_name='__main__')\n"
            "except SystemExit as done:\n"
            "    assert done.code == 0, done.code\n"
            "new = {name.split('.')[0] for name in sys.modules} - before\n"
            "print(sorted(new - sys.stdlib_module_names - {'scripts'}))\n"
        )

        result = subprocess.run(
            [sys.executable, "-c", probe], capture_output=True, text=True, check=False
        )

        assert result.returncode == 0, result.stderr
        tag, beyond_stdlib = result.stdout.splitlines()
        assert tag.startswith("shekel-test-db:"), tag
        assert beyond_stdlib == "[]", f"--print-tag imported {beyond_stdlib}"


class TestTheBuilderLeavesNothingBehind:
    """Every container the builder starts is removed WITH its volume.

    The baked image inherits the base image's ``VOLUME`` declaration, so a
    ``docker rm -f`` without ``-v`` leaks one anonymous volume per container.
    Measured on the rootless daemon: 0 -> 1 -> 4 volumes across two suite
    invocations, unbounded, on a daemon whose metadata nothing prunes.
    """

    def test_every_removal_takes_the_volume_with_it(self) -> None:
        """A bare ``rm -f`` anywhere in the builder re-opens the leak."""
        source = _SCRIPT.read_text(encoding="utf-8")

        bare = [
            line.strip()
            for line in source.splitlines()
            if '"docker", "rm", "-f"' in line
        ]

        assert not bare, f"these removals drop the anonymous volume: {bare}"

    @pytest.mark.parametrize(
        ("refused", "raised"),
        [(True, "DockerError"), (False, "BuildError")],
        ids=["a start the cluster module refuses", "a verdict reached inside it"],
    )
    def test_the_verification_starts_as_a_run_does_and_stops_by_its_token(
        self, monkeypatch: pytest.MonkeyPatch, refused: bool, raised: str
    ) -> None:
        """The checked image starts through ``scripts/private_cluster.py``
        (ruling#4660), so it owns no ``docker run`` of its own to leak, and it is
        stopped by the token it was started under on both arms: a start the
        module refuses, reported as a fault, and a verdict reached inside it.

        Args:
            monkeypatch: Used to stand in for the cluster module and docker.
            refused: Whether the start fails.
            raised: The builder's error class the verification must raise.
        """
        started: list[str] = []
        stopped: list[str] = []

        def _start(name: str, token: str, image: str) -> private_cluster.Cluster:
            """Record the token started under; refuse when the case says so."""
            started.append(token)
            if refused:
                raise private_cluster.ClusterError(f"docker could not start {name} from {image}")
            return private_cluster.Cluster("c0ffee", Path("/nowhere"))

        def _stop(token: str) -> list[str]:
            """Record the token stopped by; nothing survives."""
            stopped.append(token)
            return []

        monkeypatch.setattr(private_cluster, "new_token", lambda: "ab" * 16)
        monkeypatch.setattr(private_cluster, "start", _start)
        monkeypatch.setattr(private_cluster, "stop", _stop)
        monkeypatch.setattr(
            _MODULE, "_run",
            lambda command, **kwargs: subprocess.CompletedProcess(command, 1, "", "no relation"),
        )

        with pytest.raises(getattr(_MODULE, raised)) as caught:
            # Pylint: ``protected-access`` -- ``_verify_image`` is the unit under
            # test, and ``main`` reaches it only past the image's existence check.
            _MODULE._verify_image("shekel-test-db:deadbeef")  # pylint: disable=protected-access

        # A fault is a DockerError, and a verdict a BuildError that is NOT one,
        # since the fault class is a subclass of the verdict's.
        assert isinstance(caught.value, _MODULE.DockerError) is refused, caught.value
        assert started == stopped == ["ab" * 16]

    @pytest.mark.parametrize("function", ["build"])
    def test_the_container_start_is_inside_the_cleanup_try(
        self, function: str
    ) -> None:
        """A start that fails after CREATE must still be cleaned up.

        ``docker run`` sat outside the ``try`` in both helpers, so a refused
        start left the container behind in ``Created`` state -- four of them
        accumulated during one session of probing the rootless daemon.  The
        verification has no ``docker run`` of its own since ruling#4660
        (the case above).
        """
        tree = ast.parse(_SCRIPT.read_text(encoding="utf-8"))
        target = next(
            node
            for node in ast.walk(tree)
            if isinstance(node, ast.FunctionDef) and node.name == function
        )

        guarded = {
            id(inner)
            for node in ast.walk(target)
            if isinstance(node, ast.Try)
            for inner in ast.walk(node)
        }
        runs = [
            node
            for node in ast.walk(target)
            if isinstance(node, ast.Constant) and node.value == "run"
        ]

        assert runs, f"no docker run found in {function}"
        unguarded = [node for node in runs if id(node) not in guarded]
        assert not unguarded, (
            f"{function}'s docker run is outside the try that removes the "
            "container, so a failed start leaks it"
        )


class TestTheBakeRunsInMemory:
    """The bake's cluster lives in memory, and only a whole one is saved (ruling#4660).

    Every ``app/**/*.py`` edit bakes, 130 times on 2026-12-15, so a bake that kept its
    cluster on the disk would go on writing beside a suite that no longer does.  The
    cluster goes with its container's memory, so what saves it is the container's own
    copy, and what says the copy is whole is the container's exit status.
    """

    def test_the_cluster_is_built_in_memory_and_saved_outside_it(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """The bake's ``docker run`` and ``docker commit``, as literals.

        The run puts PGDATA on a 2 GiB tmpfs, has the image's entrypoint run
        postgres under the run's three non-durable settings, and copies the
        cluster out once postgres has exited 0.  The commit puts back the base
        image's command and names the saved cluster's directory.

        Args:
            monkeypatch: Used to stub docker and the template builder.
        """
        ran: list[list[str]] = []

        def _record(command: list[str], **kwargs: object) -> object:
            """Record each docker command; the bake's container ends well."""
            ran.append(command)
            return subprocess.CompletedProcess(command, 0, "false 0\n", "")

        monkeypatch.setattr(_MODULE, "_run", _record)
        monkeypatch.setattr(_MODULE, "_wait_ready", lambda container: None)
        monkeypatch.setattr(_MODULE, "_mapped_port", lambda container: "20000")
        monkeypatch.setattr(_MODULE, "_verify_image", lambda tag: None)
        monkeypatch.setattr(
            _MODULE.subprocess, "run",
            lambda *a, **k: subprocess.CompletedProcess([], 0, "", ""),
        )
        monkeypatch.setattr(_MODULE.os, "getpid", lambda: 12768 + 7)

        _MODULE.build("shekel-test-db:deadbeef")

        name = "shekel-bake-deadbeef-12775"
        run = next(command for command in ran if command[1] == "run")
        # The pin production runs, read by its one reader (ruling#5622).
        base = _MODULE.base_image()
        assert run == [
            "docker", "run", "-d", "--name", name,
            "-e", "POSTGRES_USER=shekel_user", "-e", "POSTGRES_PASSWORD=shekel_pass",
            "-e", "POSTGRES_DB=postgres", "-e", "PGDATA=/pgdata",
            "--mount", "type=tmpfs,destination=/pgdata,tmpfs-size=2147483648",
            # 20000 + 12775 % 12768
            "-p", "127.0.0.1:20007:5432", base,
            "sh", "-c",
            'docker-entrypoint.sh postgres "$@" && cp -a /pgdata /pgdata-baked', "sh",
            "-c", "fsync=off", "-c", "synchronous_commit=off", "-c", "full_page_writes=off",
        ]
        assert [command for command in ran if command[1] == "commit"] == [[
            "docker", "commit", "--change", 'CMD ["postgres"]',
            "--change", "ENV PGDATA=/pgdata-baked", name, "shekel-test-db:deadbeef",
        ]]

    def test_a_bake_that_ended_badly_is_never_committed(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """A container that exited on anything but 0 holds no whole cluster.

        Postgres crashed, or the copy out of memory failed part way:
        either way the bake stops before the commit, quoting the container's log,
        which goes with the container.

        Args:
            monkeypatch: Used to stub docker and the template builder.
        """
        ran: list[str] = []

        def _record(command: list[str], **kwargs: object) -> object:
            """Record each docker command; the copy ran out of disk."""
            ran.append(command[1])
            said = {
                "inspect": ("false 1\n", ""),
                "logs": ("", "cp: write error: No space left on device\n"),
            }.get(command[1], ("", ""))
            return subprocess.CompletedProcess(command, 0, *said)

        monkeypatch.setattr(_MODULE, "_run", _record)
        monkeypatch.setattr(_MODULE, "_wait_ready", lambda container: None)
        monkeypatch.setattr(_MODULE, "_mapped_port", lambda container: "20000")
        monkeypatch.setattr(
            _MODULE.subprocess, "run",
            lambda *a, **k: subprocess.CompletedProcess([], 0, "", ""),
        )

        with pytest.raises(_MODULE.BuildError) as caught:
            _MODULE.build("shekel-test-db:deadbeef")

        assert "exited 1" in str(caught.value)
        assert "cp: write error: No space left on device" in str(caught.value)
        assert "commit" not in ran
        assert ran[-1] == "rm", "the container must still be removed"


class TestOnlyTheVerificationProvesACleanShutdown:
    """An image committed over an unclean shutdown is refused when it is started.

    The bake's container exits 0 after an immediate stop as after a clean one (measured
    2026-12-16), so :func:`_wait_stopped` lets both through to the commit.  Postgres
    says which it was when the image is next started, and the verification reads it.
    """

    @staticmethod
    def _verify(monkeypatch: pytest.MonkeyPatch, logged: str) -> None:
        """Verify an image that answers every question rightly and logs ``logged``.

        Args:
            monkeypatch: Used to stand in for the started cluster and docker.
            logged: What the started cluster's container wrote.
        """
        answers = {
            "SELECT count(*) FROM pg_database": "1",
            "CREATE DATABASE": "CREATE DATABASE",
            "SELECT to_regclass": "alembic_version",
            "SELECT version_num": "abc123",
            "SELECT count(*) FROM system.audit_log": "0",
        }

        def _answer(command: list[str], **_kwargs: object) -> object:
            """Answer a question by its SQL; write the log on stderr, as postgres does."""
            if command[1] == "logs":
                return subprocess.CompletedProcess(command, 0, "", logged)
            said = next(a for sql, a in answers.items() if command[-1].startswith(sql))
            return subprocess.CompletedProcess(command, 0, said, "")

        monkeypatch.setattr(_MODULE, "_started", lambda tag: contextlib.nullcontext(
            private_cluster.Cluster("c0ffee", Path("/nowhere"))))
        monkeypatch.setattr(_MODULE, "_run", _answer)
        monkeypatch.setattr(_MODULE, "migration_head", lambda: "abc123")
        monkeypatch.setattr(_MODULE, "template_checks", lambda: ())
        # Pylint: ``protected-access`` -- ``_verify_image`` is the unit under test, and
        # ``main`` reaches it only past the image's existence check.
        _MODULE._verify_image("shekel-test-db:deadbeef")  # pylint: disable=protected-access

    def test_an_image_that_starts_in_crash_recovery_is_refused(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """PostgreSQL's own line for a cluster stopped uncleanly is a verdict (19.0 logs it
        after an immediate stop, measured 2026-12-21)."""
        with pytest.raises(_MODULE.BuildError, match="boots into crash recovery") as caught:
            self._verify(monkeypatch, "LOG:  database system was not properly shut down; "
                         "automatic recovery in progress\n")
        assert not isinstance(caught.value, _MODULE.DockerError)

    def test_an_image_that_starts_cleanly_passes(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """The control: the same image, logging a clean shutdown, is accepted."""
        self._verify(monkeypatch, "LOG:  database system was shut down at "
                     "2026-12-16 15:00:00 UTC\n")


class TestTheFaultVerdictLineHoldsAtEverySite:
    """``DockerError`` only helps where the handler was taught to see it.

    An adversarial review found the class introduced, ``main`` updated, and
    the two OTHER places that draw the same line left behind: ``build``'s
    post-verify handler, which untagged a correctly built image on a fault,
    and ``ask``, which runs SQL through ``_run`` and so reported a VERDICT as
    a fault. Each is the introduced class's own defect, at a site it missed.
    """

    def test_a_fault_after_the_commit_does_not_discard_the_image(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """A ~9 s bake must survive a lost port-bind race in verification.

        ``build`` untagged on any ``BuildError``, and ``DockerError`` is one,
        so a container that never started threw away an image that had just
        been committed correctly -- the very confusion the class exists to
        prevent.
        """
        removed: list[list[str]] = []

        def _record(command: list[str], **kwargs: object) -> object:
            """Record docker invocations without running any."""
            removed.append(command)
            return type("R", (), {"returncode": 0, "stdout": "", "stderr": ""})()

        monkeypatch.setattr(_MODULE, "_run", _record)
        monkeypatch.setattr(_MODULE, "_wait_ready", lambda container: None)
        monkeypatch.setattr(_MODULE, "_wait_stopped", lambda container: None)
        monkeypatch.setattr(_MODULE, "_mapped_port", lambda container: 5432)
        monkeypatch.setattr(
            _MODULE.subprocess,
            "run",
            lambda *a, **k: type(
                "P", (), {"returncode": 0, "stdout": "", "stderr": ""}
            )(),
        )

        def _no_start(tag: str) -> None:
            """Fail the way a refused container start does."""
            raise _MODULE.DockerError("docker run -d... exited 125: bind")

        monkeypatch.setattr(_MODULE, "_verify_image", _no_start)

        with pytest.raises(_MODULE.DockerError):
            _MODULE.build("shekel-test-db:deadbeef")

        # `build` legitimately untags a PREDECESSOR before committing, so the
        # property is ordering: nothing may untag the tag AFTER the commit
        # that created it.  Asserting on the bare presence of `rmi` failed
        # here against correct code, which is how this got written properly.
        commits = [i for i, cmd in enumerate(removed) if cmd[1] == "commit"]
        assert commits, f"nothing was committed; docker saw: {removed}"
        after_commit = [
            cmd for cmd in removed[commits[0] + 1:] if cmd[:2] == ["docker", "rmi"]
        ]
        assert not after_commit, (
            "a correctly committed image was discarded because a container "
            f"would not start: {after_commit}"
        )

    def test_a_failed_query_is_a_verdict_so_the_image_is_rebuilt(self) -> None:
        """A missing relation says the IMAGE is wrong, not the daemon.

        ``ask`` runs `docker exec psql` through ``_run``, which classifies
        every non-zero exit as a fault. `docker exec` exits non-zero both for
        an unreachable daemon and for `relation ... does not exist`, so the
        image that used to be rebuilt would instead have reported an error
        and stopped.
        """
        source = _SCRIPT.read_text(encoding="utf-8")
        start = source.index("        def ask(")
        end = source.index("        present = ask(")
        body = source[start:end]

        assert "check=False" in body, (
            "ask() lets _run raise, so a SQL failure is classified as an "
            "infrastructure fault and no longer triggers a rebuild"
        )
        assert "raise BuildError(" in body, (
            "ask() does not re-raise a failed query as a verdict"
        )


class TestAFailedTemplateBuildReportsBothStreams:
    """Ruling R-BAL121: the failure report quotes the builder's log AND its error.

    The template builder runs the migration chain through the deploy's own
    runner (``app.migration_runner``), so ``migrations/env.py`` leaves its
    logging to the app: each revision is logged as JSON on STDOUT and the
    traceback goes to stderr.  A report quoting stderr alone would drop the
    line naming the revision that was running.
    """

    def test_the_report_quotes_the_log_tail_and_the_error(self):
        """The last revisions logged and the traceback both appear; older lines do not."""
        log = "\n".join(
            f'{{"message": "Running upgrade r{i} -> r{i + 1}"}}'
            for i in range(100)
        )
        # Pylint: ``protected-access`` -- ``_builder_failure`` and its line cap
        # are the unit under test, and ``build`` reaches them only through a
        # failed docker bake.
        # pylint: disable=protected-access
        report = _MODULE._builder_failure(log, "Traceback: forged failure\n")

        tail = _MODULE._FAILED_BUILD_LOG_LINES
        assert "Running upgrade r99 -> r100" in report
        assert f"Running upgrade r{100 - tail} -> r{101 - tail}" in report
        assert f"Running upgrade r{99 - tail} -> r{100 - tail}" not in report
        assert report.rstrip().endswith("Traceback: forged failure")


class TestTheTemplateBuilderStartsUnderThePinnedLocale:
    """The scrubbed environment carries ``LC_ALL`` -- when there is one.

    ``build`` runs ``build_test_template.py`` with only ``PATH``, ``HOME`` and
    the admin DSN, and that builder calls ``create_app``, which refuses to
    start without the pinned locale (plan step ``recurrence:R12``, ruling
    ``R-R92``).  ``scripts/test.sh`` exports it, so a suite run that bakes the
    image proves the pass-through arm -- every CI run does, since its runner
    caches no image -- while a local run whose image is already built never
    reaches ``build``.  No run proves the OTHER arm: a hand run from a shell
    without ``LC_ALL`` must leave the variable ABSENT, not empty, because an
    empty value stops the child's ``load_dotenv()`` taking it from a host
    ``.env`` (dotenv never overrides a variable that is already set).
    """

    @staticmethod
    def _builder_env(monkeypatch: pytest.MonkeyPatch) -> dict[str, str]:
        """Run ``build`` with docker stubbed out; return the builder's env.

        The builder is made to fail, which stops ``build`` right after the
        one call under test.

        Args:
            monkeypatch: Used to stub docker and capture the subprocess call.

        Returns:
            The environment ``build`` handed ``build_test_template.py``.
        """
        seen: dict[str, str] = {}

        def _capture(*_args: object, **kwargs: object) -> object:
            """Record the builder's environment, then fail the build."""
            seen.update(kwargs["env"])
            return type(
                "P", (), {"returncode": 1, "stdout": "", "stderr": "stopped"}
            )()

        monkeypatch.setattr(
            _MODULE,
            "_run",
            lambda *a, **k: type(
                "R", (), {"returncode": 0, "stdout": "", "stderr": ""}
            )(),
        )
        monkeypatch.setattr(_MODULE, "_wait_ready", lambda container: None)
        monkeypatch.setattr(_MODULE, "_mapped_port", lambda container: 5432)
        monkeypatch.setattr(_MODULE.subprocess, "run", _capture)
        with pytest.raises(
            _MODULE.BuildError, match="build_test_template.py failed"
        ):
            _MODULE.build("shekel-test-db:deadbeef")
        return seen

    def test_the_parent_s_value_is_passed_through(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """The parent's own value reaches the builder, whatever it is.

        A sentinel rather than the pin, so a builder that wrote the pin
        itself whenever the parent had any value would fail here.
        """
        monkeypatch.setenv("LC_ALL", "xx_XX.sentinel")
        assert self._builder_env(monkeypatch)["LC_ALL"] == "xx_XX.sentinel"

    def test_an_absent_value_stays_absent_rather_than_empty(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """A shell with no ``LC_ALL`` leaves the child free to read ``.env``."""
        monkeypatch.delenv("LC_ALL", raising=False)
        assert "LC_ALL" not in self._builder_env(monkeypatch)
