"""What a program a test starts is handed of this process's environment, where it is not handed
all of it: the one list for a child that runs Python.

A test that writes its child's environment out by hand, as those of the shell scripts do, leaves
that child on the real day unless it names ``LD_PRELOAD`` too.
"""
from __future__ import annotations

import os

# What Python needs to run, and ``LD_PRELOAD``: the clock of a run whose today is another day
# (``scripts/moved_clock.c``).  A child without it is on the real day.
_HANDED_ON = ("PATH", "PYTHONPATH", "PYTHONHOME", "HOME", "VIRTUAL_ENV", "LANG", "LC_ALL",
              "LD_PRELOAD")


def child_env(*also: str) -> dict[str, str]:
    """The start of a child's environment: what a Python program needs to run on this run's
    clock, and nothing that names a database, a secret or a setting of the app's.

    Args:
        also: Names a case hands on besides, by saying so.

    Returns:
        Each of those names this process has, with its value.  A new mapping, the caller's to
        add to.
    """
    return {name: os.environ[name] for name in (*_HANDED_ON, *also) if name in os.environ}
