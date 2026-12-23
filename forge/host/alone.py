#!/usr/bin/python3 -EsB
"""The one lock of what changes or reads the machine's packaged files, and the one way it is taken.

An install replaces a package's files in place, so production's deploy must never read some of them
before an install and the rest after (step#5223), and two installs must never cross.  Each install,
homelab-apply's or shekel-install's, holds the lock while it checks what it is about to do, does it
and records it (``alone``), and never while it waits on a person, the network or systemd: held
through Josh's prompt it would refuse every deploy until he answered (task#6014).  Production's
deploy, its emergency command and its restores hold it for their whole run.

They take it by this file's own command, ``homelab-apply-hold COMMAND [ARGUMENT...]``, which takes
the lock and becomes COMMAND, so COMMAND, and each program it starts, holds it until the last of
them ends (``deploy/shekel-deploy-launcher.sh``).  So the lock's path, and how it is taken, are
here alone: the two packages reach the machine from two branches, and a path each spelled could
part, and then neither would keep the other out.

The lock is taken without waiting.  Held already, it is refused.
"""

import fcntl
import os
import signal
import sys
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import NoReturn

from refusal import Refusal

LOCK = Path("/var/lib/homelab-apply/lock")

# What a terminal, or a session that goes away, sends to end or suspend a program.
_STOPPING = (signal.SIGINT, signal.SIGTERM, signal.SIGHUP, signal.SIGTSTP)


@contextmanager
def alone(lock: Path) -> Iterator[None]:
    """Hold the lock at ``lock``, none of ``_STOPPING`` acting on this program, which has one
    thread, or on one it starts, until it is let go: an install cut short would leave its files
    half replaced, and one suspended would keep the lock.

    Print nothing while it is held, since a terminal whose output is stopped would keep it too.
    Raises Refusal when it is held already.
    """
    descriptor = _taken(lock)
    try:
        before = signal.pthread_sigmask(signal.SIG_BLOCK, _STOPPING)
        try:
            yield
        finally:
            signal.pthread_sigmask(signal.SIG_SETMASK, before)
    finally:
        # Closing it lets the lock go.
        os.close(descriptor)


def main(command: list[str]) -> NoReturn:
    """Take the lock and become ``command``, a program's full path and its arguments, or say why
    not and exit 1."""
    try:
        descriptor = _taken(LOCK)
    except Refusal as refusal:
        sys.exit(f"homelab-apply-hold: refused: {refusal}")
    os.set_inheritable(descriptor, True)
    os.execv(command[0], command)


def _taken(lock: Path) -> int:
    """The lock at ``lock``, taken: the descriptor that holds it until it is closed.

    Raises Refusal when an install, or a run of production's deploy or restore, holds it.
    """
    lock.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    descriptor = os.open(lock, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600)
    try:
        fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError as error:
        os.close(descriptor)
        raise Refusal(f"an install, or a deploy or restore of production's, is running, holding "
                      f"{lock}: nothing was changed; run it again once that ends") from error
    return descriptor


if __name__ == "__main__":
    main(sys.argv[1:])
