"""The signature check is not an option (step#5223, task#5298): ``shekel-deploy.sh`` checks every
new target's signature and takes no argument that skips it, and the emergency command, its
entry ``deploy/shekel-deploy-unchecked.sh``, a link to the same file, is the deploy checking
none, which says so.  Which of the two runs is the name the script was started by.

Each stack's stub ``cosign`` here refuses every signature, so a run that asked it could not
deploy: a deploy that reaches ``deploy OK`` checked nothing.
"""

from __future__ import annotations

import os
import pathlib

import pytest

from tests._empty import EMPTY_LIST
from tests._repo_root import REPO_ROOT

from ._helpers import (
    Command, Machine, _HEALTHY, _NEW, _NEW_DIGEST, _NO_MIGRATIONS, _OLD, _flat, _install_cosign,
    _said, _verifies,
)


#: What the stub ``cosign`` says of every signature here.
_REFUSED = "Error: no matching signatures: the stub refuses every signature"


def _alerts(stack) -> tuple[dict[str, str], pathlib.Path]:
    """Put a token and a stub ``curl`` where the stack's settings name them.

    Args:
        stack: The stack whose ``curl`` it writes.

    Returns:
        The settings that name the token, and the path each alert's arguments are logged to.
    """
    token = stack.root / "token"
    token.write_text("t\n", encoding="utf-8")
    log = stack.root / "curl.log"
    curl = stack.bin_dir / "curl"
    curl.write_text(
        "#!/usr/bin/env bash\n" f"(IFS=$'\\t'; printf '%s\\n' \"$*\") >>'{log}'\n",
        encoding="utf-8",
    )
    curl.chmod(0o755)
    return {"SHEKEL_NTFY_TOKEN_FILE": str(token)}, log


def _titles(log: pathlib.Path) -> list[str]:
    """The title of each alert the stub ``curl`` sent.

    Args:
        log: The log :func:`_alerts` returned.

    Returns:
        One title an alert, in order.
    """
    return [
        word.removeprefix("Title: ")
        for line in log.read_text(encoding="utf-8").splitlines()
        for word in line.split("\t") if word.startswith("Title: ")
    ]


class TestTheDeployTakesNoArgumentThatSkipsTheCheck:
    """``--no-verify`` left the deploy: refused as any unknown argument, before anything."""

    @pytest.mark.parametrize("args", [
        ["--no-verify"],
        ["--no-verify", _NEW_DIGEST],
        [_NEW_DIGEST, "--no-verify"],
        ["--dry-run", "--no-verify", _NEW_DIGEST],
    ], ids=["alone", "before-a-digest", "after-a-digest", "with-a-dry-run"])
    def test_no_verify_is_an_unknown_argument(self, stack, args):
        """Exit 2, naming it, with no cosign or docker call and the pin as it was."""
        cosign = _install_cosign(stack, refusal=_REFUSED)
        result = stack.run(_NO_MIGRATIONS, command=Command(args=args))
        calls = stack.invocations
        assert result.returncode == 2, _said(result, calls)
        assert "ERROR: unknown argument: --no-verify" in result.stderr, _said(result, calls)
        assert calls == EMPTY_LIST, _said(result, calls)
        assert _verifies(cosign) == EMPTY_LIST, _said(result, calls)
        assert stack.pin == _OLD, _said(result, calls)

    def test_a_link_of_another_name_checks(self, stack, tmp_path):
        """Started through a link named neither entry, the script is the deploy that checks:
        the refused signature ends the run before the dump and the pin."""
        _install_cosign(stack, refusal=_REFUSED)
        link = tmp_path / "elsewhere" / "deploy-it.sh"
        link.parent.mkdir()
        link.symlink_to(stack.unchecked)
        result = stack.run(_NO_MIGRATIONS, command=Command(script=link), answers=_HEALTHY)
        calls = stack.invocations
        assert result.returncode == 1, _said(result, calls)
        assert f"cosign verify FAILED for {_NEW}" in result.stderr, _said(result, calls)
        assert stack.pin == _OLD, _said(result, calls)
        assert stack.dumps == EMPTY_LIST, _said(result, calls)


class TestTheEmergencyCommandChecksNoSignatureAndSaysSo:
    """``shekel-deploy-unchecked.sh``: the deploy, every step but the signature check."""

    def test_it_deploys_with_no_cosign_call_and_says_so(self, stack):
        """No cosign call; its first line says UNCHECKED, and so does its line for the target;
        it deploys as the deploy does, and its alert's title says UNCHECKED."""
        cosign = _install_cosign(stack, refusal=_REFUSED)
        settings, alerts = _alerts(stack)
        result = stack.run(_NO_MIGRATIONS, command=Command(script=stack.unchecked),
                           machine=Machine(settings=settings), answers=_HEALTHY)
        calls = stack.invocations
        assert result.returncode == 0, _said(result, calls)
        assert _verifies(cosign) == EMPTY_LIST, _said(result, calls)
        assert result.stdout.startswith(
            "[shekel-deploy] UNCHECKED: shekel-deploy-unchecked.sh, the emergency command, "
            "checks no signature.\n"), _said(result, calls)
        assert f"UNCHECKED: no signature check of {_NEW}." in result.stdout, (
            _said(result, calls))
        assert "compose-saw-dump" in calls, _said(result, calls)
        assert stack.pin == _NEW, _said(result, calls)
        assert _titles(alerts) == ["Shekel deployed UNCHECKED"], _said(result, calls)

    def test_the_deploy_s_alert_is_the_plain_one(self, stack):
        """The control: the deploy checks, and its alert's title is ``Shekel deployed``."""
        settings, alerts = _alerts(stack)
        result = stack.run(_NO_MIGRATIONS, machine=Machine(settings=settings), answers=_HEALTHY)
        calls = stack.invocations
        assert result.returncode == 0, _said(result, calls)
        assert len(_verifies(stack.cosign_log)) == 1, _said(result, calls)
        assert "UNCHECKED" not in result.stdout, _said(result, calls)
        assert _titles(alerts) == ["Shekel deployed"], _said(result, calls)

    def test_its_dry_run_says_so_and_changes_nothing(self, stack):
        """The plan, with no cosign call, no dump and no rewrite."""
        cosign = _install_cosign(stack, refusal=_REFUSED)
        result = stack.run(_NO_MIGRATIONS,
                           command=Command(script=stack.unchecked,
                                           args=["--dry-run", _NEW_DIGEST]))
        calls = stack.invocations
        assert result.returncode == 0, _said(result, calls)
        assert "UNCHECKED: no signature check of" in _flat(result.stdout), _said(result, calls)
        assert _verifies(cosign) == EMPTY_LIST, _said(result, calls)
        assert stack.pin == _OLD, _said(result, calls)
        assert stack.dumps == EMPTY_LIST, _said(result, calls)

    def test_it_takes_no_verify_no_more_than_the_deploy(self, stack):
        """Its grammar is the deploy's: ``--no-verify`` is unknown to it too."""
        result = stack.run(_NO_MIGRATIONS,
                           command=Command(script=stack.unchecked,
                                           args=["--no-verify", _NEW_DIGEST]))
        assert result.returncode == 2, _said(result, stack.invocations)
        assert "unknown argument: --no-verify" in result.stderr, _said(result, stack.invocations)


def test_the_repository_holds_the_entry_as_a_link_to_the_deploy():
    """``deploy/shekel-deploy-unchecked.sh`` is a relative link to ``shekel-deploy.sh`` beside
    it, so a tree installed from a commit carries it and it runs that tree's deploy."""
    entry = REPO_ROOT / "deploy" / "shekel-deploy-unchecked.sh"
    assert entry.is_symlink(), f"{entry} is not a link"
    assert os.readlink(entry) == "shekel-deploy.sh", os.readlink(entry)
