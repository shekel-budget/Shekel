"""The pin is the image's full reference (ruling D11, step#4352): the image production runs is
named by the pin's own reference wherever the script names it, at an address that serves it no
longer and is never asked for it, and a ``.env`` in the layout before is refused, naming the host
steps that convert it.

Every stack here starts pinned at :data:`_EARLIER_HOME`, which the stub's registry does not serve,
as the image's old home after a move: a script that rebuilt the running image's reference from the
address it pulls targets from would ask for an image no registry serves there and stop.
"""

from __future__ import annotations

import subprocess

import pytest

from tests.test_deploy._repository import image_address

from ._helpers import (
    _EARLIER_HOME,
    _OLD,
    _OLD_DIGEST,
    _NEW,
    _NEW_DIGEST,
    _flat,
    _said,
    _refusal,
    _MIGRATION_BEARING,
    _NO_MIGRATIONS,
)


def _never_asked_for_elsewhere(
    calls: list[str], pin: str, result: subprocess.CompletedProcess,
) -> None:
    """Assert no call pulls *pin* or names its digest at the address targets are pulled from.

    Args:
        calls: The stub's invocation log, in order.
        pin: The running image's reference, the stack's pin before the run.
        result: The completed run, rendered on failure.
    """
    rebuilt = f"{image_address()}@{pin.rsplit('@', 1)[1]}"
    assert not [call for call in calls if call.startswith("pull") and pin in call], (
        _said(result, calls))
    assert not [call for call in calls if rebuilt in call], _said(result, calls)


class TestTheRunningImageIsNamedByThePin:
    """The pre-flight's listing, the re-pin and the printed restore name the pin's own reference.

    The digest alone was the pin before, and the address was rebuilt from the one the script pulls
    targets from: after a move, the address where the running image never was.
    """

    def test_the_pre_flight_lists_the_running_image_where_it_is_held(self, stack):
        """The CURRENT listing runs the pin's reference, the daemon's own copy, and the deploy
        writes the target's whole reference."""
        result = stack.run(health="healthy", **_NO_MIGRATIONS)
        calls = stack.invocations
        assert result.returncode == 0, _said(result, calls)
        assert [call for call in calls if call.startswith("run ") and _OLD in call], (
            _said(result, calls))
        assert [call for call in calls if call.startswith("run ") and _NEW in call], (
            _said(result, calls))
        _never_asked_for_elsewhere(calls, _OLD, result)
        assert stack.pin == _NEW, _said(result, calls)

    @pytest.mark.parametrize(
        "failure", [{"health": "unhealthy"}, {"compose_rc": "1"}],
        ids=["health-check", "compose"],
    )
    def test_a_failed_deploy_puts_back_the_reference_it_replaced(self, stack, failure):
        """Both re-pins write the pin's reference back, its earlier home with it, and leave every
        other line of ``.env`` as it was."""
        env_text = f"BEFORE=1\nSHEKEL_IMAGE={_OLD}\nAFTER=2\n"
        stack.env_file.write_text(env_text, encoding="utf-8")
        result = stack.run(**failure, **_NO_MIGRATIONS)
        calls = stack.invocations
        assert result.returncode == 1, _said(result, calls)
        assert "REFUSING to roll back" not in result.stdout + result.stderr, (
            _said(result, calls))
        assert stack.env_file.read_text(encoding="utf-8") == env_text, _said(result, calls)
        _never_asked_for_elsewhere(calls, _OLD, result)

    def test_the_restore_a_refusal_prints_puts_back_the_pin_s_own_reference(self, stack):
        """A release whose step 3 committed: the hand restore's rewrite names the pin's
        reference, not a digest under a variable the override reads no longer."""
        result = stack.run(health="unhealthy", **_MIGRATION_BEARING)
        calls = stack.invocations
        refusal = _refusal(result.stdout + result.stderr)
        assert stack.pin == _NEW, _said(result, calls)
        assert (
            f"sed -i 's|^SHEKEL_IMAGE=.*|SHEKEL_IMAGE={_OLD}|' {stack.env_file}" in refusal
        ), _said(result, calls)

    def test_the_dry_run_names_both_references(self, stack):
        """What it would deploy, from where, and what it would replace, each whole."""
        result = stack.run(dry_run=True, **_NO_MIGRATIONS)
        calls = stack.invocations
        assert result.returncode == 0, _said(result, calls)
        assert f"current pin: {_OLD}\n" in result.stdout, _said(result, calls)
        assert f"target pin:  {_NEW}\n" in result.stdout, _said(result, calls)
        assert (
            f"[shekel-deploy]          {_OLD}\n[shekel-deploy]       -> {_NEW}\n"
            in result.stdout
        ), _said(result, calls)

    def test_a_pin_at_the_address_itself_rolls_back_to_it(self, stack):
        """The control, the state after a move: running and target at the one address."""
        here = f"{image_address()}@{_OLD_DIGEST}"
        stack.env_file.write_text(f"SHEKEL_IMAGE={here}\n", encoding="utf-8")
        result = stack.run(health="unhealthy", **_NO_MIGRATIONS)
        calls = stack.invocations
        assert result.returncode == 1, _said(result, calls)
        assert f"rolling back to {here} ..." in result.stdout, _said(result, calls)
        assert stack.pin == here, _said(result, calls)

    def test_the_same_digest_at_another_address_is_a_pin_to_move(self, stack):
        """Not "nothing to do": the reference differs, so the deploy runs and writes it."""
        moved = f"{image_address()}@{_OLD_DIGEST}"
        result = stack.run(target=_OLD_DIGEST, health="healthy", **_NO_MIGRATIONS)
        calls = stack.invocations
        assert result.returncode == 0, _said(result, calls)
        assert "nothing to do" not in result.stdout, _said(result, calls)
        assert stack.pin == moved, _said(result, calls)

    def test_a_target_whose_address_docker_would_refuse_is_never_written(self, stack):
        """A capital in the address: refused before the pre-flight, the dump and the pin."""
        capitalised = "registry.example/Earlier-Home/shekel"
        result = stack.run(
            environment={"SHEKEL_IMAGE_REPO": capitalised}, **_NO_MIGRATIONS,
        )
        calls = stack.invocations
        assert result.returncode == 1, _said(result, calls)
        assert (
            f"the target is not <address>@sha256:<64 hex digits>, its address in lowercase "
            f"(got '{capitalised}@{_NEW_DIGEST}')" in _flat(result.stderr)
        ), _said(result, calls)
        assert stack.pin == _OLD, _said(result, calls)
        assert stack.dumps == [], _said(result, calls)
        assert not [
            call for call in calls if call.startswith(("run ", "exec ", "compose"))
        ], _said(result, calls)


#: Each way to run the script, as its arguments: a deploy, a dry run and a dump.
_EVERY_RUN = pytest.mark.parametrize("args", [
    ["--no-verify", _NEW_DIGEST],
    ["--no-verify", "--dry-run", _NEW_DIGEST],
    ["--dump-only"],
], ids=["deploy", "dry-run", "dump-only"])


class TestTheLayoutBeforeIsRefused:
    """A ``.env`` holding the digest alone, ``SHEKEL_IMAGE_DIGEST``, the pin before step#4352.

    Refused before anything is touched, in every run, naming the ``SHEKEL_IMAGE`` line to add.
    With both lines, as part way through that move (ruling#4384 point 6), a dry run and a dump
    read the pin, and a deploy is refused: the compose override before step#4352 would start
    the image the old line names, healthy, and the run would report the target deployed.
    """

    @_EVERY_RUN
    def test_the_digest_alone_is_refused_naming_the_line_to_add(self, stack, args):
        """No call past the daemon check, no dump, and ``.env`` untouched."""
        env_text = f"SHEKEL_IMAGE_DIGEST={_OLD_DIGEST}\nOTHER=1\n"
        stack.env_file.write_text(env_text, encoding="utf-8")
        result = stack.run(args=args, **_NO_MIGRATIONS)
        calls = stack.invocations
        said = _flat(result.stderr)
        assert result.returncode == 1, _said(result, calls)
        assert "pins the image by SHEKEL_IMAGE_DIGEST, the layout before step#4352" in said, (
            _said(result, calls))
        assert (
            "add SHEKEL_IMAGE=<address>@sha256:<digest> for the image production runs, as "
            "docker inspect probe-app --format '{{.Config.Image}}' prints it" in said
        ), _said(result, calls)
        assert calls == ["info"], _said(result, calls)
        assert stack.dumps == [], _said(result, calls)
        assert stack.env_file.read_text(encoding="utf-8") == env_text, _said(result, calls)

    def test_a_deploy_beside_both_lines_is_refused(self, stack):
        """The old line still there: refused before the pull, naming what is left to do."""
        env_text = f"SHEKEL_IMAGE_DIGEST={_OLD_DIGEST}\nSHEKEL_IMAGE={_OLD}\n"
        stack.env_file.write_text(env_text, encoding="utf-8")
        result = stack.run(health="healthy", **_NO_MIGRATIONS)
        calls = stack.invocations
        said = _flat(result.stderr)
        assert result.returncode == 1, _said(result, calls)
        assert "still holds SHEKEL_IMAGE_DIGEST beside SHEKEL_IMAGE" in said, (
            _said(result, calls))
        assert "copy both compose files in, then remove SHEKEL_IMAGE_DIGEST" in said, (
            _said(result, calls))
        assert calls == ["info"], _said(result, calls)
        assert stack.dumps == [], _said(result, calls)
        assert stack.env_file.read_text(encoding="utf-8") == env_text, _said(result, calls)

    def test_a_dry_run_beside_both_lines_reads_the_pin(self, stack):
        """A dry run part way through the move: the pin's reference, not the old
        line's digest at the address targets are pulled from."""
        stack.env_file.write_text(
            f"SHEKEL_IMAGE_DIGEST={_OLD_DIGEST}\nSHEKEL_IMAGE={_OLD}\n", encoding="utf-8",
        )
        result = stack.run(dry_run=True, **_NO_MIGRATIONS)
        calls = stack.invocations
        assert result.returncode == 0, _said(result, calls)
        assert f"current pin: {_OLD}\n" in result.stdout, _said(result, calls)
        _never_asked_for_elsewhere(calls, _OLD, result)

    def test_a_dump_beside_both_lines_is_named_for_the_pin(self, stack):
        """A dump part way through the move: taken, and named for the pin's digest."""
        stack.env_file.write_text(
            f"SHEKEL_IMAGE_DIGEST=sha256:{'c' * 64}\nSHEKEL_IMAGE={_OLD}\n", encoding="utf-8",
        )
        result = stack.run(args=["--dump-only"])
        calls = stack.invocations
        assert result.returncode == 0, _said(result, calls)
        assert len(stack.dumps) == 1, _said(result, calls)
        assert stack.dumps[0].name.startswith(f"shekel_prod_dump_{_OLD_DIGEST[7:19]}_"), (
            _said(result, calls))


def test_the_earlier_home_is_not_the_address_targets_come_from():
    """The fixture's premise: were the two one address, every test above would pass with the
    running image's reference rebuilt from it."""
    assert _EARLIER_HOME != image_address()
    assert _OLD.startswith(f"{_EARLIER_HOME}@")
