"""The suite runs on the postgres build production runs, pinned in one place (task#5000).

``scripts/build_test_db_image.py`` bakes the template every run clones onto a postgres image.
It held that image's digest itself, and nothing moved it: on 2026-12-20 the suite ran on a
postgres build that production did not.  It reads ``docker-compose.yml``'s now, so a move of
production's is the suite's too.
"""
from __future__ import annotations

from pathlib import Path

import pytest
import yaml

from scripts import build_test_db_image as _MODULE

_REPO_ROOT = Path(__file__).resolve().parents[2]


class TestTheBaseImageIsProductions:
    """``base_image`` is the one postgres image production's compose file pins by digest."""

    _PIN = "postgres:18-alpine@sha256:" + "a" * 64
    _MOVED = "postgres:18-alpine@sha256:" + "b" * 64

    def _compose(self, root: Path, *images: str) -> None:
        """Write a compose file at ``root`` whose services run ``images``."""
        services = "".join(f"  s{at}:\n    image: {image}\n" for at, image in enumerate(images))
        (root / "docker-compose.yml").write_text(f"services:\n{services}", encoding="utf-8")

    def test_it_is_the_image_the_production_database_runs(self) -> None:
        """The builder's image is the ``db`` service's, read here by a YAML parser."""
        compose = yaml.safe_load((_REPO_ROOT / "docker-compose.yml").read_text(encoding="utf-8"))
        assert _MODULE.base_image() == compose["services"]["db"]["image"]

    def test_a_moved_pin_changes_the_key(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """A new digest alone gives a new tag, so no run starts on the build before it."""
        monkeypatch.setattr(_MODULE, "_REPO_ROOT", tmp_path)
        monkeypatch.setattr(_MODULE, "key_inputs", lambda: ())
        self._compose(tmp_path, self._PIN)
        before = _MODULE.cache_key()
        self._compose(tmp_path, self._MOVED)
        assert _MODULE.cache_key() != before

    def test_a_commented_pin_and_another_image_are_not_read(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Only a line that runs postgres counts."""
        monkeypatch.setattr(_MODULE, "_REPO_ROOT", tmp_path)
        self._compose(tmp_path, f"{self._PIN}\n    # image: {self._MOVED}",
                      "valkey/valkey:9@sha256:" + "c" * 64)
        assert _MODULE.base_image() == self._PIN

    @pytest.mark.parametrize("images, count", [
        (("postgres:18-alpine",), 0),
        (("postgres:18-alpine@sha256:" + "a" * 63,), 0),
        ((_PIN, _MOVED), 2),
    ])
    def test_no_one_pinned_build_is_refused(
        self, images: tuple[str, ...], count: int, tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        """No digest, a short one, or two postgres images: which build to bake on is unknown."""
        monkeypatch.setattr(_MODULE, "_REPO_ROOT", tmp_path)
        self._compose(tmp_path, *images)
        with pytest.raises(_MODULE.BuildError, match=f"pins {count} postgres images by digest"):
            _MODULE.base_image()
