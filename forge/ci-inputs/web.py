"""The filler's one way to the internet: a download from a site ``publishers.py`` lists.

Every site a download passes through is checked against ``FILLER_SITES``, each one a publisher
sends it on to included, and nothing is asked but over TLS.  What comes back is only bytes here:
the caller checks them against the commit's pin.
"""

import http.client
import json
import re
import time
from pathlib import Path
from typing import BinaryIO
from urllib.error import HTTPError
from urllib.parse import urlencode, urlsplit
from urllib.request import BaseHandler, Request, build_opener

from publishers import FILLER_SITES

ANYTHING = "*/*"

# releases.astral.sh refuses the name Python's urllib gives itself (measured 2026-12-16).
_AGENT = "ci-inputs"
# How long a site may say nothing, in seconds: to git too (``stock.git``).
SILENCE_SECONDS = 60
# A site that fails for a moment would cost a job its input, so each download is tried this often,
# with a pause before each further try, in seconds.
_TRIES = 3
_PAUSE_SECONDS = 2
_PIECE = 1024 * 1024
# The answers that a further try may change: too many requests, and the site's own faults.
_PASSING = (429, 500, 502, 503, 504)
# One setting of a registry's "sign in over there" header.
_SETTING = re.compile(r'(\w+)="([^"]*)"')


class FetchError(Exception):
    """An input that could not be fetched, or is not the one pinned: which, and why."""


class _ListedSites(BaseHandler):
    """Refuses every request, a redirect's included, that is not to a listed site over TLS."""

    def https_request(self, request: Request) -> Request:
        """The request unchanged; FetchError when the filler may not make it."""
        asked = urlsplit(request.full_url)
        if asked.scheme != "https" or asked.netloc not in FILLER_SITES:
            raise FetchError(f"{asked.scheme}://{asked.netloc} is not a site the filler may ask "
                             "(publishers.py)")
        return request

    http_request = https_request


class Web:
    """Downloads from the listed sites, signing in to a registry that asks for it."""

    def __init__(self) -> None:
        """Nothing is asked yet."""
        self._opener = build_opener(_ListedSites)

    def save(self, address: str, path: Path, room: int, accept: str = ANYTHING) -> None:
        """Download ``address`` to the file ``path``, asking for the type ``accept``.

        Raises FetchError when a site on the way is not listed, the download is longer than
        ``room`` bytes, or it still fails when tried again.
        """
        for left in reversed(range(_TRIES)):
            failure: Exception
            try:
                with self._answer(address, accept) as answer, path.open("wb") as file:
                    _copy(address, answer, file, room)
                return
            except HTTPError as error:
                failure = error
                if error.code not in _PASSING:
                    break
            except (OSError, http.client.HTTPException) as error:
                failure = error
            if left:
                time.sleep(_PAUSE_SECONDS * (_TRIES - left))
        raise FetchError(f"{address}: {failure}") from failure

    def _answer(self, address: str, accept: str) -> http.client.HTTPResponse:
        """The answer to a request for ``address``, signed in if its registry asks for that."""
        try:
            return self._ask(address, accept, "")
        except HTTPError as error:
            asked = error.headers.get("WWW-Authenticate", "")
            if error.code != 401 or not asked.startswith("Bearer "):
                raise
        return self._ask(address, accept, self._token(asked))

    def _token(self, asked: str) -> str:
        """A token for what the header ``asked`` names, given to anyone who asks for one."""
        settings = dict(_SETTING.findall(asked))
        query = urlencode({name: settings[name] for name in ("service", "scope")
                           if name in settings})
        address = f"{settings.get('realm', '')}?{query}"
        with self._ask(address, ANYTHING, "") as answer:
            try:
                return json.load(answer)["token"]
            except (ValueError, KeyError) as error:
                raise FetchError(f"{address}: gives no token") from error

    def _ask(self, address: str, accept: str, token: str) -> http.client.HTTPResponse:
        """Ask for ``address``.

        The token is never sent on with a redirect: it is the registry's, and the store its layers
        come from is another site.
        """
        request = Request(address, headers={"Accept": accept, "User-Agent": _AGENT})
        if token:
            request.add_unredirected_header("Authorization", f"Bearer {token}")
        return self._opener.open(request, timeout=SILENCE_SECONDS)


def _copy(address: str, answer: http.client.HTTPResponse, file: BinaryIO, room: int) -> None:
    """Write ``answer`` to ``file``, refusing one longer than ``room`` bytes or cut short."""
    length = answer.headers.get("Content-Length")
    written = 0
    while piece := answer.read(_PIECE):
        written += len(piece)
        if written > room:
            raise FetchError(f"{address}: longer than the {room} bytes the store has room for")
        file.write(piece)
    if length is not None and written != int(length):
        raise http.client.IncompleteRead(b"", int(length) - written)
