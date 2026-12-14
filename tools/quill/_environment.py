"""The variables CI's landing check is handed: each read when what it opens is first used, and
refused unset or empty (:func:`variable`), the ONE spelling of that refusal.

Its readers: :mod:`tools.quill.landing`, for the job's own token and the repository it reads the
pull request from, and :mod:`tools.quill._ci_door`, for the three secrets its request to the
plan tracker's ci door carries.  Split out of ``landing`` (plan#4290) when the door's client
came to read its secrets the same way, since ``landing`` imports the client.
"""
from __future__ import annotations

import os


class NotSet(LookupError):
    """An environment variable the check reads is unset or empty."""


def variable(name: str, what: str) -> str:
    """The value of the environment variable ``name``, without which ``what``.

    Raises:
        NotSet: when that variable is unset or empty.
    """
    value = os.environ.get(name, "")
    if not value:
        raise NotSet(f"{name} is not set, so {what}")
    return value
