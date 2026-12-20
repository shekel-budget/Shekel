"""How a tool on this computer tells the plan tracker: the installed ``quill alert``, the local
door's write, where GitHub's workflows post to ``/ci/alert`` (:mod:`tools.update.teller`, which
holds what both kinds of teller share).  Its readers: the image scan
(:mod:`tools.update.scan_alerts`, ruling plan#4317), and on Gitea the daily update queue
(:mod:`tools.update.gitea_queue`) and the notice of a release due
(:mod:`tools.update.release_told`; plan#4379).

Standard library alone, as the scan's judge is.
"""
from __future__ import annotations

import json
import subprocess
from collections.abc import Mapping

from tools.update.teller import Untaken

#: The longest one ``quill alert`` may take: the installed client waits up to 60 s for an
#: answer, and on an answer lost sends again for up to 60 s more, the last send waiting its own
#: 60 s (the tracker's ``client/door.py`` ``ANSWER_SECONDS`` and ``client/cli.py``
#: ``RESEND_FOR_SECONDS``, read 2026-12-13 at 2130683), so one still running after this has
#: hung.
ALERT_SECONDS = 300


def command(teller: str) -> tuple[str, ...]:
    """``quill alert`` as ``teller``, its inputs read from its standard input, a pipe, so they are
    written to no file."""
    return ("quill", "alert", "--teller", teller, "--inputs-file", "/dev/stdin")


def asked(alert: tuple[str, ...], inputs: Mapping[str, object],
          seconds: float) -> subprocess.CompletedProcess[bytes]:
    """``inputs`` told to the plan by ``alert``, a :func:`command`: the finished run, whatever it
    exited.

    Raises:
        subprocess.TimeoutExpired: when it did not finish within ``seconds``.
        OSError: when it could not be run.
    """
    return subprocess.run(alert, input=json.dumps(inputs).encode("utf-8"), capture_output=True,
                          timeout=seconds, check=False)


def told(teller: str, inputs: Mapping[str, object]) -> str:
    """``inputs`` told to the plan as ``teller``: the plan's answer, saying the card it filed, the
    card it put what was told on, or the cards that hold it already.

    Raises:
        tools.update.teller.Untaken: when ``quill alert`` could not be run or finish, or exited
            anything but 0, quoting what it said.
    """
    try:
        done = asked(command(teller), inputs, ALERT_SECONDS)
    except subprocess.TimeoutExpired as error:
        raise Untaken(f"quill alert did not finish within {ALERT_SECONDS} s") from error
    except OSError as error:
        raise Untaken(f"quill alert could not be run: {error}") from error
    if done.returncode:
        said = (done.stderr + done.stdout).decode("utf-8", errors="replace")
        raise Untaken(f"quill alert exited {done.returncode}: {' '.join(said.split())}")
    return done.stdout.decode("utf-8", errors="replace").strip()
