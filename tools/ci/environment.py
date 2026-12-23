"""The variables a CI job hands the landing check and the plan tracker's door client: each read
when what it opens is first used, and refused unset or empty (:func:`variable`).  The weekly
update's queue, publish and release-due jobs refuse an unset or empty variable by a second
spelling, ``tools/update/app.py``'s ``unset``, which step#4328 deletes for this one.

Its readers: :mod:`tools.quill.landing`, for the job's own token, and the repository and the
API address it reads the pull request from, and :mod:`tools.ci.plan_door`, for the secrets each
request to the plan tracker's ``/ci/`` door carries.  Split out of ``landing`` (task#4290) when
the door's client came to read its secrets the same way, since ``landing`` imports the client;
moved here from ``tools/quill`` (task#4323) when the client did, so the bottom layer reads it too.
"""
from __future__ import annotations

import os


class NotSet(LookupError):
    """An environment variable a tool reads is unset or empty."""


def variable(name: str, what: str) -> str:
    """The value of the environment variable ``name``, without which ``what``.

    Raises:
        NotSet: when that variable is unset or empty.
    """
    value = os.environ.get(name, "")
    if not value:
        raise NotSet(f"{name} is not set, so {what}")
    return value
