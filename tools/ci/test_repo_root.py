"""Where the repository is, the one fact :mod:`tools.ci.repo_root` holds."""
from __future__ import annotations

from tools.ci import repo_root


def test_the_repository_root_is_the_checkout_holding_this_package():
    """``tools/ci/repo_root.py`` -> the root two levels above ``tools/ci``: the folder holding
    this package at that path, and what only a repository's root holds."""
    assert (repo_root.REPO / "tools" / "ci" / "repo_root.py").is_file()
    assert (repo_root.REPO / "pyproject.toml").is_file()
