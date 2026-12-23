"""Josh's approval of an apply: the commit's first characters, typed at his terminal.

homelab-apply asks at the terminal it was started from, ``TERMINAL``, never its standard input,
so no pipe or file answers for him.  It asks once the diff is shown, and first discards whatever
was typed before, so the answer is typed after the diff is read.  Only the first ``TYPED`` or more
characters of the commit's id approve it: anything else, or no answer, ends the apply with nothing
installed.
"""

import io
import os
import termios
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import TextIO

from refusal import Refusal

TERMINAL = Path("/dev/tty")
TYPED = 7


@contextmanager
def open_terminal(path: Path) -> Iterator[TextIO]:
    """The terminal at ``path``, open to ask at and to read the answer from.

    Raises Refusal when it cannot be opened, as when homelab-apply was started with no terminal.
    """
    try:
        descriptor = os.open(path, os.O_RDWR | os.O_NOCTTY | os.O_CLOEXEC)
    except OSError as error:
        raise Refusal(f"there is no terminal to type the commit's characters at: {error}") \
            from error
    # Python's open refuses to read and write a terminal, which cannot seek, so it is opened as
    # getpass opens it.
    with io.TextIOWrapper(io.FileIO(descriptor, "r+"), encoding="utf-8", errors="replace",
                          write_through=True) as terminal:
        yield terminal


def confirm(commit: str, terminal: TextIO) -> None:
    """Ask at ``terminal`` for the first ``TYPED`` or more characters of ``commit``.

    Raises Refusal unless they are what is typed.
    """
    termios.tcflush(terminal.fileno(), termios.TCIFLUSH)
    terminal.write(f"To install it, type the first {TYPED} or more characters of {commit}; "
                   f"anything else stops it: ")
    typed = terminal.readline().removesuffix("\n")
    if len(typed) < TYPED or not commit.startswith(typed):
        raise Refusal(f"{typed!r} is not the first {TYPED} or more characters of {commit}: "
                      f"nothing is installed")
