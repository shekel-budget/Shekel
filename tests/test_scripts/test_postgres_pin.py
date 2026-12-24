"""The postgres pin's one reader (``scripts/postgres_pin.py``, task#5628): the build a compose
file's text pins, its major, and the command the rehearsal bench runs on a revision's file.

The pin itself (one postgres line by digest; a comment or another image not read) is graded
through its first reader, ``base_image``, in ``test_the_suites_postgres_build.py``.  These grade
what the bench adds: the major read from the tag, and the command's answers.
"""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest
import yaml

from scripts import postgres_pin

_REPO_ROOT = Path(__file__).resolve().parents[2]
_SCRIPT = _REPO_ROOT / "scripts" / "postgres_pin.py"
_DIGEST = "@sha256:" + "a" * 64


def _compose(*images: str) -> str:
    """A compose file's text whose services run ``images``."""
    return "services:\n" + "".join(f"  s{at}:\n    image: {image}\n"
                                   for at, image in enumerate(images))


def _read(text: str) -> subprocess.CompletedProcess[str]:
    """The command run by path, as the bench runs it, with ``text`` on its standard input."""
    return subprocess.run([sys.executable, str(_SCRIPT)], input=text, capture_output=True,
                          text=True, check=False)


@pytest.mark.parametrize("tag, expected", [
    ("18-alpine", 18), ("19.0-alpine", 19), ("19", 19), ("18.6", 18), ("17.4-bookworm", 17),
])
def test_the_major_is_the_number_the_tag_begins_with(tag: str, expected: int) -> None:
    """Docker Hub's postgres tags begin with the major, then a minor or a variant, or neither."""
    assert postgres_pin.major(f"postgres:{tag}{_DIGEST}") == expected


@pytest.mark.parametrize("tag", ["alpine", "latest", "18alpine"])
def test_a_tag_that_begins_with_no_major_is_refused_by_name(tag: str) -> None:
    """A tag that names no major (``alpine``, ``latest``), or runs one into a word, is refused
    naming the image, never read as some major."""
    image = f"postgres:{tag}{_DIGEST}"
    with pytest.raises(postgres_pin.PinError, match=f"^{image}'s tag names no PostgreSQL major$"):
        postgres_pin.major(image)


def test_the_command_prints_the_major_the_text_pins() -> None:
    """A revision's compose file on standard input: its postgres line's major on one line,
    another image beside it not read."""
    done = _read(_compose(f"postgres:19.0-alpine{_DIGEST}", f"valkey/valkey:9{_DIGEST}"))
    assert (done.returncode, done.stdout, done.stderr) == (0, "19\n", "")


def test_the_command_reads_this_tree_s_own_pin() -> None:
    """On this tree's own file the command prints the major of the image the ``db`` service
    runs, read here by a YAML parser rather than the module's pattern."""
    compose = (_REPO_ROOT / "docker-compose.yml").read_text(encoding="utf-8")
    tag = yaml.safe_load(compose)["services"]["db"]["image"].split("@")[0].split(":")[1]
    done = _read(compose)
    assert (done.returncode, done.stdout) == (0, f"{int(tag.split('-')[0].split('.')[0])}\n")


@pytest.mark.parametrize("text, said", [
    (_compose("postgres:18-alpine"), "pins 0 postgres images by digest, not one"),
    (_compose(f"postgres:18-alpine{_DIGEST}", f"postgres:19-alpine{_DIGEST}"),
     "pins 2 postgres images by digest, not one"),
    (_compose(f"postgres:alpine{_DIGEST}"), "tag names no PostgreSQL major"),
])
def test_the_command_refuses_a_text_with_no_one_major_exit_one(text: str, said: str) -> None:
    """No pin by digest, two, or one whose tag names no major: exit 1, nothing printed, and
    stderr says which."""
    done = _read(text)
    assert (done.returncode, done.stdout) == (1, "")
    assert said in done.stderr
