"""The update App as the workflow's keyed jobs hand it to the queue (:mod:`tools.update.queue`)
and the publish (:mod:`tools.update.publish`), ruling plan#2448: the variables holding its
token and naming the repository it acts on, and the branch every update merges into; the
developer the release-due job's issue mentions (ruling plan#2829); each bot the update acts as,
by the login GitHub's GraphQL names it, and which bot wrote a node (:func:`bot_of`); and the
mark the queue gives each thing it tells the plan tracker (:func:`mark`).

Until plan#4326 deletes ``tools/quill/_waits.py``, the marker the App's comments held for each
thing they told (:func:`marker`, :func:`markers`) stays for its readers: ``quill sync``'s waits
pass, which read those comments, and the image scan's findings (``tools/update/scan.py``,
until plan#4325).  The queue writes no comment (plan#4324).

A leaf of the standard library and :mod:`tools.ci.gitcmd`, which quill imports too.
"""
from __future__ import annotations

import hashlib
import os
import re

from tools.ci.gitcmd import DEV

#: The variable holding the update App's token, minted for the one job that reads it.
TOKEN_VARIABLE = "UPDATE_TOKEN"
#: The variable naming the repository, ``<owner>/<name>``, as GitHub Actions sets it.
REPOSITORY_VARIABLE = "GITHUB_REPOSITORY"
#: The branch every update merges into.
INTO = DEV.partition("/")[2]
#: The developer's GitHub login, whom the release-due issue mentions: a mention is what reaches
#: him (measured 2026-10-27, on the tracker).
DEVELOPER = "SaltyReformed"
#: The update App's slug, the login GraphQL names the bot it acts as by, which opens its pull
#: requests (measured 2026-11-12 on PR 668; REST names it ``shekel-updates[bot]``).  Should a
#: rename of the App change that login (unmeasured), this changes with it in the same release:
#: else the queue reads none of the App's pull requests as a bot's, and judges none of them.
APP = "shekel-updates"
#: The login GraphQL names the bot of the workflow's own token by, which opens the release-due
#: job's issue, and opened the alert's until plan#4324 (measured 2026-11-13 on #676; REST names
#: it ``github-actions[bot]``).
ACTIONS = "github-actions"

#: A marker in a comment of the App's, naming by its digest one thing it told
#: (:func:`marker`), so nothing a pull request carried was spelled inside an HTML comment; and
#: the expression finding each in a text, made from it.  Its word ``mention`` is from when the
#: comments mentioned the developer (until plan#3627).  Read by ``quill sync`` and the scan
#: alone, until plan#4326 deletes it.
_MARKER = "<!-- update: mention {} -->"
_MARKED = re.compile(re.escape(_MARKER).replace(r"\{\}", "([0-9a-f]{64})"))


def unset(*names: str) -> list[str]:
    """Each of the variables ``names`` that is unset or empty, in their order."""
    return [name for name in names if not os.environ.get(name, "")]


def bot_of(node: dict) -> str | None:
    """The login of the bot that wrote ``node``, a pull request, issue or comment as GraphQL
    answers its ``author { __typename login }``: None for a person's, whatever its login, and
    for an author since deleted, which GitHub answers as null.  A login alone names no bot: a
    user may hold one a bot's slug spells, as no user held ``shekel-updates`` on 2026-11-13
    (``gh api users/shekel-updates``: 404) but nothing says none can, and a comment of theirs
    holding a marker would be read as the App's.  GraphQL's ``__typename`` tells them apart:
    ``Bot`` for the App's comment on PR 668 and the workflow's issue #676 (measured
    2026-11-13 13:12 UTC)."""
    author = node["author"]
    return author["login"] if author and author["__typename"] == "Bot" else None


def mark(told: str) -> str:
    """The mark the queue gives ``told``, one thing it tells the plan tracker, as the
    tracker's ``alert`` names it: its SHA-256 digest, in hex.  A thing told is a sentence of
    the queue's (``card <what it waits on>``), and what a change waits on can be a whole
    refusal of the landing check's walk, past the 100 characters the tracker holds a mark to:
    its digest is 64 whatever it digests."""
    return hashlib.sha256(told.encode()).hexdigest()


def marker(told: str) -> str:
    """The marker naming ``told``, one thing the update told, by its digest (:func:`mark`): the
    one form of it, which every reader of the App's comments found (:func:`markers`)."""
    return _MARKER.format(mark(told))


def markers(text: str) -> tuple[str, ...]:
    """Each marker (:func:`marker`) ``text`` holds, in its order, each once."""
    return tuple(dict.fromkeys(_MARKER.format(digest) for digest in _MARKED.findall(text)))
