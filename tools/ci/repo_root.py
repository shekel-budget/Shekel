"""The repository's root, for the modules of ``tools/`` and their tests to import."""
from __future__ import annotations

from pathlib import Path

#: The repository's root (``tools/ci/repo_root.py`` -> its root).
REPO = Path(__file__).resolve().parents[2]
