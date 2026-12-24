#!/usr/bin/env python3
"""PreCompact and SessionStart: a card on the auto-compaction trial is carried through.

Claude Code compacts a full session by itself, near 367,000 tokens.  On the
cards named in :data:`TRIAL_CARDS` the session goes on from the summary to its
card's end, instead of stopping for a hand-made clear (step#5927, the trial;
step#5938's Decision comment, how it works).  This module is the whole trial:
its cards, the one reading of whether a checkout is on it (:func:`trial_card`),
the words of its two hooks, and the stop rule ``context_meter.py`` says for it
(:data:`STOP_RULE`).  Every other card's session hears none of them.
The developer rules on the result (step#5939), and this file goes then.

**PreCompact** prints what the summary must list: what neither git nor the
card holds.  Claude Code follows a PreCompact hook's stdout as instructions for
the summary.  It writes that summary in the background, so the hook runs when
the writing starts, near 320,000 tokens, and every message after that moment
is kept word for word (both measured 2026-12-22 on Claude Code 2.1.354).  So
no token count is held here: the event itself says when.

**SessionStart**, wired for the source ``compact`` alone, prints how the
session goes on: from the card and git, as ``/charter`` item 0 resumes one,
with that list posted to the card first, so the next compaction cannot lose it.

**It never blocks.**  Every path exits 0: exit 2 from a PreCompact hook stops
the compaction.  An input it cannot use, a branch it cannot read and a
subagent's own compaction (``agent_id`` is set) get no words.

It imports only the standard library, so any ``python3`` of 3.10 or later on
the session's ``PATH`` runs it, venv or not.
"""

import re
import subprocess
import sys
from pathlib import Path

# ``scripts`` resolves only from the repo root, which is not on the path when
# the harness runs this file by its own path.
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

# Pylint: wrong-import-position -- the import must follow the sys.path
# bootstrap above.
from scripts.hooks._hooklib import main_session_input  # pylint: disable=wrong-import-position

#: The trial's cards.  None moves money, and each is sized at two sessions or
#: more, so each should outgrow one context (step#5938's Decision, 4).
TRIAL_CARDS = frozenset({5780, 5781, 5782, 5783})

#: The branch ``quill claim`` makes for a card.
_CARD_BRANCH = re.compile(r"card/(\d+)")

#: How long git may take to name the branch, in seconds: a hang means no words.
_GIT_TIMEOUT = 5

#: The summary's section for what is recorded nowhere else.  PreCompact asks
#: for it and SessionStart has the session act on it, so both read it here.
_UNRECORDED = "Not yet recorded"

_BEFORE = """\
step#{card} is on the auto-compaction trial: this session goes on building it \
from this summary. Give the summary a section headed "{unrecorded}", listing \
only what neither git nor the card (`quill show step#{card}`) holds:
- each decision made, and why
- each trap met
- what of the piece in progress is not built yet
- each worktree, branch, database clone, background job and file made outside \
the checkout, and whether it still stands
- each claim not yet measured
- anything Josh said that is not on the card, word for word
Write "None" in it when there is nothing."""

_AFTER = """\
This session was just compacted. step#{card} is on the auto-compaction trial \
(step#5938), so the session goes on with its card here: a compaction is not a \
stop. What came before is now a summary, so before building on it:
1. The card and git say where the work stands: `quill show step#{card}` (the \
spec, the tasks in order, the comments), then `git status`, `git diff` and \
`git log origin/dev..HEAD`. Code the card changes in the tracker's own \
repository is not in this checkout: it is in the clone made for the card, on \
its branch `card-{card}`, read there the same way against `origin/main`.
2. Each item in the summary's "{unrecorded}" section that the card lacks goes \
on the card now: each decision with `quill decide step#{card} --body-file TEXT`, \
the rest with `quill comment step#{card} --body-file TEXT`. `quill note` is a \
stop's note, not this.
3. A file is read again before it is edited (CLAUDE.md rule 2), and a figure in \
the summary is measured again before anything rests on it.
4. /charter is invoked again when its text is not in the context."""


#: What ``context_meter.py`` tells a trial card's session, once per context: a
#: start hook cannot, since a session started by hand claims in its first act.  It names
#: each text it departs from, because CLAUDE.md and the memory index come back
#: whole after every compaction and still say the ordinary rule.  It is worded
#: as the project's rule, with where that rule is written, because a session
#: given bare commands took them for an injected prompt (measured 2026-12-22).
STOP_RULE = """\
The project's rule for this card (the Decision on step#5938, for the trial the \
developer asked for in step#5927; `quill show` prints both): the session \
carries step#{card} to its end, landed in dev, through every compaction, and a \
filling context is not a stop. For this card alone that replaces CLAUDE.md's \
"stop at a boundary with `/handoff`", /charter item 4's "stop at a piece's end", \
/handoff's "at every leaf boundary", and the memory index's "CLEARED at leaf \
boundaries", "stop at a THIRD of context" and "stop at the first leaf boundary". \
A piece's end is its commit with its task's file, a push, and the start of the \
next task. Before the card lands, /handoff is only for a stop that is needed: a \
question of CLAUDE.md rule 8's four kinds left waiting, the developer's word, \
one problem still failing after repeated fixes, or the card labelled \
moves-money, which ends its trial: its number then comes out of TRIAL_CARDS in \
scripts/hooks/compaction_trial.py, on its own branch. Once the card has landed, \
`python3 ~/projects/shekel-handoffs/session-length-trial/measure.py --card \
{card}` saves its figures, then /handoff's steps 5 to 7 for a landed card (what \
was left standing, the memory file, the alert) end the session."""


def trial_card(cwd: object) -> int | None:
    """Return the trial's card the checkout at *cwd* is building, or None.

    Read from the branch checked out there, ``card/N``, the one fact that
    survives a compaction, a clear and a relaunch.  *cwd* is the hook input's
    own, which follows a session into a worktree it enters
    (``_hooklib.sh``, ``hook_repo_root``).

    Args:
        cwd: The hook input's ``cwd``, whatever JSON value it holds.

    Returns:
        The card's number when it is in :data:`TRIAL_CARDS`.  None on any
        other branch, on a detached HEAD, outside a repository, and when git
        cannot answer: a session whose card is unknown keeps the ordinary rules.
    """
    if not isinstance(cwd, str) or not cwd:
        return None
    try:
        head = subprocess.run(
            ("git", "-C", cwd, "symbolic-ref", "--quiet", "--short", "HEAD"),
            capture_output=True, text=True, check=False, timeout=_GIT_TIMEOUT,
        )
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return None
    branch = _CARD_BRANCH.fullmatch(head.stdout.strip())
    if head.returncode != 0 or branch is None:
        return None
    card = int(branch[1])
    return card if card in TRIAL_CARDS else None


def words(event: object, source: object, card: int) -> str | None:
    """Return what the session on trial card *card* hears at *event*.

    Args:
        event: The hook input's ``hook_event_name``.
        source: The hook input's ``source``, which only SessionStart carries.
        card: The trial card's number.

    Returns:
        PreCompact's instructions for the summary, or SessionStart's words
        after a compaction.  None for any other event, and for a session that
        started some other way.
    """
    if event == "PreCompact":
        return _BEFORE.format(card=card, unrecorded=_UNRECORDED)
    if event == "SessionStart" and source == "compact":
        return _AFTER.format(card=card, unrecorded=_UNRECORDED)
    return None


def main() -> int:
    """Print the trial's words for the hook event on stdin, if it has any.

    Returns:
        0 on every path: the hook never blocks a compaction or a session.
    """
    hook_input = main_session_input()
    if hook_input is None:
        return 0
    card = trial_card(hook_input.get("cwd"))
    if card is not None:
        said = words(hook_input.get("hook_event_name"), hook_input.get("source"), card)
        if said is not None:
            print(said)
    return 0


if __name__ == "__main__":
    sys.exit(main())
