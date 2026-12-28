"""A rollback by hand (ruling#4384 point 3): ``shekel-deploy --rollback <full reference>`` does
what the automatic rollback does.  It runs the copy the machine holds, refusing before anything is
touched a reference the daemon does not hold, pulls nothing and checks no signature, and keeps
the stamp pre-flight, the dump, the rewrite, the health wait and the automatic rollback of a
failure.  The two refusals that send a rollback back through the script print it whole.

Every stack here is pinned at the target a deploy failed on, :data:`_NEW`, and returns to
:data:`_OLD` at :data:`_EARLIER_HOME`, the image's home before a move, which no registry serves:
the copy on the machine is the only one there is.  So the stub's CURRENT image is the failed
target and its TARGET the previous image, and each run's ``old_migrations`` lists the first and
``new_migrations`` the second.
"""

from __future__ import annotations

import shlex

import pytest
from tests._empty import EMPTY_LIST

from ._helpers import (
    Command, Machine, Schema, _COMPOSE_FAILS, _DOWNGRADE, _HEALTHY, _MIGRATION_BEARING, _NEW,
    _NEW_DIGEST, _NO_MIGRATIONS, _OLD, _OLD_DIGEST, _STEP_3_ROLLED_BACK, _UNHEALTHY, _flat,
    _install_cosign, _said, _verifies,
)


def _pinned_at_the_failed_target(stack) -> None:
    """Pin the stack at :data:`_NEW`, the state a failed deploy that kept its pin leaves.

    Args:
        stack: The stack whose ``.env`` it rewrites.
    """
    stack.env_file.write_text(f"SHEKEL_IMAGE={_NEW}\n", encoding="utf-8")


def _pulls(calls: list[str]) -> list[str]:
    """Every ``docker pull`` among *calls*.

    Args:
        calls: The stub's invocation log, in order.

    Returns:
        The pulls, in order.
    """
    return [call for call in calls if call.startswith("pull")]


class TestARollbackByHandRunsTheLocalCopy:
    """The held image, from nowhere else: what the automatic rollback re-pins, by hand."""

    def test_it_returns_to_the_held_image_and_pulls_nothing(self, stack):
        """Back to the previous pin, its whole reference, with no pull and no cosign call, the
        pre-flight listing both images from the machine and the dump taken before compose."""
        _pinned_at_the_failed_target(stack)
        cosign = _install_cosign(stack, refusal="the stub refuses every signature")
        result = stack.run(_NO_MIGRATIONS, command=Command(returning_to=_OLD), answers=_HEALTHY)
        calls = stack.invocations
        assert result.returncode == 0, _said(result, calls)
        assert stack.pin == _OLD, _said(result, calls)
        assert _pulls(calls) == EMPTY_LIST, _said(result, calls)
        assert _verifies(cosign) == EMPTY_LIST, _said(result, calls)
        assert "image inspect --format {{.Id}} " + _OLD in calls, _said(result, calls)
        assert [call for call in calls if call.startswith("run ") and _NEW in call], (
            _said(result, calls))
        assert [call for call in calls if call.startswith("run ") and _OLD in call], (
            _said(result, calls))
        assert "compose-saw-dump" in calls, _said(result, calls)
        assert len(stack.dumps) == 1, _said(result, calls)
        assert stack.dumps[0].name.startswith(
            f"shekel_prod_predeploy_{_OLD_DIGEST[7:19]}_"), _said(result, calls)
        assert f"deploy OK: {_NEW_DIGEST[7:19]} -> {_OLD_DIGEST[7:19]}" in result.stdout, (
            _said(result, calls))

    @pytest.mark.parametrize("served", [[], [_OLD]], ids=["served-nowhere", "served"])
    def test_a_reference_the_daemon_does_not_hold_is_refused_before_anything(
        self, stack, served,
    ):
        """Refused in the script's words and docker's, with no pull even where a registry
        serves it: no container, no database call, no dump, and the pin as it was."""
        _pinned_at_the_failed_target(stack)
        result = stack.run(_NO_MIGRATIONS, command=Command(returning_to=_OLD),
                           machine=Machine(held=[_NEW], served=served), answers=_HEALTHY)
        calls = stack.invocations
        said = _flat(result.stderr)
        assert result.returncode == 1, _said(result, calls)
        assert f"this machine's docker holds no image {_OLD}" in said, _said(result, calls)
        assert f"No such image: {_OLD}" in said, _said(result, calls)
        assert calls == ["info", "image inspect --format {{.Id}} " + _OLD], (
            _said(result, calls))
        assert stack.pin == _NEW, _said(result, calls)
        assert stack.dumps == EMPTY_LIST, _said(result, calls)

    def test_the_pre_flight_refuses_an_image_older_than_the_database(self, stack):
        """The failed target's step 3 committed a revision the previous image has no script
        for: refused before the dump and the pin, naming the restore."""
        _pinned_at_the_failed_target(stack)
        result = stack.run(_DOWNGRADE, command=Command(returning_to=_OLD), answers=_HEALTHY)
        calls = stack.invocations
        said = _flat(result.stderr)
        assert result.returncode == 1, _said(result, calls)
        assert "the TARGET image cannot resolve the revision this database is stamped at" in (
            said), _said(result, calls)
        assert "restoring a dump taken at or before that revision FIRST" in said, (
            _said(result, calls))
        assert stack.pin == _NEW, _said(result, calls)
        assert stack.dumps == EMPTY_LIST, _said(result, calls)
        assert not [call for call in calls if call.startswith("compose")], (
            _said(result, calls))

    def test_the_pre_flight_refuses_an_image_the_compose_files_cannot_run(self, stack):
        """The previous image predates the migrate service: refused before the dump and the pin,
        where its ``up`` would have replaced the app and brought nothing up."""
        _pinned_at_the_failed_target(stack)
        result = stack.run(_NO_MIGRATIONS, command=Command(returning_to=_OLD),
                           answers={**_HEALTHY, "FAKE_NEW_LAYOUT_RC": "1"})
        calls = stack.invocations
        assert result.returncode == 1, _said(result, calls)
        assert "the TARGET image cannot run under the compose files in place" in (
            _flat(result.stderr)), _said(result, calls)
        assert stack.pin == _NEW, _said(result, calls)
        assert stack.dumps == EMPTY_LIST, _said(result, calls)
        assert not [call for call in calls if call.startswith("compose")], (
            _said(result, calls))

    def test_a_failure_rolls_back_to_the_pin_it_replaced(self, stack):
        """The previous image unhealthy too: the automatic rollback re-pins the pin the run
        found, from the machine as well."""
        _pinned_at_the_failed_target(stack)
        result = stack.run(_NO_MIGRATIONS, command=Command(returning_to=_OLD), answers=_UNHEALTHY)
        calls = stack.invocations
        assert result.returncode == 1, _said(result, calls)
        assert f"rolling back to {_NEW} ..." in result.stdout, _said(result, calls)
        assert stack.pin == _NEW, _said(result, calls)
        assert _pulls(calls) == EMPTY_LIST, _said(result, calls)

    def test_a_dry_run_changes_nothing(self, stack):
        """The plan, both references whole, and no dump, rewrite or container."""
        _pinned_at_the_failed_target(stack)
        result = stack.run(_NO_MIGRATIONS, command=Command(returning_to=_OLD, dry_run=True))
        calls = stack.invocations
        assert result.returncode == 0, _said(result, calls)
        assert f"current pin: {_NEW}\n" in result.stdout, _said(result, calls)
        assert f"target pin:  {_OLD}\n" in result.stdout, _said(result, calls)
        assert stack.pin == _NEW, _said(result, calls)
        assert stack.dumps == EMPTY_LIST, _said(result, calls)
        assert _pulls(calls) == EMPTY_LIST, _said(result, calls)
        assert not [
            call for call in calls if call.startswith("compose") or "pg_dump" in call
        ], _said(result, calls)


class TestItsArgumentIsTheWholeReference:
    """``--rollback`` takes one full reference and no other target: anything else is refused
    as a usage error, before the script reads ``.env`` or calls docker."""

    @pytest.mark.parametrize("args, refusal", [
        (["--rollback"], "--rollback takes the full reference of the image to return to."),
        (["--rollback", _OLD_DIGEST],
         "--rollback takes <address>@sha256:<64 hex digits>, its address in lowercase, as a "
         f"refusal prints it (got '{_OLD_DIGEST}')."),
        (["--rollback", ""],
         "--rollback takes <address>@sha256:<64 hex digits>, its address in lowercase, as a "
         "refusal prints it (got '')."),
        (["--rollback", _OLD.replace("earlier-home", "Earlier-Home")],
         "--rollback takes <address>@sha256:<64 hex digits>"),
        (["--rollback", _OLD, _NEW_DIGEST],
         "--rollback names its target whole; a digest argument beside it is a second."),
        ([_NEW_DIGEST, "--rollback", _OLD],
         "--rollback names its target whole; a digest argument beside it is a second."),
        (["--rollback", _OLD, "--rollback", _OLD], "--rollback given more than once."),
    ], ids=[
        "no-reference", "a-bare-digest", "empty", "a-capital", "and-a-digest",
        "after-a-digest", "twice",
    ])
    def test_anything_but_one_whole_reference_is_refused(self, stack, args, refusal):
        """Exit 2 and no docker call: an empty reference is not read as no ``--rollback``,
        which would deploy ``:latest``, and the bare digest the refusals printed before is
        refused, not pulled from the address targets come from."""
        _pinned_at_the_failed_target(stack)
        result = stack.run(_NO_MIGRATIONS, command=Command(returning_to=_OLD, args=args))
        calls = stack.invocations
        assert result.returncode == 2, _said(result, calls)
        assert refusal in _flat(result.stderr), _said(result, calls)
        assert calls == EMPTY_LIST, _said(result, calls)
        assert stack.pin == _NEW, _said(result, calls)


def _printed_rollback(output: str) -> list[str]:
    """The by-hand rollback a refusal printed, split as a shell would split it.

    Args:
        output: What the refusing run printed.

    Returns:
        The command's words: ``sudo``, the command, ``--rollback`` and the reference.
    """
    lines = [
        line.removeprefix("[shekel-deploy]").strip()
        for line in output.splitlines() if " --rollback " in line
    ]
    assert len(lines) == 1, output
    return shlex.split(lines[0])


#: Each refusal that sends the rollback back through the script, as the run that meets it.
_SENT_BACK = pytest.mark.parametrize("failure", [
    {"schema": _STEP_3_ROLLED_BACK, "answers": {
        **_COMPOSE_FAILS, "FAKE_MIGRATE_RUNNING": "true", "FAKE_MIGRATE_STOP_RC": "1"}},
    {"schema": _MIGRATION_BEARING, "answers": {**_UNHEALTHY, "FAKE_STAMP_REREAD_RC": "1"}},
], ids=["unstoppable", "stamp-unread"])


class TestTheRefusalsPrintARollbackThatRuns:
    """``refuse_unstoppable`` and ``refuse_to_repin``'s unread stamp print the rollback by
    hand with the previous pin's full reference, and that command, run as printed, returns to
    the previous image from the machine."""

    @_SENT_BACK
    def test_the_printed_command_returns_to_the_previous_image(self, stack, failure):
        """The deploy refuses and keeps its pin; then, the container stopped and the database
        answering at a stamp the previous image resolves, the printed words run it back,
        though no registry serves it."""
        refused = stack.run(**failure)
        assert refused.returncode == 1, _said(refused, stack.invocations)
        assert stack.pin == _NEW, _said(refused, stack.invocations)
        printed = _printed_rollback(refused.stdout)
        assert printed == ["sudo", "shekel-deploy", "--rollback", _OLD], (
            _said(refused, stack.invocations))
        stack.log.write_text("", encoding="utf-8")
        result = stack.run(Schema(old_migrations="0001_a.py\n0002_b.py\n0003_c.py\n",
                                  new_migrations="0001_a.py\n", stamped="0001"),
                           command=Command(returning_to=printed[3], args=printed[2:]),
                           answers=_HEALTHY)
        calls = stack.invocations
        assert result.returncode == 0, _said(result, calls)
        assert stack.pin == _OLD, _said(result, calls)
        assert _pulls(calls) == EMPTY_LIST, _said(result, calls)
        assert "compose-saw-dump" in calls, _said(result, calls)

    @_SENT_BACK
    def test_the_emergency_commands_refusal_names_the_emergency_command(self, stack, failure):
        """Met by a run of the emergency command, the way back is that command's, since the
        version before it need not be in the record."""
        refused = stack.run(command=Command(script=stack.unchecked), machine=Machine(recorded=[]),
                            **failure)
        assert refused.returncode == 1, _said(refused, stack.invocations)
        assert _printed_rollback(refused.stdout) == [
            "sudo", "shekel-deploy-unchecked", "--rollback", _OLD], (
                _said(refused, stack.invocations))

    @_SENT_BACK
    def test_the_alert_names_the_same_command(self, stack, failure):
        """The ntfy alert, which reaches the operator first, carries the command whole."""
        token = stack.root / "token"
        token.write_text("t\n", encoding="utf-8")
        alerts = stack.root / "curl.log"
        curl = stack.bin_dir / "curl"
        curl.write_text(
            "#!/usr/bin/env bash\n"
            f"(IFS=$'\\t'; printf '%s\\n' \"$*\") >>'{alerts}'\n",
            encoding="utf-8",
        )
        curl.chmod(0o755)
        result = stack.run(machine=Machine(settings={"SHEKEL_NTFY_TOKEN_FILE": str(token)}),
                           **failure)
        calls = stack.invocations
        assert result.returncode == 1, _said(result, calls)
        sent = [line.split("\t") for line in alerts.read_text(encoding="utf-8").splitlines()]
        bodies = [words[words.index("-d") + 1] for words in sent]
        assert len(bodies) == 1, f"{bodies}\n{_said(result, calls)}"
        assert f"run: sudo shekel-deploy --rollback {_OLD}. Dump: " in bodies[0], (
            f"{bodies}\n{_said(result, calls)}")
