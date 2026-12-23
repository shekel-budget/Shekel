"""The forge's upgrade tools refuse a call they do not understand before they touch Gitea
(``forge/gitea/programs/backup.sh`` and ``check-gitea.sh``, task#4446).

``backup.sh --leave-stopped`` makes the copy an upgrade starts from and leaves Gitea stopped, so
nothing is written between the copy and the upgrade. A misspelt flag taken for the nightly copy
would start Gitea again under the upgrade, so any argument but that one is a usage error. A
``check-gitea.sh`` without its repositories or its token would push nothing or push refused for
the wrong reason. Each test puts first on PATH a ``docker`` that records being called and fails,
and requires the usage error with no call made. What the scripts do with Docker is measured on
the host, as the runbook says (``forge/gitea/README.md``, "Put a copy back").
"""
from __future__ import annotations

import os
import pathlib
import subprocess

ROOT = pathlib.Path(__file__).resolve().parents[2]
BACKUP = ROOT / "forge/gitea/programs/backup.sh"
CHECK = ROOT / "forge/gitea/programs/check-gitea.sh"


def _run(tmp_path: pathlib.Path, script: pathlib.Path, *args: str,
         token: str | None = None) -> tuple[subprocess.CompletedProcess[str], pathlib.Path]:
    """``script`` with ``args`` and a ``docker`` that writes each call to a file and fails; the
    run, its exit status unchecked, and that file. ``token`` is GITEA_TOKEN, unset when None."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    calls = tmp_path / "docker-calls"
    fake = bin_dir / "docker"
    fake.write_text('#!/bin/sh\nprintf "%s\\n" "$*" >>"$DOCKER_CALLS"\nexit 99\n')
    fake.chmod(0o755)
    environment = {name: value for name, value in os.environ.items() if name != "GITEA_TOKEN"}
    environment["PATH"] = f"{bin_dir}{os.pathsep}{environment['PATH']}"
    environment["DOCKER_CALLS"] = str(calls)
    if token is not None:
        environment["GITEA_TOKEN"] = token
    done = subprocess.run(("bash", str(script), *args), capture_output=True, text=True,
                          check=False, env=environment)
    return done, calls


def test_backup_takes_leave_stopped_alone(tmp_path):
    """A misspelt flag, an extra argument, or the flag twice exits 2 with the usage, and no
    Docker command runs: Gitea is neither stopped nor started."""
    cases = (("--leave_stopped",), ("-leave-stopped",), ("--leave-stopped", "--leave-stopped"),
             ("--leave-stopped", "extra"), ("leave-stopped",))
    for number, args in enumerate(cases):
        case = tmp_path / str(number)
        case.mkdir()

        done, calls = _run(case, BACKUP, *args)

        assert done.returncode == 2, (args, done.stderr)
        assert "usage: backup.sh [--leave-stopped]" in done.stderr
        assert not calls.exists(), (args, calls.read_text())


def test_check_gitea_needs_a_container_a_user_and_a_repository(tmp_path):
    """Fewer than three arguments exits 2 with the usage, and no Docker command runs: a check
    naming no repository would pass having pushed nothing."""
    cases = ((), ("gitea",), ("gitea", "shekel-session"))
    for number, args in enumerate(cases):
        case = tmp_path / str(number)
        case.mkdir()

        done, calls = _run(case, CHECK, *args, token="t")

        assert done.returncode == 2, (args, done.stderr)
        usage = "usage: GITEA_TOKEN=TOKEN check-gitea.sh CONTAINER USER REPOSITORY..."
        assert usage in done.stderr
        assert not calls.exists(), (args, calls.read_text())


def test_check_gitea_needs_its_token(tmp_path):
    """With no GITEA_TOKEN, or an empty one, it stops before any Docker command, saying what is
    missing, rather than pushing as no one and failing for the wrong reason."""
    for number, token in enumerate((None, "")):
        case = tmp_path / str(number)
        case.mkdir()

        done, calls = _run(case, CHECK, "gitea", "shekel-session", "josh/scratch.git",
                           token=token)

        assert done.returncode != 0
        assert "set GITEA_TOKEN to the token USER pushes with" in done.stderr
        assert not calls.exists(), calls.read_text()
