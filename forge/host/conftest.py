"""The sources homelab-apply's tests fetch from, a sources file to name them in, the builds of
their commits, and a throwaway machine to install onto."""

from collections.abc import Callable
from pathlib import Path

import pytest

from build import Built, build
from convention import select
from fetch import fetch
from machine import Machine
from sandbox import Sandbox
from sources import DESCENDS, REACHABLE, Branch, Source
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
    """Both sources, as the sources file names them: Shekel's dev installs alpha and beta, and
    the homelab's main nothing."""
    return [Source("shekel", str(shekel.path), (Branch("dev", REACHABLE, ("alpha", "beta")),)),
            Source("homelab", str(homelab.path), (Branch("main", DESCENDS, ()),))]


@pytest.fixture(name="released")
def _released(shekel: Repository) -> list[Source]:
    """Shekel's dev and main as two branches of its one source, alone in a sources file: dev
    installs alpha, main beta, and main is made at dev's first commit."""
    shekel.git("branch", "main")
    return [Source("shekel", str(shekel.path), (Branch("dev", REACHABLE, ("alpha",)),
                                                Branch("main", REACHABLE, ("beta",))))]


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
        """Commit ``files``, fetch the commit and build the packages an apply selects; them."""
        commit = shekel.commit("packages", files)
        folder = tmp_path / "built" / commit
        folder.mkdir(parents=True)
        fetched = fetch(sources, commit, tmp_path / "mirrors")
        return build(fetched, select(fetched).chosen, folder, sandbox)
    return built


@pytest.fixture(name="machine")
def _machine(tmp_path: Path) -> Machine:
    """A throwaway machine, with nothing installed."""
    return new_machine(tmp_path / "machine")
