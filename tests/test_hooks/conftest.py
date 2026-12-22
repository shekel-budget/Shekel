"""Fixtures the hook tests share.

A hook learns which card a session holds from the branch its checkout is on, so
the tests of a hook that asks give it a real repository on a real branch.
"""
from __future__ import annotations

import os
import pathlib
import subprocess
from collections.abc import Callable

import pytest


def git(cwd: pathlib.Path, *args: str) -> None:
    """Run git in *cwd* with no setting or binding of the developer's in force."""
    environment = {name: value for name, value in os.environ.items()
                   if not name.startswith("GIT_")}
    subprocess.run(
        ("git", "-c", "commit.gpgsign=false", "-c", "core.hooksPath=/dev/null",
         "-c", "user.name=t", "-c", "user.email=t@example.com", "-C", str(cwd), *args),
        check=True, capture_output=True, text=True, env=environment)


@pytest.fixture(name="checkout")
def _checkout(tmp_path) -> Callable[[str], pathlib.Path]:
    """Return a function that puts one real checkout on the branch it is given."""
    root = tmp_path / "checkout"
    root.mkdir()
    git(root, "init", "-q", "-b", "dev")
    git(root, "commit", "-q", "--allow-empty", "-m", "seed")

    def on(branch: str) -> pathlib.Path:
        git(root, "checkout", "-q", "-B", branch)
        return root

    return on
