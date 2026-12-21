"""The sources homelab-apply's tests fetch from, and a sources file to name them in."""

from collections.abc import Callable
from pathlib import Path

import pytest

from sources import DESCENDS, REACHABLE, Source
from throwaway import Repository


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
