"""The Monday update's publish on GitHub (rulings plan#2351, plan#2448, plan#2450): GitHub's side
of :mod:`tools.update.publishing`, which holds every decision the publish makes and the order it
makes them in, for GitHub and for the Gitea on this computer (:mod:`tools.update.gitea_publish`)
alike.

**It runs main's own code holding the update App's token, and no package code but the
``landing`` group's** (``.github/workflows/updates.yml``'s ``publish`` job): ``requests`` and
``cryptography`` and the packages they need, installed from main's lock, each file checked
against its hash.  What it publishes is the folder the ``refresh`` job wrote, which ran
package code and held no secret (:mod:`tools.update.folder`), and no workflow restores a cache
that code could write (ruling plan#2471).

**Each commit is made through GitHub's API**: a tree on the ``dev`` commit's tree holding the
change's files, then the commit, which GitHub signs as the App's, then its branch made or moved
there.  That the ``dev`` commit is ``dev``'s or in its history is GitHub's compare's to say.
Each read it makes needs none of the token's permissions, the repository being public
(measured, ``.github/workflows/updates.yml``, THE KEY).

Usage, at the root of a checkout of this repository::

    UPDATE_TOKEN=<token> GITHUB_REPOSITORY=<owner>/<name> \\
        python -m tools.update.publish <folder> <dev-commit>

It prints a line for each branch, what it did, and exits as :mod:`tools.update.publishing`
says; 1 too where a variable is unset, saying which.
"""
from __future__ import annotations

import argparse
import base64
import os
import sys
from collections.abc import Mapping, Sequence
from functools import partial
from pathlib import Path

import requests

from tools.quill.door import GitHub, GitHubError, paged, reading
from tools.update import folder, publishing
from tools.update.app import DEVELOPER, INTO, REPOSITORY_VARIABLE, TOKEN_VARIABLE, unset
from tools.update.publishing import PROPOSING, Base, Closed

#: A regular file's mode in a git tree, each file a change carries.
_FILE = "100644"
#: GitHub's compare status when the commit compared from is the other's or in its history.
_IN_HISTORY = frozenset({"identical", "ahead"})
#: A page of the pull requests closed unmerged into ``dev`` from one branch, newest first,
#: each with its head, whether it came from a fork, and who closed it last
#: (``timelineItems(last: 1)``: the newest close, with no page of a pull request's events to
#: walk).  Like every read the publish and the queue make, it needs none of the token's
#: permissions, the repository being public (measured, ``.github/workflows/updates.yml``,
#: THE KEY).
_CLOSED = """query($owner: String!, $name: String!, $branch: String!, $after: String) {
  repository(owner: $owner, name: $name) {
    pullRequests(headRefName: $branch, baseRefName: "%s", states: CLOSED, first: 100,
                 after: $after, orderBy: {field: CREATED_AT, direction: DESC}) {
      nodes {
        number isCrossRepository headRefOid
        timelineItems(last: 1, itemTypes: [CLOSED_EVENT]) {
          nodes { ... on ClosedEvent { actor { login } } }
        }
      }
      pageInfo { hasNextPage endCursor }
    }
  }
}""" % INTO


class _OnGitHub(publishing.Host):
    """GitHub, as the publish's decisions ask it (:class:`tools.update.publishing.Host`)."""

    name = "GitHub"
    refusals = (GitHubError, requests.RequestException)
    developer = DEVELOPER

    def __init__(self, github: GitHub, repository: str) -> None:
        """Ask ``github`` of ``repository`` (``<owner>/<name>``)."""
        self._github = github
        self._repository = repository

    def _rest(self, method: str, path: str, body: dict | None = None) -> object:
        """One request of GitHub's REST API for ``path`` under the repository."""
        return self._github.rest(method, f"/repos/{self._repository}{path}", body)

    def outside(self, commit: str) -> str | None:
        """GitHub's compare of ``commit`` with ``dev``: its status where it is neither."""
        with reading(f"{commit[:12]} against {INTO}"):
            status = self._rest("GET", f"/compare/{commit}...{INTO}")["status"]
        return None if status in _IN_HISTORY else status

    def tree_of(self, commit: str) -> str:
        """The tree GitHub's record of ``commit`` names."""
        with reading(f"commit {commit[:12]}"):
            return self._rest("GET", f"/git/commits/{commit}")["tree"]["sha"]

    def branches(self) -> dict[str, str]:
        """Each branch under :data:`folder.PREFIX`, GitHub's matching refs."""
        with reading(f"the branches under {folder.PREFIX}"):
            refs = self._rest("GET", f"/git/matching-refs/heads/{folder.PREFIX}")
        return {ref["ref"].removeprefix("refs/heads/"): ref["object"]["sha"] for ref in refs}

    def tree(self, files: Mapping[str, str], base: Base) -> str:
        """A tree on ``base``'s, made by GitHub, which answers the same id for the same
        files."""
        return self._rest("POST", "/git/trees", {
            "base_tree": base.tree,
            "tree": [{"path": name, "mode": _FILE, "type": "blob", "content": text}
                     for name, text in files.items()]})["sha"]

    def holds(self, commit: str, tree: str, base: Base) -> bool:
        """GitHub's record of ``commit``: its tree and its parents."""
        with reading(f"commit {commit[:12]}"):
            held = self._rest("GET", f"/git/commits/{commit}")
        return (held["tree"]["sha"] == tree
                and [parent["sha"] for parent in held["parents"]] == [base.commit])

    def commit(self, message: str, tree: str, base: Base) -> str:
        """A commit GitHub makes, and signs as the App's."""
        return self._rest("POST", "/git/commits", {
            "message": message, "tree": tree, "parents": [base.commit]})["sha"]

    def point(self, branch: str, commit: str, held: str | None) -> None:
        """``branch``'s ref made, or moved by force."""
        if held is None:
            self._rest("POST", "/git/refs", {"ref": f"refs/heads/{branch}", "sha": commit})
        else:
            self._rest("PATCH", f"/git/refs/heads/{branch}", {"sha": commit, "force": True})

    def open_pull(self, branch: str) -> int | None:
        """The open pull request GitHub lists for ``branch`` of the repository's owner."""
        owner = self._repository.split("/", 1)[0]
        with reading(f"the open pull requests from {branch}"):
            pulls = self._rest("GET", f"/pulls?state=open&base={INTO}&head={owner}:{branch}")
        return pulls[0]["number"] if pulls else None

    def closed(self, branch: str) -> list[Closed]:
        """GraphQL's closed pull requests from ``branch``, each with its newest close's
        actor."""
        owner, name = self._repository.split("/", 1)
        pulls, _ = paged(partial(self._github.graphql, _CLOSED, owner=owner, name=name,
                                 branch=branch),
                         lambda answer: answer["repository"]["pullRequests"],
                         f"the pull requests closed from {branch}")
        return [Closed(pull["number"], pull["headRefOid"], pull["isCrossRepository"],
                       closes[0]["actor"]["login"]
                       if (closes := pull["timelineItems"]["nodes"]) and closes[0]["actor"]
                       else None)
                for pull in pulls]

    def proposing(self, commit: str) -> dict[str, str] | None:
        """GitHub's list of the files ``commit`` changes, each read as its blob."""
        with reading(f"the files commit {commit[:12]} changes"):
            changed = self._rest("GET", f"/commits/{commit}")["files"]
        held = {}
        for entry in changed:
            if entry["filename"] in PROPOSING:
                with reading(f"{entry['filename']} at {commit[:12]}"):
                    held[entry["filename"]] = self._rest(
                        "GET", f"/git/blobs/{entry['sha']}")["content"]
        try:
            return {name: base64.b64decode(content).decode("utf-8")
                    for name, content in held.items()}
        except ValueError:
            return None

    def refresh(self, number: int, change: folder.Change) -> None:
        """GitHub's edit of the pull request."""
        self._rest("PATCH", f"/pulls/{number}", {"title": change.title, "body": change.body})

    def open(self, change: folder.Change) -> int:
        """GitHub's new pull request."""
        return self._rest("POST", "/pulls", {"title": change.title, "body": change.body,
                                             "head": change.branch, "base": INTO})["number"]

    def delete(self, branch: str, held: str) -> None:
        """GitHub's delete of the ref, whatever it holds."""
        self._rest("DELETE", f"/git/refs/heads/{branch}")


def run(github: GitHub, repository: str, out: Path, base: str) -> int:
    """Publish each change in the folder ``out``, prepared from ``dev``'s commit ``base``, to
    ``repository`` on ``github`` (:func:`tools.update.publishing.run`)."""
    return publishing.run(_OnGitHub(github, repository), out, base)


def main(argv: Sequence[str] | None = None) -> int:
    """Publish the folder the command line names, prepared from the ``dev`` commit it names,
    with the token and to the repository the environment names."""
    parser = argparse.ArgumentParser(prog="python -m tools.update.publish",
                                     description="The Monday update's publish (ruling "
                                                 "plan#2351).")
    parser.add_argument("out", type=Path, help="the folder the refresh wrote")
    parser.add_argument("base", help="the dev commit the refresh read")
    args = parser.parse_args(argv)
    if missing := unset(TOKEN_VARIABLE, REPOSITORY_VARIABLE):
        print(f"update publish: {', '.join(missing)} unset, so nothing was published",
              file=sys.stderr)
        return 1
    return run(GitHub(os.environ[TOKEN_VARIABLE]), os.environ[REPOSITORY_VARIABLE], args.out,
               args.base)


if __name__ == "__main__":
    sys.exit(main())
