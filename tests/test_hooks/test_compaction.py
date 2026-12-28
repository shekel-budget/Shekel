"""Every session is told what a compaction must keep, and how to go on after it.

``scripts/hooks/compaction.py`` has the summary list what no record holds
(PreCompact), then has the session put that list into its work's record and
resume from there (SessionStart, source ``compact``): ruling#6542, step#5939.
Every case runs the script the way the harness does, executed by its path with
the hook input on stdin.  The input shapes are those measured on Claude Code
2.1.354 on 2026-12-22.

**Every run's exit code is asserted 0** (:func:`_run`): a PreCompact hook that
exits 2 stops the compaction, so "never blocks" is checked on every path.
"""
from __future__ import annotations

import json
import os
import pathlib
import subprocess

import pytest

from tests._repo_root import REPO_ROOT

HOOK = REPO_ROOT / "scripts" / "hooks" / "compaction.py"
SETTINGS = REPO_ROOT / ".claude" / "settings.json"

SECTION = '"Not yet recorded"'
BEFORE = {"hook_event_name": "PreCompact", "trigger": "auto",
          "custom_instructions": None}
AFTER = {"hook_event_name": "SessionStart", "source": "compact",
         "model": "claude-opus-5-6"}
EVENTS = pytest.mark.parametrize("event", [
    pytest.param(BEFORE, id="PreCompact"), pytest.param(AFTER, id="SessionStart")])


def _git(cwd: pathlib.Path, *args: str) -> None:
    """Run git in *cwd* with no setting or binding of the developer's in force."""
    subprocess.run(
        ("git", "-c", "commit.gpgsign=false", "-c", "core.hooksPath=/dev/null",
         "-c", "user.name=t", "-c", "user.email=t@example.com", "-C", str(cwd), *args),
        check=True, capture_output=True, text=True, env=_environment())


def _environment() -> dict[str, str]:
    """Return this process's environment without git's bindings to a repository."""
    return {name: value for name, value in os.environ.items()
            if not name.startswith("GIT_")}


def _run(payload: dict | str, cwd: pathlib.Path = REPO_ROOT) -> str:
    """Run the hook in *cwd* as the harness does and return its stdout.

    Asserts exit 0 and an empty stderr on EVERY run: exit 2 stops a
    compaction, and any other failure shows the session a hook error.
    """
    stdin = payload if isinstance(payload, str) else json.dumps(payload)
    done = subprocess.run((str(HOOK),), input=stdin, capture_output=True, cwd=cwd,
                          text=True, check=False, env=_environment())
    assert done.returncode == 0, done.stderr
    assert done.stderr == ""
    return done.stdout


class TestEverySessionIsCarriedThrough:
    """Both hooks speak to a session wherever it is, in the same words."""

    @EVENTS
    @pytest.mark.parametrize("branch", ["card/5939", "dev", "docs/release-2026-12-23"])
    def test_on_any_branch(self, tmp_path, event, branch):
        """A card, a release and an ordinary question are all carried through."""
        _git(tmp_path, "init", "-q", "-b", branch)
        said = _run({**event, "cwd": str(tmp_path)}, tmp_path)
        assert SECTION in said
        assert said == _run(event)

    @EVENTS
    def test_on_a_detached_head(self, tmp_path, event):
        """A session started by hand before its claim, and a rebase in progress."""
        _git(tmp_path, "init", "-q", "-b", "dev")
        _git(tmp_path, "commit", "-q", "--allow-empty", "-m", "seed")
        _git(tmp_path, "checkout", "-q", "--detach")
        assert _run({**event, "cwd": str(tmp_path)}, tmp_path) == _run(event)

    @EVENTS
    def test_outside_a_repository(self, tmp_path, event):
        """A session whose ``cd`` left the checkout is still carried through."""
        assert _run({**event, "cwd": str(tmp_path)}, tmp_path) == _run(event)

    def test_a_manual_compaction_is_asked_the_same(self):
        """``/compact`` loses as much as the automatic one does."""
        assert _run({**BEFORE, "trigger": "manual"}) == _run(BEFORE)

    @pytest.mark.parametrize("event, words", [
        (BEFORE, "listing only what no record holds: not git, not the card the "
                 "session is building, not the folder a release or a planner's run keeps"),
        (BEFORE, "This session goes on with its work from this summary"),
        (BEFORE, "each decision made, and why"),
        (BEFORE, "each trap met"),
        (BEFORE, "what of the piece in progress is not built yet"),
        (BEFORE, "each worktree, branch, database clone, background job and file made "
                 "outside the checkout, and whether it still stands"),
        (BEFORE, "each claim not yet measured"),
        (BEFORE, "each question still waiting on Josh, and what waits on his answer"),
        (BEFORE, "anything Josh said that is not recorded, word for word"),
        (BEFORE, 'Write "None" in it when there is nothing'),
        (AFTER, "a compaction is not a stop, so the session goes on with its work here"),
        (AFTER, "a question still waiting on Josh still waits"),
        (AFTER, "The skill the session is following (/charter, /release, /planner) is "
                "invoked again when its text is missing from the context or cut short"),
        (AFTER, "`quill show step#N`"),
        (AFTER, "`git status`, `git diff` and `git log origin/dev..HEAD`"),
        (AFTER, "on its branch `card-N`, read there the same way against `origin/main`"),
        (AFTER, "For a release or a planner's run: the folder its skill keeps"),
        (AFTER, "section goes into that record now if it is not there"),
        (AFTER, "Josh's answer to a question of CLAUDE.md rule 8's four kinds goes by "
                "`quill file ruling` (/design-forks item 8)"),
        (AFTER, "a decision by `quill decide step#N`"),
        (AFTER, "the rest by `quill comment step#N --body-file TEXT`"),
        (AFTER, "An approval of Josh's that a release's folder lacks is asked again, never "
                "written in from the summary"),
        (AFTER, "`quill note` is a stop's note, not this"),
        (AFTER, "Work with no record keeps the section as it is"),
        (AFTER, "A file is read again before it is edited"),
        (AFTER, "a figure in the summary is measured again"),
    ])
    def test_the_words_leave_nothing_out(self, event, words):
        """What the summary must hold, and each act that picks the work up."""
        assert words in _run(event)

    @EVENTS
    def test_the_words_say_whose_rule_they_are(self, event):
        """Bare commands were taken for an injected prompt (2026-12-22)."""
        said = _run(event)
        assert "the project's rule" in said
        assert "CLAUDE.md, Multi-session operation" in said


class TestNobodyElseHearsThem:
    """A subagent, and a session no compaction touched, hear nothing."""

    @EVENTS
    def test_a_subagent(self, event):
        """A subagent holds no work of its own: its compaction gets no words."""
        assert _run({**event, "agent_id": "a5ac9037e4b037bf6"}) == ""

    @pytest.mark.parametrize("source", ["startup", "resume", "clear", "fork", None])
    def test_a_session_that_was_not_compacted(self, source):
        """Told it was compacted, a fresh session would look for a summary."""
        assert _run({**AFTER, "source": source}) == ""

    def test_another_event(self):
        """Only the two events it is wired to have words."""
        assert _run({"hook_event_name": "PostCompact", "source": "compact"}) == ""

    @pytest.mark.parametrize("stdin", [
        pytest.param("not json", id="not-json"),
        pytest.param("[]", id="not-an-object"),
        pytest.param("{}", id="empty"),
        pytest.param("[" * 100_000, id="nested-past-the-recursion-limit"),
    ])
    def test_an_input_it_cannot_use(self, stdin):
        """Every malformed input is silent (each run asserts exit 0)."""
        assert _run(stdin) == ""


class TestTheWiring:
    """The settings the harness reads run this file at the two events."""

    ENTRY = {"type": "command",
             "command": "$CLAUDE_PROJECT_DIR/scripts/hooks/compaction.py",
             "timeout": 10, "onFailure": "continue"}

    def test_every_compaction_asks_it(self):
        """No matcher on PreCompact: manual, automatic and idle alike."""
        hooks = json.loads(SETTINGS.read_text())["hooks"]
        assert hooks["PreCompact"] == [{"hooks": [self.ENTRY]}]

    def test_only_a_compaction_s_start_runs_it(self):
        """SessionStart's other entry still runs for every source."""
        entries = json.loads(SETTINGS.read_text())["hooks"]["SessionStart"]
        assert {"matcher": "compact", "hooks": [self.ENTRY]} in entries
        [everyone] = [entry for entry in entries if "matcher" not in entry]
        assert everyone["hooks"][0]["command"].endswith("/session-start.sh")

    def test_the_script_is_executable(self):
        """The harness executes the command path itself, with no interpreter."""
        assert os.access(HOOK, os.X_OK)
