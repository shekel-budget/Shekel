"""The update App as the workflow's keyed jobs hand it to the queue (:mod:`tools.update.queue`)
and the publish (:mod:`tools.update.publish`), ruling plan#2448: the variables holding its
token, naming it by its slug and naming the repository it acts on, and the branch every update
merges into; the developer the release-due job's issue mentions (ruling plan#2829); the bot the
workflow's own token acts as, by the login GitHub's GraphQL names it, and which bot wrote a node
(:func:`bot_of`); and the mark the queue gives each thing it tells the plan tracker
(:func:`mark`).

A leaf of the standard library and :mod:`tools.ci.gitcmd`, which quill imports too.
"""
from __future__ import annotations

import hashlib
import os

from tools.ci.gitcmd import DEV

#: The variable holding the update App's token, minted for the one job that reads it.
TOKEN_VARIABLE = "UPDATE_TOKEN"
#: The variable naming the update App by its slug, the login GraphQL names the bot it acts as
#: by, which opens its pull requests: measured 2026-12-14 on ``shekel-budget/Shekel`` #14,
#: whose author GraphQL names ``{"__typename": "Bot", "login": "shekel-update"}`` where the
#: App's installation names its ``app_slug`` ``shekel-update`` (REST: ``app/shekel-update``).
#: The mint of the token outputs it (``actions/create-github-app-token``'s ``app-slug``, the
#: installation's ``app_slug``), so it names the App whose key minted the token, whatever the
#: App is called, and no copy of the App's name is kept to fall out of step with it (ruling
#: plan#4394).
SLUG_VARIABLE = "UPDATE_APP_SLUG"
#: The variable naming the repository, ``<owner>/<name>``, as GitHub Actions sets it.
REPOSITORY_VARIABLE = "GITHUB_REPOSITORY"
#: The branch every update merges into.
INTO = DEV.partition("/")[2]
#: The developer's GitHub login, whom the release-due issue mentions: a mention is what reaches
#: him (measured 2026-10-27, on the tracker).
DEVELOPER = "SaltyReformed"
#: The login GraphQL names the bot of the workflow's own token by, which opens the release-due
#: job's issue, and opened the alert's until plan#4324 (measured 2026-11-13 on #676; REST names
#: it ``github-actions[bot]``).
ACTIONS = "github-actions"


def unset(*names: str) -> list[str]:
    """Each of the variables ``names`` that is unset or empty, in their order."""
    return [name for name in names if not os.environ.get(name, "")]


def bot_of(node: dict) -> str | None:
    """The login of the bot that wrote ``node``, a pull request as the queue reads it, GraphQL
    answering its ``author { __typename login }``: None for a person's, whatever its login, and
    for an author since deleted, which GitHub answers as null.  A login alone names no bot: a
    user may hold one a bot's slug spells, as no user held ``shekel-updates`` on 2026-11-13
    (``gh api users/shekel-updates``: 404) but nothing says none can, and the queue would judge
    a pull request of theirs as the App's.  GraphQL's ``__typename`` tells them apart:
    ``Bot`` for the App's comment on PR 668 and the workflow's issue #676 (measured
    2026-11-13 13:12 UTC), whose author is the same ``Actor`` a pull request's is."""
    author = node["author"]
    return author["login"] if author and author["__typename"] == "Bot" else None


def mark(told: str) -> str:
    """The mark the queue gives ``told``, one thing it tells the plan tracker, as the
    tracker's ``alert`` names it: its SHA-256 digest, in hex.  A thing told is a sentence of
    the queue's (``card <what it waits on>``), and what a change waits on can be a whole
    refusal of the landing check's walk, past the 100 characters the tracker holds a mark to:
    its digest is 64 whatever it digests."""
    return hashlib.sha256(told.encode()).hexdigest()
