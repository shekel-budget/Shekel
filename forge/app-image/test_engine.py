"""What the builder takes from Docker's answers (``engine.py``) that no whole build shows it."""

from pathlib import Path

import pytest

from engine import Docker
from refusal import Refusal
from stand_ins import program

DIGEST = "sha256:" + "ab" * 32
REFERENCE = f"shekel.invalid/app@{DIGEST}"


def _answering(folder: Path, answer: str) -> Docker:
    """A Docker that prints ``answer`` whatever it is asked."""
    return Docker(program(folder / "docker", f"#!/bin/sh\nprintf '%s\\n' '{answer}'\n"))


def test_an_image_of_another_digest_is_refused(tmp_path: Path) -> None:
    """A Docker that keeps images the older way calls one by its config's digest, not its index's,
    and a deploy's reference would then name nothing: it is refused, whatever its label says."""
    held = f"\"sha256:{'c' * 64}\""
    docker = _answering(tmp_path, held + ' {"org.opencontainers.image.revision":"a"}')
    with pytest.raises(Refusal, match=f'docker answers for {REFERENCE} with "sha256:cccc'):
        docker.commit(REFERENCE, DIGEST)


@pytest.mark.parametrize("labels", ["null", "{}", '{"another": "label"}'])
def test_an_image_that_names_no_commit_says_none(tmp_path: Path, labels: str) -> None:
    """An image with no labels, or none that names a commit, is one of no commit."""
    assert _answering(tmp_path, f'"{DIGEST}" {labels}').commit(REFERENCE, DIGEST) is None
