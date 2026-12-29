"""How the commit hook ends: refused (:class:`Refused`), failed, printed as one line
(:func:`described`), or with what its work returns (:func:`exit_status`).  CI's landing check,
the session-start hook's release line, the release tool and the update tools print a failure by
:func:`described` too.

Apart from ``_github`` (task#1990, from step#1861's review) so the commit hook, which reads
local git alone, never imports the HTTP path to GitHub: it once loaded that module and its
installed packages, and a shell whose ``python`` lacked them failed every commit.  This module
imports the standard library alone, and the commit hook's test runs the hook with no installed
package (``test_commit_hook``).
"""
from __future__ import annotations

import sys
from collections.abc import Callable


class Refused(Exception):
    """A command that will not run as asked; its message says why."""


def exit_status(act: Callable[[], int], failures: tuple[type[Exception], ...]) -> int:
    """The exit status of a door that runs ``act``, as each door's docstring states it: what
    ``act`` returns; 1 when it is refused (:class:`Refused`), printed ``refused: <why>``; and 2
    when it fails with one of ``failures``, printed ``failed: <the failure>`` on one line
    (:func:`described`); each printed on standard error."""
    try:
        return act()
    except Refused as refused:
        print(f"refused: {refused}", file=sys.stderr)
        return 1
    except failures as error:
        print(f"failed: {described(error)}", file=sys.stderr)
        return 2


def described(error: BaseException) -> str:
    """A failure as ONE line: its message, then what was being read when it ended (each
    note :func:`_github.reading` added), each run of whitespace one space.  One line, because
    a scheduled run's failure is pushed with that run's last fifteen log lines
    (``notify-failure@``, the homelab's package), and GitHub's 504 page, which its answer
    text carries, took twenty printed as it came (measured 2026-10-26, the page cut at 500
    characters), pushing the failure itself out.  The line is a run's last only if what it
    printed before reached the log first: off a terminal Python buffers stdout, and not
    stderr, where this one goes."""
    return " ".join("; ".join([str(error), *getattr(error, "__notes__", ())]).split())
