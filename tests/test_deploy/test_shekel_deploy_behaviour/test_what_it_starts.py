"""What a deploy started: after each ``up``, the image the app and migrate containers run is
compared with the reference that ``up`` was to start, and another image is a failure
(``runs_release``, step#5223, task#5298).

The signature check and the record of checked versions judge a reference, and compose starts
whatever image its files name.  A compose file whose app or migrate service reads its image from
anywhere but the pin would start another image under a pin that names the checked one, and a
health check would pass it.  So each ``up`` is asked what it started: the deploy's own, the
automatic rollback's, whichever failure it follows.  The stub ``docker`` answers each
container's image ID: what the test names after the deploy's own ``up``, and after a later one
the pin's, or the image the test names instead.
"""

from __future__ import annotations

import pytest

from ._helpers import (
    _HEALTHY, _MIGRATION_BEARING, _NEW, _NEW_SHORT, _NO_MIGRATIONS, _OLD, _UNHEALTHY, _as_read,
    _image_id, _refusal, _said,
)


#: An image no reference of the run names: what a compose file reading its image from elsewhere
#: would start.
_ELSEWHERE = _image_id("registry.example/elsewhere@sha256:" + "e" * 64)


#: Each container a deploy starts, by the stub's answers that make it run :data:`_ELSEWHERE`
#: after the deploy's own ``up``, the other running the target.
_EACH_CONTAINER = pytest.mark.parametrize("container, started", [
    ("probe-app", {"FAKE_CONTAINER_IMAGE_ID": _ELSEWHERE,
                   "FAKE_MIGRATE_IMAGE_ID": _image_id(_NEW)}),
    ("probe-migrate", {"FAKE_MIGRATE_IMAGE_ID": _ELSEWHERE}),
], ids=["app", "migrate"])


class TestAnotherImageThanTheTargetIsAFailedDeploy:
    """The deploy's own ``up``: a healthy app running another image is no deploy."""

    @_EACH_CONTAINER
    def test_it_fails_and_rolls_back_to_the_previous_pin(self, stack, container, started):
        """No health wait, no ``deploy OK``: the run names the container and both images,
        re-pins the previous reference, whose containers run it, and exits 1."""
        result = stack.run(_NO_MIGRATIONS, answers={**_HEALTHY, **started})
        calls = stack.invocations
        said = _as_read(result.stdout)
        assert result.returncode == 1, _said(result, calls)
        assert "deploy OK" not in said, _said(result, calls)
        assert "waiting for probe-app to report healthy" not in said, _said(result, calls)
        assert (
            f"{container} runs the image {_ELSEWHERE}, not {_NEW}, whose image is "
            f"{_image_id(_NEW)}." in said
        ), _said(result, calls)
        assert f"rolling back to {_OLD} ..." in said, _said(result, calls)
        assert f"rollback healthy. Failed target: {_NEW}" in said, _said(result, calls)
        assert stack.pin == _OLD, _said(result, calls)

    def test_a_target_whose_id_cannot_be_read_is_a_failure(self, stack):
        """Nothing to compare with: the deploy is not taken as done, however healthy."""
        result = stack.run(_NO_MIGRATIONS, answers={**_HEALTHY, "FAKE_TARGET_IMAGE_ID": ""})
        calls = stack.invocations
        said = _as_read(result.stdout)
        assert result.returncode == 1, _said(result, calls)
        assert "deploy OK" not in said, _said(result, calls)
        assert f"could not read the image ID of {_NEW}" in said, _said(result, calls)
        assert stack.pin == _OLD, _said(result, calls)

    def test_the_containers_running_the_target_deploy(self, stack):
        """The control: both run the target's image, so the run waits for health and ends
        ``deploy OK`` with the target pinned."""
        result = stack.run(_NO_MIGRATIONS, answers=_HEALTHY)
        calls = stack.invocations
        assert result.returncode == 0, _said(result, calls)
        assert "deploy OK" in result.stdout, _said(result, calls)
        assert stack.pin == _NEW, _said(result, calls)

    def test_an_app_running_another_image_is_stopped_when_the_rollback_is_refused(self, stack):
        """A stamp the previous image cannot resolve refuses the re-pin: the app running the
        image nothing checked is stopped before the stamp is read, not left serving."""
        result = stack.run(_MIGRATION_BEARING,
                           answers={**_HEALTHY, "FAKE_CONTAINER_IMAGE_ID": _ELSEWHERE})
        calls = stack.invocations
        assert result.returncode == 1, _said(result, calls)
        assert f"the containers do not run {_NEW_SHORT}." in _as_read(
            _refusal(result.stdout + result.stderr)), _said(result, calls)
        assert "stop probe-app" in calls, _said(result, calls)
        assert stack.pin == _NEW, _said(result, calls)


class TestAnAppRunningThePreviousImageKeepsServing:
    """``stop_failed_container`` stops the app unless it runs the previous image."""

    def test_the_previous_image_s_app_is_left_and_another_is_stopped(self, stack):
        """Compose failed before replacing the previous app: left serving.  The same run with
        the app on an image neither reference names: stopped."""
        kept = stack.run(_NO_MIGRATIONS,
                         answers={"FAKE_COMPOSE_RC": "1",
                                  "FAKE_CONTAINER_IMAGE_ID": _image_id(_OLD)})
        assert "stop probe-app" not in stack.invocations, _said(kept, stack.invocations)
        assert "probe-app runs " in kept.stdout and "the release before; left as it is" in (
            kept.stdout), _said(kept, stack.invocations)
        assert stack.pin == _OLD, _said(kept, stack.invocations)
        stack.log.write_text("", encoding="utf-8")
        stopped = stack.run(_NO_MIGRATIONS,
                            answers={"FAKE_COMPOSE_RC": "1",
                                     "FAKE_CONTAINER_IMAGE_ID": _ELSEWHERE})
        assert "stop probe-app" in stack.invocations, _said(stopped, stack.invocations)


class TestEveryLaterUpIsAskedToo:
    """The automatic rollback's ``up``, after an unhealthy release and after a failed ``up``."""

    def test_a_rollback_whose_containers_run_another_image_is_not_healthy(self, stack):
        """The re-pin's ``up`` starts another image than the previous pin: no ``rollback
        healthy``, the run ends as a rollback that did not come up."""
        result = stack.run(_NO_MIGRATIONS,
                           answers={**_UNHEALTHY, "FAKE_REPIN_IMAGE_ID": _ELSEWHERE})
        calls = stack.invocations
        assert result.returncode == 1, _said(result, calls)
        assert "rollback healthy" not in result.stdout, _said(result, calls)
        assert f"probe-migrate runs the image {_ELSEWHERE}, not {_OLD}" in _as_read(
            result.stdout), _said(result, calls)
        assert "rollback container also unhealthy" in result.stderr, _said(result, calls)
        assert stack.pin == _OLD, _said(result, calls)

    def test_a_rollback_after_a_failed_up_is_asked_the_same(self, stack):
        """After a failed ``up`` too, a re-pin that starts another image, or an app that is not
        healthy, is a rollback that did not come up, and one that runs the previous pin healthy
        is ``rollback healthy``."""
        for came_up, answers in (
            (False, {**_HEALTHY, "FAKE_REPIN_IMAGE_ID": _ELSEWHERE}),
            (False, _UNHEALTHY),
            (True, _HEALTHY),
        ):
            stack.log.write_text("", encoding="utf-8")
            result = stack.run(_NO_MIGRATIONS, answers={"FAKE_COMPOSE_RC": "1", **answers})
            said = _said(result, stack.invocations)
            assert result.returncode == 1 and stack.pin == _OLD, said
            assert ("rollback healthy" in result.stdout) is came_up, said
            assert ("rollback container also unhealthy" in result.stderr) is not came_up, said
