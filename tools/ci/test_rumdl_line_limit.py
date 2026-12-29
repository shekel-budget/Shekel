"""The locked rumdl holds a checkbox item to the line limit (ruling#2076, ruling#5598).

The Markdown gate is the rumdl the lock installs: ``rumdl check`` in CI's ``polyglot-lint`` job
and in the pre-commit hook, with ``rumdl fmt`` as the way a session fixes what it flags.  rumdl
0.2.79 to 0.4.2 measure a checkbox item that has nested sub-items without its ``[x] ``: their
``fmt`` writes its first line at 101 to 104 characters (measured 2026-12-21 on all sixteen of
those releases).  Their ``check`` passes some of those lines and refuses others (on 0.4.2, a
103-character line of ordinary words and a 104-character line of two-letter words), so a document
either goes over the limit unseen or has no layout the check accepts.  0.4.3 fixes it.  No
document here holds an item of that shape whose first line 0.4.2 lengthens, so ``polyglot-lint``
passes a release that brings the defect back, and a 0.4.x patch moves with the Monday lock refresh
with no card.  These tests are the one check that a rumdl move still holds the limit.  Each but
the first runs the locked rumdl on a sample document, in a directory of its own, under a copy of
the checkout's ``.rumdl.toml``, once for each box the documents' checklist items hold, ``[x]``
and ``[ ]``.

The rumdl run is the one installed beside the running interpreter (``sysconfig``'s
``scripts`` directory), where CI's ``tools`` job and a lane's ``.venv`` install the lock's dev
group.  It is never ``PATH``'s: a host package at another version would be graded in its place
(``.pre-commit-config.yaml``, the polyglot floors' comment).

Controls, measured 2026-12-21 with each of the sixteen releases from 0.2.79 to 0.4.2 installed in
place of the lock's: eight of the eleven fail, for each box the refusal, both cases of the ``fmt``
limit test, and the short-word case of ``check`` accepting ``fmt``'s output.  The ordinary-words
case of that last test passes there, since each one's ``check`` accepts its own over-long line of
ordinary words (0.4.2's is 103 characters); the limit test is the one that sees it.  With 0.2.78
or 0.4.3, all eleven pass.
"""
from __future__ import annotations

import shutil
import subprocess
import sysconfig
import tomllib
from itertools import cycle
from pathlib import Path

import pytest

from tools.ci import repo_root

#: The rumdl the running interpreter's environment holds, the lock's (the module docstring
#: says why not ``PATH``'s).
RUMDL = Path(sysconfig.get_path("scripts")) / "rumdl"
#: The checkout's rumdl configuration; its ``[global]`` ``line-length`` is the limit, which
#: MD013 inherits.
CONFIG = repo_root.REPO / ".rumdl.toml"
#: How long one rumdl run may take before the test gives up on it, in seconds: a run here
#: takes milliseconds, so this only stops a hung binary from hanging the job.
RUN_TIMEOUT_SECONDS = 60
#: The words the sample items are written in.
WORDS = ("alpha bravo charlie delta echo foxtrot golf hotel india juliet kilo lima mike "
         "november oscar papa quebec romeo sierra tango uniform victor whiskey xray yankee "
         "zulu").split()
#: The checkbox item's text that ``fmt`` rewraps: ordinary words, twice the alphabet, which
#: 0.4.2 wrapped with a first line of 103 characters.
LONG_TEXT = " ".join(WORDS * 2) + "."
#: The same with two-letter words, the shape of 2026-10-20's CC-5-5 item: with a space so close
#: after the limit, 0.4.2 wrote a first line of 104 characters, and its own ``check`` refused it.
SHORT_WORD_TEXT = " ".join(["ab"] * 120) + "."
#: What every sample item holds under it: the nested sub-item that makes the item one the
#: defect measures wrongly.
SUB_ITEM = "  - [x] A sub-item."
#: The boxes a sample item is written with, checked and unchecked, the two the documents hold.
BOXES = pytest.mark.parametrize("box", ["[x]", "[ ]"], ids=["checked", "unchecked"])
#: The texts a sample item's ``fmt`` is run on.
TEXTS = pytest.mark.parametrize("text", [LONG_TEXT, SHORT_WORD_TEXT], ids=["words", "short-words"])


@pytest.fixture(name="limit")
def _limit() -> int:
    """The line limit, read from the checkout's ``.rumdl.toml``, its one home."""
    return tomllib.loads(CONFIG.read_text(encoding="utf-8"))["global"]["line-length"]


@pytest.fixture(name="workdir")
def _workdir(tmp_path: Path) -> Path:
    """A directory of the test's own holding a copy of the checkout's ``.rumdl.toml``."""
    shutil.copy(CONFIG, tmp_path / CONFIG.name)
    return tmp_path


def _rumdl(workdir: Path, command: str, document: Path) -> subprocess.CompletedProcess[str]:
    """Run the locked rumdl's ``command`` (``check`` or ``fmt``) on ``document`` in ``workdir``.

    The configuration is ``workdir``'s copy, named outright so that no other file rumdl might
    discover takes part, and the cache is off, so every run reads the document afresh.  The
    output is plain text whatever ``RUMDL_OUTPUT_FORMAT`` says.

    Returns:
        The finished run, its output captured as text; a failure is the caller's to judge.
    """
    return subprocess.run(
        [str(RUMDL), command, "--config", str(workdir / CONFIG.name), "--no-cache",
         "--output-format", "text", document.name],
        cwd=workdir, capture_output=True, text=True, check=False, timeout=RUN_TIMEOUT_SECONDS,
    )


def _over_the_limit(limit: int, box: str) -> str:
    """A checkbox item's first line, its box ``box``, of ``limit + 3`` characters whose last
    word begins before the limit, so a wrap at that word's space brings the line within it.

    A line whose overflow cannot be wrapped (one word with no space before the limit) is one
    MD013 excuses outside its strict mode, so the overflow here is one a wrap can fix.
    """
    line = f"- {box}"
    for word in cycle(WORDS):
        if len(line) + 1 + len(word) > limit - 10:
            break
        line += " " + word
    return line + " " + "z" * (limit + 3 - len(line) - 1)


def _formatted(workdir: Path, box: str, text: str) -> tuple[str, str, Path]:
    """Write a checkbox item of ``text``, its box ``box``, with a sub-item under it, and run
    ``fmt`` on it.

    Returns:
        The document as written, as ``fmt`` left it, and its path.
    """
    document = workdir / "item.md"
    source = f"# Sample\n\n- {box} {text}\n{SUB_ITEM}\n"
    document.write_text(source, encoding="utf-8")
    run = _rumdl(workdir, "fmt", document)
    assert run.returncode == 0, run.stdout + run.stderr
    return source, document.read_text(encoding="utf-8"), document


class TestTheLockedRumdlHoldsACheckboxItemToTheLimit:
    """A checkbox item with a nested sub-item is held to the configured line limit, both by
    what the locked rumdl's ``check`` refuses and by what its ``fmt`` writes."""

    def test_the_locked_rumdl_is_installed_beside_the_interpreter(self):
        """The binary these tests grade exists, so a missing one fails rather than skips."""
        assert RUMDL.is_file(), f"no rumdl at {RUMDL}: sync the lock's dev group"

    @BOXES
    def test_check_refuses_a_checkbox_item_over_the_limit(self, workdir: Path, limit: int,
                                                          box: str):
        """``check`` flags a first line of the limit plus three that a wrap could fix."""
        first = _over_the_limit(limit, box)
        assert len(first) == limit + 3
        document = workdir / "item.md"
        document.write_text(f"# Sample\n\n{first}\n{SUB_ITEM}\n", encoding="utf-8")
        run = _rumdl(workdir, "check", document)
        assert run.returncode == 1, (
            f"check passed a {len(first)}-character checkbox item with a sub-item "
            f"(exit {run.returncode}): {run.stdout}{run.stderr}")
        assert f"{document.name}:3:" in run.stdout and "[MD013]" in run.stdout, run.stdout

    @BOXES
    @TEXTS
    def test_fmt_wraps_a_checkbox_item_within_the_limit(self, workdir: Path, limit: int,
                                                        box: str, text: str):
        """``fmt`` rewraps the item with no line over the limit and its words unchanged."""
        source, written, _ = _formatted(workdir, box, text)
        assert written != source, "fmt left an unwrapped item as it was"
        over = [len(line) for line in written.splitlines() if len(line) > limit]
        assert over == [], f"fmt wrote lines of {over} characters, over {limit}:\n{written}"
        assert written.split() == source.split(), f"fmt changed the words:\n{written}"

    @BOXES
    @TEXTS
    def test_check_accepts_what_fmt_wrote(self, workdir: Path, box: str, text: str):
        """The locked rumdl's ``check`` passes its own ``fmt``'s output."""
        _, _, document = _formatted(workdir, box, text)
        run = _rumdl(workdir, "check", document)
        assert run.returncode == 0, run.stdout + run.stderr
