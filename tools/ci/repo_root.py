"""The repository's root, as every tool and its tests find it: one home (rule 14)."""
from __future__ import annotations

from pathlib import Path

#: The repository's root (``tools/ci/repo_root.py`` -> its root).
REPO = Path(__file__).resolve().parents[2]
