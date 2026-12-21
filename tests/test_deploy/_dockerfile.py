"""The Dockerfile's Python base image as the deploy tests read it, from its ``FROM`` lines, which
are the one home of that pin.
"""
from __future__ import annotations

import re

from tests._repo_root import REPO_ROOT

DOCKERFILE = REPO_ROOT / "Dockerfile"

#: A FROM line on the Python base image: its ``X.Y`` tag and its digest.  No digest is named
#: here, because it moves with each update: the assertion is that the pin EXISTS, not that it
#: points at one image.
PYTHON_BASE_PATTERN = re.compile(
    r"^FROM\s+python:(\d+\.\d+)-slim@sha256:([0-9a-f]{64})\b",
    re.MULTILINE,
)


def python_base_image() -> str:
    """The app's Python base image, by tag and digest, for a test that runs a container of
    Python's: the app's own pin, so an update moves both and no test names an image by its tag
    alone (finding#4711).

    Raises:
        ValueError: The Dockerfile has no such line.
    """
    stage = PYTHON_BASE_PATTERN.search(DOCKERFILE.read_text(encoding="utf-8"))
    if stage is None:
        raise ValueError(f"{DOCKERFILE} builds from no python:X.Y-slim image pinned by digest")
    return f"python:{stage[1]}-slim@sha256:{stage[2]}"
