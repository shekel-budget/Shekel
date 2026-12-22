"""The sources homelab-apply's tests fetch from, a sources file to name them in, the builds of
their commits, and a throwaway machine to install onto."""

from collections.abc import Callable
from pathlib import Path

import pytest

from build import Built, Sandbox, build
from fetch import fetch
from machine import Machine
from sources import DESCENDS, REACHABLE, Source
from throwaway import Build, Repository, directly, new_machine


@pytest.fixture(name="shekel")
def _shekel(tmp_path: Path) -> Repository:
    """A source whose commits must be reachable from its branch ``dev``."""
    return Repository(tmp_path / "remote" / "shekel", "dev")


@pytest.fixture(name="homelab")
def _homelab(tmp_path: Path) -> Repository:
    """A source whose commits must descend from the one installed."""
    return Repository(tmp_path / "remote" / "homelab", "main")


@pytest.fixture(name="sources")
def _sources(shekel: Repository, homelab: Repository) -> list[Source]:
    """Both sources, as the sources file names them."""
    return [Source("shekel", str(shekel.path), "dev", REACHABLE),
            Source("homelab", str(homelab.path), "main", DESCENDS)]


@pytest.fixture(name="write_sources")
def _write_sources(tmp_path: Path) -> Callable[[str], Path]:
    """Writes a sources file holding the text it is given, and returns its path."""
    def write(text: str) -> Path:
        """Write the sources file holding ``text``; its path."""
        path = tmp_path / "sources"
        path.write_text(text, encoding="utf-8")
        return path
    return write


@pytest.fixture(name="built")
def _built(sources: list[Source], shekel: Repository, tmp_path: Path) -> Build:
    """Builds a commit of ``files`` on Shekel's dev, run by ``sandbox``; its packages."""
    def built(files: dict[str, str], sandbox: Sandbox = directly) -> list[Built]:
        """Commit ``files``, fetch the commit and build it; its packages."""
        commit = shekel.commit("packages", files)
        folder = tmp_path / "built" / commit
        folder.mkdir(parents=True)
        return build(fetch(sources, commit, tmp_path / "mirrors"), folder, sandbox)
    return built


@pytest.fixture(name="machine")
def _machine(tmp_path: Path) -> Machine:
    """A throwaway machine, with nothing installed."""
    return new_machine(tmp_path / "machine")
