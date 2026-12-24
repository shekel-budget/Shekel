"""The auto-compaction trial's hooks speak on the trial's cards, and nowhere else.

``scripts/hooks/compaction_trial.py`` has the summary list what neither git nor
the card holds (PreCompact), then has the session post that list and resume
from its card (SessionStart, source ``compact``): step#5938, for step#5927's
trial.  Every case runs the script the way the harness does, executed by its
path with the hook input on stdin, against a real repository on the branch the
case names, since the branch is the one thing that says which card a session
holds.  The input shapes are those measured on Claude Code 2.1.354 on
2026-12-22.

**Every run's exit code is asserted 0** (:func:`_run`): a PreCompact hook that
exits 2 stops the compaction, so "never blocks" is checked on every path.
"""
from __future__ import annotations

import json
import os
import pathlib
import subprocess
import sys

import pytest

from scripts.hooks import compaction_trial
from tests.test_hooks.conftest import git

ROOT = pathlib.Path(__file__).resolve().parents[2]
HOOK = ROOT / "scripts" / "hooks" / "compaction_trial.py"
SETTINGS = ROOT / ".claude" / "settings.json"

#: The trial's cards, spelled here by hand from step#5938's Decision (4).
TRIAL = (5780, 5781, 5782, 5783)
#: This card, which is not on its own trial.
OTHER = 5938

SECTION = '"Not yet recorded"'
BEFORE = {"hook_event_name": "PreCompact", "trigger": "auto",
          "custom_instructions": None}
AFTER = {"hook_event_name": "SessionStart", "source": "compact",
         "model": "claude-opus-5-6"}
EVENTS = pytest.mark.parametrize("event", [
    pytest.param(BEFORE, id="PreCompact"), pytest.param(AFTER, id="SessionStart")])


def _run(payload: dict | str, **variables: str) -> str:
    """Run the hook as the harness does and return its stdout.

    Asserts exit 0 and an empty stderr on EVERY run: exit 2 stops a
    compaction, and any other failure shows the session a hook error.
    *variables* replace the environment's own.
    """
    stdin = payload if isinstance(payload, str) else json.dumps(payload)
    environment = {name: value for name, value in os.environ.items()
                   if not name.startswith("GIT_")} | variables
    done = subprocess.run((str(HOOK),), input=stdin, capture_output=True,
                          text=True, check=False, env=environment)
    assert done.returncode == 0, done.stderr
    assert done.stderr == ""
    return done.stdout


class TestATrialCardIsCarriedThrough:
    """On ``card/N`` of each trial card, both hooks speak, naming that card."""

    @pytest.mark.parametrize("card", TRIAL)
    def test_the_summary_is_asked_for_what_nothing_else_holds(self, checkout, card):
        """PreCompact asks for the section, and says where the rest already is."""
        said = _run({**BEFORE, "cwd": str(checkout(f"card/{card}"))})
        assert f"step#{card} is on the auto-compaction trial" in said
        assert SECTION in said
        assert f"only what neither git nor the card (`quill show step#{card}`) holds" in said

    @pytest.mark.parametrize("card", TRIAL)
    def test_the_session_resumes_from_its_card(self, checkout, card):
        """SessionStart names the card, git, and the list to post first."""
        said = _run({**AFTER, "cwd": str(checkout(f"card/{card}"))})
        assert f"step#{card} is on the auto-compaction trial" in said
        assert f"`quill show step#{card}`" in said
        assert "`git status`, `git diff`" in said
        assert f"`quill comment step#{card} --body-file TEXT`" in said
        assert "read again before it is edited" in said

    def test_the_cards_are_the_decision_s(self):
        """A card added to the script's list, or lost from it, fails here."""
        assert compaction_trial.TRIAL_CARDS == frozenset(TRIAL)

    @pytest.mark.parametrize("event, words", [
        (BEFORE, "each decision made, and why"),
        (BEFORE, "each trap met"),
        (BEFORE, "what of the piece in progress is not built yet"),
        (BEFORE, "each worktree, branch, database clone, background job and file"),
        (BEFORE, "each claim not yet measured"),
        (BEFORE, "anything Josh said that is not on the card, word for word"),
        (BEFORE, 'Write "None" in it when there is nothing'),
        (AFTER, "a compaction is not a stop"),
        (AFTER, "`git log origin/dev..HEAD`"),
        (AFTER, f"on its branch `card-{TRIAL[0]}`, read there the same way "
                "against `origin/main`"),
        (AFTER, f"each decision with `quill decide step#{TRIAL[0]} --body-file TEXT`"),
        (AFTER, "`quill note` is a stop's note, not this"),
        (AFTER, "a figure in the summary is measured again"),
        (AFTER, "/charter is invoked again when its text is not in the context"),
    ])
    def test_the_words_leave_nothing_out(self, checkout, event, words):
        """What the summary must hold, and each act that resumes the card."""
        assert words in _run({**event, "cwd": str(checkout(f"card/{TRIAL[0]}"))})

    def test_both_name_one_section(self, checkout):
        """What the summary is asked for is what the session is told to post."""
        cwd = str(checkout(f"card/{TRIAL[0]}"))
        assert SECTION in _run({**BEFORE, "cwd": cwd})
        assert SECTION in _run({**AFTER, "cwd": cwd})

    def test_no_placeholder_reaches_the_session(self, checkout):
        """Every name in the templates is filled in."""
        cwd = str(checkout(f"card/{TRIAL[0]}"))
        for event in (BEFORE, AFTER):
            said = _run({**event, "cwd": cwd})
            assert "{" not in said and "}" not in said

    def test_a_directory_inside_the_checkout_is_the_checkout(self, checkout):
        """A session's ``cwd`` follows its ``cd``, so it may be a subdirectory."""
        inside = checkout(f"card/{TRIAL[0]}") / "app"
        inside.mkdir()
        assert SECTION in _run({**BEFORE, "cwd": str(inside)})

    def test_a_manual_compaction_is_asked_the_same(self, checkout):
        """``/compact`` loses as much as the automatic one does."""
        said = _run({**BEFORE, "trigger": "manual",
                     "cwd": str(checkout(f"card/{TRIAL[0]}"))})
        assert SECTION in said


class TestEveryOtherSessionHearsNothing:
    """The trial reaches its own cards only (step#5927, item 6)."""

    @EVENTS
    @pytest.mark.parametrize("branch", [
        f"card/{OTHER}", "dev", "card/57800", "card/578", f"x/card/{TRIAL[0]}",
        f"card/{TRIAL[0]}-old", f"released/{TRIAL[0]}/1"])
    def test_another_branch(self, checkout, event, branch):
        """A branch that is not exactly a trial card's is not on the trial."""
        assert _run({**event, "cwd": str(checkout(branch))}) == ""

    @EVENTS
    def test_a_detached_head(self, checkout, event):
        """A session started by hand before its claim, and a rebase in progress."""
        cwd = checkout(f"card/{TRIAL[0]}")
        git(cwd, "checkout", "-q", "--detach")
        assert _run({**event, "cwd": str(cwd)}) == ""

    @EVENTS
    def test_a_subagent(self, checkout, event):
        """A subagent holds no card: its own compaction gets no words."""
        cwd = str(checkout(f"card/{TRIAL[0]}"))
        assert _run({**event, "cwd": cwd, "agent_id": "a5ac9037e4b037bf6"}) == ""

    @pytest.mark.parametrize("source", ["startup", "resume", "clear", "fork", None])
    def test_a_session_that_was_not_compacted(self, checkout, source):
        """Told it was compacted, a fresh session would look for a summary."""
        cwd = str(checkout(f"card/{TRIAL[0]}"))
        assert _run({**AFTER, "source": source, "cwd": cwd}) == ""

    def test_another_event(self, checkout):
        """Only the two events it is wired to have words."""
        cwd = str(checkout(f"card/{TRIAL[0]}"))
        assert _run({"hook_event_name": "PostCompact", "source": "compact",
                     "cwd": cwd}) == ""


class TestItFailsSoft:
    """No usable input or branch: no words, exit 0, nothing on stderr."""

    @pytest.mark.parametrize("stdin", [
        pytest.param("not json", id="not-json"),
        pytest.param("[]", id="not-an-object"),
        pytest.param("{}", id="empty"),
        pytest.param("[" * 100_000, id="nested-past-the-recursion-limit"),
    ])
    def test_an_input_it_cannot_use(self, stdin):
        """Every malformed input is silent (each run asserts exit 0)."""
        assert _run(stdin) == ""

    @EVENTS
    @pytest.mark.parametrize("cwd", [None, 7, "", "/nonexistent", "a\0b"])
    def test_a_cwd_it_cannot_use(self, event, cwd):
        """A directory git cannot answer for is not on the trial."""
        assert _run({**event, "cwd": cwd}) == ""

    @EVENTS
    def test_no_git_on_the_path(self, tmp_path, checkout, event):
        """A machine without git is answered as an unknown branch is."""
        path = tmp_path / "bin"
        path.mkdir()
        (path / "python3").symlink_to(sys.executable)
        cwd = str(checkout(f"card/{TRIAL[0]}"))
        assert _run({**event, "cwd": cwd}, PATH=str(path)) == ""

    def test_a_git_that_hangs(self, tmp_path, checkout, monkeypatch):
        """A git that never answers is given up on, not waited for."""
        path = tmp_path / "bin"
        path.mkdir()
        hung = path / "git"
        hung.write_text("#!/bin/sh\nexec sleep 60\n")
        hung.chmod(0o755)
        cwd = str(checkout(f"card/{TRIAL[0]}"))
        assert compaction_trial.trial_card(cwd) == TRIAL[0]
        monkeypatch.setattr(compaction_trial, "_GIT_TIMEOUT", 0.2)
        monkeypatch.setenv("PATH", str(path), prepend=":")
        assert compaction_trial.trial_card(cwd) is None

    @EVENTS
    def test_outside_a_repository(self, tmp_path, event):
        """No repository, no branch, no words."""
        assert _run({**event, "cwd": str(tmp_path)}) == ""


class TestTheWiring:
    """The settings the harness reads run this file at the two events."""

    ENTRY = {"type": "command",
             "command": "$CLAUDE_PROJECT_DIR/scripts/hooks/compaction_trial.py",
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
