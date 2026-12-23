"""What a tool on this computer is handed to reach the Gitea here, read with the standard library
alone: the account and token systemd hands its unit (:func:`credential`), the repository its
address names (:func:`located`), how long a request may wait (:data:`TIMEOUT_SECONDS`), and
how many entries a page of a listing is asked for (:data:`PAGE`).

The updates' tools ask Gitea through :mod:`tools.update.gitea`, which needs ``requests``; the
scheduled checks' alert (:mod:`tools.update.scheduled_alert`) runs as ``python3 -S``, with no
package installed (task#2481), so what both read is here, where both import it.
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit

#: How many seconds one request waits for Gitea to connect, and then for each part of an answer.
TIMEOUT_SECONDS = 30
#: How many entries a page of a listing is asked for, Gitea's own cap where it is left as it
#: ships.  A listing ends at its first empty page, never at a short one
#: (:mod:`tools.update.gitea`).
PAGE = 50
#: The variable naming the folder systemd hands a unit its credentials in, and the file there.
CREDENTIALS_VARIABLE = "CREDENTIALS_DIRECTORY"
CREDENTIAL = "gitea"


@dataclass(frozen=True)
class Credential:
    """An account of Gitea's and its ``token``."""

    account: str
    token: str


def credential(folder: str) -> Credential:
    """The account and token ``folder``'s :data:`CREDENTIAL` holds, in the two lines git's
    credential helpers answer with (``username=`` and ``password=``), as systemd hands it to a
    unit.

    Raises:
        OSError: when it cannot be read.
        ValueError: when it holds no ``username=`` or no ``password=`` line.
    """
    path = Path(folder) / CREDENTIAL
    held = dict(line.split("=", 1) for line in path.read_text(encoding="utf-8").splitlines()
                if "=" in line)
    if not (held.get("username") and held.get("password")):
        raise ValueError(f"{path} holds no username= and password= lines")
    return Credential(held["username"], held["password"])


def located(address: str) -> tuple[str, str]:
    """The Gitea that serves the repository git fetches from ``address``, as its scheme and host
    (``http://127.0.0.1:3000``), and that repository, as ``OWNER/NAME``."""
    parts = urlsplit(address)
    return f"{parts.scheme}://{parts.netloc}", parts.path.strip("/").removesuffix(".git")
