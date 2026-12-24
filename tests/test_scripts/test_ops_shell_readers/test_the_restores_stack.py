"""The restore starts the app the way docker compose made it, and hands the database to the owner
with the database container's script.
"""

from __future__ import annotations

import pytest

from ._helpers import (
    _LABELS,
    _START,
    _PROVISION_ROLES,
    _HOOK_CHECK,
    _HAND_OVER,
    _AppContainer,
    _RESTORE_CONFIG,
    _restore_functions,
    _restore_main,
)


class TestRestoreStartsTheAppTheWayComposeMadeIt:
    """ruling#3534: the start is a ``docker compose up``, which deploys first.

    A ``docker start`` runs no deploy since task#3421, so the app would serve
    a restored database its code is ahead of, holding no grant on it.  The
    compose command is read from the app container's own labels, so it
    names the stack the restore stopped and never a compose file of the
    directory the script runs from.
    """

    @pytest.mark.parametrize(
        ("labels", "argv"),
        [
            (_LABELS, _START.split(" ")),
            (
                {
                    "project": "other",
                    "project.working_dir": "/srv/other stack",
                    "project.config_files": "/srv/other stack/compose.yml",
                    "service": "web",
                },
                [
                    "compose", "--project-name", "other",
                    "--project-directory", "/srv/other stack",
                    "--file", "/srv/other stack/compose.yml",
                    "up", "--pull", "never", "-d", "web",
                ],
            ),
        ],
        ids=["two-files", "one-file-another-service"],
    )
    def test_the_start_is_the_compose_up_its_labels_name(
        self, tmp_path, labels, argv,
    ):
        """Every word of the start comes from a label, each label one word;
        the project is parsed first, and a ``docker start`` is never run.

        The second case's directory holds a space, which only the bracketed
        log can show is one word.
        """
        result, calls = _restore_functions(
            tmp_path, "read_app_stack; start_app", app=_AppContainer(labels=labels),
        )
        assert result.returncode == 0, result.stdout + result.stderr
        argvs = (tmp_path / "bin" / "argv.log").read_text(
            encoding="utf-8").splitlines()
        config = argv[:argv.index("up")] + ["config", "--quiet"]
        assert argvs.count("".join(f"[{word}]" for word in config)) == 1, argvs
        assert argvs.count("".join(f"[{word}]" for word in argv)) == 1, argvs
        assert calls.index(" ".join(config)) < calls.index(" ".join(argv)), calls
        assert not [call for call in calls if call.startswith("start ")], calls
        assert "Application container is running" in result.stdout

    @pytest.mark.parametrize("missing", list(_LABELS))
    def test_a_missing_label_is_refused_before_anything_is_changed(
        self, tmp_path, missing,
    ):
        """No label, no start: the refusal names it, and compose is never run.

        Without the check an empty project, directory or file list would
        let compose fall back to the current directory's compose file.
        """
        labels = {key: value for key, value in _LABELS.items() if key != missing}
        result, calls = _restore_functions(
            tmp_path, "read_app_stack", app=_AppContainer(labels=labels),
        )
        assert result.returncode == 1, result.stdout + result.stderr
        assert (
            f"App container 'probe-app' has no com.docker.compose.{missing} label"
            in result.stdout
        )
        assert "Nothing has been changed." in result.stdout
        assert not [call for call in calls if call.startswith("compose ")], calls

    def test_a_project_that_does_not_parse_is_refused(self, tmp_path):
        """A file gone or a value unset: refused, naming the check that failed."""
        result, calls = _restore_functions(
            tmp_path, "read_app_stack", failing=frozenset({"config"}),
        )
        assert result.returncode == 1, result.stdout + result.stderr
        assert "does not parse" in result.stdout
        assert (
            "      docker compose --project-name probe-project"
            " --project-directory /stacks/probe"
            " --file /stacks/probe/docker-compose.yml"
            " --file /stacks/probe/docker-compose.override.yml config --quiet"
        ) in result.stdout.splitlines()
        assert "Nothing has been changed." in result.stdout
        assert not [call for call in calls if " up " in call], calls

    def test_with_no_app_container_it_advises_a_host_migration_as_the_owner(
        self, tmp_path,
    ):
        """Nothing to start: no label is read, compose is never run, and the
        advice names the owner login a host migration must run as
        (ruling#3608)."""
        result, calls = _restore_functions(
            tmp_path, "read_app_stack; start_app", app=_AppContainer(exists=False),
        )
        assert result.returncode == 0, result.stdout + result.stderr
        assert calls == ["inspect probe-app"], calls
        assert "Application container 'probe-app' not found" in result.stdout
        assert (
            "Run 'flask db upgrade' from the checkout, with .env's DATABASE_URL"
            " naming the owner login, shekel_owner (ruling#3608)"
        ) in result.stdout

    def test_a_failed_start_stops_the_script(self, tmp_path):
        """The deploy the start runs failed: the script exits 1 and waits for
        nothing."""
        result, calls = _restore_functions(
            tmp_path, "read_app_stack; start_app", failing=frozenset({"up"}),
        )
        assert result.returncode == 1, result.stdout + result.stderr
        assert calls.count(_START) == 1, calls
        assert not [call for call in calls if "State." in call], calls


class TestRestoreHandsTheDatabaseToTheOwner:
    """The restored objects are the superuser's until the provisioning script runs.

    ``scripts/backup.sh`` dumps ``--no-owner --no-privileges``, so the
    restore makes every object the superuser's, holding no grant: the
    owner's deploy could not change one and the web login could read none.
    """

    def test_a_db_container_without_the_script_is_refused_first(self, tmp_path):
        """A stack from before step#2166: refused, and nothing else is asked."""
        result, calls = _restore_functions(
            tmp_path, "check_prerequisites",
            failing=frozenset({"hook-check"}),
        )
        assert result.returncode == 1, result.stdout + result.stderr
        assert (
            f"Database container 'probe-db' holds no executable {_PROVISION_ROLES}."
            in result.stdout
        )
        assert "Nothing has been changed." in result.stdout
        assert calls == [
            "inspect --format {{.State.Running}} probe-db", _HOOK_CHECK,
        ], calls

    def test_the_prerequisites_check_the_script_then_read_the_app_stack(
        self, tmp_path,
    ):
        """The script is checked as a file and executable, then the app's
        project is read and parsed, then the two majors are read (task#5631)."""
        result, calls = _restore_functions(tmp_path, "check_prerequisites")
        assert result.returncode == 0, result.stdout + result.stderr
        assert calls[:3] == [
            "inspect --format {{.State.Running}} probe-db", _HOOK_CHECK,
            "inspect probe-app",
        ], calls
        parsed = [call.endswith(" config --quiet") for call in calls].index(True)
        assert [call.split(" ")[0] for call in calls[parsed + 1:]] == [
            "inspect", "compose", "image", "exec",
        ], calls

    @pytest.mark.parametrize(
        ("database", "call"),
        [
            (None, _HAND_OVER),
            ("probe_data",
             f"exec --env POSTGRES_DB=probe_data probe-db {_PROVISION_ROLES}"),
        ],
        ids=["default-database", "the-database-it-restored"],
    )
    def test_the_hand_over_runs_the_script_on_the_restored_database(
        self, tmp_path, database, call,
    ):
        """The provisioning script, in the database container, told which
        database: the one ``PGDATABASE`` names."""
        prefix = "" if database is None else f"PGDATABASE={database}; "
        result, calls = _restore_functions(
            tmp_path, prefix + 'eval "$1"; hand_over_to_owner', _RESTORE_CONFIG,
        )
        assert result.returncode == 0, result.stdout + result.stderr
        assert calls == [call], calls


class TestRestoreRefusesFilesThatPinAnotherMajor:
    """task#5631: the restore's start makes the database's container again on the image its
    compose files pin, which cannot open another PostgreSQL major's files, as a deploy whose move
    to a new major did not finish leaves the two.  So it is refused before anything is changed."""

    #: What a restore changes: the app stopped, the database written to, the app started.
    _CHANGES = ("stop ", "exec -i ", "exec --env ", "exec probe-db pg_dump ")

    def _refused(self, tmp_path, **stub) -> str:
        """Run a whole restore, which must stop having changed nothing.

        Args:
            tmp_path: pytest's per-test temporary directory.
            **stub: :func:`_restore_stub`'s keyword arguments.

        Returns:
            What it printed.
        """
        result, calls = _restore_main(tmp_path, safety_dump=True, **stub)
        said = result.stdout + result.stderr
        assert result.returncode == 1, said
        assert not [call for call in calls
                    if call.startswith(self._CHANGES) or " up " in call], calls
        assert "Nothing has been" in said, said
        return said

    @pytest.mark.parametrize(("majors", "pinned", "running"), [
        (("PG_MAJOR=19", "180006"), "19", "18"), (("PG_MAJOR=18", "190000"), "18", "19"),
    ], ids=["a-newer-one", "an-older-one"])
    def test_another_major_is_refused(self, tmp_path, majors, pinned, running):
        """Both majors are named, whichever is the newer."""
        said = self._refused(tmp_path, majors=majors)
        assert (f"runs PostgreSQL {running}, and the app's compose files pin {pinned},"
                in said), said

    @pytest.mark.parametrize("stub", [
        {"failing": frozenset({"image-name"})}, {"failing": frozenset({"image"})},
        {"failing": frozenset({"server"})}, {"majors": ("LANG=en_US", "180006")},
        {"majors": ("PG_MAJOR=18", "")},
    ], ids=["no-image-name", "no-image", "no-server", "no-major-named", "an-empty-version"])
    def test_a_major_that_cannot_be_read_is_refused(self, tmp_path, stub):
        """Never taken as equal."""
        said = self._refused(tmp_path, **stub)
        assert "Could not tell the PostgreSQL major" in said, said

    def test_with_no_app_container_nothing_is_asked(self, tmp_path):
        """The restore starts nothing then, so no files' image can meet the database's."""
        result, calls = _restore_main(tmp_path, app=_AppContainer(exists=False),
                                      majors=("PG_MAJOR=19", "180006"))
        assert result.returncode == 0, result.stdout + result.stderr
        assert not [call for call in calls if "server_version_num" in call], calls

    def test_the_same_major_restores(self, tmp_path):
        """The control: the restore goes on to its start."""
        result, calls = _restore_main(tmp_path)
        assert result.returncode == 0, result.stdout + result.stderr
        assert calls.count(_START) == 1, calls
