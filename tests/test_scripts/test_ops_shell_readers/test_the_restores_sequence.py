"""The restore's whole sequence: its steps in order, what it says of a failure, and a pre-deploy
dump in one transaction.
"""

from __future__ import annotations

import pytest

from ._helpers import (
    _START,
    _STARTED_AS,
    _PROVISION_ROLES,
    _HOOK_CHECK,
    _HAND_OVER,
    _DUMP_SQL,
    _restore_functions,
    _PREDEPLOY_DUMP,
    _restore_main,
)


class TestRestoreSaysWhereAFailureLeftIt:
    """The exit trap names the state a failure left, and the way on from it.

    The ERR trap it replaced never ran: bash runs no ERR trap inside a
    function without errtrace, and every step runs inside ``main``.  The
    first test is the one that fails on it.
    """

    _BANNER = "============================================================"

    def test_a_failed_restore_names_the_safety_dump(self, tmp_path):
        """The restore's ``psql`` failed inside the destructive window: the
        guidance says the database may be empty and names the dump to
        recover; nothing is handed over or started."""
        result, calls = _restore_main(
            tmp_path, safety_dump=True, failing=frozenset({"restore"}),
        )
        assert result.returncode == 1, result.stdout + result.stderr
        assert "RESTORE FAILED INSIDE THE DESTRUCTIVE WINDOW" in result.stderr
        dumps = list((tmp_path / "dumps").glob("pre_restore_safety_*.sql.gz"))
        assert len(dumps) == 1, dumps
        assert (
            f"      ./scripts/restore.sh --skip-safety-dump {dumps[0]}"
            in result.stderr.splitlines()
        ), result.stderr
        assert "The app container was left STOPPED on purpose." in result.stderr
        assert _HAND_OVER not in calls, calls
        assert _START not in calls, calls

    def test_a_failed_hand_over_says_how_to_finish(self, tmp_path):
        """Restored, not handed over: the guidance says to put right what the
        hand-over's own error names first, since a hand-over run again over
        the same cause fails again (a short owner password, measured
        2026-11-13), then gives the hand-over and the start to run, and the
        script keeps its own exit status."""
        result, calls = _restore_main(
            tmp_path, failing=frozenset({"hand-over"}),
        )
        assert result.returncode == 1, result.stdout + result.stderr
        assert "RESTORED, BUT NOT HANDED TO THE OWNER" in result.stderr
        assert "what stopped the hand-over (its error is above)" in result.stderr
        lines = result.stderr.splitlines()
        assert (
            "      docker exec --env POSTGRES_DB=shekel probe-db " + _PROVISION_ROLES
        ) in lines, result.stderr
        assert "      docker " + _START in lines, result.stderr
        assert "RESTORE FAILED INSIDE" not in result.stderr
        assert _START not in calls, calls

    def test_a_failed_start_says_where_to_read_why(self, tmp_path):
        """Restored and handed over, the start failed: the guidance gives the
        logs to read and the start to run again."""
        result, calls = _restore_main(tmp_path, failing=frozenset({"up"}))
        assert result.returncode == 1, result.stdout + result.stderr
        assert "RESTORED, BUT THE APP DID NOT START" in result.stderr
        lines = result.stderr.splitlines()
        logs = _START.replace("up --pull never -d app", "logs")
        assert "      docker " + logs in lines, result.stderr
        assert "      docker " + _START in lines, result.stderr
        assert calls.index(_HAND_OVER) < calls.index(_START), calls

    @pytest.mark.parametrize("failing, commands", [
        ("restore", [f"{_STARTED_AS} --skip-safety-dump {{dump}}"]),
        ("hand-over", [
            f"docker exec --env POSTGRES_DB=shekel probe-db {_PROVISION_ROLES}",
            f"docker {_START}"]),
        ("up", ["docker " + _START.replace("up --pull never -d app", "logs"),
                f"docker {_START}"]),
    ])
    def test_a_root_run_prints_each_command_with_sudo(self, tmp_path, failing, commands):
        """Production's restore runs as root, over a stack whose ``.env`` root alone can read,
        and its operator types what it prints from their own account: each command begins with
        ``sudo``, and none is printed without it."""
        result, _ = _restore_main(
            tmp_path, safety_dump=True, failing=frozenset({failing}), as_root=True,
        )
        assert result.returncode == 1, result.stdout + result.stderr
        dumps = list((tmp_path / "dumps").glob("pre_restore_safety_*.sql.gz"))
        assert len(dumps) == 1, dumps
        printed = [line.strip() for line in result.stderr.splitlines()
                   if line.startswith("      ") and ("docker " in line or _STARTED_AS in line)]
        assert printed == ["sudo " + command.format(dump=dumps[0]) for command in commands], (
            result.stderr)

    def test_a_refusal_before_the_drop_prints_no_guidance(self, tmp_path):
        """Nothing was changed, so there is no state to report: no banner, and
        the app is never stopped."""
        result, calls = _restore_main(
            tmp_path, failing=frozenset({"hook-check"}),
        )
        assert result.returncode == 1, result.stdout + result.stderr
        assert self._BANNER not in result.stderr
        assert "stop probe-app" not in calls, calls

    def test_a_restore_runs_its_steps_in_order_and_prints_no_guidance(
        self, tmp_path,
    ):
        """Checked, dumped, stopped, dropped, restored, handed over, started:
        each step's docker call in that order, and a clean exit."""
        result, calls = _restore_main(tmp_path, safety_dump=True)
        assert result.returncode == 0, result.stdout + result.stderr
        assert self._BANNER not in result.stderr
        config = _START.replace("up --pull never -d app", "config --quiet")

        def first(prefix: str) -> int:
            """The index of the first call opening with *prefix*."""
            return next(i for i, call in enumerate(calls) if call.startswith(prefix))

        order = [
            first(_HOOK_CHECK), first(config), first("exec probe-db pg_dump"),
            first("stop probe-app"),
            first("exec probe-db psql -U shekel_user -d postgres --quiet -c DROP"),
            first("exec -i probe-db psql"), first(_HAND_OVER), first(_START),
        ]
        assert order == sorted(order), calls


class TestRestoreTakesAPreDeployDump:
    """ruling#3675: a pre-deploy dump is restored in ONE transaction.

    ``pg_restore --clean`` drops only what the dump holds, so a table the failed
    release's committed migration added made the typed restore refuse
    (finding#3674).  The script drops the app's schemas inside the transaction first,
    and sends its COMMIT only once ``pg_restore`` has written the whole dump.
    """

    _BANNER = "============================================================"

    #: What the restore's ``psql`` reads, worked by hand: the transaction, the
    #: app's schemas as ``_backup_lib.sh`` lists them, the dump, the COMMIT.
    _STREAM = (
        "BEGIN;\n"
        "SET LOCAL client_min_messages = warning;\n"
        "DROP SCHEMA IF EXISTS ref, auth, budget, salary, system CASCADE;\n"
        + _DUMP_SQL
        + "COMMIT;\n"
    )

    def test_it_runs_its_steps_in_order_and_never_drops_the_database(
        self, tmp_path,
    ):
        """Checked, decoded, dumped, stopped, connections ended, restored in the
        transaction, handed over, started: each step's docker call in that order,
        and no DROP DATABASE, which a nightly restore runs.

        The transaction's two calls, ``pg_restore`` writing the dump as SQL and
        ``psql`` reading it, are the two ends of one pipeline, started together,
        so either may reach the stub first: each is held only to its place
        between the connections' end and the hand-over.
        """
        result, calls = _restore_main(tmp_path, safety_dump=True, predeploy=True)
        assert result.returncode == 0, result.stdout + result.stderr
        assert self._BANNER not in result.stderr

        def first(prefix: str) -> int:
            """The index of the first call opening with *prefix*."""
            return next(i for i, call in enumerate(calls) if call.startswith(prefix))

        ended = first("exec probe-db psql -U shekel_user -d postgres -c SELECT"
                      " pg_terminate_backend")
        order = [
            first(_HOOK_CHECK), first(_START.replace("up --pull never -d app",
                                                     "config --quiet")),
            first("exec -i probe-db pg_restore -f /dev/null"),
            first("exec probe-db pg_dump"), first("stop probe-app"), ended,
            first(_HAND_OVER), first(_START),
        ]
        assert order == sorted(order), calls
        for end in ("exec -i probe-db pg_restore --clean --if-exists --file -",
                    "exec -i probe-db psql -U shekel_user -d shekel --quiet"
                    " --set ON_ERROR_STOP=1 --output /dev/null"):
            assert ended < first(end) < first(_HAND_OVER), calls
        assert not [call for call in calls if "DATABASE" in call], calls

    def test_the_restore_is_one_transaction_that_drops_the_app_schemas_first(
        self, tmp_path,
    ):
        """psql reads BEGIN, the drop, the dump and COMMIT, in that order, and
        nothing else: psql runs no ``--single-transaction`` of its own."""
        result, calls = _restore_main(tmp_path, predeploy=True)
        assert result.returncode == 0, result.stdout + result.stderr
        assert (tmp_path / "psql.in").read_text(encoding="utf-8") == self._STREAM
        assert not [call for call in calls if "--single-transaction" in call
                    and "psql -U shekel_user -d shekel " in call], calls

    def test_the_schemas_dropped_are_the_backup_library_s(self, tmp_path):
        """The drop names ``SHEKEL_APP_SCHEMAS`` as it stands, so the list has one
        home: two schemas set in its place are the two the drop names."""
        result, _ = _restore_functions(
            tmp_path, 'SHEKEL_APP_SCHEMAS=(alpha beta); predeploy_restore_sql "$1"',
            str(tmp_path),
        )
        assert result.returncode == 0, result.stderr
        assert (
            "DROP SCHEMA IF EXISTS alpha, beta CASCADE;" in result.stdout.splitlines()
        ), result.stdout

    def test_a_dump_that_does_not_decode_is_refused_before_anything_is_changed(
        self, tmp_path,
    ):
        """A truncated or corrupt dump: refused by name, nothing dumped, stopped
        or restored, and no banner, since nothing changed."""
        result, calls = _restore_main(
            tmp_path, safety_dump=True, predeploy=True,
            failing=frozenset({"decode"}),
        )
        assert result.returncode == 1, result.stdout + result.stderr
        assert (
            "Pre-deploy dump does not decode end to end in probe-db's pg_restore,"
            in result.stdout
        ), result.stdout
        assert self._BANNER not in result.stderr
        assert not [call for call in calls if call.startswith(
            ("exec probe-db pg_dump", "stop ", "exec -i probe-db psql"))], calls

    def test_a_stream_cut_short_ends_without_its_commit(self, tmp_path):
        """``pg_restore`` stopped part way: psql reads no COMMIT, so the server
        rolls the transaction back, and the guidance says nothing changed and
        to run the same restore again; nothing is handed over or started."""
        result, calls = _restore_main(
            tmp_path, predeploy=True, failing=frozenset({"dump-sql"}),
        )
        assert result.returncode == 1, result.stdout + result.stderr
        assert (tmp_path / "psql.in").read_text(encoding="utf-8") == (
            self._STREAM.removesuffix("COMMIT;\n")
        )
        assert "RESTORE FAILED, AND ITS TRANSACTION ROLLED BACK" in result.stderr
        lines = result.stderr.splitlines()
        assert f"      {tmp_path / _PREDEPLOY_DUMP}" in lines, result.stderr
        assert "The app container was left STOPPED on purpose." in result.stderr
        assert _HAND_OVER not in calls, calls
        assert _START not in calls, calls

    def test_a_failed_hand_over_says_the_dump_kept_its_owners(self, tmp_path):
        """Restored, not handed over: the guidance says the dump's owners and
        grants are in place, not that every object is the superuser's as a
        nightly backup's are, and gives the hand-over and the start."""
        result, _ = _restore_main(
            tmp_path, predeploy=True, failing=frozenset({"hand-over"}),
        )
        assert result.returncode == 1, result.stdout + result.stderr
        assert "RESTORED, BUT NOT HANDED TO THE OWNER" in result.stderr
        assert "with\n  the owners and grants it holds" in result.stderr
        assert "every object\n  in it is still the superuser's" not in result.stderr
        assert "what stopped the hand-over (its error is above)" in result.stderr
        assert "      docker " + _START in result.stderr.splitlines()
