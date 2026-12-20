"""Gitea's REST API, as the updates' tools on this computer ask it (plan#4379): one token, one
repository, every failure one error.

Gitea runs on this computer, so a request is sent once: there is no rate limit and no far network
to wait out, and a write sent twice could do a thing twice.  A failed run says so, and the next
day's run asks again.

**A listing ends at its first empty page**, never at a short one: Gitea caps a page at a size of
its own choosing (``MAX_RESPONSE_ITEMS``), so a page shorter than was asked for may not be the
last, and the count its timeline's header gives is the page's own
(``ListIssueCommentsAndTimeline``, read at 28.4.0 and on ``main``, 2026-12-20).
"""
from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit

import requests

#: How many seconds one request waits for Gitea to connect, and then for each part of an answer.
TIMEOUT_SECONDS = 30
#: How many entries a page is asked for, Gitea's own cap where it is left as it ships.
PAGE = 50
#: The status Gitea answers for what it does not hold.
NOT_FOUND = 404
#: The variable naming the folder systemd hands a unit its credentials in, and the file there.
CREDENTIALS_VARIABLE = "CREDENTIALS_DIRECTORY"
CREDENTIAL = "gitea"


class GiteaError(RuntimeError):
    """Gitea refused a request, or answered it with what cannot be read; ``status`` is the answer's
    HTTP status, None where there was no answer."""

    def __init__(self, status: int | None, message: str) -> None:
        """The error, saying ``message``."""
        super().__init__(message)
        self.status = status


class Gitea:
    """The API of one ``repository`` (``<owner>/<name>``) of the Gitea at ``address``, under
    ``token``.  ``session`` is any object with ``requests.Session.request``'s signature; the tests
    pass one that answers as Gitea would."""

    def __init__(self, address: str, repository: str, token: str,
                 session: requests.Session | None = None) -> None:
        """Ask for ``repository`` at ``address``, sending ``token`` with each request."""
        self.repository = repository
        self._root = f"{address}/api/v1/repos/{repository}"
        self._session = session or requests.Session()
        self._headers = {"Accept": "application/json", "Authorization": f"token {token}"}

    def ask(self, method: str, path: str, *, body: dict[str, object] | None = None,
            query: dict[str, object] | None = None) -> object:
        """One request for ``path`` under the repository: its JSON answer.  No redirect is
        followed, as Gitea answers one for a repository renamed, which is not the one named.

        Raises:
            GiteaError: when Gitea cannot be reached, answers anything but a success, or answers
                with no JSON.
        """
        url = f"{self._root}{path}"
        try:
            response = self._session.request(method, url, headers=self._headers, json=body,
                                             params=query, timeout=TIMEOUT_SECONDS,
                                             allow_redirects=False)
        except requests.RequestException as error:
            raise GiteaError(None, f"{method} {url} -> no answer: {error}") from error
        status = response.status_code
        if not 200 <= status < 300:
            raise GiteaError(status, f"{method} {url} -> {status}: {response.text[:500]}")
        try:
            return response.json()
        except requests.JSONDecodeError as error:
            raise GiteaError(status, f"{method} {url} -> {status} with a body that is not JSON: "
                                     f"{response.text[:200]!r}") from error

    def pages(self, path: str, **query: object) -> Iterator[object]:
        """Each page of the listing at ``path``, asked with ``query``, in order and without end:
        the caller stops at the first that holds nothing.

        Raises:
            GiteaError: as :meth:`ask` raises it.
        """
        number = 1
        while True:
            yield self.ask("GET", path, query={**query, "page": number, "limit": PAGE})
            number += 1

    def listed(self, path: str, **query: object) -> list[dict]:
        """Every entry of the listing at ``path``, asked with ``query``, in Gitea's order.  An
        empty page is ``[]``, or ``null`` for the timeline's.

        Raises:
            GiteaError: as :meth:`ask` raises it.
        """
        found: list[dict] = []
        for page in self.pages(path, **query):
            if not page:
                break
            found += page
        return found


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


def opened(address: str, held: Credential) -> Gitea:
    """The API of the repository git fetches from ``address``, under ``held``'s token."""
    parts = urlsplit(address)
    return Gitea(f"{parts.scheme}://{parts.netloc}",
                 parts.path.strip("/").removesuffix(".git"), held.token)
