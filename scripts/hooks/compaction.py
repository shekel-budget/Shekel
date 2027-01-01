#!/usr/bin/env python3
"""PreCompact and SessionStart: every session is carried through a compaction.

Claude Code compacts a full session by itself, near 367,000 tokens, and the
session goes on with its work from the summary (ruling#6542; the rule is in
CLAUDE.md, Multi-session operation).  This hook says what the summary must
keep, and how the session picks its work up again.

**The words are the same for every session**, whether it builds a card,
releases, sorts the plan or answers a question, and on any branch or none.
Which checkout and branch the session is on is not read here:
``session-start.sh`` prints both at the same start.

**PreCompact** prints what the summary must list: what no record holds.
Claude Code follows a PreCompact hook's stdout as instructions for the
summary.  It writes that summary in the background, so the hook runs when the
writing starts, near 320,000 tokens, and every message after that moment is
kept word for word (both measured 2026-12-22 on Claude Code 2.1.354).

**SessionStart**, wired for the source ``compact`` alone, prints how the
session goes on: from its work's record, with that list put into the record
first, so the next compaction cannot lose it.

**It never blocks.**  Every path exits 0: exit 2 from a PreCompact hook stops
the compaction.  An input it cannot use gets no words.  Nor does a subagent's
own compaction, which fires the same hooks with ``agent_id`` set: the words
are for a session that holds work of its own.
"""

import json
import sys

#: The summary's section for what is recorded nowhere else.  PreCompact asks
#: for it and SessionStart has the session act on it, so both read it here.
_UNRECORDED = "Not yet recorded"

_BEFORE = f"""\
This session goes on with its work from this summary (the project's rule: \
CLAUDE.md, Multi-session operation). Give the summary a section headed \
"{_UNRECORDED}", listing only what no record holds: not git, not the card the \
session is building, not the folder a release or a planner's run keeps:
- each decision made, and why
- each trap met
- what of the piece in progress is not built yet
- each worktree, branch, database clone, background job and file made outside \
the checkout, and whether it still stands
- each claim not yet measured
- each question still waiting on Josh, and what waits on his answer
- anything Josh said that is not recorded, word for word
Write "None" in it when there is nothing."""

_AFTER = f"""\
This session was just compacted. By the project's rule (CLAUDE.md, \
Multi-session operation; ruling#6542) a compaction is not a stop, so the \
session goes on with its work here, and a question still waiting on Josh still \
waits. What came before is now a summary, so before building on it:
1. The skill the session is following (/charter, /release, /planner) is invoked \
again when its text is missing from the context or cut short.
2. The work's record says where it stands. For a card, on its branch `card/N`: \
`quill show step#N` (the problem, the tasks in order, the comments), then \
`git status`, `git diff` and `git log origin/dev..HEAD`; code it changes in the \
tracker's own repository is in the clone made for the card, on its branch \
`card-N`, read there the same way against `origin/main`. For a release or a \
planner's run: the folder its skill keeps.
3. Each item in the summary's "{_UNRECORDED}" section goes into that record now \
if it is not there. On a card, Josh's answer to a question of CLAUDE.md rule 8's \
four kinds goes by `quill file ruling` (/design-forks item 8), a decision by \
`quill decide step#N`, and the rest by `quill comment step#N --body-file TEXT`; \
`quill note` is a stop's note, not this. An approval of Josh's that a release's \
folder lacks is asked again, never written in from the summary. Work with no \
record keeps the section as it is.
4. A file is read again before it is edited (CLAUDE.md rule 2), and a figure in \
the summary is measured again before anything rests on it."""


def words(hook_input: object) -> str | None:
    """Return what the session hears for *hook_input*, if anything.

    Args:
        hook_input: The hook's input, whatever JSON value it is.

    Returns:
        PreCompact's instructions for the summary, or SessionStart's words
        after a compaction.  None for a subagent's input, for any other event,
        for a session that started some other way, and for an input that is
        not a JSON object.
    """
    if not isinstance(hook_input, dict) or hook_input.get("agent_id") is not None:
        return None
    event = hook_input.get("hook_event_name")
    if event == "PreCompact":
        return _BEFORE
    if event == "SessionStart" and hook_input.get("source") == "compact":
        return _AFTER
    return None


def main() -> int:
    """Print the words for the hook input on stdin, if it has any.

    Returns:
        0 on every path: the hook never blocks a compaction or a session.
    """
    try:
        said = words(json.load(sys.stdin))
    except (ValueError, RecursionError):
        return 0
    if said is not None:
        print(said)
    return 0


if __name__ == "__main__":
    sys.exit(main())
