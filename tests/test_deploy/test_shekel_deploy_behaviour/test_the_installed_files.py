"""The files a deploy runs with are its target's own (step#5223, ruling#5295, ruling#5433).

Production's files, the deploy's tree and the compose files among them, are one package,
``homelab-shekel``, whose version names the commit it was built from, whole (ruling#5434).  A
deploy and its dry run refuse while pacman says the package installed was built from another
commit than the one the target's ``org.opencontainers.image.revision`` label names, or that a
file of it is changed or missing since, and name ``sudo shekel-install`` with the target's
commit.  A rollback, by hand or automatic, warns instead and goes on.

The stub ``pacman`` answers as pacman 7.1 does (``_stub_programs.py``), and the stub ``docker``
names each image's commit by :func:`_commit`, so the default run's installed files are its
target's own and every other part of this package deploys as before.
"""

from __future__ import annotations

import pytest
from tests._empty import EMPTY_LIST

from ._helpers import (
    Command, Machine, _HEALTHY, _NEW, _NO_MIGRATIONS, _OLD, _UNHEALTHY, _as_read, _commit, _said,
    _verifies, _version,
)


#: The label the release build records an image's commit in.
_LABEL = "org.opencontainers.image.revision"

#: What pacman says of a file of the package changed since its install.
_CHANGED = (
    "warning: homelab-shekel: /etc/shekel/deploy/shekel-deploy.sh (Modification time mismatch)\n"
    "warning: homelab-shekel: /etc/shekel/deploy/shekel-deploy.sh (SHA256 checksum mismatch)"
)

#: A commit no image in a run was built from.
_ELSEWHERE = "0123456789abcdef0123456789abcdef01234567"


def _install_line(commit: str) -> str:
    """The install a refusal or a warning names, as the operator reads it.

    Args:
        commit: The commit whose files it installs.

    Returns:
        The command, whole.
    """
    return f"sudo shekel-install {commit}"


def _refused_with_nothing_changed(stack, result, why: str) -> None:
    """Assert *result* refused, saying *why*, before the dump, the pin and any container.

    Args:
        stack: The stack the run used.
        result: The completed run.
        why: What the refusal must say, as the operator reads it.
    """
    calls = stack.invocations
    said = _as_read(result.stderr)
    assert result.returncode == 1, _said(result, calls)
    assert "ERROR: production's installed files are not those of the commit" in said, (
        _said(result, calls))
    assert why in said, _said(result, calls)
    assert "Nothing has been changed." in said, _said(result, calls)
    assert stack.pin == _OLD, _said(result, calls)
    assert stack.dumps == EMPTY_LIST, _said(result, calls)
    assert not [call for call in calls if call.startswith(("run ", "compose"))], (
        _said(result, calls))


class TestADeployRunsUnderItsTargetsOwnFiles:
    """A deploy and its dry run go on only while the installed files are the target's commit's,
    unchanged since their install, and otherwise refuse before anything is touched."""

    def test_the_target_s_own_files_deploy(self, stack):
        """The package built from the target's commit, its files unchanged: deployed, after
        pacman was asked both questions of production's package and the target's label read."""
        result = stack.run(_NO_MIGRATIONS, answers=_HEALTHY)
        calls = stack.invocations
        assert result.returncode == 0, _said(result, calls)
        assert stack.pin == _NEW, _said(result, calls)
        assert stack.pacman_calls == ["-Q homelab-shekel", "-Qkk homelab-shekel"], (
            _said(result, calls))
        assert f'image inspect --format {{{{index .Config.Labels "{_LABEL}"}}}} {_NEW}' in calls, (
            _said(result, calls))
        assert (
            f"installed files: homelab-shekel {_version(_commit(_NEW))}, of the commit {_NEW} "
            "was built from, unchanged since their install."
        ) in _as_read(result.stdout), _said(result, calls)

    def test_another_commit_s_files_are_refused_naming_the_install(self, stack):
        """The package built from another commit: refused after the signature check and before
        the pre-flight starts a container, naming both commits and the install of the
        target's."""
        result = stack.run(_NO_MIGRATIONS,
                           answers={**_HEALTHY, "FAKE_INSTALLED_VERSION": _version(_ELSEWHERE)})
        _refused_with_nothing_changed(
            stack, result,
            f"they are commit {_ELSEWHERE}'s (homelab-shekel {_version(_ELSEWHERE)}), and {_NEW} "
            f"was built from {_commit(_NEW)}.")
        assert _install_line(_commit(_NEW)) in _as_read(result.stderr), (
            _said(result, stack.invocations))
        assert [call[-1] for call in _verifies(stack.cosign_log)] == [_NEW], (
            _said(result, stack.invocations))
        assert stack.pacman_calls == ["-Q homelab-shekel"], _said(result, stack.invocations)

    def test_the_first_12_characters_of_the_target_s_commit_are_refused(self, stack):
        """A version naming only the commit's first 12 characters is another commit's: the two
        are compared whole (ruling#5434)."""
        short = _commit(_NEW)[:12]
        result = stack.run(_NO_MIGRATIONS,
                           answers={**_HEALTHY, "FAKE_INSTALLED_VERSION": f"r8641.{short}-1"})
        _refused_with_nothing_changed(
            stack, result, f"they are commit {short}'s (homelab-shekel r8641.{short}-1)")

    def test_the_dry_run_refuses_too(self, stack):
        """The release's dry run says so before the deploy would."""
        result = stack.run(_NO_MIGRATIONS, command=Command(dry_run=True),
                           answers={"FAKE_INSTALLED_VERSION": _version(_ELSEWHERE)})
        _refused_with_nothing_changed(stack, result, f"they are commit {_ELSEWHERE}'s")
        assert "dry-run: would" not in result.stdout, _said(result, stack.invocations)

    def test_the_emergency_command_refuses_too(self, stack):
        """The emergency command skips the signature check alone."""
        result = stack.run(_NO_MIGRATIONS, command=Command(script=stack.unchecked),
                           answers={**_HEALTHY, "FAKE_INSTALLED_VERSION": _version(_ELSEWHERE)})
        _refused_with_nothing_changed(stack, result, f"they are commit {_ELSEWHERE}'s")
        assert _verifies(stack.cosign_log) == EMPTY_LIST, _said(result, stack.invocations)

    def test_no_installed_package_is_refused(self, stack):
        """No ``homelab-shekel`` at all: pacman's own error, then the refusal naming the
        install."""
        result = stack.run(_NO_MIGRATIONS, answers={**_HEALTHY, "FAKE_INSTALLED_VERSION": ""})
        _refused_with_nothing_changed(
            stack, result,
            f"pacman names no installed homelab-shekel, and {_NEW} was built from "
            f"{_commit(_NEW)}.")
        assert "error: package 'homelab-shekel' was not found" in result.stderr, (
            _said(result, stack.invocations))
        assert _install_line(_commit(_NEW)) in _as_read(result.stderr), (
            _said(result, stack.invocations))

    def test_a_version_naming_no_commit_is_refused(self, stack):
        """A version not of the shape the installer writes names no commit to compare."""
        result = stack.run(_NO_MIGRATIONS, answers={**_HEALTHY, "FAKE_INSTALLED_VERSION": "2.0-1"})
        _refused_with_nothing_changed(
            stack, result,
            "pacman's line for homelab-shekel, 'homelab-shekel 2.0-1', names no commit")

    def test_a_file_changed_since_the_install_is_refused(self, stack):
        """The target's commit's package, a file of it changed since: refused, with pacman's
        lines, naming the install of the same commit, which puts the file back."""
        result = stack.run(_NO_MIGRATIONS, answers={**_HEALTHY, "FAKE_FILES_CHANGED": _CHANGED})
        _refused_with_nothing_changed(
            stack, result,
            f"they are commit {_commit(_NEW)}'s, {_NEW}'s own, and pacman finds files of them "
            "changed or missing since their install:")
        for line in _CHANGED.splitlines():
            assert line in result.stderr, _said(result, stack.invocations)
        assert _install_line(_commit(_NEW)) in _as_read(result.stderr), (
            _said(result, stack.invocations))

    @pytest.mark.parametrize("label", ["", "main", _commit(_NEW)[:12], _commit(_NEW).upper()],
                             ids=["no-label", "a-branch", "short", "capitals"])
    def test_an_image_naming_no_whole_commit_is_refused(self, stack, label):
        """A label that is not a whole commit id: refused, naming no install, and pacman is not
        asked."""
        result = stack.run(_NO_MIGRATIONS, answers={**_HEALTHY, "FAKE_TARGET_COMMIT": label})
        _refused_with_nothing_changed(
            stack, result, f"{_NEW} names no commit in its {_LABEL} label (it holds '{label}')")
        assert "shekel-install" not in result.stderr, _said(result, stack.invocations)
        assert stack.pacman_calls == EMPTY_LIST, _said(result, stack.invocations)

    def test_a_label_that_cannot_be_read_is_refused(self, stack):
        """docker cannot answer: what cannot be read cannot be said to match."""
        result = stack.run(_NO_MIGRATIONS, answers={**_HEALTHY, "FAKE_LABEL_RC": "1"})
        _refused_with_nothing_changed(
            stack, result, f"the commit {_NEW} was built from could not be read.")
        assert stack.pacman_calls == EMPTY_LIST, _said(result, stack.invocations)


def _warned(result, reference: str) -> None:
    """Assert *result* warned that the installed files are not *reference*'s commit's, naming
    the install of that commit's.

    Args:
        result: The completed run.
        reference: The image the rollback returned to.
    """
    said = _as_read(result.stdout)
    assert ("WARN: production's installed files are not those of the commit "
            f"{reference} was built from:") in said, said
    assert _install_line(_commit(reference)) in said, said


class TestARollbackWarns:
    """A rollback returns to an image that ran under its own commit's files: it says how the
    installed files differ, names the install of its target's, and goes on."""

    def test_a_rollback_by_hand_warns_and_returns(self, stack):
        """``--rollback`` to the previous image, the files still the failed target's: returned
        to, healthy, with the warning."""
        stack.env_file.write_text(f"SHEKEL_IMAGE={_NEW}\n", encoding="utf-8")
        result = stack.run(_NO_MIGRATIONS, command=Command(returning_to=_OLD),
                           answers={**_HEALTHY, "FAKE_INSTALLED_VERSION": _version(_commit(_NEW))})
        calls = stack.invocations
        assert result.returncode == 0, _said(result, calls)
        assert stack.pin == _OLD, _said(result, calls)
        _warned(result, _OLD)

    def test_the_automatic_rollback_warns(self, stack):
        """A target that never reports healthy: re-pinned to the previous image, which is
        warned of, the files being the target's."""
        result = stack.run(_NO_MIGRATIONS, answers=_UNHEALTHY)
        calls = stack.invocations
        assert result.returncode == 1, _said(result, calls)
        assert stack.pin == _OLD, _said(result, calls)
        _warned(result, _OLD)

    def test_the_revert_after_a_failed_up_warns(self, stack):
        """The deploy's own ``up`` failing: reverted to the previous image, warned of."""
        result = stack.run(_NO_MIGRATIONS, answers={"FAKE_COMPOSE_RC": "1"})
        calls = stack.invocations
        assert result.returncode == 1, _said(result, calls)
        assert stack.pin == _OLD, _said(result, calls)
        _warned(result, _OLD)


class TestARunWithNothingToDo:
    """"Nothing to do" is a claim about the files too: asked as a deploy's are, before the
    record is written."""

    def test_a_deploy_with_nothing_to_do_refuses_while_the_files_differ(self, stack):
        """The pin already the target, the files another commit's: refused, the record not
        written and no signature checked."""
        stack.env_file.write_text(f"SHEKEL_IMAGE={_NEW}\n", encoding="utf-8")
        result = stack.run(_NO_MIGRATIONS, machine=Machine(recorded=[]),
                           answers={**_HEALTHY, "FAKE_INSTALLED_VERSION": _version(_ELSEWHERE)})
        calls = stack.invocations
        assert result.returncode == 1, _said(result, calls)
        assert f"they are commit {_ELSEWHERE}'s" in _as_read(result.stderr), (
            _said(result, calls))
        assert "nothing to do" not in result.stdout, _said(result, calls)
        assert stack.record == EMPTY_LIST, _said(result, calls)
        assert _verifies(stack.cosign_log) == EMPTY_LIST, _said(result, calls)
        assert stack.pin == _NEW, _said(result, calls)

    def test_a_rollback_with_nothing_to_do_warns(self, stack):
        """``--rollback`` to the pin itself, the files another commit's: warned of, and nothing
        to do."""
        result = stack.run(_NO_MIGRATIONS, command=Command(returning_to=_OLD),
                           answers={**_HEALTHY, "FAKE_INSTALLED_VERSION": _version(_ELSEWHERE)})
        calls = stack.invocations
        assert result.returncode == 0, _said(result, calls)
        _warned(result, _OLD)
        assert "already at target; nothing to do." in result.stdout, _said(result, calls)


class TestADumpAsksNothingOfThem:
    """``--dump-only`` reads the pin and the database alone."""

    def test_dump_only_asks_pacman_and_the_label_nothing(self, stack):
        """No pacman call and no label read, whatever is installed."""
        result = stack.run(command=Command(args=["--dump-only"]),
                           answers={"FAKE_INSTALLED_VERSION": _version(_ELSEWHERE)})
        calls = stack.invocations
        assert result.returncode == 0, _said(result, calls)
        assert stack.pacman_calls == EMPTY_LIST, _said(result, calls)
        assert not [call for call in calls if _LABEL in call], _said(result, calls)
