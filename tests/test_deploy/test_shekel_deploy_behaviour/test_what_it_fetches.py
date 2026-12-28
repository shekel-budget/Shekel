"""What a run fetches, and when (task#6095): every image it will start, before it writes anything,
each pull and the signature check stopped once ``SHEKEL_NETWORK_TIMEOUT_S`` have passed.

A run holds the lock every other deploy, restore and install takes, and only root can stop it, so
a registry that accepts a call and never answers would leave production with no deploy, no
rollback and no restore.  The stub's stalled registry sleeps past any test's own limit, so a pull
with no limit fails these.  The other half, that no later command can fetch, is the stub's in
every test here: it refuses a ``run`` or an ``up`` not told ``--pull never``.
"""

from __future__ import annotations

import subprocess

import pytest

from tests._empty import EMPTY_LIST
from tests.test_deploy._repository import image_address

from ._helpers import (
    Command, Machine, _HEALTHY, _NEW, _NEW_DIGEST, _NO_MIGRATIONS, _OLD, _STACK_IMAGES, _flat,
    _position, _refused_before_the_pre_flight, _said,
)
from .test_the_restore import _changed_nothing, _dump, _restore

#: A limit a stalled call meets quickly and an answered one, a stub's, never does.
_SHORT = {"SHEKEL_NETWORK_TIMEOUT_S": "2"}

_DATABASE, _VALKEY = _STACK_IMAGES


def _pulls(calls: list[str]) -> list[str]:
    """The references pulled, in order.

    Args:
        calls: The stub's invocation log, in order.

    Returns:
        Each ``docker pull``'s reference.
    """
    return [call.removeprefix("pull -q ") for call in calls if call.startswith("pull ")]


def _says_it_stopped(result: subprocess.CompletedProcess, reference: str,
                     calls: list[str]) -> None:
    """Assert the run ended saying the pull of *reference* was stopped and nothing was changed.

    Args:
        result: The completed run.
        reference: The image whose registry never answered.
        calls: The stub's invocation log, rendered on failure.
    """
    said = _flat(result.stderr)
    assert result.returncode == 1, _said(result, calls)
    assert "docker had not finished after 2s, so it was stopped" in said, _said(result, calls)
    assert f"docker pull {reference} failed (above). Nothing has been changed." in said, (
        _said(result, calls))


class TestAPullThatNeverEndsStopsTheRun:
    """The versions' own images: the target's, by digest and by tag, and the current one's."""

    @pytest.mark.parametrize("dry_run", [False, True], ids=["deploy", "dry-run"])
    @pytest.mark.parametrize("pull_latest, reference", [
        (False, _NEW), (True, f"{image_address()}:latest"),
    ], ids=["digest", "latest"])
    def test_the_targets(self, stack, dry_run, pull_latest, reference):
        """Stopped at the limit: no container run, no dump, and the pin as it was."""
        result = stack.run(_NO_MIGRATIONS,
                           command=Command(pull_latest=pull_latest, dry_run=dry_run),
                           machine=Machine(settings=_SHORT),
                           answers={"FAKE_STALLED_REF": reference})
        _says_it_stopped(result, reference, stack.invocations)
        _refused_before_the_pre_flight(stack, result)

    def test_the_current_versions(self, stack):
        """The pin names an image this machine does not hold, as on a new one: its pull has the
        same limit, where the pre-flight's ``docker run`` would have fetched it with none."""
        result = stack.run(_NO_MIGRATIONS,
                           machine=Machine(held=list(_STACK_IMAGES), settings=_SHORT),
                           answers={"FAKE_STALLED_REF": _OLD})
        _says_it_stopped(result, _OLD, stack.invocations)
        _refused_before_the_pre_flight(stack, result)

    def test_a_current_version_a_registry_serves_is_fetched(self, stack):
        """Not held and served: pulled before the pre-flight reads it, and the deploy goes on."""
        result = stack.run(_NO_MIGRATIONS,
                           machine=Machine(held=list(_STACK_IMAGES), served=[_NEW, _OLD]),
                           answers=_HEALTHY)
        calls = stack.invocations
        assert result.returncode == 0, _said(result, calls)
        assert _pulls(calls) == [_NEW, _OLD], _said(result, calls)
        assert stack.pin == _NEW, _said(result, calls)


class TestTheDatabasesAndValkeysImagesAreFetchedFirst:
    """The compose files pin both, so files just installed may name one never run here, which
    ``compose up`` would fetch after the pin was written."""

    @pytest.mark.parametrize("missing", _STACK_IMAGES, ids=["database", "valkey"])
    def test_a_missing_one_is_pulled_before_the_dump(self, stack, missing):
        """Pulled once, before the dump and the start, and the one held is not asked for."""
        held = [_OLD, *(image for image in _STACK_IMAGES if image != missing)]
        result = stack.run(_NO_MIGRATIONS, machine=Machine(held=held, served=[_NEW, missing]),
                           answers=_HEALTHY)
        calls = stack.invocations
        assert result.returncode == 0, _said(result, calls)
        assert _pulls(calls) == [_NEW, missing], _said(result, calls)
        dumped = next((i for i, call in enumerate(calls) if " pg_dump " in call), None)
        assert dumped is not None, _said(result, calls)
        assert _position(calls, f"pull -q {missing}", result) < dumped, _said(result, calls)

    @pytest.mark.parametrize("command", [
        Command(), Command(dry_run=True), Command(returning_to=_NEW),
    ], ids=["deploy", "dry-run", "rollback"])
    def test_one_whose_pull_never_ends_stops_the_run(self, stack, command):
        """No dump, no pin written, nothing started."""
        result = stack.run(_NO_MIGRATIONS, command=command,
                           machine=Machine(held=[_OLD, _NEW, _VALKEY], settings=_SHORT),
                           answers={**_HEALTHY, "FAKE_STALLED_REF": _DATABASE})
        calls = stack.invocations
        _says_it_stopped(result, _DATABASE, calls)
        assert stack.pin == _OLD, _said(result, calls)
        assert stack.dumps == EMPTY_LIST, _said(result, calls)
        assert not [call for call in calls if call.startswith("compose")], _said(result, calls)

    def test_a_restore_is_stopped_before_the_app_is(self, stack):
        """The restore's own start fetches nothing, so without this it would fail with the
        database already restored."""
        result = _restore(stack, _dump(stack),
                          machine=Machine(held=[_OLD, _NEW, _VALKEY], settings=_SHORT),
                          answers={"FAKE_STALLED_REF": _DATABASE})
        _says_it_stopped(result, _DATABASE, stack.invocations)
        _changed_nothing(stack, result)

    def test_a_restore_never_asks_for_the_version_it_leaves(self, stack):
        """The failed release's image is gone from this machine and its registry never answers:
        the restore, which does not start it, goes through and pulls nothing."""
        result = _restore(stack, _dump(stack),
                          machine=Machine(held=[_OLD, *_STACK_IMAGES], settings=_SHORT),
                          answers={"FAKE_STALLED_REF": _NEW})
        calls = stack.invocations
        assert result.returncode == 0, _said(result, calls)
        assert _pulls(calls) == EMPTY_LIST, _said(result, calls)


class TestASignatureCheckThatNeverEndsStopsTheRun:
    """cosign ends the stalls measured by itself; the limit is for those it does not."""

    def test_it_refuses_the_target_saying_so(self, stack):
        """Neither confirmed nor refused by cosign: refused here, before the pre-flight."""
        cosign = stack.bin_dir / "cosign"
        cosign.write_text("#!/usr/bin/env bash\nexec sleep 300\n", encoding="utf-8")
        result = stack.run(_NO_MIGRATIONS, command=Command(args=[_NEW_DIGEST]),
                           machine=Machine(settings=_SHORT))
        calls = stack.invocations
        said = _flat(result.stderr)
        assert result.returncode == 1, _said(result, calls)
        assert f"cosign verify FAILED for {_NEW}" in said, _said(result, calls)
        assert "cosign had not finished after 2s, so it was stopped" in said, (
            _said(result, calls))
        _refused_before_the_pre_flight(stack, result)
