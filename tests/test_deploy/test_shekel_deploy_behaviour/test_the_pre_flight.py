"""The pre-flight, before anything is written: both images' listings read whole; a target older
than the database, compose files with no migrate service and a target they cannot run refused; a
broken probe never read as safe; and the stamp read that waits for a step 3 still ending.
"""

from __future__ import annotations

import dataclasses
import re
import threading
import time
from unittest import mock

import pytest
from sqlalchemy import text

from app.extensions import db
from tests._empty import EMPTY_LIST
from tests.test_deploy._repository import DEPLOY_LIB

from ._helpers import (
    Command, Schema, _DOWNGRADE, _HEALTHY, _MIGRATION_BEARING, _NEW, _NEW_SHORT, _NO_MIGRATIONS,
    _OLD, _OLD_SHORT, _UNHEALTHY, _as_read, _flat, _refusal, _said,
)


class TestThePreflightIsHonest:
    """The classification itself, since every branch the other parts grade turns on it."""

    def test_it_reports_a_migration_bearing_release(self, stack):
        """The added revisions are named, not merely counted."""
        result = stack.run(_MIGRATION_BEARING, answers=_HEALTHY)
        output = result.stdout + result.stderr
        assert "MIGRATION-BEARING release" in output
        assert "0002_b.py" in output and "0003_c.py" in output
        assert "adds these revisions" in output, output
        assert "0001_a.py" not in output.split("adds these revisions")[1][:200]

    def test_dry_run_reports_the_classification_and_changes_nothing(self, stack):
        """``--dry-run`` answers "can this be rolled back?" without deploying."""
        result = stack.run(_MIGRATION_BEARING, command=Command(dry_run=True), answers=_HEALTHY)
        assert result.returncode == 0
        assert "MIGRATION-BEARING release" in result.stdout, (
            "--dry-run does not report whether the release can be rolled back"
        )
        assert stack.pin == _OLD, "--dry-run moved the pin"
        assert stack.dumps == EMPTY_LIST, "--dry-run took a dump"
        assert not any(
            i.startswith("compose") for i in stack.invocations
        ), "--dry-run started a container"


#: Filler that outgrows a pipe, C-sorted after every fixture revision (the
#: script's ``comm`` needs C-sorted listings): 65,536 lines, 1,245,184 bytes.
#: Measured 2026-10-09 (GNU grep 3.12, Linux 7.2, 4 KiB pages): before a
#: ``grep -q`` matching line 1 exited, a writer filling its pipe in 4 KiB
#: writes got at most 131,072 bytes in, over 300 trials.  This filler is over
#: nine times that, so the writer is still writing when grep leaves.
_PAST_A_PIPE = "".join(f"f{i:07d}_filler.py\n" for i in range(65536))


class TestAListingLargerThanAPipeIsReadWhole:
    """Finding BAL-618, plan step balance:X-dm: a listed revision read as absent.

    ``image_resolves_revisions`` used to ask ``printf '%s\\n' "$listing" |
    grep -q "^${rev}_"`` under ``pipefail``.  ``grep -q`` exits at its first
    match, and printf, if it was still writing, died of SIGPIPE: status 141,
    so a revision on an early line read as ABSENT.  On a fixture of a few
    lines that was a race a loaded CI runner lost now and then.  Findings
    BAL-509 and N-408 recorded this refusal in CI; BAL-618 and N-510 lost
    their output, and their failures match it.  Holding printf between its
    writes reproduced all four on demand.  On a listing larger than the pipe
    plus grep's one read it is no race: printf is still writing when grep
    leaves, every run.  One test per caller, since each asks a safety
    question of its own.
    """

    def test_the_pre_flight_resolves_a_stamp_on_line_one(self, stack):
        """The deploy is not refused up front for a revision the target lists."""
        listing = "0001_a.py\n" + _PAST_A_PIPE
        result = stack.run(Schema(old_migrations=listing, new_migrations=listing, stamped="0001"),
                           answers=_HEALTHY)
        calls = stack.invocations
        assert result.returncode == 0, _said(result, calls)
        assert stack.pin == _NEW, _said(result, calls)

    def test_the_re_pin_decision_resolves_an_unmoved_stamp(self, stack):
        """A failed release that moved no stamp still rolls back on its own."""
        listing = "0001_a.py\n0002_b.py\n" + _PAST_A_PIPE
        result = stack.run(Schema(old_migrations=listing, new_migrations=listing, stamped="0002"),
                           answers=_UNHEALTHY)
        output = result.stdout + result.stderr
        calls = stack.invocations
        assert "REFUSING to roll back" not in output, _said(result, calls)
        assert "rolling back to" in output, _said(result, calls)
        assert stack.pin == _OLD, _said(result, calls)

    def test_the_refusal_resolves_the_stamp_the_target_committed(self, stack):
        """The refusal offers starting the target again, not only the restore."""
        result = stack.run(dataclasses.replace(
            _MIGRATION_BEARING, old_migrations=_MIGRATION_BEARING.old_migrations + _PAST_A_PIPE,
            new_migrations=_MIGRATION_BEARING.new_migrations + _PAST_A_PIPE), answers=_UNHEALTHY)
        refusal = _refusal(result.stdout + result.stderr)
        calls = stack.invocations
        assert stack.pin == _NEW, _said(result, calls)
        assert f"{_NEW_SHORT}'s step 3 COMMITTED its" in refusal, (
            _said(result, calls)
        )
        assert "cannot resolve that revision either" not in refusal, (
            _said(result, calls)
        )


class TestTheDowngradeCaseTheOldDesignCalledSAFE:
    """A target OLDER than the database adds nothing, and cannot boot.

    The defect adversarial review found in the first implementation of R-F8.
    It classified releases by "does the target ADD migrations", which is
    directional: a rollback deploy adds nothing, was therefore called safe,
    took the ordinary path, and produced the two dead containers F-8 is about.
    The question asked now -- "can the target resolve the revision the
    database is stamped at" -- has no direction and catches this before
    anything is written.
    """

    def test_a_target_older_than_the_database_is_refused_up_front(self, stack):
        """It aborts before the dump, the pin, and any container."""
        result = stack.run(_DOWNGRADE, answers=_HEALTHY)
        output = result.stdout + result.stderr
        assert result.returncode == 1
        assert (
            "cannot resolve the revision this database is stamped at"
            in _flat(output)
        )
        assert stack.pin == _OLD, "the pin moved for an unbootable target"
        assert stack.dumps == EMPTY_LIST, "a dump was taken for a refused deploy"
        assert not any(i.startswith("compose") for i in stack.invocations), (
            "a container was started with an image that cannot migrate"
        )

    def test_the_refusal_says_how_a_real_downgrade_is_done(self, stack):
        """It names restore-first rather than leaving the operator stuck."""
        result = stack.run(_DOWNGRADE, answers=_HEALTHY)
        output = result.stdout + result.stderr
        assert (
            "restoring a dump taken at or before that revision FIRST"
            in _flat(output)
        )


class TestABrokenProbeIsNeverReadAsSafe:
    """An empty migration listing is a broken probe, not "no migrations".

    ``ls`` in a renamed directory, a changed WORKDIR, a missing ``xargs`` --
    each yields an empty list, and an empty list used to classify the release
    as safe to roll back, silently disabling the whole check.
    """

    def test_an_empty_listing_aborts_rather_than_assuming(self, stack):
        """Zero migrations from an image is refused, loudly."""
        result = stack.run(Schema(old_migrations="", new_migrations="", stamped="0001"))
        output = result.stdout + result.stderr
        assert result.returncode == 1
        assert "ZERO migrations" in output
        assert stack.pin == _OLD
        assert stack.dumps == EMPTY_LIST


class TestThePreflightAsksWhetherThePreviousImageRunsHere:
    """Card step#2166: a re-pin is a recovery only under compose files the image can run.

    The migrate service runs ``scripts/owner_entrypoint.sh`` from the app's
    image, which an image built before the card does not hold, so the
    pre-flight asks the CURRENT image for it and the dry run reports the
    answer.  The first release of the card is the case it is absent.
    """

    def test_an_image_that_runs_here_keeps_the_rollback_claim(self, stack):
        """The probe answers yes: the ordinary claim, and no other."""
        result = stack.run(_NO_MIGRATIONS, command=Command(dry_run=True))
        output = _as_read(result.stdout + result.stderr)
        assert result.returncode == 0, output
        assert "runs under the compose files in place, so the rollback applies as usual" in (
            output)
        assert "CANNOT run" not in output

    def test_an_image_that_cannot_run_here_is_named_and_no_rollback_claimed(
        self, stack,
    ):
        """The probe answers no: the dry run says a failure is refused, and changes nothing."""
        result = stack.run(_NO_MIGRATIONS, command=Command(dry_run=True),
                           answers={"FAKE_OLD_LAYOUT_RC": "1"})
        output = _as_read(result.stdout + result.stderr)
        assert result.returncode == 0, output
        assert (
            f"{_OLD_SHORT} CANNOT run under the compose files in place: their migrate "
            "service runs /home/shekel/app/scripts/owner_entrypoint.sh" in output
        ), output
        assert "A failure is NOT rolled back by re-pinning it" in output, output
        assert "rollback applies" not in output, output
        assert stack.pin == _OLD
        assert stack.dumps == EMPTY_LIST

    def test_a_probe_docker_cannot_answer_stops_before_the_dump(self, stack):
        """docker fails the probe itself: no guess, no dump, no pin written."""
        result = stack.run(_NO_MIGRATIONS, answers={"FAKE_OLD_LAYOUT_RC": "125"})
        calls = stack.invocations
        output = _as_read(result.stdout + result.stderr)
        assert result.returncode == 1, _said(result, calls)
        assert "could not ask the CURRENT image" in output, _said(result, calls)
        assert "docker run exited 125" in output, _said(result, calls)
        assert stack.pin == _OLD, _said(result, calls)
        assert stack.dumps == EMPTY_LIST, _said(result, calls)
        assert not any(c.startswith("compose") for c in calls), _said(result, calls)


class TestComposeFilesWithNoMigrateServiceAreRefused:
    """Card step#2166: the compose files in place must hold the service that runs the deploy.

    The files reach the host by a release's host steps and the image by this script, so a run
    before those steps meets files from before the card: nothing there would run the target's
    deploy, and its web server refuses the superuser's password they hand it.
    """

    #: What compose lists of the release before the card: no service that runs a deploy.  One
    #: whose name only holds the migrate service's is not it.
    _BEFORE = "db\nvalkey\napp\nmigrate-notes\n"

    @pytest.mark.parametrize("dry_run", [True, False])
    @pytest.mark.parametrize("old_layout_rc", ["0", "1"])
    def test_a_run_is_refused_with_nothing_changed(self, stack, dry_run, old_layout_rc):
        """A dry run and a deploy alike: refused naming the folder and the host steps, after
        the stamp and the migrations are reported, before the dump, the pin and any
        container; and nothing is claimed of either image under a migrate service the files
        do not hold."""
        result = stack.run(_MIGRATION_BEARING, command=Command(dry_run=dry_run),
                           answers={**_HEALTHY, "FAKE_SERVICES": self._BEFORE,
                                    "FAKE_OLD_LAYOUT_RC": old_layout_rc,
                                    "FAKE_NEW_LAYOUT_RC": old_layout_rc})
        calls = stack.invocations
        said = _flat(result.stderr)
        assert result.returncode == 1, _said(result, calls)
        assert f"the compose files in {stack.shekel_dir} hold no migrate service" in said, (
            _said(result, calls))
        assert "docs/runbook/2_deployment.md 2.5 and 2.6. Nothing has been changed." in said, (
            _said(result, calls))
        assert "database is stamped at: 0001" in result.stdout, _said(result, calls)
        assert "MIGRATION-BEARING release" in result.stdout, _said(result, calls)
        assert "run under the compose files in place" not in _as_read(
            result.stdout + result.stderr), _said(result, calls)
        assert stack.pin == _OLD, _said(result, calls)
        assert stack.dumps == EMPTY_LIST, _said(result, calls)
        assert not any(c.startswith("compose") for c in calls), _said(result, calls)

    def test_a_rollback_by_hand_is_refused_too(self, stack):
        """``--rollback`` to an image the machine holds asks the files the same question."""
        result = stack.run(_NO_MIGRATIONS, command=Command(returning_to=_NEW),
                           answers={"FAKE_SERVICES": self._BEFORE})
        calls = stack.invocations
        assert result.returncode == 1, _said(result, calls)
        assert "hold no migrate service" in _flat(result.stderr), _said(result, calls)
        assert stack.pin == _OLD, _said(result, calls)
        assert stack.dumps == EMPTY_LIST, _said(result, calls)

    def test_files_compose_cannot_read_are_refused_in_its_own_words(self, stack):
        """Compose refuses the files, as for a setting ``.env`` lacks: no guess, its error
        shown, no dump, no pin written."""
        result = stack.run(_NO_MIGRATIONS, answers={**_HEALTHY, "FAKE_CONFIG_RC": "1"})
        calls = stack.invocations
        said = _flat(result.stderr)
        assert result.returncode == 1, _said(result, calls)
        assert "required variable OWNER_ROLE_PASSWORD is missing a value" in said, (
            _said(result, calls))
        assert f"could not read the compose files in {stack.shekel_dir}" in said, (
            _said(result, calls))
        assert stack.pin == _OLD, _said(result, calls)
        assert stack.dumps == EMPTY_LIST, _said(result, calls)

    def test_the_files_read_are_the_stacks(self, stack):
        """The question is asked in the stack's folder, whose files ``up`` would run."""
        result = stack.run(_NO_MIGRATIONS, answers=_HEALTHY)
        calls = stack.invocations
        assert result.returncode == 0, _said(result, calls)
        assert "files-read: compose config --services" in calls, _said(result, calls)
        assert f"files-read-in: {stack.shekel_dir}" in calls, _said(result, calls)

    def test_a_dump_only_run_asks_nothing_of_the_files(self, stack):
        """The release's same-day dump is taken before its host steps, under the old files."""
        result = stack.run(_NO_MIGRATIONS, command=Command(args=["--dump-only"]),
                           answers={"FAKE_SERVICES": self._BEFORE})
        calls = stack.invocations
        assert result.returncode == 0, _said(result, calls)
        assert not any(c.startswith("files-read") for c in calls), _said(result, calls)
        assert len(stack.dumps) == 1, _said(result, calls)


class TestATargetThatCannotRunHereIsRefused:
    """Card step#2166: an image that cannot run under the compose files in place is never deployed.

    ``--rollback`` takes any image the machine holds, one built before the card among them.  Its
    migrate container could not start, so its ``up`` would fail once the app serving now had been
    replaced: the pre-flight refuses it instead, though it resolves the stamp.
    """

    def test_it_is_refused_before_the_dump_naming_the_compose_files(self, stack):
        """The probe answers no for the target: no dump, no pin written, no container."""
        result = stack.run(_NO_MIGRATIONS, answers={**_HEALTHY, "FAKE_NEW_LAYOUT_RC": "1"})
        calls = stack.invocations
        said = _flat(result.stderr)
        assert result.returncode == 1, _said(result, calls)
        assert "the TARGET image cannot run under the compose files in place" in said, (
            _said(result, calls))
        assert "/home/shekel/app/scripts/owner_entrypoint.sh" in said, _said(result, calls)
        assert "takes the compose files it ran under as well as its reference" in said, (
            _said(result, calls))
        assert stack.pin == _OLD, _said(result, calls)
        assert stack.dumps == EMPTY_LIST, _said(result, calls)
        assert not any(c.startswith("compose") for c in calls), _said(result, calls)

    def test_a_probe_docker_cannot_answer_stops_before_the_dump(self, stack):
        """docker fails the target's probe: no guess, no dump, no pin written."""
        result = stack.run(_NO_MIGRATIONS, answers={**_HEALTHY, "FAKE_NEW_LAYOUT_RC": "125"})
        calls = stack.invocations
        said = _flat(result.stderr)
        assert result.returncode == 1, _said(result, calls)
        assert "could not ask the TARGET image" in said, _said(result, calls)
        assert "docker run exited 125" in said, _said(result, calls)
        assert stack.pin == _OLD, _said(result, calls)
        assert stack.dumps == EMPTY_LIST, _said(result, calls)


class TestInitDatabaseStillRaises:
    """R-R14's other prohibition, tested by behaviour rather than by shape.

    The earlier source-level version walked the AST for a ``Try`` containing
    the ``command.upgrade`` call.  Review found five wrappings it missed --
    ``except*`` (which parses to ``ast.TryStar``), ``contextlib.suppress``, a
    decorator, a nested function, and a try at the CALL site -- and two
    harmless shapes it wrongly rejected (``try/finally`` with no handler, and
    ``try/except: raise``).  Asking whether the exception actually escapes has
    none of those gaps.
    """

    def test_an_upgrade_failure_propagates_out_of_migrate(self, monkeypatch):
        """``migrate_existing_database`` does not swallow an Alembic error.

        This is the failure mode F-8 turns on: an unresolvable revision must
        abort the deploy loudly rather than let the app boot against a schema
        it cannot describe.
        """
        # Pylint: ``import-outside-toplevel`` -- the module is loaded by path
        # (scripts/ is not a package), and only this test needs it.
        # pylint: disable=import-outside-toplevel
        from app import migration_runner
        from tests._test_helpers import load_init_database_module

        module = load_init_database_module()

        def _boom(*_args, **_kwargs):
            """Stand in for a revision Alembic cannot locate."""
            raise RuntimeError("Can't locate revision identified by 'deadbeef'")

        # Alembic's own ``upgrade``, which the one migration runner calls, so
        # the error starts where a real one would.  It raises before the
        # config's connection is used, so a stand-in that is already inside a
        # transaction (the one question the runner asks of it) takes its place.
        monkeypatch.setattr(migration_runner.command, "upgrade", _boom)
        in_a_transaction = mock.Mock(**{"in_transaction.return_value": True})
        with pytest.raises(RuntimeError, match="Can't locate revision"):
            module.migrate_existing_database(in_a_transaction)


def _the_script_s_stamp_read() -> str:
    """Return the SQL ``db_stamped_revisions`` sends, read from the file that holds it.

    Returns:
        The one ``SELECT ... public.alembic_version ...`` statement the script
        holds, exactly as ``docker exec psql -c`` would send it.
    """
    found = re.findall(
        r'"(SELECT version_num FROM public\.alembic_version[^"]*)"',
        DEPLOY_LIB.read_text(encoding="utf-8"),
    )
    assert len(found) == 1, found
    return found[0]


class TestTheStampReadWaitsForAStep3StillEnding:
    """Plan step balance:X-cv, ruling R-BAL115: the re-read's SQL, on real PostgreSQL.

    The stub (``_stub_programs.py``'s ``_write_fake_docker``) can pin only how the
    stamp question is SPELLED.  This runs
    the script's own statement against the test database while another
    connection holds an uncommitted stamp UPDATE -- the state a stopped
    deploy's step 3 leaves when its COMMIT is still on the
    wire -- and measures that the read WAITS for it (PostgreSQL reports the
    reader blocked on a lock) and then returns the COMMITTED stamp, not the
    one it would have read past.
    """

    def test_the_read_waits_then_returns_what_step_3_committed(self):
        """Blocked while the UPDATE is open; the new stamp once it commits."""
        engine = db.engine
        sql = _the_script_s_stamp_read()
        read = {}

        def _read_the_stamp():
            """Run the script's read on a connection of its own."""
            with engine.connect() as reader:
                read["stamp"] = reader.execute(text(sql)).scalar_one()

        with engine.connect() as step_3, engine.connect() as watcher:
            step_3.execute(text(
                "UPDATE public.alembic_version SET version_num = 'xcvwaits0001'"
            ))
            reader_thread = threading.Thread(target=_read_the_stamp)
            reader_thread.start()
            deadline = time.monotonic() + 10
            while not watcher.execute(text(
                "SELECT count(*) FROM pg_stat_activity "
                "WHERE datname = current_database() "
                "  AND pid <> pg_backend_pid() AND wait_event_type = 'Lock' "
                "  AND query LIKE '%public.alembic_version%'"
            )).scalar_one():
                watcher.rollback()
                assert time.monotonic() < deadline, (
                    f"the stamp read never waited on step 3's lock; it read "
                    f"{read.get('stamp')!r} past it"
                )
                time.sleep(0.05)
            assert "stamp" not in read
            step_3.commit()
            reader_thread.join(timeout=10)

        assert not reader_thread.is_alive()
        assert read["stamp"] == "xcvwaits0001"
