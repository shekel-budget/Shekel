"""Shared by the Claude Code hooks in this directory that are written in Python.

Import it; do not run it.  ``_hooklib.sh`` is its counterpart for the shell
hooks.  It imports only the standard library, as its importers do.
"""

import json
import sys


def main_session_input() -> dict[str, object] | None:
    """Return the hook input on stdin when it is the main session's, else None.

    A subagent's events fire the same hooks with ``agent_id`` set and the MAIN
    session's ``transcript_path``, while the hook's words would reach only the
    subagent (measured 2026-10-27), so its input is not the session's.

    Returns:
        The input's JSON object.  None for a subagent's, and for one that is
        not a JSON object or nests past Python's recursion limit: a hook that
        only informs has nothing to say about it.
    """
    try:
        hook_input = json.load(sys.stdin)
    except (ValueError, RecursionError):
        return None
    if not isinstance(hook_input, dict) or hook_input.get("agent_id") is not None:
        return None
    return hook_input
