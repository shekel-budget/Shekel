"""A ``requests`` session as the tests of ``tools/`` stand it in for a client that is handed one
(:class:`tools.quill._github.GitHub`, :class:`tools.update.gitea.Gitea`): the one method the client
calls, a test's own function, and each answer a :class:`requests.Response`, so its text and its
JSON are read by ``requests`` itself.  Nothing reaches a network.
"""
from __future__ import annotations

import io
import json
from collections.abc import Callable, Mapping
from types import SimpleNamespace
from typing import NoReturn

import requests


def answered(status: int, body: object = "",
             headers: Mapping[str, str] | None = None) -> requests.Response:
    """An answer of ``status`` with the header fields ``headers``: its body ``body`` as it is where
    that is text, none by default, else ``body`` in JSON."""
    text = body if isinstance(body, str) else json.dumps(body)
    answer = requests.Response()
    answer.status_code = status
    answer.headers.update(headers or {})
    answer.encoding = "utf-8"
    answer.raw = io.BytesIO(text.encode())
    return answer


def session_of(request: Callable[..., requests.Response]) -> SimpleNamespace:
    """A session whose every request ``request`` answers, called as
    :meth:`requests.Session.request` is."""
    return SimpleNamespace(request=request)


def _refused(method: str, url: str, **_sent: object) -> NoReturn:
    """Fail the test: it asked for something."""
    raise AssertionError(f"{method} {url}")


def untouched() -> SimpleNamespace:
    """A session no request may reach."""
    return session_of(_refused)
